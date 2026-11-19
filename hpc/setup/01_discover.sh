#!/bin/bash
# Read-only environment discovery. Safe on a CX3 login node: a few seconds,
# no installs, and only two tiny HTTPS requests. Paste the output back.
#   bash hpc/setup/01_discover.sh 2>&1 | tee ~/gbgrid_discovery.txt
echo "== host / time";       hostname; date -u
echo "== groups";            id -Gn
echo "== variables";         echo "HOME=$HOME"; echo "EPHEMERAL=${EPHEMERAL:-unset}"; echo "TMPDIR=${TMPDIR:-unset}"
echo "== storage";           df -h "$HOME" "${EPHEMERAL:-$HOME}" 2>/dev/null
(command -v quota >/dev/null && quota -s 2>/dev/null) || echo "(quota command unavailable)"
echo "== scheduler";         command -v qsub qstat qdel; qstat -Q 2>/dev/null | head -25
echo "== modules";           (module load tools/prod >/dev/null 2>&1; module avail Python 2>&1 | grep -Eo 'Python/3\.[0-9.]+-[A-Za-z0-9.-]+' | sort -u | tail -5)
(module avail miniforge 2>&1 | grep -i miniforge | head -3) || true
echo "== system python";     python3 --version 2>&1
echo "== git";               git --version
echo "== outbound HTTPS from this LOGIN node (tiny requests)"
curl -sS -o /dev/null --max-time 20 -w "elexon HTTP %{http_code} in %{time_total}s\n" \
  "https://data.elexon.co.uk/bmrs/api/v1/balancing/settlement/system-prices/2026-10-25?format=json" || echo "elexon: FAILED"
curl -sS -o /dev/null --max-time 20 -w "neso HTTP %{http_code} in %{time_total}s\n" \
  "https://api.neso.energy/api/3/action/datastore_search?resource_id=aa9d4303-b7ec-4881-be07-16bad8824ab6&limit=1" || echo "neso: FAILED"
env | grep -i '_proxy=' || echo "(no proxy variables set)"
