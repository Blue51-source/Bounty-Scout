"""Serve only cached public demo files. No external requests or query parameters."""
import argparse
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path

def handler(report, archive):
    pages={"/": (report,"text/html; charset=utf-8")}
    if archive: pages["/source.zip"]=(archive,"application/zip")
    class Handler(BaseHTTPRequestHandler):
        def do_HEAD(self): self.respond(False)
        def do_GET(self): self.respond(True)
        def respond(self,body):
            selected=pages.get(self.path)
            if selected is None:
                self.send_error(404);return
            data,mime=selected
            self.send_response(200)
            self.send_header("Content-Type",mime)
            self.send_header("Content-Length",str(len(data)))
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Cache-Control","no-store")
            if self.path=="/source.zip":
                self.send_header("Content-Disposition",'attachment; filename="bounty-scout.zip"')
            self.end_headers()
            if body:self.wfile.write(data)
    return Handler

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--report",type=Path,default=Path("demo.html"))
    p.add_argument("--archive",type=Path)
    p.add_argument("--host",default="127.0.0.1")
    p.add_argument("--port",type=int,default=8080)
    args=p.parse_args()
    with HTTPServer((args.host,args.port),handler(args.report.read_bytes(),args.archive.read_bytes() if args.archive else None)) as server:
        server.serve_forever()

if __name__=="__main__":main()
