"""Keep the live FlagForge web route compatible with its API function."""
import ast
import inspect
from pathlib import Path
from tunelock import flagforge, web


def test_browser_flag_creation_calls_supported_api_kwargs():
    tree = ast.parse(Path(web.__file__).read_text())
    calls = [node for node in ast.walk(tree)
             if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Attribute)
             and isinstance(node.func.value, ast.Name)
             and node.func.value.id == "flagforge"
             and node.func.attr == "create_via_api"]
    assert len(calls) == 1
    names = {p.name for p in inspect.signature(flagforge.create_via_api).parameters.values()}
    keywords = {k.arg for k in calls[0].keywords}
    assert None not in keywords  # never forward arbitrary browser keys
    assert keywords <= names, f"Unexpected FlagForge arguments: {keywords - names}"
    assert {"phrase", "master_key"} <= keywords


def test_browser_flag_create_route_returns_success_not_500(monkeypatch):
    """Exercise the real HTTP handler with a fake, non-network creation backend."""
    import json
    import threading
    import time
    from urllib.request import Request, urlopen
    from http.server import ThreadingHTTPServer

    servers = []
    calls = []

    def server_factory(address, handler):
        server = ThreadingHTTPServer(address, handler)
        servers.append(server)
        return server

    def fake_create(file, names, plan_id, project, org, *, phrase, master_key):
        calls.append((file, names, plan_id, project, org, phrase, master_key))
        return {"ok": True, "created": ["zg_search_candidate_limit"]}

    monkeypatch.setattr(web, "ThreadingHTTPServer", server_factory)
    monkeypatch.setattr(web.flagforge, "create_via_api", fake_create)
    worker = threading.Thread(target=lambda: web.serve("127.0.0.1", 0), daemon=True)
    worker.start()
    try:
        for _ in range(200):
            if servers:
                break
            time.sleep(0.005)
        assert servers
        port = servers[0].server_port
        payload = {"file": "examples/tuning_example.py",
                   "names": ["SEARCH_CANDIDATE_LIMIT"],
                   "plan_id": "test-plan", "project": "TUNELOCK", "organisation": "HAck",
                   "phrase": "CREATE LOCAL FLAGS", "local_management_key": "fake-for-test"}
        req = Request(f"http://127.0.0.1:{port}/api/forge-create",
                      data=json.dumps(payload).encode(), method="POST",
                      headers={"Content-Type": "application/json",
                               "Origin": f"http://127.0.0.1:{port}"})
        with urlopen(req, timeout=4) as response:
            assert response.status == 200
            body = json.load(response)
        assert body["created"] == ["zg_search_candidate_limit"]
        assert calls == [(payload["file"], payload["names"], payload["plan_id"],
                          payload["project"], payload["organisation"],
                          payload["phrase"], payload["local_management_key"])]
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
        worker.join(timeout=3)
