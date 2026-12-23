"""Ubuntu offline integration test with dummy weights and local fake HTTP service."""
import json, tempfile, shutil, hashlib, io, unittest, os
from pathlib import Path
from unittest.mock import patch
import pilot

FAKE = r'''#!/usr/bin/env python3
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import sys,json
root=Path(__file__).parent
name=sys.argv[sys.argv.index("--alias")+1]
assert Path(sys.argv[sys.argv.index("-m")+1]).is_file()
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
    def do_POST(self):
        req=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert req['model']==name
        with (root/"counter").open("a") as f:
            print(name,file=f)
        text=req["messages"][0]["content"]
        if (root/"break").exists() and name=="qwen3-06" and "/srv/" in text:
            (root/"break").unlink()
            self.send_error(500)
            return
        ans="/media/test.mp4" if "/srv/" in text else ("18096" if "ports" in text else "wrong")
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"choices":[{"message":{"content":ans}}]}).encode())
HTTPServer(("127.0.0.1",int(sys.argv[sys.argv.index("--port")+1])),Handler).serve_forever()
'''
class Test(unittest.TestCase):
    @unittest.skipIf(os.name=="nt","Fake executable uses a Unix shebang")
    def test_pilot(self):
        orig=pilot.urlopen
        weights=[]
        def fetch(url,**kw):
            if isinstance(url,str) and url.startswith("https://huggingface.co/"):
                weights.append(url)
                return io.BytesIO(b"corrupt" if len(weights)==1 else url.encode())
            return orig(url,**kw)
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            engine=root/"fake"
            engine.write_text(FAKE)
            engine.chmod(0o700)
            plan=json.loads((pilot.ROOT/"plan.json").read_text(encoding="utf-8"))
            for m in plan["models"]:
                for f in m["files"]:
                    f["sha256"]=hashlib.sha256(f["url"].encode()).hexdigest()
            (root/"plan.json").write_text(json.dumps(plan))
            with patch.multiple(pilot,ROOT=root,ENGINE=engine,CACHE=root/"cache",urlopen=fetch):
                (root/"break").touch()
                self.assertEqual(pilot.series(),0)
                self.assertIn("7/12",(root/"history.log").read_text())
                self.assertIn("12/12, 8 passed",(root/"status.txt").read_text())
                self.assertEqual(len(weights),3)
                self.assertEqual(pilot.run(),0)
                self.assertEqual(len((root/"counter").read_text().splitlines()),13)
                next((root/"runs").glob("*/qwen3-17_1_log.json")).write_text("bad")
                self.assertEqual(pilot.run(),0)
                self.assertEqual(len((root/"counter").read_text().splitlines()),14)
                self.assertEqual(len(weights),3)
                plan["repeats"]=3
                (root/"plan.json").write_text(json.dumps(plan))
                self.assertEqual(pilot.run(),0)
                self.assertIn("18/18, 12 passed",(root/"status.txt").read_text())
                self.assertEqual(len(weights),3)
if __name__=="__main__":
    unittest.main()
