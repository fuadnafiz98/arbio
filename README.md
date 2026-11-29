# Arbio guest operations

The FastAPI backend in `backend/` handles guest messages, cases, tickets, and operational decisions. The browser app lives in `arbio-ui/`, with the Vite app under `apps/web/` and shared components under `packages/ui/`. See the [engine architecture](backend/docs/architecture.md) and the [browser API merge](MERGE_PLAN.md).

## Run locally

Start the API, PostgreSQL and ClickHouse from the workspace root.

```sh
docker compose up --build --wait
curl --fail http://localhost:4000/health
make -C backend sim-load
```

Start the browser app in another terminal. The workspace pins Bun 1.4.3 and declares Node.js 20.19 or newer.

```sh
cd arbio-ui
bun install --frozen-lockfile
bun run dev
```

Open `http://localhost:5173`. Vite proxies API requests, server-sent events, and WebSockets to `http://127.0.0.1:4000`. The demo pack is in `backend/data/pack/`.

Run `bun run typecheck` to check the frontend or `bun run build` to generate the production bundle under `arbio-ui/apps/web/dist/`. For a custom API origin, set `VITE_API_BASE_URL` in `arbio-ui/apps/web/.env.local` and serve the API through a proxy configured for the browser origin.

The browser hydrates from `GET /api/v1/bootstrap` and receives updates from `GET /api/v1/stream`. Voice notes use `POST /api/v1/conversations/{reservationId}/voice-notes`. Live calls use `/api/v1/voice/live/{sessionId}?role=guest|operator`. Microphone and camera capture require localhost or HTTPS.

On startup the backend runs the Alembic migrations. If `backend/.env` points to hosted PostgreSQL, those migrations run against that database. See [.env.example](.env.example) for every setting.

### Replay the demo day

The clock is simulated (`SIM_MODE=true`). Load the data pack, which also runs the startup sweep, then move the clock forward. Every pack event due by then is released, and the engine reacts as it would live.

```sh
make -C backend sim-advance
make -C backend sim-advance SIM_ADVANCE='{"to":"2026-11-28T16:20:00+01:00"}'
```

- `POST /sim/load` takes `{"branch": {"S02": "job_declined"}}` to replay the night lockout instead of the prevented one.
- `GET /api/v1/sim/personas` lists demo identities for scripts.
- `GET /api/v1/stream` is the browser event stream. Scripts can use `GET /api/v1/engine/stream` with `X-Dev-Actor`.
- The full API is at `/docs`.

`AUTH_MODE=dev` means anyone can be anyone. Use it only with this invented pack.

## What is built

The engine:

- **Event queue and worker.** Each event is routed: the sender is identified (including the 21 pack events without refs), the message is split into needs, and the needs are attached to a case, a need and a fault. Then the harness takes a turn: leases, per-step commits, a budget, and idempotent tool calls.
- **Gate.** Every changing tool call goes through it: hard rules, fact status, then the permission port's answer (`allow`, `notify` with undo, `ask` as a decision ticket that resumes the waiting call, `deny`).
- **Tools.** The closed list of 42 tools, with the vendor directory and ranking, holds and a coordinator, stay moves and cancellations, and payouts on mock adapters.
- **Replies.** Guest replies go through a brief, a draft, code checks and a critic. Credentials are scrubbed from every text and kept encrypted as handles.
- **Supporting pieces.** Facts with statuses, scoped retrieval, playbooks as validated JSON with a propose-and-approve loop, the scheduler's checks plus agent tasks (including a pre-arrival weather check that can warm a flat through its thermostat), takeover with a live assist panel, feedback effects, and the five ClickHouse log tables behind `/metrics/summary`.

What is real and what is a stand-in:

| | State |
|---|---|
| Gemini | Every model call goes through the router. With no key, the deterministic offline policy answers instead (see MODELS.md). The model path is tested with a scripted provider response. |
| Auth, permission, notification | Local stubs behind ports (plan section 25.6). HTTP clients for the real services exist and are selected by setting the `*_BASE_URL` variables. |
| Booking, payments, locks | Mock adapters over the pack tables. Each change writes `reservation_changes`, `payouts` or `access_codes`. |
| Tavily | Real API when `TAVILY_API_KEY` is set. Without it, the look-up returns nothing and says so. |
| Browser voice | Set `GEMINI_API_KEY` to enable warm call transcription with `GEMINI_LIVE_TRANSCRIBE_MODEL` and streamed replies with `GEMINI_LIVE_TTS_MODEL`. `GEMINI_TRANSCRIBE_MODEL` and `GEMINI_TTS_MODEL` configure recorded audio and voice notes. Typed turns and human audio relay work without a model. |
| Gradium | The voice socket (`/api/v1/voice/ws`) runs in text mode without `GRADIUM_API_KEY`. The realtime audio framing follows Gradium's guide and has not been tested against their service. |
| Vendors | The world simulation in `app/replay/world.py` plays the vendors during a replay: it accepts offers, does the work and reports proof. |

## Backend development

The browser uses the engine for guest and staff conversations, read flags, Copilot, consent, calls, and mock lock requests. Owner approvals and vendor repairs use the property and vendor endpoints. An approved quote can resume the waiting job, and submitted proof can trigger a guest update or a draft for the operator. Some case-board actions, including priority and team reassignment, still edit the browser store. See [the repair flow](backend/docs/architecture.md#11-owner-approved-repair).

Run these from `backend/` with Python 3.13 or newer and `uv` installed.

| Command | Action |
| --- | --- |
| `make sync` | Install the dependencies. |
| `make migrate` | Apply Alembic migrations to the configured PostgreSQL database. |
| `make seed` | Migrate and seed PostgreSQL with the data pack and operational seed records (`backend/data/seed.json`). |
| `make dev` | Apply migrations to the configured PostgreSQL database and run FastAPI with reload on port 4000. |
| `make test` | Run the test suite. It needs PostgreSQL, see below. |
| `make lint` | Run `ruff check` and `ruff format --check`. |

Set `DATABASE_URL` or the `PG*` variables in `backend/.env` to point at a development database. Set `SIM_MODE=true` to use the replay commands. ClickHouse is optional for native development and is enabled when `CLICKHOUSE_URL` is configured.

The tests create and migrate their own database, named by `TEST_DATABASE_URL`. The default is `postgresql://arbio:arbio_local@127.0.0.1:55432/arbio_test`. To start a PostgreSQL container for local development and tests:

```sh
docker run -d --name arbio-pg -e POSTGRES_USER=arbio -e POSTGRES_PASSWORD=arbio_local -e POSTGRES_DB=arbio -p 127.0.0.1:55432:5432 postgres:17
```

The replay tests run the demo situations end to end:

- `test_replay_s04.py`: the first milestone.
- `test_replay_s02.py`: both branches.
- `test_replay_s08_s12.py`
- `test_replay_s05.py`
- `test_replay_s06.py`: one joint decision for two families.

A full run takes about 10 minutes.

`test_live_integrations.py` calls the real Gemini, Tavily and Gradium services. Each test runs only when its key is set (`GEMINI_API_KEY` with `LLM_TIER1_MODEL`, `TAVILY_API_KEY`, `GRADIUM_API_KEY`) and is skipped otherwise.

## Langfuse tracing

Set `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_BASE_URL` in `backend/.env` to send traces. Set `LANGFUSE_TRACING_ENABLED=false` to turn them off.
