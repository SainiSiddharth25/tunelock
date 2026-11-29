# Track 3 — verify TUNELOCK with self-hosted, open-source Flagsmith

This is a **separate local instance**. It does not replace or reconfigure your working Flagsmith Cloud experiment. We have verified the `selfhost-check` command with automated fake-SDK tests; **the Docker integration must be run on your own Docker/WSL machine before you can claim end-to-end self-hosted validation**.

## 1. Start upstream Flagsmith

Requirements: Docker Engine/Desktop with WSL integration, Compose v2, free port 8000, and adequate available memory. In the TUNELOCK directory:

```bash
bash scripts/selfhost-up.sh
```

This fetches the [official upstream Compose](https://github.com/Flagsmith/flagsmith/blob/main/docker-compose.yml) into `~/flagsmith-local/` and launches the local Flagsmith API, frontend, PostgreSQL and task processor. It does not edit the TUNELOCK repository or copy your Cloud credentials. To inspect or recover startup:

```bash
cd ~/flagsmith-local
docker compose ps
docker compose logs --tail=70 flagsmith
```

Visit **http://localhost:8000/signup**, sign up locally, and create organization `TUNELOCK-local`, project `TUNELOCK-local` and environment `Development`. Upstream Compose uses example passwords and secrets: it is a **local testing stack only**, not a production-safe deployment. Avoid exposing port 8000 publicly.

## 2. Exercise the reusable SDK adapter against the local instance

In the **local** Development environment, add an **enabled** feature with name:

`tunelock_search_policy`

For the initial Track 3 smoke test, set its default value to this **JSON string** (no variants or experiment necessary yet):

```json
{"key":"baseline","algorithm":"linear","candidate_limit":800,"threshold":0.15}
```

Before sending the smoke event, go to **local Environment Settings → Warehouse → Flagsmith database → Enable** and confirm it shows **Connected**. This ensures the smoke event has somewhere to be stored. See [Experimentation Self-Hosting](https://docs.flagsmith.com/experimentation/self-hosting).

Get the **SDK environment key** from **local** Environment Settings (not the Cloud project). In your regular TUNELOCK directory (where `run.py` lives), run:

```bash
python3 run.py selfhost-check
```

Paste the **local Development SDK key** when prompted; the command hides it and does **not** save it. It uses:

- SDK endpoint: `http://localhost:8000/api/v1/`
- Events endpoint: `http://localhost:8000/api/`

**Expected response** (the local event does not prove ingestion until the warehouse confirms it):

```json
{
  "ok": true,
  "mode": "self-hosted Flagsmith (SDK)",
  "feature": "tunelock_search_policy",
  "resolved_variant": "baseline",
  "experiment_enrolled": false,
  "event": "tunelock_selfhost_smoke",
  "event_delivery": "SDK flush/close attempted; verify ingestion in Warehouse",
  "cloud_connection_untouched": true
}
```

The full response contains the local API URL, timestamp and saved local evidence path; no API credentials. `experiment_enrolled=false` is expected because the local instance does not have an experiment yet. The test still demonstrates a real remote configuration read through **the exact same reusable adapter** as the Cloud benchmark.

## 3. Verify local warehouse and optionally run a local experiment

Because the local PostgreSQL warehouse was enabled before the smoke event, now check whether `tunelock_selfhost_smoke` was received (processing may be delayed). Save a real screenshot showing the local Flagsmith dashboard and Connected warehouse status. If the first event does not appear yet, do not claim ingestion.

For stronger but optional proof, configure the same three multivariate configurations, metric and experiment from [FLAGSMITH_SETUP.md](FLAGSMITH_SETUP.md) in the **local** environment, and use **local-only SDK key and URLs**:

```bash
read -rsp 'Local Flagsmith SDK key: ' FLAGSMITH_ENVIRONMENT_KEY; echo
export FLAGSMITH_ENVIRONMENT_KEY
export FLAGSMITH_SDK_API_URL=http://localhost:8000/api/v1/
export FLAGSMITH_EVENTS_URL=http://localhost:8000/api/
python3 run.py bench --mode flagsmith --queries 60
```

**Be careful:** these exports override TUNELOCK's saved Cloud config for this *shell only*. Clear them with `unset FLAGSMITH_ENVIRONMENT_KEY FLAGSMITH_SDK_API_URL FLAGSMITH_EVENTS_URL` before running your Cloud benchmark again. Use a separate terminal if possible. Do not repeat the 400-query Cloud experiment unnecessarily.

## 4. Evidence and cleanup

Track 3 evidence: (a) `docker compose ps`, (b) local Flagsmith UI with flag `tunelock_search_policy`, (c) successful `python3 run.py selfhost-check`, and ideally (d) local Warehouse events. Save screenshots before shutting it down.

When finished:

```bash
cd ~/flagsmith-local
docker compose down
```

Do **not** run `docker compose down -v` unless you intentionally want to delete the local database.

This is an SDK-based *reusable integration and Docker setup* for developers; it is **not** an extension installed inside the Flagsmith dashboard, and it is not claimed to be production-ready.
