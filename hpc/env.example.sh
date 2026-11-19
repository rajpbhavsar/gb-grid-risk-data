# GB Grid Risk Data: per-user configuration for Imperial CX3.
# Copy to ~/.config/gbgrid/env.sh on CX3 (never commit the copy) and edit.
#
#   mkdir -p ~/.config/gbgrid && cp hpc/env.example.sh ~/.config/gbgrid/env.sh
#
# Retained data must live on persistent RDS storage, never in $EPHEMERAL
# (deleted after 30 days) or $TMPDIR (deleted when the job ends).
# If your group has an RDS project, prefer it, e.g.:
#   export GBGRID_DATA_ROOT=/rds/general/project/<PROJECT_NAME>/live/gbgrid-data
# Otherwise use your RDS home directory (930 GB quota at the time of writing):
export GBGRID_DATA_ROOT="$HOME/gbgrid-data"

export GBGRID_RAW_DIR="$GBGRID_DATA_ROOT/raw"
export GBGRID_PROCESSED_DIR="$GBGRID_DATA_ROOT/processed"
export GBGRID_RELEASE_DIR="$GBGRID_DATA_ROOT/releases"
export GBGRID_LOG_DIR="$GBGRID_DATA_ROOT/logs"

# Code checkout and Python environment (small; home directory is fine).
export GBGRID_REPO="$HOME/gb-grid-risk-data"
export GBGRID_VENV="$HOME/venvs/gbgrid"

# Python module: confirm with `module load tools/prod && module spider Python`.
export GBGRID_PYTHON_MODULE="Python/3.12.3-GCCcore-13.3.0"
