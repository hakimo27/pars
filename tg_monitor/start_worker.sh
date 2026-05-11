#!/usr/bin/env bash
set -e
cd "$(dirname "$0")/backend"
source .venv/bin/activate
exec python -m arq worker.WorkerSettings
