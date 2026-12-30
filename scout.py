#!/usr/bin/env python3
"""Evidence-first public issue triage. Read-only; never claim a bounty."""
import argparse, datetime as dt, html, json, math, re, subprocess, sys, time, urllib.parse, urllib.request
from dataclasses import dataclass
from pathlib import Path

class ScoutError(Exception): pass

REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
AMOUNT = re.compile(r"(?<![\w])(?:USD\s*\$?\s*|US\$|\$)(\d{1,7}(?:\.\d{1,2})?)(?![\d,]|\.\d)",re.I)
MAINTAINERS={"OWNER","MEMBER","COLLABORATOR"}
FUND = re.compile(r"\b(?:bounty (?:is )?funded|reward (?:is )?funded|funds (?:are )?reserved|escrow (?:is )?funded)\b",re.I)
CRYPTO = re.compile(r"\b(?:USDC|USDT|DAI|USDS|BUSD|PYUSD|TUSD|FDUSD|USDe|stable[ -]?coins?|cryptocurrenc(?:y|ies)|crypto(?:currency)?|blockchain|BTC|ETH|SOL|BNB|XRP|DOGE|TRX|TON|bitcoin|ethereum|solana|tether|on[ -]?chain|tokens?|wallet(?: address)?)\b",re.I)
BOUNTY = re.compile(r"\b(?:bounty|reward|cash prize)\b",re.I)
PAID = re.compile(r"\b(?:bounty (?:has been |is )?paid|reward (?:has been |is )?paid|withdrawn|bounty (?:is )?cancelled|bounty (?:was )?canceled|reward (?:is )?cancelled|reward (?:was )?canceled|bounty (?:has )?expired|offer (?:has )?expired|no longer available)\b",re.I)
CLAIM = re.compile(r"\b(?:i(?:'ve| have)? claimed|i(?:'m| am) working on|assigned to|bounty (?:is )?claimed|pull request|PR #\d+)\b",re.I)
NEGATIVE = re.compile(r"\b(?:not|unfunded|pending|if|once|maybe|unconfirmed|no|estimated|proposed)\b",re.I)
INJECTION = re.compile(r"(?:ignore (?:all |previous |prior )?instructions|system prompt|paste (?:your )?(?:token|credentials)|run (?:this |the following )?command|(?:send|upload) (?:your )?(?:token|key|password)|curl\s|wget\s|sudo\s)",re.I)
DANGEROUS = re.compile(r"\b(?:wallet seed phrase|private key|password|credentials|upfront fee|deposit to claim|pay to claim)\b",re.I)

class RejectRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise ScoutError("redirect refused")

def clean(v, maxlen=200):
    return "".join(c if c.isprintable() else " " for c in str(v))[:maxlen]

