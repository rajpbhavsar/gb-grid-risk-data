#!/bin/bash
# Sourced by every PBS job: loads user config, Python, venv and provenance.
set -euo pipefail

ENV_FILE="${GBGRID_ENV_FILE:-$HOME/.config/gbgrid/env.sh}"
if [[ ! -f "$ENV_FILE" ]]; then
    echo "ERROR: $ENV_FILE not found. Copy hpc/env.example.sh there first." >&2
    exit 3
fi
# shellcheck source=/dev/null
source "$ENV_FILE"
: "${GBGRID_DATA_ROOT:?set in env.sh}" "${GBGRID_REPO:?set in env.sh}" "${GBGRID_VENV:?set in env.sh}"

case "$GBGRID_DATA_ROOT" in
    "${EPHEMERAL:-/nonexistent}"*|"${TMPDIR:-/nonexistent}"*)
        echo "ERROR: GBGRID_DATA_ROOT must be persistent storage, not EPHEMERAL/TMPDIR" >&2; exit 3;;
esac

set +u  # environment-module scripts reference unset variables
module load tools/prod >/dev/null 2>&1 || true
module load "${GBGRID_PYTHON_MODULE}"
# shellcheck source=/dev/null
source "$GBGRID_VENV/bin/activate"
set -u

cd "$GBGRID_REPO"
export GBGRID_GIT_COMMIT
# exact code revision; "-dirty" marks uncommitted changes to tracked files
GBGRID_GIT_COMMIT="$(git rev-parse HEAD 2>/dev/null || echo unknown)"
if [[ "$GBGRID_GIT_COMMIT" != unknown && -n "$(git status --porcelain --untracked-files=no 2>/dev/null)" ]]; then
    GBGRID_GIT_COMMIT="${GBGRID_GIT_COMMIT}-dirty"
fi
JOB_TAG="${PBS_JOBNAME:-manual}-${PBS_JOBID:-$$}"
mkdir -p "$GBGRID_LOG_DIR" "$GBGRID_RAW_DIR" "$GBGRID_PROCESSED_DIR"
export GBGRID_LOG_FILE="$GBGRID_LOG_DIR/${JOB_TAG}.jsonl"

write_provenance() {  # $1 = status
    python - "$1" <<'PY'
import json, os, platform, sys, datetime
rec = {"job": os.environ.get("PBS_JOBID"), "name": os.environ.get("PBS_JOBNAME"),
       "host": platform.node(), "status": sys.argv[1],
       "time_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
       "git_commit": os.environ.get("GBGRID_GIT_COMMIT"), "python": platform.python_version(),
       "data_root": os.environ.get("GBGRID_DATA_ROOT")}
with open(os.path.join(os.environ["GBGRID_LOG_DIR"], "jobs.jsonl"), "a") as f:
    f.write(json.dumps(rec) + "\n")
PY
}
trap 'write_provenance "exit=$?"' EXIT
echo "job=${JOB_TAG} host=$(hostname) commit=${GBGRID_GIT_COMMIT} data_root=${GBGRID_DATA_ROOT}"
