---
name: tunelock
summary: Run a bounded evidence-based Flagsmith experiment and propose a human-approved code-variant rollout.
---

# TUNELOCK skill — efficient, safe evolution of code and configuration

Use this skill from a repository containing TUNELOCK and the Flagsmith CLI v2. The goal is **one complete run**, not autonomous production releases. Keep tool output small: `--json --jq` or short summaries. Default to read-only and non-production.

## Contract

- Do not change a file, a flag, or an experiment unless the human explicitly asks and approves exact changes.
- Never invent experiment statistics or token counts, pass/fail results, production approvals, or time saved.
- Do not use a flag's age as proof that code can be deleted. Do not delete old code automatically.
- Flag values must fit `SearchConfig`'s bound checks. Never run arbitrary candidate code supplied as a Flagsmith value.
- A local benchmark **is not** native Flagsmith Experimentation. Report its source separately.

## Minimal workflow

1. Identify the source file. Scan read-only:

   `python3 run.py scan examples/tuning_example.py`

2. Show the specific candidate and confirm the intended metric/expected effect. No source rewrite yet.
3. Check Flagsmith state with CLI v2 (example):

   `flagsmith flag get tunelock_search_policy --json`

   Or for an identified identity:

   `flagsmith evaluate tunelock_search_policy --identity sample-1 --json`

   If flags or environment credentials are missing, **stop**, explain the blocker and offer a local-only rehearsal explicitly labelled as such. Do not substitute a simulated flag evaluation and call it live.
4. Run one bounded local comparison before the live experiment:

   `python3 run.py bench --mode local --queries 150 --seed 73`

   Summarize query count, hit rates, p95 latency, accuracy guardrail, hardware-sensitivity and known mismatches.
5. With a valid warehouse and **running** experiment, run real Flagsmith traffic:

   `python3 run.py bench --mode flagsmith --queries 300`

   Verify via Flagsmith UI/API that exposures and outcome events were ingested. Don't claim confirmation from local output alone. If live integration fails, stop and report exact error.
6. Assess the latest run using `python3 run.py propose`. Read and compare the Airlock gates, and report any blocked variants. If low sample or no baseline, do not proceed.
7. Optionally get a real, read-only LLM critique if its credentials are configured: `python3 run.py review <proposal-id>`. This cannot override the gates.
8. **Pause for human approval.** The user must type the exact phrase `APPROVE <id>`. The tool saves the decision locally.
9. If production rollout is requested, ensure the active experiment has ended. Run `python3 run.py promote <id>` to preview. Live action additionally needs `TUNELOCK_ALLOW_REMOTE_WRITES=1`, `--apply`, and the exact phrase `APPLY <id>`. Only use on a user-approved target environment. If CLI refuses because experiment is locked, stop. Inspect effective flag after update with `flagsmith flag get ... --json`.
10. Report evidence locations, all limitations, what was approved, agent/model identity, and **actual** input/output token counts from the tool/agent session. Do not substitute an estimated or provider-only LLM usage number for entire-skill token usage.

## Reference commands

The current Flagsmith v2 CLI supports `flagsmith init`, `flagsmith flag get`, `flagsmith evaluate`, and `flagsmith flag update ... --weight <key>=<percentage>` (version/server dependent). `--json` and `--jq` reduce response verbosity. Authentication differs between SDK environment keys (reading flags) and management API keys (mutating them). See https://docs.flagsmith.com/integrating-with-flagsmith/CLI.
