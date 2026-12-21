#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
umask 077
if [[ ! -x .venv/bin/python ]]; then echo 'Сначала выполните bash install.sh'; exit 1; fi
exec .venv/bin/python -m app.operations "$@"
