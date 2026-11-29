# ◎ TUNELOCK — Stop guessing. Start proving.

**One-line pitch:** A tiny open-source experiment cockpit that finds hard-coded tuning parameters, compares competing code paths on real executed workloads, and proposes a gated, human-approved Flagsmith promotion.

**ZeroGuess → CodeDarwin → Airlock**, one workflow. Built for the Toggle Wars / Flagsmith hackathon.

![Local dashboard after running a real local rehearsal](docs/dashboard-local-preview.png)

*Screenshot: local measured benchmark only — not a Flagsmith Experimentation results screenshot.*

## What works today

- **Discover:** read-only Python AST scanner discovers likely tuning constants (`SEARCH_CANDIDATE_LIMIT`, timeouts, thresholds, etc.). It does not modify code automatically.
- **Race:** two real search algorithms (`linear` vs. trigram-indexed), with `candidate_limit=12` vs. `48`. No fabricated sleeps: actual measured execution time, correctness against fixed known-answer queries, and query fingerprints. The built-in corpus and query cases are **synthetic**.
- **Airlock:** rejects challengers that miss the baseline hit rate by more than 1 percentage point, exceed baseline p95 latency by more than 25%, or have fewer than 30 examples. Among passing variants, suggests the one with lowest observed p95. A guardrail pass does **not** prove production safety or statistical significance.
- **Flagsmith:** optional real A/B experimentation, using the Flagsmith Python SDK's `get_experiment_flag` and `track_event`, with the same identity for exposure and outcomes. Exact event names are below.
- **Approval:** a recorded decision requires the exact `APPROVE <id>` phrase. A live update additionally requires `APPLY <id>`, `--apply`, a management-authenticated Flagsmith CLI and `TUNELOCK_ALLOW_REMOTE_WRITES=1`. All mutations are disabled by default.
- **Agent:** an optional, *real* OpenAI-compatible read-only model review (`review`) and a complete agent skill in `skills/tunelock/SKILL.md`. Without a model/API key, only the deterministic evidence engine runs; we do not mislabel it as an LLM agent.
- **Shareable:** localhost dashboard, CLI, Docker image, reproducible tests, self-hosted Flagsmith setup docs.

## Try it immediately — no API keys

Requires **Python 3.11+**. The local dashboard and paired benchmark have **zero third-party Python dependencies**.

```bash
python3 run.py serve
# open http://127.0.0.1:8765
```

Click **Run experiment** (Local rehearsal), **Assess latest run**, and inspect the Airlock gate. Or use the CLI:

```bash
python3 run.py scan examples/tuning_example.py
python3 run.py bench --mode local --queries 270 --seed 73
python3 run.py propose
python3 run.py report
# use the exact ID returned by propose, e.g. abc12345:
python3 run.py approve abc12345 --phrase "APPROVE abc12345"
python3 run.py promote abc12345    # safe preview, NO mutation
```

The local benchmark runs **each algorithm on the same randomized query sample** (paired comparison), but **does not** send experiment traffic to Flagsmith. Results are hardware- and sample-dependent. The full query set is a reproducible mix of exact, misspelled, shortened and vowel-compressed documentation queries; target documents are known by construction. The suite deliberately includes compressed inputs that can expose recall regressions in a small trigram shortlist.

## Agent workflow and reproducibility

TUNELOCK includes a reproducible agent run, a documented Flagsmith experiment, and a self-hosted integration path:

