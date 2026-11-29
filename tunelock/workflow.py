"""Experiment execution, comparisons, approvals, and controlled promotion."""
from __future__ import annotations
from collections import defaultdict
from datetime import datetime, timezone
from math import ceil
import hashlib
import json
import os
import random
import subprocess
from statistics import mean, median
from time import perf_counter
import uuid
from .core import VARIANTS, cases, catalog, case_fingerprint, evaluate
from . import store
from .flagsmith_bridge import LiveFlags, FLAG_NAME

def _percentile(vals, percentile):
    v=sorted(vals)
    if not v: return None
    return round(v[max(0,ceil(len(v)*percentile/100)-1)],4)

def _summary(rows):
    groups=defaultdict(list)
    for r in rows:groups[r["variant"]].append(r)
    result=[]
    for name,events in groups.items():
        hits=sum(e["hit"] for e in events)
        latencies=[e["latency_ms"] for e in events]
        result.append({"variant":name,"n":len(events),"hits":hits,"hit_rate":round(hits/len(events),4),
                       "p50_ms":round(median(latencies),4),"p95_ms":_percentile(latencies,95),
                       "mean_ms":round(mean(latencies),4),"configuration":events[0]["config"],
                       "incorrect_examples":[{"query":e["query"],"expected":e["expected"],"returned":e["returned"]} for e in events if not e["hit"]][:4]})
    return sorted(result,key=lambda v: (0 if v["variant"]=="baseline" else 1,v["variant"]))

def benchmark(mode="local", n=270, seed=73, save=True):
    """Local mode is paired exhaustive comparison; live mode is Flagsmith assignment.

    Paired local trials are *not* data in Flagsmith's experiment warehouse.
    Live mode evaluates a fresh identity once per query and emits SDK exposure
    and named outcome events. Do not claim live results until verified remotely.
    """
    if mode not in {"local","flagsmith"}:raise ValueError("mode must be local or flagsmith")
    if not 1 <= n <= 3000:raise ValueError("n must be in [1,3000]")
    run_id=uuid.uuid4().hex[:10]
    rng=random.Random(seed)
    selection=[rng.choice(cases()) for _ in range(n)]
    flags=LiveFlags() if mode=="flagsmith" else None
    rows=[]
    nonenrolled=0
    start=perf_counter()
    try:
        for i,case in enumerate(selection):
            identity=f"tl-{run_id}-{i:04d}"
            if mode=="local":
                configs=list(VARIANTS.values())
            else:
                remote_config,enrolled=flags.resolve(identity)
                if not enrolled:
                    nonenrolled+=1
                    continue
                configs=[remote_config]
            for config in configs:
                outcome=evaluate(case["query"],case["expected"],config)
                if flags:
                    # Only successful searches trigger the success/conversion event;
                    # latency is tracked for *all* requests as an independent guardrail.
                    if outcome["hit"]:flags.event("tunelock_search_hit",identity,1)
                    flags.event("tunelock_search_latency_ms",identity,outcome["latency_ms"])
                rows.append({"identity":identity,"variant":config.key,"config":config.value(),"query":case["query"],
                             "expected":case["expected"],"kind":case["kind"],"hit":outcome["hit"],
                             "latency_ms":outcome["latency_ms"],"returned":[x["id"] for x in outcome["results"]]})
            if flags and (i + 1) % 50 == 0:
                # SDK flush attempts delivery in small batches. A 1000-item
                # event buffer never fills during normal 50-query batches.
                flags.flush()
    finally:
        if flags:
            flags.close()
    # Explicit processing distinction and no fictitious win probability.
    report={"run_id":run_id,"mode":mode,"seed":seed,"queries":n,"executions":len(rows),
            "created_at":datetime.now(timezone.utc).isoformat(),"corpus_documents":len(catalog()),
            "case_set_sha":case_fingerprint(),"wall_seconds":round(perf_counter()-start,3),"results":_summary(rows),
            "nonenrolled":nonenrolled,"source":"local paired benchmark (not Flagsmith)" if mode=="local" else "Flagsmith-assigned SDK experiment events (check warehouse for ingestion)",
            "limitations":["Synthetic documentation corpus and query workloads, not production users",
               "Runtime measured locally and sensitive to hardware/cache and workload order",
               "No inferred statistical win probability from local report",
               "Live experiment analysis requires exposures and metric results in the Flagsmith warehouse",
            "SDK flushes are delivery attempts, not warehouse receipt guarantees"],
            "examples":rows[:12]}
    if save:store.save_run(report)
    return report

