#!/usr/bin/env bash
# Safety-only helper: checks repo contents and points to next steps. No uploads.
set -euo pipefail
cd "$(dirname "$0")/.."
echo 'TUNELOCK pre-publish check'
python3 -m pytest -q
if [ -f .tunelock/flagsmith-connection.json ]; then
  echo 'Private SDK credentials exist locally; they are gitignored.'
fi
if command -v git >/dev/null 2>&1 && [ -d .git ]; then
  if git ls-files | grep -E '^(.env$|.tunelock/|flagsmith.json$|.*\.sqlite3$)' ; then
    echo 'ERROR: sensitive local config is tracked by git.' >&2
    exit 1
  fi
  echo 'Git tracked-file hygiene check passed.'
else
  echo 'Not yet a git repo. Create a new PUBLIC empty GitHub repo, then git init/add/commit/push.'
fi
echo 'Verify real Flagsmith results, model token count, self-host evidence, video URL separately.'
