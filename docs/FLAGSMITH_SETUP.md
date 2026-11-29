# Flagsmith setup for a genuine TUNELOCK experiment

The following uses verified functionality from [Experimentation](https://docs.flagsmith.com/experimentation), [run an experiment](https://docs.flagsmith.com/experimentation/run-an-experiment), [self-hosting](https://docs.flagsmith.com/experimentation/self-hosting) and [Flagsmith CLI v2](https://github.com/Flagsmith/flagsmith-cli). Check the current documentation if the UI has changed.

## Fastest path: existing Flagsmith environment

1. Create a project and environment in Flagsmith Cloud **with Experimentation access**, or self-host the open-source version as below.
2. Go to Environment Settings > Warehouse and connect the supported warehouse. The managed Flagsmith warehouse is cloud-only. Self-hosted Flagsmith can use its PostgreSQL database for experiments, but that mode is evaluation-only.
3. Create a feature named `tunelock_search_policy`, enabled, with default **string value** (control):

   ```json
   {"key":"baseline","algorithm":"linear","candidate_limit":800,"threshold":0.15}
   ```

4. Add two multivariate variants to the feature with **keys**, not just display labels:

   | Key | String value (JSON encoded) |
   | --- | --- |
   | `evolve_12` | `{"key":"evolve_12","algorithm":"indexed","candidate_limit":12,"threshold":0.15}` |
   | `evolve_48` | `{"key":"evolve_48","algorithm":"indexed","candidate_limit":48,"threshold":0.15}` |

   The JSON document is the entire remote-config string. The SDK parses the returned value and rejects unknown algorithms/out-of-bounds values. No source rewrite is needed.

5. Define a **conversion rate** metric on `tunelock_search_hit`; optional numeric guardrail metric `tunelock_search_latency_ms`. We send `tunelock_search_hit` only for top-3 correct results. Each trial is a unique simulated user identity and a genuine search execution. Failed lookups are part of the denominator (exposures, not a fabricated `failure` event).
6. Create an experiment on `tunelock_search_policy` with 100% rollout and equal distribution for control/variants. Do not modify the flag while the experiment is running; changes are locked.
7. Install SDK and run actual traffic:

   ```bash
   python3 -m pip install -r requirements-live.txt
   export FLAGSMITH_ENVIRONMENT_KEY='...'
   python3 run.py bench --mode flagsmith --queries 400
   ```

   For a locally hosted Flagsmith instance also:

   ```bash
   export FLAGSMITH_SDK_API_URL=http://localhost:8000/api/v1/
   export FLAGSMITH_EVENTS_URL=http://localhost:8000/api/
   ```

8. Check experiment Exposures and results in Flagsmith itself (event ingestion can lag). Capture 1–3 real screenshots from Flagsmith, not fabricated figures or local-only charts. No arbitrary Bayesian win probability is printed by TUNELOCK. Use native Flagsmith charts if available; a chance-to-win calculation is not a formal safety guarantee.

### CLI v2 — optional setup/check

These are **real CLI commands**; the CLI needs a valid management session (for writes):

```bash
flagsmith init
flagsmith flag list --json --jq '.[].name'
flagsmith evaluate tunelock_search_policy --identity tl-smoke-test --json
flagsmith flag get tunelock_search_policy --json
```

If the list output shape differs by version, run `flagsmith flag list --json` without a jq filter first; don't guess.

The CLI also supports creating the feature: `flagsmith feature create tunelock_search_policy --enabled --value '<control JSON>'`; and keyed variants via `flagsmith feature variant add tunelock_search_policy --key evolve_12 --value '<variant JSON>' --weight 33`. You may find the UI more reliable when configuring experiment-specific weights: use the Experiment wizard for the allocation.

## Self-hosted (Track 3)

Use the **upstream maintained** Docker Compose rather than a guessed older stack:

```bash
mkdir -p flagsmith
curl -fsSL https://raw.githubusercontent.com/Flagsmith/flagsmith/main/docker-compose.yml -o flagsmith/docker-compose.yml
# Review the downloaded configuration and services; enable EXPERIMENTATION_ENABLED=true on the Flagsmith API service.
cd flagsmith
docker compose up -d
# Visit http://localhost:8000, create project/environment/feature as above.
```

Latest Flagsmith experimental support: choose **Flagsmith database** under Warehouse (requires PostgreSQL). For self-hosted SDK traffic point API at `http://localhost:8000/api/v1/` and events at `http://localhost:8000/api/`. Do not expose the upstream default-secrets Compose stack to the internet. Review official [Docker instructions](https://docs.flagsmith.com/deployment-self-hosting/hosting-guides/docker) and [experiment self-hosting](https://docs.flagsmith.com/experimentation/self-hosting).

We do not ship a modified copy of Flagsmith because keeping the experiment ingestion services aligned with the server release matters. The TUNELOCK adapter itself is open source and can be used alongside any compatible self-hosted instance.

## Experiment interpretation

The control is the existing linear search. The two challengers use indexed search with `candidate_limit` 12 or 48. Hypothesis: the indexed method will improve p95 query latency while maintaining top-3 hit rate within 1 percentage point of control on the **specified** synthetic workload. Primary outcome: success event rate per identity. Secondary outcome: event-valued latency and local p95. The experiment does not establish behavior for real-world user distributions or statistical non-inferiority by itself.

The local paired benchmark is *rehearsal* and may show different conclusions from native A/B traffic. If an experiment is running, do not try to reweight the flag. End the experiment and verify your evidence first. Human approval and remote-write opt-in are separate gates.