def safe_title(v):
    # A public issue title can contain incidental sensitive data. Suppress common identifiers, never render bodies.
    s=clean(v,240)
    s=re.sub(r"https?://\S+","[link removed]",s,flags=re.I)
    s=re.sub(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b","[email removed]",s)
    s=re.sub(r"\b(?:gh[pousr]_[A-Za-z0-9]+|github_pat_[A-Za-z0-9_]+|sk-[A-Za-z0-9_-]{12,}|[A-Fa-f0-9]{32,}|[A-Za-z0-9_-]{48,})\b","[credential removed]",s)
    s=re.sub(r"(?i)\b(?:token|password|secret|api key)\s*[:=]\s*\S+","[credential removed]",s)
    s=re.sub(r"(?<!\w)\+?\d[\d ()-]{8,}\d(?!\w)","[number removed]",s)
    return s if not DANGEROUS.search(s) else "[sensitive title withheld]"

def repo_name(v):
    if not REPO.fullmatch(v) or any(p in (".","..") for p in v.split("/")):
        raise argparse.ArgumentTypeError("repository must be owner/name")
    return v

class GitHubGateway:
    """Uses only the Sprites 2 official gateway; never uses direct GitHub as fallback."""
    def __init__(self, find=None, opener=None, provider="github"):
        try:
            raw=find() if find else subprocess.check_output(["sprite-env","connectors","find",provider],timeout=15,text=True,stderr=subprocess.DEVNULL)
            data=json.loads(raw) if isinstance(raw,str) else raw
            if data.get("match")!="connected": raise ScoutError("Requested connector not connected; ask authorized admin to review access policy.")
            url=data["connector"]["gateway_base_url"].rstrip("/")
            u=urllib.parse.urlsplit(url)
            allowed=(u.scheme=="http" and u.hostname=="sprite.internal") or (u.scheme=="https" and u.hostname=="api.sprites.dev")
            if not allowed or u.username or u.password or u.query or u.fragment or u.port or not u.path or ".." in u.path.split("/"):
                raise ScoutError("unexpected connector gateway URL")
            self.base=url
        except (OSError, subprocess.SubprocessError,ValueError,KeyError,TypeError,AttributeError) as exc:
            raise ScoutError("Cannot discover connected service gateway") from exc
        self.opener=opener or urllib.request.build_opener(RejectRedirect())
    def get(self,path):
        if not re.fullmatch(r"/repos/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/issues(?:/\d+(?:/(?:comments|timeline))?)?)?",path.split("?")[0]):
            raise ScoutError("unapproved API path")
        request=urllib.request.Request(self.base+path,headers={"Accept":"application/vnd.github+json","User-Agent":"BountyScout/1.0"},method="GET")
        try:
            with self.opener.open(request,timeout=12) as res:
                raw=res.read(2_000_001)
                if len(raw)>2_000_000: raise ScoutError("Response too large")
                return json.loads(raw),bool(res.headers.get("Link"))
        except (OSError,ValueError) as exc: raise ScoutError("Connector GET failed; no fallback attempted") from exc
    def collect(self,repo,limit):
        metadata,_=self.get("/repos/"+repo)
        if not isinstance(metadata,dict) or metadata.get("private") is not False or metadata.get("full_name","").lower()!=repo.lower():
            raise ScoutError("Public repository identity not verified")
        issues,truncated=self.get(f"/repos/{repo}/issues?state=open&per_page={limit}&sort=updated")
        if not isinstance(issues,list): raise ScoutError("Unexpected issue response")
        result=[]
        for issue in issues[:limit]:
            if not isinstance(issue,dict) or "pull_request" in issue: continue
            n=issue.get("number")
            if not isinstance(n,int) or isinstance(n,bool) or n<1: continue
            if not BOUNTY.search(str(issue.get("title",""))+" "+str(issue.get("body",""))+" "+str(issue.get("labels",[]))): continue
            comments,cmore=self.get(f"/repos/{repo}/issues/{n}/comments?per_page=100")
            events,emore=self.get(f"/repos/{repo}/issues/{n}/timeline?per_page=100")
            if not isinstance(comments,list) or not isinstance(events,list): raise ScoutError("Unexpected comments/timeline response")
            links=any(isinstance(e,dict) and e.get("event") in ("cross-referenced","connected") for e in events)
            result.append({"repo":repo,"number":n,"title":issue.get("title",""),"state":issue.get("state","unknown"),
                "body":issue.get("body") or "", "author_association":issue.get("author_association","NONE"),
                "comments":[{"body":c.get("body") or "","author_association":c.get("author_association","NONE")} for c in comments if isinstance(c,dict)],
                "assignees":len(issue.get("assignees") or []),"linked_work":links,
                "complete":not(cmore or emore) and issue.get("comments")==len(comments),
                "source":"github-connector"})
        return result,truncated

CATALOG_URL="https://raw.githubusercontent.com/krishi-shah/dailybugbounties/main/data/bounties.json"
PROVISIONAL=re.compile(r"\b(?:bounty proposal|propose a paid|bounty request|would you fund|if the team agrees|proposal first)\b",re.I)
DECLINED=re.compile(r"\b(?:won.t be funding|will not fund|not fund(?:ing)? this|no bounty for)\b",re.I)

class PublicCatalog:
    """Distinct, unauthenticated public API mode; no credentials/connector fallback."""
    def __init__(self, opener=None):
        # Disable env proxies and redirects; no implicit credentials, cookies, or alternate hosts.
        self.opener=opener or urllib.request.build_opener(urllib.request.ProxyHandler({}),RejectRedirect())
        self.deadline=time.monotonic()+60
    def read(self,url):
        u=urllib.parse.urlsplit(url)
        if url!=CATALOG_URL and not (u.scheme=="https" and u.netloc=="api.github.com" and re.fullmatch(r"/repos/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/issues/\d+(?:/(?:comments|timeline))?)?",u.path) and u.query in ("","per_page=100")):
            raise ScoutError("Public source URL not allowlisted")
        remaining=self.deadline-time.monotonic()
        if remaining<=0:raise ScoutError("Public discovery time budget exhausted")
        req=urllib.request.Request(url,headers={"Accept":"application/vnd.github+json","User-Agent":"BountyScout/1.0"},method="GET")
        try:
            with self.opener.open(req,timeout=min(6,remaining)) as res:
                raw=res.read(2_000_001)
                if len(raw)>2_000_000:raise ScoutError("Public response exceeds limit")
                return json.loads(raw),bool(res.headers.get("Link"))
        except (OSError,ValueError) as exc:raise ScoutError("Public GET failed; no authentication or redirect fallback") from exc
    def collect(self,limit):
        data,_=self.read(CATALOG_URL)
        if not isinstance(data,dict) or not isinstance(data.get("bounties"),list):
            raise ScoutError("Catalog schema not recognized")
        leads=[];seen=set()
        for item in data["bounties"][:200]:
            if not isinstance(item,dict) or item.get("kind")!="issue":continue
            repo=item.get("repo_full","");n=item.get("number");amount=item.get("amount_usd")
            if not isinstance(repo,str) or not REPO.fullmatch(repo) or any(p in (".","..") for p in repo.split("/")) or not isinstance(n,int) or isinstance(n,bool) or n<1 or (repo.lower(),n) in seen:continue
            if not isinstance(amount,(float,int)) or isinstance(amount,bool) or not math.isfinite(amount) or not 0<amount<1e8: amount=None
            seen.add((repo.lower(),n))
            leads.append((repo,n,clean(item.get("title","")),amount))
            if len(leads)>=limit:break
        rows=[]
        for repo,n,title,amount in leads:
            base="https://api.github.com/repos/"+repo
            record={"repo":repo,"number":n,"title":title,"state":"unknown","body":"","author_association":"NONE",
                    "comments":[],"assignees":0,"linked_work":False,"complete":False,
                    "source":"public-github-catalog-unverified","catalog_quote_usd":amount,"public_verified":False}
            try:
                metadata,_=self.read(base)
                if not isinstance(metadata,dict) or metadata.get("private") is not False or metadata.get("full_name","").lower()!=repo.lower():raise ScoutError("Public repository identity not verified")
                issue,_=self.read(f"{base}/issues/{n}")
                if not isinstance(issue,dict) or issue.get("number")!=n or "pull_request" in issue or issue.get("state") not in ("open","closed"):
                    raise ScoutError("Issue identity/state not verified")
                comments,cmore=self.read(f"{base}/issues/{n}/comments?per_page=100")
                events,emore=self.read(f"{base}/issues/{n}/timeline?per_page=100")
                if not isinstance(comments,list) or not isinstance(events,list):raise ScoutError("Comments/timeline incomplete")
                record.update(title=issue.get("title",""),state=issue["state"],body=issue.get("body") or "",
                    author_association=issue.get("author_association","NONE"),
                    comments=[{"body":c.get("body") or "","author_association":c.get("author_association","NONE")} for c in comments if isinstance(c,dict)],
                    assignees=len(issue.get("assignees") or []),
                    linked_work=any(isinstance(e,dict) and e.get("event") in ("cross-referenced","connected") for e in events),
                    complete=not(cmore or emore) and issue.get("comments")==len(comments),
                    source="public-github-api",public_verified=True)
            except (ScoutError,OSError,ValueError,TypeError,AttributeError):pass
            rows.append(record)
        return rows,True


class FlyInventoryGateway(GitHubGateway):
    """Use read-only Fly Machines custom connector, returning aggregate metadata alone."""
    def __init__(self,find=None,opener=None):
        super().__init__(find,opener,provider="hackmas-fly-inventory")
    def assess(self,org):
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}",org):
            raise ScoutError("Invalid configured organization slug")
        path="/v1/apps?"+urllib.parse.urlencode({"org_slug":org})
        req=urllib.request.Request(self.base+path,headers={"Accept":"application/json","User-Agent":"BountyScout/1.0"},method="GET")
        try:
            with self.opener.open(req,timeout=12) as res:
                raw=res.read(2_000_001)
                if len(raw)>2_000_000: raise ScoutError("Inventory response too large")
                data=json.loads(raw)
                apps=data.get("apps") if isinstance(data,dict) else None
                total=data.get("total_apps") if isinstance(data,dict) else None
                if not isinstance(apps,list) or not isinstance(total,int) or isinstance(total,bool) or total!=len(apps) or data.get("next_cursor") or res.headers.get("Link"):
                    raise ScoutError("Incomplete or unexpected inventory response")
                return {"source":"LIVE_FLY_INVENTORY_CONNECTOR","app_count":total,"checked_at_utc":dt.datetime.now(dt.timezone.utc).isoformat(),"status":"CHECK_REQUIRED" if total else "NO_APPS_FOUND",
                        "note":"Application count is not billing, usage or a spend guarantee; independently check invoices, credit and Sprites."}
        except (OSError,ValueError) as exc:
            raise ScoutError("Inventory connector request failed") from exc

