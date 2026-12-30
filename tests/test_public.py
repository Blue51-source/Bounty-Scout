import unittest
from scout import *
class PublicTests(unittest.TestCase):
 def fixture(self,fail=False):
  c=PublicCatalog()
  def read(url):
   if url==CATALOG_URL:
    return {"bounties":[{"repo_full":"a/b","number":1,"kind":"issue","title":"Proposal","amount_usd":100},{"repo_full":"a/b","number":1,"kind":"issue","amount_usd":100}]},False
   if url.endswith("/repos/a/b"):
    if fail:raise ScoutError("no connection")
    return {"private":False,"full_name":"a/b"},False
   if url.endswith("/issues/1"):
    return {"number":1,"state":"open","title":"[Bounty Proposal] US$100","body":"Would you fund $100?","author_association":"NONE","assignees":[],"comments":1},False
   if "comments?" in url:return [{"body":"We won't be funding this","author_association":"MEMBER"}],False
   return [],False
  c.read=read;return c
 def test_public_proposal(self):
  rows,partial=self.fixture().collect(3)
  self.assertEqual(len(rows),1);self.assertTrue(partial)
  r=triage(rows[0]);self.assertEqual(r["status"],"CLOSED")
  self.assertEqual(r["catalog_quote_usd"],100);self.assertIsNone(r["quoted_usd"])
  self.assertEqual(r["source_url"],"https://github.com/a/b/issues/1")
 def test_public_offline(self):
  rows,_=self.fixture(True).collect(3);r=triage(rows[0]);self.assertEqual(r["status"],"VERIFY");self.assertEqual(r["source"],"public-github-catalog-unverified")
 def test_currency_and_cost(self):
  for text in ("Bounty CAD $100\nBounty is funded","Bounty AU$100\nBounty is funded","Bounty: $1000 cost\nBounty is funded"):
   with self.subTest(text=text):self.assertIsNone(triage({"repo":"a/b","number":1,"state":"open","title":"Task","body":text,"author_association":"OWNER","comments":[],"complete":True})["quoted_usd"])
 def test_terminal_punctuation(self):
  row={"repo":"a/b","number":1,"state":"open","title":"Task","body":"Bounty $100.\nBounty is funded.","author_association":"OWNER","comments":[],"complete":True}
  self.assertEqual(triage(row)["quoted_usd"],100)
 def test_crypto_not_cash(self):
  for text in ("Bounty is funded. Bounty $60 USDC.","Bounty USD 70.\nBounty is funded. Pay in USDT.","Bounty $50 via Bitcoin.\nBounty is funded.","Bounty $80.\nBounty is funded. Crypto wallet required.","Bounty $90 paid in ETH.\nBounty is funded.","Bounty $120, payout in stablecoins.\nReward is funded"):
   with self.subTest(text=text):
    row={"repo":"a/b","number":1,"state":"open","title":"Task","body":text,"author_association":"OWNER","comments":[],"complete":True}
    r=triage(row)
    self.assertIsNone(r["quoted_usd"]);self.assertEqual(r["status"],"VERIFY")
 def test_cash_guard_separate_message(self):
  row={"repo":"a/b","number":1,"state":"open","title":"Task","body":"Bounty USD 100.\nBounty is funded.","author_association":"OWNER","comments":[{"body":"Payout in USDC only","author_association":"MEMBER"}],"complete":True}
  self.assertIsNone(triage(row)["quoted_usd"])
 def test_catalog_label(self):
  row={"repo":"a/b","number":1,"state":"open","title":"Bounty $50 USDC","body":"","author_association":"NONE","comments":[],"complete":True,"catalog_quote_usd":50,"source":"public-github-api"}
  page=render(run([row],100,"PUBLIC_GITHUB_API"))
  self.assertIn("currency and payout route unverified",page);self.assertNotIn("Discovery amount: USD",page)
  self.assertNotIn("No remote assets, links",page)
 def test_title_redaction(self):
  title=safe_title("report jane@example.com ghp_12345678901234567890123456 https://example.org/x")
  self.assertNotIn("jane@",title);self.assertNotIn("ghp_",title);self.assertNotIn("https://",title)
 def test_declined_overrides_funding(self):
  row={"repo":"a/b","number":1,"state":"open","title":"Fix test","body":"Bounty $100\nBounty is funded","author_association":"OWNER","comments":[{"body":"Bounty has been paid","author_association":"MEMBER"}],"complete":True}
  r=triage(row);self.assertEqual(r["status"],"CLOSED");self.assertFalse(r["funding_statement"])
 def test_url_allowlist(self):
  for u in ("https://api.github.com/user","http://api.github.com/repos/a/b","https://api.github.com/repos/a/b?token=x","https://api.github.com@evil.net/repos/a/b"):
   with self.assertRaises(ScoutError):PublicCatalog().read(u)
if __name__=="__main__":unittest.main()
