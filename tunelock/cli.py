import argparse
import json
import sys
from . import store, workflow, scanner, agent, connection, skill_agent, selfhost, oss_inspector, lab, flagforge
from .core import SearchConfig, search

def output(obj):print(json.dumps(obj,indent=2,ensure_ascii=False))

def main(argv=None):
    p=argparse.ArgumentParser(prog="tunelock",description="Tune code with evidence, promote only after approval")
    sp=p.add_subparsers(dest="command", required=True)
    run=sp.add_parser("bench",help="Run real search workload and record measured outcomes")
    run.add_argument("--mode",choices=["local","flagsmith"],default="local")
    run.add_argument("--queries",type=int,default=135)
    run.add_argument("--seed",type=int,default=73)
    sp.add_parser("report",help="Show saved evidence and approval decisions")
    s=sp.add_parser("skill-demo",help="Run the real read-only tool-using agent skill; record provider tokens")
    s.add_argument("--model",default=None)
    sp.add_parser("connect",help="Interactively connect Flagsmith and send one warehouse test event")
    s=sp.add_parser("selfhost-check",help="Verify local Flagsmith integration without changing Cloud credentials")
    s.add_argument("--sdk-url",default="http://localhost:8000/api/v1/")
    s.add_argument("--events-url",default="http://localhost:8000/api/")
    sp.add_parser("lab-doctor",help="Read-only Docker/Flagsmith readiness check + actionable next step")
    s=sp.add_parser("lab-up",help="Safely start official self-hosted Flagsmith in an isolated workspace")
    s.add_argument("--workspace",default=None)
    s.add_argument("--timeout",type=int,default=150)
    sp.add_parser("lab-recipe",help="Print portable, versioned search experiment recipe (no credentials)")
    s=sp.add_parser("lab-seed",help="Preview or explicitly create TUNELOCK variants in a LOCAL Flagsmith project")
    s.add_argument("--project",required=True)
    s.add_argument("--organisation",default=None)
    s.add_argument("--apply",action="store_true")
    s.add_argument("--phrase",default="")
    s=sp.add_parser("forge-preview",help="Preview new LOCAL Flagsmith features from selected ZeroGuess candidates")
    s.add_argument("--file",required=True)
    s.add_argument("--select",nargs="+",required=True)
    s=sp.add_parser("forge-create",help="Explicitly create reviewed flags in LOCAL Flagsmith, without changing source")
    s.add_argument("--file",required=True)
    s.add_argument("--select",nargs="+",required=True)
    s.add_argument("--plan-id",default="")
    s.add_argument("--project",default="")
    s.add_argument("--organisation",default="")
    s.add_argument("--apply",action="store_true")
    s.add_argument("--phrase",default="")
    s=sp.add_parser("selfhost-audit",help="Read local Flagsmith config and rehearse candidates with no remote writes")
    s.add_argument("--sdk-url",default="http://localhost:8000/api/v1/")
    s.add_argument("--queries",type=int,default=90)
    s=sp.add_parser("scan",help="Read-only numeric tuning scanner")
    s.add_argument("file")
    s=sp.add_parser("search",help="Try one config/search variant")
    s.add_argument("query");s.add_argument("--variant",choices=["baseline","evolve_12","evolve_48"],default="baseline")
    s=sp.add_parser("propose",help="Generate an evidence-based, guarded promotion proposal")
    s.add_argument("run_id",nargs="?")
    s=sp.add_parser("review",help="Use a real OpenAI-compatible model to review one proposal (read-only)")
    s.add_argument("proposal_id")
    s=sp.add_parser("approve",help="Require explicit human approval")
    s.add_argument("proposal_id");s.add_argument("--phrase",required=True)
    s=sp.add_parser("promote",help="Preview or explicitly execute a Flagsmith CLI update")
    s.add_argument("proposal_id");s.add_argument("--apply",action="store_true");s.add_argument("--phrase",default="")
    s=sp.add_parser("serve",help="Launch local browser dashboard")
    s.add_argument("--host",default="127.0.0.1");s.add_argument("--port",default=8765,type=int)
    args=p.parse_args(argv)
    try:
        if args.command=="bench":output(workflow.benchmark(args.mode,args.queries,args.seed))
        elif args.command=="report":output(workflow.latest())
        elif args.command=="skill-demo":output(skill_agent.demo(model=args.model))
        elif args.command=="connect":output(connection.connect_interactive())
        elif args.command=="selfhost-check":output(selfhost.check(sdk_url=args.sdk_url,events_url=args.events_url))
        elif args.command=="lab-doctor":output(lab.doctor())
        elif args.command=="lab-up":output(lab.up(workspace=args.workspace,timeout=args.timeout))
        elif args.command=="lab-recipe":output(lab.recipe())
        elif args.command=="lab-seed":output(lab.seed(project=args.project,organisation=args.organisation,
                                                       apply=args.apply,phrase=args.phrase))
        elif args.command=="forge-preview":output(flagforge.preview(args.file,args.select))
        elif args.command=="forge-create":output(flagforge.create(args.file,args.select,args.plan_id,args.project,
                                           organisation=args.organisation or None,apply=args.apply,phrase=args.phrase))
        elif args.command=="selfhost-audit":output(oss_inspector.audit(sdk_url=args.sdk_url,queries=args.queries))
        elif args.command=="scan":output(scanner.scan(args.file))
        elif args.command=="search":
            from .core import VARIANTS
            output(search(args.query,VARIANTS[args.variant]))
        elif args.command=="propose":
            runs=store.get_runs(1)
            rid=args.run_id or (runs[0]["run_id"] if runs else None)
            if not rid:raise ValueError("No benchmark yet; run bench first")
            output(workflow.propose(rid))
        elif args.command=="review":output(agent.review(args.proposal_id))
        elif args.command=="approve":output(workflow.approve(args.proposal_id,args.phrase))
        elif args.command=="promote":output(workflow.promote(args.proposal_id,args.phrase,args.apply))
        elif args.command=="serve":
            from .web import serve
            serve(args.host,args.port)
        return 0
    except (ValueError,RuntimeError,ConnectionError,OSError) as e:
        print(f"TUNELOCK ERROR: {e}",file=sys.stderr)
        return 1

if __name__=="__main__":sys.exit(main())