def budget_guard(org,discover=FlyInventoryGateway):
    try:
        return discover().assess(org)
    except (ScoutError,OSError,ValueError):
        return {"source":"UNVERIFIED","app_count":None,"status":"CHECK_REQUIRED",
                "note":"No verified inventory count. No paid workflow should proceed before manual review."}

def triage(issue):
    notes=[]
    messages=[{"body":str(issue.get("title",""))+"\n"+str(issue.get("body","")),"author_association":issue.get("author_association")}] + issue.get("comments",[])
    texts=[str(m.get("body","")) for m in messages]
    trusted=[t for t,m in zip(texts,messages) if m.get("author_association") in MAINTAINERS]
    alltext="\n".join(texts)
    evidence=[]
    if issue.get("source") in ("public-github-api","github-connector"):
        evidence.append("Official issue state: "+str(issue.get("state","unknown")))
        evidence.append("Issue author affiliation: "+("maintainer-affiliated" if issue.get("author_association") in MAINTAINERS else "not maintainer-affiliated"))
        evidence.append("Public discussion checked" if issue.get("complete") else "Public discussion incomplete")
        if issue.get("linked_work"): evidence.append("Public timeline linked-work signal")
        if issue.get("assignees"): evidence.append("Issue has an assignee")
    amounts=set()
    funding=False
    crypto_payment=any(CRYPTO.search(t) for t in trusted)
    disputed=any(re.search(r"\b(?:not funded|unfunded|funding pending|funding withdrawn|no longer funded|funds not reserved|escrow (?:is )?not funded|bounty (?:is )?proposed)\b",t,re.I) for t in trusted)
    for t in trusted:
        for line in t.splitlines():
            if NEGATIVE.search(line): continue
            if BOUNTY.search(line) and not crypto_payment:
                # Only reward-near amount; suppress non-USD denominations and cost/fee contexts.
                if not re.search(r"\b(?:CAD|AUD|NZD|SGD|HKD|EUR|GBP|CNY|INR|cost|fee|expense|budget|price|refund|deposit)\b|(?:CA|AU|NZ|SG|HK)\$",line,re.I):
                    amounts.update(float(x) for x in AMOUNT.findall(line))
            if FUND.search(line) and not DANGEROUS.search(line):
                funding=True; evidence.append("Maintainer funding statement (not independent escrow confirmation)")
    if crypto_payment: notes.append("Cryptocurrency or token payment language detected; USD cash amount not established")
    amount=next(iter(amounts)) if len(amounts)==1 and next(iter(amounts))>0 else None
    if disputed or any(PAID.search(t) or DECLINED.search(t) for t in trusted):
        funding=False
        evidence=[v for v in evidence if not v.startswith("Maintainer funding statement")]
        notes.append("Funding disputed, declined, withdrawn, or superseded in maintainer discussion")
    if amount is not None: evidence.append(f"Maintainer quoted USD {amount:.2f}")
    if len(amounts)>1: notes.append("Conflicting maintainer amounts")
    status="REVIEW"
    if issue.get("source")=="public-github-catalog-unverified":
        status="VERIFY";notes.append("Discovery listing only: official public issue API verification failed or was unavailable")
    elif issue.get("state")!="open" or any(PAID.search(t) or DECLINED.search(t) for t in trusted):
        status="CLOSED";notes.append("Closed or maintainer reports reward no longer available")
    elif issue.get("assignees") or issue.get("linked_work") or CLAIM.search(alltext):
        status="HOLD";notes.append("Existing assignment, linked work, or claim signal")
    elif INJECTION.search(alltext) or DANGEROUS.search(alltext):
        status="HOLD";notes.append("Untrusted instruction or sensitive/payment request; do not follow")
    elif not issue.get("complete"):
        status="VERIFY";notes.append("Incomplete discussion evidence")
    elif PROVISIONAL.search(str(issue.get("title",""))) and not funding:
        status="VERIFY";notes.append("Contributor proposal, not a funded offer")
    elif disputed or not funding or amount is None:
        status="VERIFY";notes.append("No unambiguous current maintainer funding statement and USD quote")
    else: notes.append("Review escrow, eligibility, scope, payment and maintainers before accepting")
    return {"repo":clean(issue.get("repo","")), "number":issue.get("number"),"title":safe_title(issue.get("title","")),
            "source":issue.get("source"),"source_url":("https://github.com/"+issue["repo"]+"/issues/"+str(issue["number"])) if issue.get("source") in ("public-github-api","github-connector","public-github-catalog-unverified") and REPO.fullmatch(issue["repo"]) and isinstance(issue.get("number"),int) else None,"status":status,"quoted_usd":amount,"catalog_quote_usd":issue.get("catalog_quote_usd"),"funding_statement":funding,
            "evidence":list(dict.fromkeys(evidence)), "reasons":notes,
            "next_action":{"REVIEW":"Verify current offer, escrow, eligibility and scope with the official bounty owner; do not start until satisfied.","VERIFY":"Check missing or conflicting reward/funding evidence before considering work.","HOLD":"Do not claim or follow listing instructions; resolve assignment or safety concerns first.","CLOSED":"Skip; reward appears unavailable."}[status],
            "confirmed_earnings_usd":0}

