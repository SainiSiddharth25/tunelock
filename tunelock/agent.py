"""Optional actual LLM reviewer with bounded, read-only scope.

The engine and Airlock gates never trust or execute the model's text. Actual
provider usage tokens can be measured if its API supplies them.
"""
import json
import os
import urllib.request
import subprocess
import shutil
from . import store

SYSTEM = """You are TUNELOCK's read-only experiment reviewer. Assess only the supplied measured evidence.
You cannot claim a win probability, deployed flag, statistical significance, or production safety.
No tool use, code generation, or API changes. Explicitly flag synthetic-data limitations.
Return concise actionable text (max 170 words)."""

def review(proposal_id):
    proposal=store.get_proposal(proposal_id)
    if not proposal:raise ValueError("Unknown proposal")
    run=store.get_run(proposal["run_id"])
    key=os.getenv("OPENAI_API_KEY") or os.getenv("LLM_API_KEY")
    if not key:raise RuntimeError("Set OPENAI_API_KEY or LLM_API_KEY to invoke a real model; no simulated agent response")
    base=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model=os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    if not base.startswith("https://") and not base.startswith("http://localhost:") and not base.startswith("http://127.0.0.1:"):
        raise RuntimeError("Use HTTPS for remote model providers")
    flag_snapshot={"status":"not_connected"}
    if shutil.which("flagsmith"):
        read=subprocess.run(["flagsmith","flag","get","tunelock_search_policy","--json","--no-input"],
                            capture_output=True,text=True,timeout=12,check=False)
        if read.returncode==0:
            # SDK environment keys and management tokens are not passed to the LLM.
            try:
                data=json.loads(read.stdout)
                if isinstance(data,dict):
                    for key_name in ("key","api_key","environment_key","token","secret"):
                        data.pop(key_name,None)
                flag_snapshot={"status":"read_only_cli","data":data}
            except ValueError:flag_snapshot={"status":"unparseable_cli_output"}
        else:flag_snapshot={"status":"cli_error","message":"Check Flagsmith CLI credentials; no remote flag state supplied"}
    payload={"model":model,"temperature":0,"max_tokens":280,"messages":[{"role":"system","content":SYSTEM},
              {"role":"user","content":json.dumps({"proposal":proposal,"measured_results":run["results"],"mode":run["mode"],
                                                    "flagsmith_cli_snapshot":flag_snapshot})}]}
    data=json.dumps(payload).encode()
    req=urllib.request.Request(base+"/chat/completions",data=data,headers={"Authorization":f"Bearer {key}","Content-Type":"application/json"},method="POST")
    with urllib.request.urlopen(req,timeout=25) as res:
        result=json.loads(res.read())
    content=result["choices"][0]["message"]["content"]
    return {"model":model,"review":content,"flagsmith_cli_state":flag_snapshot["status"],"usage":result.get("usage"),
            "note":"Provider-reported usage only; not an end-to-end agent skill token count"}
