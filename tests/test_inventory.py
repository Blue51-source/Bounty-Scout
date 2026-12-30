import unittest, json
from scout import FlyInventoryGateway, budget_guard, ScoutError, render, run
from serve import handler
class Response:
 def __init__(self,payload): self.payload=payload; self.headers={}
 def __enter__(self):return self
 def __exit__(self,*args):pass
 def read(self,n):return json.dumps(self.payload).encode()
class Opener:
 def __init__(self,payload):self.payload=payload; self.requests=[]
 def open(self,req,timeout):
  self.requests.append(req);return Response(self.payload)
def adapter(payload):
 o=Opener(payload)
 g=FlyInventoryGateway(find=lambda:{"match":"connected","connector":{"gateway_base_url":"http://sprite.internal/v1/gateway/inventory"}},opener=o)
 return g,o
class Inventory(unittest.TestCase):
 def test_zero(self):
  g,o=adapter({"apps":[],"total_apps":0})
  state=g.assess("example")
  self.assertEqual(state["status"],"NO_APPS_FOUND")
  self.assertEqual(state["source"],"LIVE_FLY_INVENTORY_CONNECTOR")
  self.assertEqual(state["app_count"],0);self.assertIn("checked_at_utc",state)
  self.assertEqual(o.requests[0].full_url,"http://sprite.internal/v1/gateway/inventory/v1/apps?org_slug=example")
  self.assertEqual(o.requests[0].get_method(),"GET")
  self.assertIsNone(o.requests[0].get_header("Authorization"))
 def test_nonzero(self):
  g,o=adapter({"apps":[{"name":"secret-example","id":"private-id"}],"total_apps":1})
  state=g.assess("example")
  self.assertEqual(state["status"],"CHECK_REQUIRED")
  self.assertNotIn("secret-example",json.dumps(state));self.assertNotIn("private-id",json.dumps(state))
 def test_incomplete(self):
  for payload in ({"apps":[],"total_apps":1},{"apps":[],"total_apps":0,"next_cursor":"secret"},{"apps":[]},[]):
   with self.subTest(payload=payload),self.assertRaises(ScoutError):
    adapter(payload)[0].assess("example")
 def test_invalid_org(self):
  with self.assertRaises(ScoutError):adapter({"apps":[],"total_apps":0})[0].assess("x&secret=y")
 def test_failure(self):
  def denied():raise ScoutError("Denied")
  result=budget_guard("example",denied)
  self.assertIsNone(result["app_count"]);self.assertEqual(result["status"],"CHECK_REQUIRED")
 def test_public_cached(self):
  result=run([],100,"SYNTHETIC")
  result["budget_guard"]=adapter({"apps":[],"total_apps":0})[0].assess("example")
  page=render(result)
  self.assertIn("SYNTHETIC DEMO",page);self.assertIn("LIVE_FLY_INVENTORY_CONNECTOR",page)
  self.assertNotIn("org_slug",page);self.assertNotIn("sprite.internal",page)
 def test_server_allowlist(self):
  import threading,urllib.request,urllib.error
  from http.server import HTTPServer
  server=HTTPServer(("127.0.0.1",0),handler(b"static report",b"zip"))
  thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
  try:
   root=f"http://127.0.0.1:{server.server_port}"
   with urllib.request.urlopen(root+"/") as res:self.assertEqual(res.read(),b"static report")
   with urllib.request.urlopen(root+"/source.zip") as res:self.assertEqual(res.read(),b"zip")
   for path in ("/?org_slug=bad","/scout.py","/../private"):
    with self.assertRaises(urllib.error.HTTPError) as ctx:urllib.request.urlopen(root+path)
    self.assertEqual(ctx.exception.code,404)
  finally:
   server.shutdown();server.server_close();thread.join()
if __name__=="__main__":unittest.main()
