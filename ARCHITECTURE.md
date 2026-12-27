# Architecture

One FastAPI process serves a responsive browser client and the API. SQLite WAL stores the match on disk. Uvicorn must use one worker. Every mutation runs on the same event loop and no write transaction spans an await. Password hashing uses a bounded thread pool. The Ollama worker performs asynchronous HTTP outside transactions.

```mermaid
flowchart TD
  Browser -->|REST| API
  Browser <-->|WebSocket| Hub
  Timer --> Delivery
  API -->|Admin step| Delivery
  Delivery -->|Atomic write| SQLite
  Delivery -->|After commit| Hub
  API --> SQLite
  API -->|Approved chat| Hub
  SQLite -->|Pending lines| Worker
  Worker --> Ollama
  Worker -->|Verified line| SQLite
  Worker -->|Patch by seq| Hub
  API -->|Intent and moderation| Ollama
```

## Contract

The sole match id is `demo`. Public routes include health, matches, balls, chat history, leaderboard and read-only WS. Supply `Authorization: Bearer <token>` on protected actions.

| Route | Input or output |
|---|---|
| GET /api/health | {"status":"ok"} |
| POST /api/auth/signup | email, password, name → token and user |
| POST /api/auth/login | email, password → token and user |
| GET /api/matches | matches array with score, recent balls, lastSeq and nextPrediction |
| GET /api/matches/:id/balls?since=0 | balls array, exclusive cursor, ascending, complete through request boundary |
| WS /ws?matchId=demo&since=0 | JSON ball frames with type and seq. Other types are chat, leaderboard and commentary. |
| POST /api/matches/:id/predictions | innings, over and bucket from 0-5, 6-10 or 11+. Copy the target from nextPrediction. |
| GET /api/matches/:id/leaderboard | leaderboard, ranked by sum of points, exact picks, then user ID |
| POST /api/matches/:id/chat | text → message. 422 abuse, 429 throttled, 503 configured moderator unavailable |
| POST /api/matches/:id/ask | question → answer |
| POST /api/matches/:id/simulate | No body needed. 401 anonymous, 403 fan, one ball for admin |

## Data and scoring

- users holds unique normalized emails, salts, scrypt hashes and roles. sessions stores token digests, expiry and user links.
- match_state has one current snapshot. balls has an integer primary key seq, cycle, batter, bat runs, immutable event data, line, source and retry time. The score and ball commit together. Mutable commentary never changes delivery identity.
- picks is unique per user, game cycle, innings and over. chat stores only accepted messages. These tables are scoped to the only supported match. Unknown ids fail. Multiple matches would require match_id in keys and separate channels.
- Every 2.5 seconds the timer chooses one outcome. A wide or no-ball adds a single extra. Neither consumes a legal ball. The simplified wicket is a legal dismissal of the striker. Overs use quotient and remainder of legal balls divided by six. Run rate uses six times runs divided by legal balls.
- Matches have two five-over innings. A chase ends as soon as the target is reached. The next cycle resets scores while seq continues. Predict the immediate next unstarted over. Its first delivery locks it, including an extra. The API uses one-based innings and over numbers. The browser sends optional X-Cycle to guard stale requests.
- A completed over, including a terminal partial over, awards 10 for the correct bucket, 3 for either adjacent bucket and 0 otherwise. Only pending rows are updated. Unplayed targets are void. The top 100 aggregate across cycles. Rolling chat limits count attempts before moderation and reset on restart.

## Recovery and grounding

A fresh browser uses the snapshot and lastSeq from one read. A returning browser reconnects with its last applied seq. After acceptance, the hub registers a bounded queue and captures high-water H without yielding. It sends stored rows in (since,H] before draining the queue of post-H events. A delivery committed during a socket write waits in that queue. For example, after 100, history through 104 goes first, followed by queued 105. A full queue triggers disconnect and replay. The browser ignores duplicate seq values, closes on a gap and reconnects. It refreshes recent side data separately. Chat and commentary never advance the ball cursor.

Ask supports top scorer, score, run rate, wickets, target, last ball and last completed over. The model classifies intent. Fixed server logic retrieves current game facts, groups tied scorers by batter and excludes extras. Unsupported questions get a refusal. Classification can misunderstand a question, so test phrasing with the deployed model. Commentary is constrained to event-specific candidate sentences. A slow model can create a backlog, visible as rules rows. The feed proceeds independently.

## Scaling trade-offs

The most likely early limits at 100,000 viewers are outbound bandwidth, per-socket buffers and event-loop fan-out. A hypothetical 500-byte frame needs 50 MB per ball and about 400 Mbit/s to send within a second before overhead. The actual serialized event may be larger. SQLite and one process keep setup simple but do not provide high availability. Move to a single authoritative writer on PostgreSQL, multiple WebSocket gateways with Redis notifications, a shared rate limiter, bounded replay and independent AI workers. Recover missed notifications from persistent delivery sequences. Public load, provider throughput and failure recovery require measurements before making a capacity claim.