def propose(run_id):
    run=store.get_run(run_id)
    if not run:raise ValueError("Unknown run")
    by={x["variant"]:x for x in run["results"]}
    baseline=by.get("baseline")
    if not baseline:raise ValueError("Baseline unobserved; more experiment traffic required")
    # Airlock: do not automatically bless small samples, regressions or flaky results.
    evaluations=[]
    for name,stats in by.items():
        # Benchmark gates are *minimum* operational checks, not statistical proof.
        accuracy_ok = stats["hit_rate"] >= baseline["hit_rate"] - 0.01
        latency_ok = stats["p95_ms"] <= max(0.01,baseline["p95_ms"] * 1.25)
        sample_ok = stats["n"] >= 30
        passes=bool(accuracy_ok and latency_ok and sample_ok)
        evaluations.append({"variant":name,"accuracy_ok":accuracy_ok,"latency_ok":latency_ok,"sample_ok":sample_ok,
                            "passed":passes,"hit_rate":stats["hit_rate"],"p95_ms":stats["p95_ms"]})
    approved_candidates=[v for v in evaluations if v["passed"]]
    # Among candidates satisfying the accuracy non-inferiority guardrail, minimize measured p95.
    selected=sorted(approved_candidates,key=lambda v:(v["p95_ms"],-v["hit_rate"]))[0]["variant"] if approved_candidates else None
    status="pending" if selected else "blocked"
    proposal={"id":uuid.uuid4().hex[:8],"run_id":run_id,"status":status,"mode":run["mode"],
              "selected":selected,"gates":evaluations,"notes": [
              "Human approval never overrides a failing gate",
              "Local benchmark is a rehearsal; the Flagmsith experiment must separately demonstrate results".replace("Flagmsith","Flagsmith"),
              "A/B test assignment is not paired; interpret small live samples cautiously",
              "Stop the Flagsmith experiment before updating a locked flag",
              "Production rollout is opt-in and requires separate CLI confirmation"],
              "configuration":by[selected]["configuration"] if selected else None}
    store.save_proposal(proposal)
    return proposal

def approve(pid, phrase):
    proposal=store.get_proposal(pid)
    if not proposal:raise ValueError("Unknown proposal")
    if proposal["status"]!="pending":raise ValueError("Proposal cannot be approved in its current state")
    if phrase != f"APPROVE {pid}":raise ValueError(f"Type exactly: APPROVE {pid}")
    if proposal["selected"] not in VARIANTS:raise ValueError("Unknown selected variant")
    return store.update_proposal(pid,"approved")

def promotion_command(proposal):
    """Exactly the documented Flagsmith CLI v2 multivariate weight syntax."""
    selected=proposal["selected"]
    if selected not in VARIANTS:raise ValueError("Invalid selected variant")
    return ["flagsmith","flag","update",FLAG_NAME,
            "--weight",f"evolve_12={100 if selected=='evolve_12' else 0}",
            "--weight",f"evolve_48={100 if selected=='evolve_48' else 0}",
            "--no-input"]

def promote(pid, phrase, apply=False):
    p=store.get_proposal(pid)
    if not p:raise ValueError("Unknown proposal")
    if p["status"] != "approved":raise ValueError("First approve the proposal")
    cmd=promotion_command(p)
    if not apply:return {"dry_run":True,"command":cmd,"warning":"Experiment must be ended and its evidence independently reviewed"}
    if phrase != f"APPLY {pid}":raise ValueError(f"Type exactly: APPLY {pid}")
    if os.getenv("TUNELOCK_ALLOW_REMOTE_WRITES")!="1":
        raise RuntimeError("Set TUNELOCK_ALLOW_REMOTE_WRITES=1 to opt in to live flag updates")
    # No shell interpolation. CLI itself enforces locked experiments/permissions.
    result=subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"Flagsmith CLI declined update: {result.stderr[-500:] or result.stdout[-500:]}")
    _mark_promoted(pid)
    return {"dry_run":False,"applied":True,"cli_output":result.stdout[-600:]}

def _mark_promoted(pid):
    # Separate compare-and-swap for already-approved proposals.
    import sqlite3
    with store.connection() as db:
        current=store.get_proposal(pid)
        current["status"]="promoted"
        cursor=db.execute("UPDATE proposals SET status=?, data=? WHERE id=? AND status='approved'",
                   ("promoted",json.dumps(current),pid))
        if cursor.rowcount!=1:raise ValueError("Concurrent promotion; check actual Flagsmith state")

def latest():
    return {"runs":store.get_runs(),"proposals":store.proposals()}
