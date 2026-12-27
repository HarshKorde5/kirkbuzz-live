#!/usr/bin/env bash
# Explicit opt-in. Users can run the equivalent commands manually instead.
set -euo pipefail
cd "$(dirname "$0")"
if [ "${1:-}" != '--public' ]; then
  echo 'Run bash share-repo.sh --public to publish this source to your GitHub profile.'
  exit 1
fi
if ! command -v gh >/dev/null; then echo 'Install GitHub CLI with sudo apt install gh git'; exit 1; fi
gh auth status >/dev/null 2>&1 || gh auth login --hostname github.com --git-protocol https --web
owner=$(gh api user --jq .login)
repo="$owner/krikbuzz-live"
if [ ! -d .git ]; then git init -b main; fi
if [ "$(git branch --show-current)" != main ]; then echo 'Use a clean folder on main.'; exit 1; fi
if git remote get-url origin >/dev/null 2>&1; then
  case "$(git remote get-url origin)" in
    "https://github.com/$repo"|"https://github.com/$repo.git"|"git@github.com:$repo.git") ;;
    *) echo 'Unexpected origin. Check git remote -v.'; exit 1 ;;
  esac
fi
if ! git config user.name >/dev/null; then git config user.name "$owner"; fi
if ! git config user.email >/dev/null; then git config user.email "$(gh api user --jq .id)+$owner@users.noreply.github.com"; fi
git add .gitignore .env.example README.md ARCHITECTURE.md app.py game.py ai.py probe.py test_app.py requirements.txt run.sh tunnel.sh share-repo.sh static/{app.js,index.html,style.css,manifest.webmanifest,sw.js,field.svg,mark.svg}
git diff --cached --quiet || git commit -m 'Build live cricket centre with ordered replay, predictions and offline scorecard'
if ! gh repo view "$repo" >/dev/null 2>&1; then gh repo create "$repo" --public; fi
git remote get-url origin >/dev/null 2>&1 || git remote add origin "https://github.com/$repo.git"
git -c 'credential.https://github.com.helper=' -c 'credential.https://github.com.helper=!gh auth git-credential' push -u origin main
gh repo view "$repo" --json url,visibility
