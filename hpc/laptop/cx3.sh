#!/usr/bin/env bash
# Laptop-side helper for operating CX3 (Git Bash on Windows, or any OpenSSH >= 7.4 client).
#
# CX3 accepts password (+MFA) logins only. `connect` opens ONE shared SSH connection that you
# authenticate yourself; `run` and `push` then reuse it without further prompts. Nothing is
# stored: the connection ends when you stop `connect` (Ctrl-C) or run `disconnect`.
# Proxy mode (-O proxy) is used because Git-for-Windows OpenSSH cannot pass file descriptors
# over the control socket; it works on Linux and macOS too.
#
#   export GBGRID_SSH_TARGET=<college-username>@login.cx3.hpc.imperial.ac.uk
#   bash hpc/laptop/cx3.sh connect            # leave this terminal open
#   bash hpc/laptop/cx3.sh run 'qstat -u $USER'
#   bash hpc/laptop/cx3.sh run < script.sh    # script on stdin, login shell
#   bash hpc/laptop/cx3.sh push               # git push cx3 main (see docs/hpc_setup.md)
#   bash hpc/laptop/cx3.sh disconnect
set -euo pipefail
: "${GBGRID_SSH_TARGET:?export GBGRID_SSH_TARGET=<college-username>@login.cx3.hpc.imperial.ac.uk}"
CP="${GBGRID_SSH_CONTROL_PATH:-$HOME/.ssh/cm/%C}"
mkdir -p "$(dirname "$CP")"

case "${1:-}" in
    connect)
        if ssh -o ControlPath="$CP" -O check "$GBGRID_SSH_TARGET" 2>/dev/null; then
            echo "already connected"; exit 0
        fi
        echo "Enter your password/MFA when prompted. Keep this terminal open; Ctrl-C closes the connection."
        exec ssh -N -o ControlMaster=yes -o ControlPath="$CP" -o ServerAliveInterval=60 \
            -o ServerAliveCountMax=5 "$GBGRID_SSH_TARGET" ;;
    status)
        exec ssh -o ControlPath="$CP" -O check "$GBGRID_SSH_TARGET" ;;
    run)
        shift
        if [[ $# -eq 0 ]]; then set -- bash -l -s; fi
        exec ssh -O proxy -o ControlPath="$CP" -o BatchMode=yes -o LogLevel=ERROR "$GBGRID_SSH_TARGET" "$@" ;;
    push)
        export GIT_SSH_COMMAND="ssh -O proxy -o ControlPath=$CP -o BatchMode=yes -o LogLevel=ERROR"
        # with no branch argument, git uses remote.<name>.push (see docs/hpc_setup.md)
        if [[ -n "${3:-}" ]]; then exec git push "${2:-cx3}" "$3"; else exec git push "${2:-cx3}"; fi ;;
    disconnect)
        exec ssh -o ControlPath="$CP" -O exit "$GBGRID_SSH_TARGET" ;;
    *)
        echo "usage: $0 connect | status | run [command] | push [remote] [branch] | disconnect" >&2
        exit 2 ;;
esac
