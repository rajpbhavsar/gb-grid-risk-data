#!/bin/bash
# Create the Python virtual environment (login node; ~1-3 minutes, ~250 MB in $HOME).
#   bash hpc/setup/02_create_env.sh
set -euo pipefail
# shellcheck source=/dev/null
source "${GBGRID_ENV_FILE:-$HOME/.config/gbgrid/env.sh}"
set +u
module load tools/prod >/dev/null 2>&1 || true
module load "$GBGRID_PYTHON_MODULE"
set -u
python3 --version
python3 -m venv "$GBGRID_VENV"
# shellcheck source=/dev/null
source "$GBGRID_VENV/bin/activate"
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -e "$GBGRID_REPO[dev]"
python -c "import gbgrid, pyarrow, pandas; print('gbgrid', gbgrid.__version__, 'pyarrow', pyarrow.__version__, 'pandas', pandas.__version__)"
gbgrid paths
echo "Environment ready. Run the offline tests as a job: qsub hpc/jobs/05_tests.pbs"
