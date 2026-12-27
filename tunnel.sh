#!/usr/bin/env bash
# This script intentionally publishes ONLY the running Krikbuzz HTTP app.
set -euo pipefail
cd "$(dirname "$0")"
if [ -f .env ]; then source .env; fi
url="http://127.0.0.1:${PORT:-8000}"
curl -fsS "$url/api/health" | grep -q '"ok"' || { echo 'Start bash run.sh first.'; exit 1; }
curl -fsS "$url/api/matches" | grep -q 'Mumbai vs Bengaluru' || { echo 'Wrong local app. Stopping.'; exit 1; }
if command -v cloudflared >/dev/null; then
  program=$(command -v cloudflared)
else
  case "$(uname -m)" in
    x86_64) arch=amd64 ;;
    aarch64) arch=arm64 ;;
    *) echo 'Install cloudflared for your architecture first.'; exit 1 ;;
  esac
  cache="${XDG_CACHE_HOME:-$HOME/.cache}/krikbuzz"
  mkdir -p "$cache"
  program="$cache/cloudflared"
  if [ ! -x "$program" ]; then
    echo 'Downloading cloudflared from the official Cloudflare GitHub release…'
    curl -fsSL --retry 2 "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-$arch" -o "$program.part"
    chmod 700 "$program.part"
    mv "$program.part" "$program"
  fi
fi
echo 'Copy the https://…trycloudflare.com URL below. Leave this terminal open.'
exec "$program" tunnel --url "$url"
