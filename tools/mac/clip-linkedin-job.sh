#!/bin/zsh
# Clip the LinkedIn job currently open in Google Chrome into Job Radar.
#
# Designed to be called from a terminal alias, macOS Shortcuts (with a global
# keyboard shortcut), or Raycast/Automator.
#
# Environment variables (all optional if run inside a job-radar checkout):
#   JOB_RADAR_REPOS        Comma-separated owner/repo list to search & update
#   JOB_RADAR_CREATE_REPO  Repo to create a new Issue in when no Issue matches
#   JOB_RADAR_GH_USER      gh CLI username to pull a token for (multi-account setups)
#   JOB_RADAR_BIN          Path to the `radar` executable (defaults to repo .venv)
set -euo pipefail

export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

SCRIPT_DIR="${0:A:h}"
REPO_ROOT="${SCRIPT_DIR:h:h}"
RADAR_BIN="${JOB_RADAR_BIN:-$REPO_ROOT/.venv/bin/radar}"

if [[ ! -x "$RADAR_BIN" ]]; then
  RADAR_BIN="$(command -v radar || true)"
fi
if [[ -z "$RADAR_BIN" || ! -x "$RADAR_BIN" ]]; then
  echo "Could not find radar executable. Set JOB_RADAR_BIN or create $REPO_ROOT/.venv." >&2
  exit 1
fi

if [[ -n "${JOB_RADAR_GH_USER:-}" && -z "${GH_TOKEN:-}" ]]; then
  export GH_TOKEN="$(gh auth token -u "$JOB_RADAR_GH_USER")"
fi

args=(linkedin-clip --notify)
if [[ -n "${JOB_RADAR_CREATE_REPO:-}" ]]; then
  args+=(--create-repo "$JOB_RADAR_CREATE_REPO")
fi
args+=("$@")

exec "$RADAR_BIN" "${args[@]}"
