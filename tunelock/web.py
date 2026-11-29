"""Dependency-free localhost dashboard; production mutations CLI-only."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import os
from . import workflow, scanner

INDEX=Path(__file__).resolve().parent/"static"/"index.html"

def serve(host="127.0.0.1",port=8765):
    if host not in ("127.0.0.1","localhost","::1"):
        if not (host=="0.0.0.0" and os.getenv("TUNELOCK_DOCKER_LOCALHOST")=="1"):
            raise ValueError("Dashboard is localhost-only; don't expose unauthenticated endpoints")
    class Handler(BaseHTTPRequestHandler):
        def _reply(self,status,obj):
            data=json.dumps(obj,ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type","application/json; charset=utf-8")
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Length",str(len(data)))
            self.end_headers();self.wfile.write(data)
        def do_GET(self):
            if self.path in ("/","/index.html"):
                content=INDEX.read_bytes()
                self.send_response(200);self.send_header("Content-Type","text/html; charset=utf-8")
                self.send_header("Content-Length",str(len(content)))
                self.end_headers();self.wfile.write(content)
            elif self.path=="/api/state":self._reply(200,workflow.latest())
            elif self.path=="/api/health":self._reply(200,{"status":"ok","service":"TUNELOCK", "mode":"localhost demo"})
            else:self._reply(404,{"error":"not found"})
        def do_POST(self):
            if self.path not in ("/api/bench","/api/propose","/api/approve","/api/scan"):
                return self._reply(404,{"error":"not found"})
            if int(self.headers.get("Content-Length",0))>4096:
                return self._reply(413,{"error":"payload too large"})
            try:
                payload=json.loads(self.rfile.read(int(self.headers.get("Content-Length",0))) or b"{}")
                if not isinstance(payload,dict):raise ValueError("Expected object")
                if self.path=="/api/bench":
                    mode=payload.get("mode","local")
                    result=workflow.benchmark(mode,int(payload.get("queries",75)),int(payload.get("seed",73)))
                elif self.path=="/api/propose":result=workflow.propose(str(payload["run_id"]))
                elif self.path=="/api/approve":result=workflow.approve(str(payload["id"]),str(payload.get("phrase","")))
                else:result=scanner.scan(str(payload["file"]))
                self._reply(200,result)
            except (ValueError,KeyError,RuntimeError,ImportError) as e:
                self._reply(400,{"error":str(e)})
            except Exception as e:
                self._reply(500,{"error":"Internal operation failed; see server logs"})
                raise
    server=ThreadingHTTPServer((host,port),Handler)
    print(f"TUNELOCK dashboard: http://{host}:{port}",flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