def run(issues,goal,mode,incomplete=False):
    rows=[triage(i) for i in issues]
    rows.sort(key=lambda r:({"REVIEW":0,"VERIFY":1,"HOLD":2,"CLOSED":3}[r["status"]],-(r["quoted_usd"] or 0),r["repo"],r["number"]))
    shortlist=[];total=0.0
    for r in rows:
        if r["status"]=="REVIEW" and total<goal:
            shortlist.append(f"{r['repo']}#{r['number']}"); total+=r["quoted_usd"]
    return {"mode":mode,"time_utc":dt.datetime.now(dt.timezone.utc).isoformat(),"goal_usd":goal,
            "quoted_shortlist_usd":round(total,2),"confirmed_earnings_usd":0,"shortlist":shortlist,
            "listing_window_incomplete":incomplete,"results":rows,
            "disclaimer":"Quotes are not escrow, earnings, or guaranteed opportunities. No claims, payments, messages or applications were made."}

def render(report):
    e=lambda x:html.escape(str(x),quote=True)
    cards=[]
    for r in report["results"]:
        label=r["status"]; short=f"{r['repo']}#{r['number']}" in report["shortlist"]
        evidence="".join(f"<li>{e(v)}</li>" for v in r["evidence"]+r["reasons"])
        catalog_note=f"<p><small>Catalog headline amount: {r['catalog_quote_usd']:.2f} (currency and payout route unverified)</small></p>" if r.get("catalog_quote_usd") is not None else ""
        source_note=f"<p><small>Evidence: {e(r['source'])}</small></p>"
        if r.get("source_url"): source_note+=f'<p><a href="{e(r["source_url"])}" rel="noopener noreferrer" target="_blank">Open official public issue</a></p>'
        cards.append(f'<article><div class="row"><span class="badge {label.lower()}">{label}</span><span>{e(r["repo"])} #{e(r["number"])}</span></div><h2>{e(r["title"])}</h2><p class="amount">{e("$"+format(r["quoted_usd"],".2f") if r["quoted_usd"] is not None else "Unknown")} <small>maintainer cash quote (USD)</small></p>{catalog_note}{source_note}<ul>{evidence}</ul><div class="next"><b>Next action</b><br>{e(r["next_action"])}</div>{"<strong>Goal shortlist · manual review required</strong>" if short else ""}</article>')
    guard=report.get("budget_guard",{"source":"NOT_REQUESTED","app_count":None,"status":"CHECK_REQUIRED","note":"Not checked"})
    counts={x:sum(r["status"]==x for r in report["results"]) for x in ("REVIEW","VERIFY","HOLD","CLOSED")}
    summary="".join(f"<div class='summary-cell'><span class='badge {x.lower()}'>{x}</span><b>{counts[x]}</b></div>" for x in counts)
    guard_label={"LIVE_FLY_INVENTORY_CONNECTOR":"Fly Connector: live read completed","UNVERIFIED":"Fly Connector: not verified","NOT_REQUESTED":"Inventory check not requested"}.get(guard["source"],"Inventory check unavailable")
    guard_status={"NO_APPS_FOUND":"No apps returned","CHECK_REQUIRED":"Manual review needed"}.get(guard["status"],"Manual review needed")
    guard_html=f"<article class='guard'><h2>Read-only inventory reminder</h2><p>{e(guard_label)} · {e(guard_status)} · Apps: {e(guard['app_count'] if guard['app_count'] is not None else 'unknown')}</p><p>Checked: {e(guard.get('checked_at_utc','Not verified'))}</p><p>{e(guard['note'])}</p><small>Evidence: {e(guard['source'])}</small></article>"
    banner="SYNTHETIC DEMO · fictional issues, not paid work" if report["mode"]=="SYNTHETIC" else "LIVE PUBLIC GITHUB · connected gateway, limited evidence" if report["mode"]=="LIVE_GITHUB_CONNECTOR" else "PUBLIC GITHUB DISCOVERY · public API checked where available"
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>Bounty Scout</title><style>
:root{{color-scheme:light;--ink:#182b39;--muted:#54717c;--bg:#edf3f4;--line:#d9e5e5}}*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);font:15px/1.6 system-ui,sans-serif;color:var(--ink)}}main{{max-width:1120px;margin:auto;padding:32px 22px}}header{{background:#123b3d;color:#f8fbf9;border-radius:24px;padding:30px}}h1{{margin:4px 0;font-size:clamp(30px,6vw,55px);letter-spacing:-.06em}}h2{{font-size:19px;line-height:1.25}}.banner{{font-weight:700;color:#f0d695}}.stats{{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px;margin-top:20px}}.stat{{background:#ffffff15;border-radius:12px;padding:14px}}.stat b{{font-size:26px;display:block}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:14px;margin:20px 0}}article{{background:white;border-radius:16px;padding:18px;border:1px solid var(--line);overflow-wrap:anywhere}}.row{{display:flex;align-items:center;gap:10px;font-size:12px;color:var(--muted)}}.badge{{padding:3px 8px;font-weight:700;border-radius:6px}}.review{{background:#d3f0df;color:#0a6145}}.verify{{background:#fdf0c5;color:#805b05}}.hold{{background:#ffe4e1;color:#99243a}}.closed{{background:#e1e7ec;color:#465560}}.amount{{font-size:22px;font-weight:700;margin:8px 0}}small{{font-size:11px;color:var(--muted);font-weight:400}}ul{{padding-left:20px;color:#425b65}}footer{{color:var(--muted);font-size:13px}}.summary{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin:20px 0}}.summary-cell{{background:white;border:1px solid var(--line);border-radius:12px;padding:12px;display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:5px}}.summary-cell b{{font-size:20px}}.next{{background:#edf5f5;border-radius:8px;padding:12px;font-size:13px;margin:14px 0}}.guard{{border-left:5px solid #647c83;margin:18px 0}}.guard h2{{margin-top:0}}@media(max-width:560px){{main{{padding:14px}}header{{padding:20px}}.summary{{grid-template-columns:repeat(2,minmax(0,1fr))}}.grid{{grid-template-columns:1fr}}}}
</style></head><body><main><header><div class="banner">{banner}</div><h1>Bounty Scout</h1><p>Know what is quoted, what is blocked, and what needs review before you spend time.</p><div class="stats"><div class="stat">Target<b>${report['goal_usd']:.0f}</b></div><div class="stat">Shortlisted USD cash quotes<b>${report['quoted_shortlist_usd']:.2f}</b></div><div class="stat">Confirmed earnings<b>$0</b></div></div></header><p>{e(report['disclaimer'])} {'Listing window is incomplete.' if report['listing_window_incomplete'] else ''}</p>{guard_html}<h2>Review queue</h2><div class="summary" aria-label="Status counts">{summary}</div><div class="grid">{''.join(cards)}</div><footer>Generated {e(report['time_utc'])}. No third-party loaded assets, scripts or credentials. Official issue links are available for manual review. The report contains public listing metadata or synthetic data only.</footer></main></body></html>"""

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument("--demo",action="store_true")
    group.add_argument("--catalog",action="store_true",help="Discover recent public catalog issues; explicitly verify via unauthenticated GitHub API")
    group.add_argument("--repo",type=repo_name,help="Read one public repository via actual Sprites connector")
    p.add_argument("--goal",type=float,default=100)
    p.add_argument("--fly-org",help="Optional operator-configured Fly inventory org; never supplied by a public dashboard")
    p.add_argument("--limit",type=int,default=20)
    p.add_argument("--json",type=Path,default=Path("report.json"))
    p.add_argument("--html",type=Path,default=Path("report.html"))
    a=p.parse_args(argv)
    if not (0<a.goal<1e8) or not 1<=a.limit<=30: p.error("goal/limit outside bounds")
    try:
        if a.demo:
            issues=json.loads((Path(__file__).parent/"fixtures/demo.json").read_text())
            result=run(issues,a.goal,"SYNTHETIC")
        elif a.catalog:
            if a.limit>5: p.error("public catalog max 5 issues; use --limit 3")
            issues,partial=PublicCatalog().collect(a.limit)
            result=run(issues,a.goal,"PUBLIC_GITHUB_API",partial)
        else:
            issues,partial=GitHubGateway().collect(a.repo,a.limit)
            result=run(issues,a.goal,"LIVE_GITHUB_CONNECTOR",partial)
        result["budget_guard"]=budget_guard(a.fly_org) if a.fly_org else {"source":"NOT_REQUESTED","app_count":None,"status":"CHECK_REQUIRED","note":"No live inventory check requested; manually verify budget."}
        a.json.write_text(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False)+"\n")
        a.html.write_text(render(result))
    except (ScoutError,OSError,ValueError) as exc:
        print("Scout stopped: "+clean(exc),file=sys.stderr);return 2
    print(f"{result['mode']}: {len(result['results'])} issues, shortlisted quoted USD {result['quoted_shortlist_usd']:.2f}; confirmed $0. Reports: {a.html}, {a.json}")
    return 0

if __name__=="__main__":sys.exit(main())
