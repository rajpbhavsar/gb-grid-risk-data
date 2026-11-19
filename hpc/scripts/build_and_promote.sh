#!/bin/bash
# Stage raw snapshots to node-local $TMPDIR, build + validate there, and copy
# outputs to persistent storage only when validation passes. Never overwrites
# an existing promoted build. Expects START, END, LABEL and the common.sh env.
set -euo pipefail
: "${START:?}" "${END:?}" "${LABEL:?}" "${TMPDIR:?TMPDIR must be the node-local job directory}"
DEST="$GBGRID_PROCESSED_DIR/$LABEL"
if [[ -e "$DEST" ]]; then
    echo "ERROR: $DEST already exists; choose a new LABEL (promoted builds are immutable)" >&2
    exit 4
fi

WORK="$TMPDIR/gbgrid-$LABEL"
mkdir -p "$WORK"
rsync -a --exclude '.tmp-*' "$GBGRID_RAW_DIR/" "$WORK/raw/"   # local reads, not RDS
du -sh "$WORK/raw"

set +e
# DATASETS (default all) and FULL_RANGE (e.g. boundary_limits) are optional, space-separated
# shellcheck disable=SC2086
gbgrid build ${DATASETS:-all} --start "$START" --end "$END" --raw-dir "$WORK/raw" --out-dir "$WORK/out" \
    ${FULL_RANGE:+--full-range $FULL_RANGE} ${BUILD_ARGS:-}
status=$?
set -e

mkdir -p "$GBGRID_LOG_DIR/validation"
cp "$WORK/out/validation_report.md" "$GBGRID_LOG_DIR/validation/${LABEL}-$(date -u +%Y%m%dT%H%M%SZ).md" || true
if [[ $status -ne 0 ]]; then
    echo "VALIDATION FAILED (exit $status): outputs NOT promoted. See $GBGRID_LOG_DIR/validation/" >&2
    exit "$status"
fi

gbgrid verify "$WORK/out/manifest.json"
# The manifest records raw snapshots relative to the raw root, so lineage still
# points at $GBGRID_RAW_DIR after promotion.
mkdir -p "$GBGRID_PROCESSED_DIR"
rsync -a "$WORK/out/" "$DEST.tmp/"
mv "$DEST.tmp" "$DEST"
gbgrid verify "$DEST/manifest.json"
du -sh "$DEST"
echo "Promoted validated build to $DEST"