- [Agent + Flagsmith CLI skill demo](docs/AGENT_SKILL_DEMO.md) — `python3 run.py skill-demo`; actual OpenAI-compatible model tool calls, read-only Flagsmith CLI check, and cumulative provider token accounting (requires your own model key and CLI installation).
- [Self-hosted Flagsmith](docs/SELF_HOST_VALIDATION.md) — use official Docker Compose in a separate directory, verify PostgreSQL warehouse and SDK events (must run on your machine; Docker isn't part of the local unit-test suite).

One-command local confidence check (no network writes): `bash scripts/publish-check.sh`.

The AI demo *never* approves or remotely applies flags; the separate human `approve` and opt-in `promote` gates still apply. It is important to distinguish a successful local agent run from an actual end-to-end self-hosted validation.

## Native Flagsmith Experimentation (Track 1)

**Flagsmith Cloud setup:** `python3 -m pip install -r requirements-live.txt` and `python3 run.py connect`. This interactively accepts an SDK environment key without echoing it, checks SDK reachability, and submits a harmless warehouse event without modifying flags. Connection details are saved locally under `.tunelock/`, which is gitignored. Do not mistake an event submission for warehouse ingestion confirmation.


Read **[docs/FLAGSMITH_SETUP.md](docs/FLAGSMITH_SETUP.md)** before doing the live run. You need a **connected experiment warehouse** and a running experiment in Flagsmith; the SDK does not create it. Setup in brief:

1. In Flagsmith create feature `tunelock_search_policy`, enabled with a **default value** (control) containing this JSON string:

   `{"key":"baseline","algorithm":"linear","candidate_limit":800,"threshold":0.15}`

2. Add **keyed multivariate variants**:
   - `evolve_12` → `{"key":"evolve_12","algorithm":"indexed","candidate_limit":12,"threshold":0.15}`
   - `evolve_48` → `{"key":"evolve_48","algorithm":"indexed","candidate_limit":48,"threshold":0.15}`

3. In Environment Settings → Warehouse enable your connected warehouse. Create a **conversion rate** metric for `tunelock_search_hit`. Add `tunelock_search_latency_ms` (numeric values) as an optional performance guardrail. Create an experiment on the above multivariate flag with 100% rollout, equal allocation across control and variants, and the success metric as primary. **Use a new experiment, not a prior run with broken instrumentation.**
4. Install the live SDK, and either run the interactive connection command or configure your environment key manually (never commit it):

```bash
python3 -m pip install -r requirements-live.txt
# Run `python3 run.py connect` instead if you prefer an interactive prompt and local settings file.
export FLAGSMITH_ENVIRONMENT_KEY='YOUR_SDK_ENVIRONMENT_KEY'
python3 run.py bench --mode flagsmith --queries 400
```

5. Verify that `get_experiment_flag` exposures and post-exposure conversion events **actually arrived** and that experiment results populate the Flagsmith UI. **If the SDK logs `Event buffer was full`, discard that run for warehouse comparison: exposures/conversions were lost.** Version 0.2 uses a larger event buffer and 50-identity flush checkpoints; SDK flush does not imply warehouse ingestion. Take authentic result screenshots (up to 3) for the submission. **The dashboard's local benchmark stats are not Flagsmith results**. A self-hosted database may be used for evaluation; refer to official current docs.

### CLI promotion (after the experiment ends)

```bash
# Inspect credentials, configuration and current flag state first:
flagsmith auth status
flagsmith flag get tunelock_search_policy --json
# End the live experiment in Flagsmith and independently check its results.
python3 run.py promote YOUR_PROPOSAL_ID       # preview exact CLI weights
# Only on a non-production environment you own, after review:
export TUNELOCK_ALLOW_REMOTE_WRITES=1
python3 run.py promote YOUR_PROPOSAL_ID --apply --phrase "APPLY YOUR_PROPOSAL_ID"
```

All variants and control remain in code so rollback stays possible; no automated code deletion or archiving. The Flagsmith CLI must be v2 and your Flagsmith server must support multivariate flag updates. Flagsmith itself locks active experiment flags, so promotion while a test is still running should fail. An LLM recommendation **never** bypasses the Airlock or approval checks.

## Track mapping

| Track | Proof in repository |
|---|---|
| 1 — Test Something Real | A/B/C experiment with *actual search executions* and two event names; only live Flagsmith results/screenshots qualify |
| 2 — AI Agents & Feature Flags | Read-only model evidence review, guarded proposal, two-stage human approval, actual CLI-based mutation (opt-in only) |
| 3 — Build on Open Source Flagsmith | A reusable Python SDK adapter and self-hosted experimentation instructions; independent Docker runnable dashboard |
| 4 — Flagsmith Agent Skills | `skills/tunelock/SKILL.md`, v2 CLI steps, compact JSON outputs; user-reported successful GPT-6 Sol / Requesty run (4,070 provider tokens); see `reports/agent-run-2026-11-29.md` |

## Architecture

```text
repo AST scanner ───────┐
                        ↓
             TUNELOCK experiment runner ←──── Flagsmith SDK / multivariate flag
                        │                            │
   search linear / indexed (real executions)         │ exposure + hit + latency events
                        │                            ↓
                  SQLite evidence           Flagsmith warehouse/results
                        │
                Airlock guardrails ──→ LLM reviewer (optional, READ ONLY)
                        │
                   human APPROVE
                        │
        optional CLI APPLY (end active experiment first)
                        ↓
             Flagsmith flag weights (no source deletion)
```

## Development

```bash
python3 -m pytest -q
python3 run.py search "react authentication" --variant evolve_48
```

Runtime requirements: Python 3.11+, official Flagsmith Python SDK >=6.6 (live), Flagsmith CLI v2 (only for promotion), Docker Compose if self-hosting. The CLI's `--json` and `--jq` flags are used in the skill to avoid dumping large API responses into a model context.

## Known limitations / safety

- The real SDK + CLI integration **cannot be externally tested here without a user-provided Flagsmith instance, environment key, and network access**. Automated tests exercise a fake Flagsmith SDK boundary; they are not a substitute for an end-to-end live test.
- Local benchmarks are synthetic, not representative of every application. p95 and accuracy vary with corpus, cache, system load and query mix. The Airlock tolerances are demonstrative, not universal.
- The scanner identifies *candidates*, not semantics or proof that a constant can be remotely tuned safely.
- Live enrolled identities only are summarized; FlagSmith's native results are authoritative for its own experiment. Exposure ingest may be delayed.
- No background autonomous production changes, arbitrary code execution, or automatic removal of old implementations.
- Optional LLM reviews are genuinely model-generated only when a provider key is configured; record the provider's token fields and the full agent trace for a Track 4 token-efficiency claim.

## Verify open-source Flagsmith (Track 3)

Run the documented local Flagsmith stack with `bash scripts/selfhost-up.sh`, add the `tunelock_search_policy` feature in the local dashboard, and execute `python3 run.py selfhost-check` using the **local** Development SDK key. This checks remote flag evaluation using the same Python adapter as Cloud and sends a single local warehouse smoke event, without overwriting Cloud credentials. See [Track 3 self-hosted validation](docs/SELF_HOST_VALIDATION.md). Actual Docker/SDK screenshots are required before claiming validation completed.

## Open source / reuse

MIT licence. Integrate `tunelock.flagsmith_bridge.LiveFlags` and `tunelock.core.SearchConfig` with a real service; change the benchmark workload and safe bounds to fit your application. See docs for deployment and reproduction.

**Official sources:** [Flagsmith Experimentation](https://docs.flagsmith.com/experimentation) · [Run an Experiment](https://docs.flagsmith.com/experimentation/run-an-experiment) · [Self-Hosting](https://docs.flagsmith.com/experimentation/self-hosting) · [Flagsmith CLI](https://docs.flagsmith.com/integrating-with-flagsmith/CLI).
