# Tracks 2 + 4: a real agent and a real CLI run

The skill is at [`skills/tunelock/SKILL.md`](../skills/tunelock/SKILL.md). TUNELOCK additionally includes a **bounded tool-using agent**, not just a prompt or an offline rules engine. The agent uses an OpenAI-compatible model to choose among four allowlisted tools:

1. Read the actual `tunelock_search_policy` state with Flagsmith CLI v2.
2. Scan a Python file for numeric tuning constants.
3. Execute a **local, paired** 90-query benchmark (no warehouse writes).
4. Prepare an Airlock proposal with deterministic accuracy/latency/sample checks.

The agent cannot approve a proposal, change flags, execute arbitrary shell commands, or modify repository files. Human approval remains a separate action. Local SQLite evidence and exact provider-reported tokens are captured in `.tunelock/agent-runs/`.

## Step 1. Install the real Flagsmith CLI v2

Use the [official CLI instructions](https://docs.flagsmith.com/integrating-with-flagsmith/CLI) (not the legacy `npm @flagsmith/cli`):

```bash
curl -fsSL https://raw.githubusercontent.com/Flagsmith/flagsmith-cli/main/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
flagsmith --version
flagsmith init
flagsmith flag get tunelock_search_policy --json
```

Authenticate through your account and select the **TUNELOCK / Development** environment. If the read fails, use `flagsmith auth login`/`flagsmith init` to resolve configuration **before** attempting the skill. The SDK environment key can evaluate flags but does **not** grant management privileges.

## Step 2. Choose a model (no credentials committed)

OpenAI-compatible example (model name is only an example, not a claim that we tested it):

```bash
export OPENAI_API_KEY='YOUR_PROVIDER_KEY'
export OPENAI_BASE_URL='https://openrouter.ai/api/v1'  # omit for OpenAI
export OPENAI_MODEL='openai/gpt-4o-mini'                 # use a model supporting tool calling
python3 run.py skill-demo
```

You may use another OpenAI-compatible provider with tool-calling support. **Never include your API key or SDK environment key in a screenshot or submission.** This command makes read-only Flagsmith CLI calls, runs a local benchmark, and saves its tool/action log. It does not send experiment events, and does not mutate live flags.

If you prefer OpenCode, Claude Code or Codex, tell it: "Read `skills/tunelock/SKILL.md` and execute the full read-only TUNELOCK workflow, stopping at human approval. Use the real Flagsmith CLI and record the total token usage from your session." Report the actual agent/model and total usage from the execution you choose to submit.

## Step 3. Record proof honestly

Capture a terminal screenshot showing the agent's tool sequence, the CLI read, the pending approval, and the measured token count. TUNELOCK reports the **sum of usage fields returned by the model provider for all tool-calling turns**. If a provider omits usage, the value is `null` and is **not a valid token count**. This excludes any extra IDE/system usage outside the agent loop.

Example response shape (the numbers here are placeholders, **not** measured results):

```json
{
  "model": "<actual model>",
  "flagsmith_cli_read_succeeded": true,
  "benchmark_run_id": "<actual run id>",
  "proposal_id": "<actual proposal id>",
  "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
}
```

The **total token count** in the hackathon form must come from the user's *real run*, not these placeholders or from the `review` subcommand (which only counts one model critique).

## Step 4. Show the human approval gate

```bash
python3 run.py propose                   # if you do not already have a pending proposal
python3 run.py report
python3 run.py approve <id> --phrase "APPROVE <id>"
python3 run.py promote <id>             # preview only; no remote mutation
```

A real rollout is **not needed** to demonstrate a safe human-approval boundary. Never reweight the flag while an experiment is running. No production changes are authorized by this guide.
