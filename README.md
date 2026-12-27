# Krikbuzz Live

A five-over match centre with an always-running simulator while the server is up. Mumbai and Bengaluru use fictional rosters. Guests can follow the match without an account. Fans can sign up to predict, chat and ask questions.

## Run on Ubuntu

Use Python 3.11 or newer with venv and SQLite support. Run from the source folder.

```bash
sudo apt update
sudo apt install -y python3-venv curl
bash run.sh
```

Visit [the local match](http://127.0.0.1:8000/). The script creates an isolated environment, installs dependencies and runs **one** Uvicorn worker. There is no frontend build. SQLite creates krikbuzz.db in the project directory. Keep the process running. Reopening it with the same database resumes the sequence. No ball is produced while the process is stopped.

### Optional local LLM

With [Ollama](https://ollama.com/) installed and its local service running, execute the following before launching the web server.

```bash
ollama pull gemma3:1b
OLLAMA_MODEL=gemma3:1b bash run.sh
```

Use an already installed model from `ollama list` instead if appropriate. The launch script auto-detects a short list of installed models when OLLAMA_MODEL is unset. See .env.example for optional settings. A local .env is sourced as shell input, so use only settings you wrote and trust. An explicitly empty OLLAMA_MODEL forces rules mode. Leave Ollama on localhost. Never expose its port.

With a model active, the asynchronous worker obtains one schema-constrained line per ball from a small list of valid wordings. Until then the UI uses an immediate factual line. The /balls response exposes source "ai" or "rules". Older rules-only rows get processed first. Inspect the last few rows and monitor whether the model keeps up. A configured but unreachable model makes chat return 503. Without a configured model, the app runs in visibly marked rules mode with a local abuse filter, fixed commentary and pattern-based Ask. **Rules mode does not satisfy the LLM requirement.**

### Test login and roles

- No shared password is shipped. Choose Sign in → Create a free account. Use a unique synthetic address such as fan42@example.test and a fresh throwaway password of eight or more characters. Sign out and sign back in to verify login.
- The browser keeps bearer tokens in memory and signs out on reload. Tokens expire after 24 hours. Names and approved chat messages are public. Never enter private details.
- Signup always creates a fan. For local admin testing, register your own account first, then run the following on the machine hosting the default DB. Only promote an account you control.

```bash
.venv/bin/python - <<'PY'
import sqlite3
with sqlite3.connect("krikbuzz.db") as db:
    print("Updated", db.execute("UPDATE users SET role='admin' WHERE email=?", ("replace-with-your-own-email@example.test",)).rowcount)
PY
```

Replace the example address in the command with the actual registered lowercase address. The next request reads the role from the database. Admin POST simulate advances exactly one delivery.

## Quick demo link

Start the server first. From another terminal in the same folder run `bash tunnel.sh`. It verifies the running app and uses cloudflared, downloading the official Linux binary to the user cache if missing. This explicitly exposes the local app to the public. Use the printed HTTPS link in a private window, try signup and watch several deliveries. A [Cloudflare Quick Tunnel](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) is temporary, intended for demos and has no uptime guarantee. Both terminals, power and network must stay active. Restarting the tunnel can change its address. Do not use this for sensitive information.

On a long-running Linux host with persistent storage, install requirements and run `.venv/bin/python -m uvicorn app:app --host 0.0.0.0 --port 8000 --workers 1` behind HTTPS with WebSocket upgrades, original Host and persistent DB_PATH. Set OLLAMA_MODEL only if the host can reach its own local Ollama. A host that sleeps cannot provide continuous simulation.

## Checks

```bash
.venv/bin/python -m unittest -v
.venv/bin/python probe.py http://127.0.0.1:8000
# Replace with the actual URL of your own running demo
.venv/bin/python probe.py https://YOUR-DEMO.trycloudflare.com 50 30
```

The test suite uses an in-memory database. The probe uses a real server, reads a recent cursor, opens 50 WebSockets, compares 30 new deliveries per socket against REST, estimates time offset, reports maximum latency and reconnects to verify replay plus the next live delivery. Allow about 80 seconds. The clock estimate is approximate. A local result cannot establish hosted latency.

## Scope

| Area | Status |
|---|---|
| M1 | Fan signup and login, scrypt hashes, expiring bearer sessions, server-only roles |
| M2 | Persistent sequenced deliveries, legal balls, extras, strike rotation, run rate and innings transitions |
| M3 | Single-process real-time fan-out, ordered replay and reconnect. Public performance depends on deployment. |
| M4 | Next-over picks, first-delivery cutoff, unique picks, 10/3/0 settlement and live standings |
| M5 | Public chat history, live messages, per-user rolling 5/10 s limit, rules and optional model moderation |
| M6 | Constrained local commentary and intent classification when configured. Pattern fallback and database facts. Limited question set. |
| M7 | Responsive UI, native controls, status messages, retry and offline states |
| Bonus | Offline scorecard after an online visit. Cache stores the app shell and the last public score with recent deliveries. |
| Deferred | Multiple instances, AI innings summary, wicket push, voice and full cricket laws |

## AI usage log

- ChatGPT assisted with the design, Python backend, interface, tests and documentation in a single accelerated session. No five-day development history is claimed.
- At runtime ai.py can call Ollama's local generate endpoint. The model picks an outcome-compatible line, interprets a question or decides whether a message is allowed. It does not execute SQL or calculate scores.
- Local validation included a mock Ollama API to test the integration. No real model's accuracy, speed or moderation quality was certified. Verify these on the host.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the contract, data model, races and limitations.

### Local verification record

Two local 50-client runs received all 1,500 expected live frames each and verified reconnect plus the next live ball. The second run resumed the same database and measured 47.33 ms maximum local receipt delay, roughly ±2.18 ms clock uncertainty and a maximum delivery interval of 2,526 ms. The first run measured 53.85 ms maximum local delay. These runs used rules mode. A separate headless Chromium check exercised a 360 px viewport, signup, a prediction, chat, Ask, offline reload and reconnection. The real public URL and real LLM remain host-side checks.
