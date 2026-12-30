# Bounty Scout

A small tool for deciding which public GitHub bounties deserve a closer look.

The goal is to find $100 worth of potential work without starting a task that is already claimed, has unclear funding, or contains a suspicious request. Bounty Scout checks public issue metadata, comments and linked work, then makes a report with four statuses: REVIEW, VERIFY, HOLD and CLOSED.

A quote is never counted as earnings. The tool does not claim jobs, contact maintainers, send applications, execute instructions found in issues or spend money.

Developed with AI assistance for Hack-mas 2026. The original source was recreated after the first prototype files were lost. Python 3.9+; no third-party Python packages or model API.

## Live Hack-mas demo

[Open Bounty Scout](https://hackmas-bounty-scout-demo-cao3l.sprites.app/) · [Walkthrough screenshot](walkthrough.jpg) · [Separate connector connectivity check](connector-proof.json)

The public page is a dated snapshot from December 28, 2026, not a streaming dashboard. Five public issues were checked: three VERIFY, two HOLD; no confirmed cash was earned. The screenshot and local reproduction commands below remain useful if the demo is unavailable. The connectivity check is independent of the dated inventory snapshot.

## Try the demo

```sh
python3 -B -m unittest discover -s tests -v
python3 -B scout.py --demo --goal 100 --html demo.html --json demo-report.json
```

Open `demo.html` in a browser. It works offline. All 45 automated tests passed locally and on the Fly Sprite, including mocked connector calls and the cached server. The live checks below were separate runs.

The eight sample issues are fictional. The $60 CSV fix and $45 keyboard navigation task make up a $105 review shortlist. An assigned $120 issue stays on hold, as does a $100 issue that asks for credentials. Nothing has been earned. The status and next action on each card explain what still needs checking.

## Connect to a public GitHub repository

The GitHub adapter uses the Fly Sprites 2 connector gateway. It verifies that the requested repository is public, reads a bounded set of open issues and checks their comments and timeline. The gateway is the only upstream route; no direct GitHub fallback.

Official documentation:
- [Hack-mas requirements](https://fly.io/hackmas/)
- [Sprites 2 quickstart](https://docs.fly.io/sprites/quickstart)
- [Find and use connectors](https://docs.fly.io/sprites/sprites-2/connectors)
- [Fly free plan](https://fly.io/pricing?view=full)
- [Sprite spend limit](https://docs.fly.io/flyctl/cmd/fly_sprites_spend-limit_set)

The operator must select and authorize the organization, Sprite and connector scope. Confirm the plan and remaining credit before creating a resource. Keep privileged Sprite access private. Publish only the reviewed report through the limited public service. An active-use limit is not a cap on storage or all charges; cold storage continues until deleted and active-use limits reset monthly.

```sh
fly version
fly sprites list
fly sprites create bounty-scout --skip-console
fly sprites spend-limit set bounty-scout 0.10
# Copy verified source files using the officially documented file push or archive flow.
# On the Sprite:
sprite-env connectors find github
# The result must be connected; verify expected account and admin-approved read-only scope.
python3 -B -m unittest discover -s tests -v
python3 -B scout.py --repo superfly/sprites-docs --limit 10 --goal 100 --json live-report.json --html live-report.html
```

The repository above is a Fly documentation example, not a bounty board. A zero-item result is valid for a connector check. For a useful bounty search, select a public repository known to publish rewards. The tool considers at most 30 issues per run and up to 100 comments and timeline events per candidate; the listing or history can be incomplete.

An administrator should grant only the necessary read permissions for the named Sprite and public repository. The adapter checks the gateway hostname, uses GET without an Authorization header, rejects redirects and verifies repository identity. A disconnected or failed upstream request exits with status 2; it does not switch to sample data.

This adapter has local mock tests. The Hack-mas deployment used unauthenticated public GitHub discovery for issue data and the separate Fly inventory Connector for its live resource check; it did not use a GitHub Connector.

## Find recent public leads

```sh
python3 -B scout.py --catalog --limit 3 --goal 100 --html public-report.html --json public-report.json
```

This starts with [Daily Bug Bounties](https://github.com/krishi-shah/dailybugbounties/blob/main/data/bounties.json), then checks each selected public repository, issue, comments and timeline using GitHub's unauthenticated REST API. It is a separate public mode, not a Connector. The catalog is only a discovery source. Its advertised amounts are shown separately from authority-backed quotes; a contributor's proposed fee is not a bounty offer.

Select up to five distinct issues. The program checks its 60-second request-start deadline, uses at most six seconds per socket operation, rejects redirects and caps each response at 2 MB. It does not send credentials, post comments or accept destination URLs from catalog content. If the catalog cannot be accessed, the command stops. If an individual issue cannot be checked, its label is VERIFY and its catalog amount is not added to the shortlist. The results may be incomplete. The source links lead to the original public GitHub issue; only title, metadata and rule summaries appear in the report. Common credential and personal-data patterns in titles are suppressed, but the operator must review the report before sharing it.

The public API was unavailable on the development machine. On December 28, 2026 (03:20 UTC), the same code successfully checked five current public issues from a Fly Sprite. Three needed funding verification and two had existing-work or claim signals. The selected shortlist and confirmed earnings were both $0.

## Check Fly application inventory

The Fly Machines inventory connector is a separate checkpoint for infrastructure review. It can flag existing applications before the operator considers spending more time or money on a bounty.

The operator configures `hackmas-fly-inventory` with read-only access to the intended organization. Inside an authorized Sprite:

```sh
python3 -B scout.py --demo --fly-org YOUR_CONFIGURED_ORG --html public-report.html --json private-report.json
```

This combines fictional bounty cards with a live inventory check if the connector succeeds. To check public leads instead, use `--catalog --limit 3 --fly-org YOUR_CONFIGURED_ORG` in place of `--demo --fly-org YOUR_CONFIGURED_ORG`. The inventory remains a separate live check. The adapter calls GET /v1/apps?org_slug=... through the connector gateway ([List Apps](https://docs.fly.io/api/machines/apps/list-apps)), validates the response and retains the count, timestamp and status. It discards application names, IDs and organization metadata.

On December 28, 2026 (03:20 UTC), the actual Fly inventory Connector returned zero applications. Zero apps means the scoped request returned no apps. It says nothing about existing Sprites, accrued charges, usage or billing. A nonzero or unknown count calls for manual review; the tool does not enforce a spending limit or read invoices. A failed check is shown as UNVERIFIED. Live inventory does not make the sample bounties real.

## Read the queue

- REVIEW: a maintainer-affiliated statement contains an unambiguous reward quote and affirmative funding language. The issue appears open, its fetched discussion complete, and no configured risk signal was found. Verify the actual payment and claim terms before working.
- VERIFY: reward or funding evidence is missing, ambiguous or incomplete.
- HOLD: an assignment, linked work, claim or suspicious instruction was detected. Resolve the issue first.
- CLOSED: the issue is closed or the maintainer appears to say the reward is unavailable.

These are rule-based classifications, not verified escrow records. GitHub author association does not guarantee payment. Declined, paid, withdrawn and cancelled rewards override positive funding language. Non-USD and cost-like amounts are excluded when detected; bare dollar signs may be ambiguous. If a maintainer discusses cryptocurrency, stablecoin, token or wallet payment, the cash quote is withheld. The catalog amount may refer to another currency or asset, and is always labeled unverified. Language differences, context, dated statements and contradictory messages can defeat keyword rules. Check the original issue and confirm eligibility, licensing, payment route and scope. The report sorts review candidates by quoted amount; it does not estimate work hours or predict earnings.

## Share a cached report

The public server is optional and serves only the selected static files. Review them first; public issue titles and other public metadata can still contain information that should not be republished.

```sh
python3 -B serve.py --report public-report.html --archive bounty-scout.zip --host 0.0.0.0 --port 8080
```

It serves the report at / and the ZIP at /source.zip. Query parameters, arbitrary paths and POST requests are rejected. It does not accept organization names, contact upstream services or collect credentials. The inventory timestamp does not refresh automatically.

Keep private connector metadata, raw upstream content and credentials out of the public archive. Share only a reviewed report and source when permitted.
