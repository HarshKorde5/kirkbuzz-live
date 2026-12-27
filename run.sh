#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv || { echo 'Install python3-venv and rerun this command.'; exit 1; }
fi
if ! .venv/bin/python -c 'import fastapi, httpx, uvicorn, websockets, pydantic' 2>/dev/null; then
  .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt
fi
if [ -f .env ]; then
  set -a
  source .env
  set +a
fi
if [ -z "${OLLAMA_MODEL+x}" ]; then
  OLLAMA_MODEL=$(.venv/bin/python - <<'PY'
import httpx
try:
    models = [m['name'] for m in httpx.get('http://127.0.0.1:11434/api/tags', timeout=2,trust_env=False).json()['models']]
    for name in ['gemma3:1b','qwen2.5:1.5b','llama3.2:1b','qwen2.5:3b','gemma3:4b']:
        if name in models:
            print(name)
            break
except Exception:
    pass
PY
)
fi
export OLLAMA_MODEL
echo "Commentary and moderation mode: ${OLLAMA_MODEL:-rules only (no model detected)}"
echo "Local address http://127.0.0.1:${PORT:-8000}"
exec .venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port "${PORT:-8000}" --workers 1 --ws-max-size 4096 --no-access-log
