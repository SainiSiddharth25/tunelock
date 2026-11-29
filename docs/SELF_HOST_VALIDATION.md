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

## 5. New: Read-only OSS Inspector (reusable preflight)

The original `selfhost-check` verifies a live SDK feature read and submits a
smoke event. The **OSS Inspector** adds a developer-facing tool: it reads the
*actual effective default configuration* from self-hosted Flagsmith, validates
its schema, runs bounded paired local comparisons with alternative search
implementations, applies the same simple Airlock checks, and produces a
sanitized report. No management token, admin writes, or event tracking.

### In the browser (one-button workflow)

Start TUNELOCK with `python3 run.py serve`, open `http://localhost:8765`,
and scroll to **Self-hosted Flagsmith Inspector**. Paste the **local** SDK
environment key (not your Cloud key) into the password field, then click
**Verify & compare**. The key is sent only to the localhost TUNELOCK process
and is cleared from the form immediately. It is not saved or returned in the
report. The server connects only to `http://localhost:8000/api/v1/`.

Results show the remote active configuration, its SHA-256 fingerprint, accuracy
and measured p95 for the active config and any *different* local challenger
configs. Use **Download sanitized JSON evidence** for your Track 3 demo.

### In the terminal

```bash
# Your self-hosted Flagsmith must already be running on http://localhost:8000
python3 run.py selfhost-audit --queries 90
# Paste the LOCAL SDK environment key when asked (input is hidden).
```

Or set `FLAGSMITH_SELFHOST_SDK_KEY` in the current shell; don't commit it.
The report is written to `.tunelock/selfhost-audit.json` (gitignored).

**Meaning and boundaries:** This uses *real, read-only Flagsmith SDK data* for
the active flag and *real local search executions* for the comparison. It does
**not** pull configured multivariate weights, test segment/identity overrides,
run an experiment on your self-hosted instance, or establish statistical
significance. The command never uses the saved Cloud SDK credentials.

The inspector is a reusable example of a sidecar workflow for validating
configuration contracts around a self-hosted feature flag. To adapt it to
another application, replace the `SearchConfig` validation and the `evaluate`
workload with your application's own bounded contract and tests.

## 6. NEW: Lab Capsule for reproducible onboarding

Flagsmith's upstream Compose starts the infrastructure, but a new developer
would still have to rediscover the exact feature schema, variant values, metric
events, and reproducible benchmark. **Lab Capsule** packages those into a
versioned recipe and exposes read-only readiness status inside the dashboard.

### Simplest path for a fresh contributor

1. Run `python3 run.py lab-doctor`: this checks Docker, the running engine,
   Compose v2 and the local Flagsmith health endpoint, without changing anything.
2. Run `python3 run.py lab-up`: this reuses a healthy instance or starts the
   official upstream Compose in `~/flagsmith-local`; it refuses to stop
   processes already using local ports 8000/8001. It doesn't delete volumes.
3. Open http://localhost:8000 and create your local admin account, organisation
   and project, or reuse the project already set up.
4. Run `python3 run.py lab-recipe` to review the **same** search configuration
   and metric/guardrail recipe shipped with the source.
5. Preview provisioning with
   `python3 run.py lab-seed --project TUNELOCK-local`. Nothing changes.
6. If your project does not already have the feature and you want to create it,
   use `python3 run.py lab-seed --project TUNELOCK-local --apply --phrase "SEED LOCAL LAB"`.
   It prompts privately for a **local** organisation management API key, uses
   the official Flagsmith CLI v2, and refuses to modify any existing feature.
   Use `--organisation YOUR_LOCAL_ORG` if needed to resolve the project name.
7. In local Flagsmith, enable the **Flagsmith database** warehouse, create the
   metrics from `recipes/search-lab.json`, and configure the experiment split.
   These last steps remain manual because the CLI tool does not promise a
   complete supported experiment/metric provisioning workflow.
8. Open TUNELOCK's dashboard, click **Check local setup**, then in the
   **Self-hosted Flagsmith Inspector** supply the local SDK key and click
   **Verify & compare**. Save its sanitized evidence report. The Inspector also compares the active
config against the versioned recipe to highlight differences; differences
may be deliberate and are not automatically treated as unsafe.

The new commands work only with `http://localhost:8000`; none of them may
write to Cloud. `lab-doctor`, `lab-recipe`, and the Inspector never change flags.
`lab-up` changes Docker state locally but is safe to rerun. `lab-seed` can
create new local flags only with the exact approval phrase and a local
management token. That token is neither printed nor persisted. A failed
provisioning step is reported clearly, not silently retried.

The recipe and audit establish reproducibility, not statistical significance.
Native experiment statistics still come from Flagsmith's warehouse.

## 7. FlagForge — create reviewed flags from discovered variables

After starting the local server and installing the official CLI v2, run
`python3 run.py serve`. In the ZeroGuess scanner, click **Scan**, check
the variables you want, click **Review selected flags**, and confirm the
project/name/default mapping. Enter a *local organisation management API key*,
check the approval box, then click **Add selected flags**. Repeated creation
with the same default is a no-op; an existing conflicting default is rejected.

FlagForge is explicitly bound to `http://localhost:8000` and has no Cloud
management path. No keys are stored, no application code is edited, and
creating a flag does **not** automatically change runtime behaviour. SDK
wiring and experiment creation remain a reviewable follow-up.
