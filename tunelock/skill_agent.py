"""Minimal real tool-using agent harness for TUNELOCK's Flagsmith skill.

Runs only allowlisted read-only tools, records provider-reported tokens for the
WHOLE session, and never applies flags or source-code changes. Credential-bearing
configuration is never included in model prompts or saved traces.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import json
import os
import shutil
import subprocess
import urllib.error
import urllib.request
import uuid

from . import scanner, workflow
from .flagsmith_bridge import FLAG_NAME

ROOT = Path(__file__).resolve().parent.parent
SYSTEM = """You are TUNELOCK, a read-only coding-agent skill executor.
Goal: inspect the Flagsmith feature, discover one tunable Python constant, execute
one real local paired benchmark, run TUNELOCK's Airlock gate, and explain the
human approval needed for promotion. Use the four named tools; prefer small
outputs. DO NOT alter files, flags, traffic allocations, or environments.
The local benchmark is not a Flagsmith experiment result. Do not invent win
probabilities, claim non-inferiority, or infer safety from a small sample.
Once you have evidence, finish with a concise evidence-backed recommendation.
If a tool fails, report the blocker and continue safely if possible.
"""

TOOLS = [
    {"type": "function", "function": {"name": "read_flagsmith_flag", "description": "Read-only query of the real Flagsmith v2 CLI and its configured environment.", "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {"name": "scan_tuning_constants", "description": "Read-only scan of a local example file for candidate numeric tuning parameters.", "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {"name": "run_paired_benchmark", "description": "Execute actual search code on 90 paired synthetic documentation queries; no network writes.", "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {"name": "assess_airlock", "description": "Assess the latest benchmark with hard guardrails; creates a pending proposal requiring human approval.", "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
]

REDACTED = ("token", "secret", "credential", "api_key", "environment_key", "password", "authorization")


def _redact(value):
    if isinstance(value, dict):
        return {k: ("<redacted>" if any(word in str(k).lower() for word in REDACTED) else _redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v) for v in value[:20]]
    return value


def _compact_flag_cli():
    binary = shutil.which("flagsmith")
    if not binary:
        return {"ok": False, "reason": "Flagsmith CLI v2 not installed; see docs/AGENT_SKILL_DEMO.md"}
    # A saved SDK key is present in TUNELOCK's local non-committed connection
    # file. Pass it directly to the CLI process; never reveal it to the LLM.
    from .connection import settings
    env = os.environ.copy()
    saved = settings()
    if not env.get("FLAGSMITH_ENVIRONMENT_KEY") and saved["FLAGSMITH_ENVIRONMENT_KEY"]:
        env["FLAGSMITH_ENVIRONMENT_KEY"] = saved["FLAGSMITH_ENVIRONMENT_KEY"]
    command = [binary, "flag", "get", FLAG_NAME, "--json", "--no-input"]
    try:
        proc = subprocess.run(command, env=env, capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return {"ok": False, "reason": "Flagsmith CLI unavailable or timed out"}
    if proc.returncode:
        # No raw stderr: it may contain environment or management credentials.
        return {"ok": False, "reason": "Flagsmith CLI flag read failed; run flagsmith init or auth login manually", "exit_code": proc.returncode}
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        return {"ok": False, "reason": "Flagsmith CLI returned non-JSON output"}
    # Only a bounded sanitized snapshot reaches the model, to avoid accidentally
    # sharing credentials, extremely long feature values, or user records.
    clean = json.dumps(_redact(data), ensure_ascii=False)
    return {"ok": True, "command": "flagsmith flag get tunelock_search_policy --json --no-input", "snapshot": clean[:1400]}


def _run_tool(name, context):
    if name == "read_flagsmith_flag":
        outcome = _compact_flag_cli()
        context["cli_checked"] = bool(outcome.get("ok"))
        return outcome
    if name == "scan_tuning_constants":
        result = scanner.scan(ROOT / "examples" / "tuning_example.py")
        return {"ok": True, "candidates": result.get("candidates", [])[:8]}
    if name == "run_paired_benchmark":
        if context.get("run_id"):
            return {"ok": True, "run_id": context["run_id"], "note": "Previously executed in this session; not repeated"}
        result = workflow.benchmark("local", n=90, seed=73)
        context["run_id"] = result["run_id"]
        return {"ok": True, "run_id": result["run_id"], "executions": result["executions"], "source": result["source"], "results": result["results"], "limitations": result["limitations"][:2]}
    if name == "assess_airlock":
        if not context.get("run_id"):
            return {"ok": False, "reason": "First run run_paired_benchmark"}
        if context.get("proposal_id"):
            return {"ok": True, "proposal_id": context["proposal_id"], "note": "Already assessed"}
        proposal = workflow.propose(context["run_id"])
        context["proposal_id"] = proposal["id"]
        return {"ok": True, "proposal_id": proposal["id"], "selected": proposal["selected"], "status": proposal["status"], "gates": proposal["gates"], "human_approval": f"APPROVE {proposal['id']}" if proposal["status"] == "pending" else "Blocked"}
    raise ValueError("Unknown tool: no execution permitted")


def _provider_call(messages, model, key, base, timeout=35):
    payload = {"model": model, "temperature": 0, "max_tokens": 520, "tool_choice": "auto", "tools": TOOLS, "messages": messages}
    req = urllib.request.Request(base + "/chat/completions", data=json.dumps(payload).encode(), method="POST", headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.loads(res.read())


def demo(model=None, max_steps=8, call_provider=None):
    """Run a model-controlled, no-write skill with a real token ledger.

    In provider tests pass call_provider(messages, model, key, base). Otherwise
    send actual OpenAI-compatible requests. The complete usage is summed across
    requests; no estimated token count is manufactured.
    """
    key = os.getenv("OPENAI_API_KEY") or os.getenv("LLM_API_KEY")
    if not key and call_provider is None:
        raise RuntimeError("Set OPENAI_API_KEY (or LLM_API_KEY) for a real tool-using agent run")
    base = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    if not (base.startswith("https://") or base.startswith("http://127.0.0.1:") or base.startswith("http://localhost:")):
        raise RuntimeError("Remote agent API must use HTTPS")
    model = model or os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    if max_steps < 1 or max_steps > 12:
        raise ValueError("max_steps must be between 1 and 12")
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": "Execute your entire TUNELOCK skill in read-only mode. Inspect Flagsmith, scan, benchmark, assess, summarize. Do not approve or apply anything."}]
    context, history, usage = {}, [], {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    usage_complete = True
    text = ""
    status = "max_steps_reached"
    invoke = call_provider or (lambda ms, mo, ke, ba: _provider_call(ms, mo, ke, ba))
    for step in range(max_steps):
        data = invoke(messages, model, key, base)
        u = data.get("usage")
        if not isinstance(u, dict) or not all(isinstance(u.get(k), int) for k in usage):
            usage_complete = False
        else:
            for k in usage:
                usage[k] += u[k]
        choice = data.get("choices", [{}])[0]
        response = choice.get("message", {})
        calls = response.get("tool_calls") or []
        if not calls:
            text = response.get("content") or ""
            status = "completed" if text else "no_response"
            break
        # The SDK-compatible tool call transcript preserves the exact tool
        # schema but never includes private keys or raw flags from CLI.
        messages.append({"role": "assistant", "content": response.get("content") or None, "tool_calls": calls})
        for call_index, call in enumerate(calls):
            fn = call.get("function", {})
            name = fn.get("name", "")
            tool_id = call.get("id") or f"tool-{step}"
            if call_index >= 4:
                result = {"ok": False, "error": "Too many tool calls in one step; skipped"}
            elif name not in {t["function"]["name"] for t in TOOLS}:
                result = {"ok": False, "error": "Unknown or unsafe tool"}
            else:
                # No arguments are accepted, so malicious model arguments are ignored.
                try:
                    result = _run_tool(name, context)
                except (RuntimeError, ValueError, OSError) as exc:
                    result = {"ok": False, "error": str(exc)[:250]}
            history.append({"tool": name, "ok": bool(result.get("ok")), "run_id": result.get("run_id"), "proposal_id": result.get("proposal_id")})
            messages.append({"role": "tool", "tool_call_id": tool_id, "content": json.dumps(result, ensure_ascii=False)[:4500]})
    required_tools = {"read_flagsmith_flag", "scan_tuning_constants", "run_paired_benchmark", "assess_airlock"}
    completed_tools = {t["tool"] for t in history if t["ok"]}
    missing_tools = sorted(required_tools - completed_tools)
    # Never describe a text-only answer as a completed agent skill.
    if status == "completed" and missing_tools:
        status = "incomplete"
    result = {"missing_tools": missing_tools, "run_id": uuid.uuid4().hex[:10], "created_at": datetime.now(timezone.utc).isoformat(), "status": status, "model": model, "provider_base": base, "usage": usage if usage_complete else None, "usage_note": "Sum of provider-reported tokens across all agent API requests; null when missing. Does not include external IDE overhead.", "tools": history, "flagsmith_cli_read_succeeded": bool(context.get("cli_checked")), "benchmark_run_id": context.get("run_id"), "proposal_id": context.get("proposal_id"), "final_answer": text[:4000], "safety": "All model-callable tools are read-only against source files and Flagsmith; local benchmark and proposal write only local evidence."}
    dest = ROOT / ".tunelock" / "agent-runs" / (result["run_id"] + ".json")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    result["evidence_file"] = str(dest.relative_to(ROOT))
    return result
