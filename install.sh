#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
if [[ ! -x .venv/bin/python ]]; then
  if python3 -c 'import sys; sys.exit(sys.version_info[:2] not in [(3,11),(3,12),(3,13)])'; then
    python3 -m venv .venv
  else
    python3 -m venv .bootstrap
    .bootstrap/bin/python -m pip install uv
    .bootstrap/bin/uv venv --python 3.12 --seed .venv
  fi
fi
.venv/bin/python -m pip install -r requirements-ml.txt
.venv/bin/python -m pip check
.venv/bin/python -c 'import app.main, catboost, lightgbm, xgboost, sklearn'
echo 'Установка завершена. Выполните bash start.sh'
