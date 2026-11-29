# Arbio guest operations

An agent that handles guest messages for short-stay flats. It opens cases, files and follows tickets, picks vendors, and hands a case to a person when the rules say so.

- `backend/`: the FastAPI engine.
- `arbio-ui/`: the browser app, with the Vite app under `apps/web/` and shared components under `packages/ui/`.

How it works is in the [architecture](backend/docs/architecture.md) and the [data model](backend/docs/data-model.md).

## Main challenge: Arbio

Arbio is our main track. Guests write in when something is wrong in their flat. Today a person reads the thread, decides which tickets are needed, sends them to cleaning, maintenance or the local team, and then tracks them by hand. The brief offers three layers, and we built all three on one engine.

| Layer | What we built | Where to see it |
| --- | --- | --- |
| 1. Solve the guest problem without a person | The agent works a case through to the end, by chat or voice. It answers from our records, files the tickets, picks a vendor, asks the owner when a cost needs approval, and asks the guest for entry. A case closes only once there is proof, such as a photo or the guest confirming the fix. | `/guest/messages`, voice calls |
| 2. Help the person who takes over | When an operator takes over, the agent stops replying to the guest. Its unsent reply becomes a suggestion, and an assist panel updates with each new event, showing linked tickets, facts and warnings. The operator copilot can also draft a reply. | `/inbox`, `/cases` |
| 3. Manage everything behind the problem | Jobs, fact checks, approvals and hand-overs are all tickets on one board, each with a clear owner. A ticket can belong to a reservation, a flat or a building. A new need links to the open ticket for the same goal instead of creating a second one. When something changes, for example a revised estimate or a bed bug report, tickets update or go on hold by themselves, and every affected guest's case hears about it. | `/admin`, `/vendor/technician`, `/vendor/cleaner`, `/owner` |

The brief says the missing piece is knowing what to do next in a case. We wrote that knowledge as data the engine reads:

- **Playbooks** (`backend/app/playbooks/seed/`): one per situation, such as a guest who cannot get in, something broken, or a dirty flat. Each lists its steps, the tools allowed at each step, and things the agent must never do.
- **Rules and lanes:** when a rule matches, code acts and the model only writes the text. When none matches, the model chooses only from that step's tools. A case that fits no playbook goes to a lane where a person approves every change.
- **A gate:** each action is allowed, needs a person's approval, or is refused. Safety cases, such as gas, fire or someone hurt, send a fixed 112 message and hand the case to a person straight away.
- **An ontology** (`backend/config/ontology.seed.json`): facts about flats and buildings, with their sources. When two sources disagree, such as a listing that allows pets and a house manual that does not, the fact is marked disputed and is never acted on until a property manager certifies the answer. Every later guest then gets that answer.

The [architecture](backend/docs/architecture.md) explains each part in detail.

## Side challenges

We entered four sponsor challenges alongside the main Arbio challenge.

| Sponsor | Where it is used | Evidence |
| --- | --- | --- |
| Google DeepMind (Gemini) | Every model call in the live path: the agent turn, the operator copilot, ontology discovery, and guest voice calls. Models are listed below. | `backend/app/llm/`, `backend/app/voice/`, model ids in `backend/app/settings.py` |
| ClickHouse | Five log tables: `event_log`, `decision_log`, `llm_calls`, `task_runs_log` and `reply_log`. Every gate decision and ontology certification is written to `decision_log` with its case ID. `GET /api/v1/metrics/summary` reads lane share and reply edits from ClickHouse. | `backend/app/integrations/clickhouse.py`, `backend/app/api/metrics.py` |
| Tavily | The `look_up_outside` tool searches the web for things our records do not hold, for example a laundromat open on Sunday near the flat when the washing machine is broken. Results are stored as `claimed` facts with their URL, and the guest is told the source. They never become policy. | `backend/app/integrations/tavily.py`, `backend/tests/test_replay_s05.py` |
| Aikido | The repository was scanned with Aikido and the findings were fixed. Aikido also runs in CI as a release gate on every push and pull request to `main`. The build fails on any SAST, infrastructure-as-code or leaked-secret finding of high severity or above. | [Final Aikido report](docs/Aikido-report.png), `.github/workflows/aikido-security.yml` |

### Models

All model ids are environment variables, so they can be changed without code changes. API keys are read from the environment only and never committed.

| Setting | Default | Used for |
| --- | --- | --- |
| `LLM_TIER1_MODEL` | `gemini-4-hydrogen` | Questions the records answer, such as Wi-Fi details or check-in times |
| `LLM_TIER2_MODEL` | `gemini-4-neon` | Most agent turns, including danger cases where speed matters most |
| `LLM_TIER3_MODEL` | `gemini-4-carbon` | Cases flagged health, legal or money, and ontology discovery |
| `GEMINI_TRANSCRIBE_MODEL` | `gemini-4-hydrogen` | Transcribing guest voice notes and call audio |
| `GEMINI_LIVE_TRANSCRIBE_MODEL` | `gemini-3.5-transcribe-live` | Live transcription during guest voice calls |
| `GEMINI_TTS_MODEL`, `GEMINI_LIVE_TTS_MODEL` | `gemini-3.8-flash-lite-tts` | Spoken replies (voice `Kore`) |

Without `GEMINI_API_KEY`, a deterministic offline policy answers instead (see below).

## Run locally

You need Docker, Python 3.13 or newer with `uv`, and Bun 1.4.3 with Node.js 20.19 or newer.

Start the databases from the workspace root, then the backend:

```sh
docker compose up -d --wait
cp -n backend/.env.example backend/.env
make -C backend sync
make -C backend dev
```

`docker compose` starts PostgreSQL on `127.0.0.1:5432` and ClickHouse on `127.0.0.1:58123`. Set `PGPORT` or `CLICKHOUSE_PORT` in a root `.env` if those ports are taken, and change `backend/.env` to match. `make dev` applies the migrations and runs the backend on port 4000. If `backend/.env` points to a hosted PostgreSQL, the migrations run against that database.

Start the browser app in another terminal and open `http://localhost:5173`:

```sh
cd arbio-ui
bun install --frozen-lockfile
bun run dev
```

Without a `GEMINI_API_KEY`, a deterministic offline policy answers in place of the model, so everything runs with no keys. `AUTH_MODE=dev` means anyone can be anyone. Use it only with the invented demo pack in `backend/data/pack/`.

### Optional keys

To turn on the sponsor integrations, set these in `backend/.env` and restart `make dev`:

| Variable | Turns on |
| --- | --- |
| `GEMINI_API_KEY` | Gemini for agent turns, the copilot, ontology discovery and voice. Model ids are listed under [Models](#models). |
| `TAVILY_API_KEY` | Web search for `look_up_outside`. Without it, the tool reports that it cannot search. |
| `CLICKHOUSE_URL` | ClickHouse logs and metrics. It is already set in `backend/.env.example` for the compose container. Leave it empty to turn ClickHouse off. |

Never commit `backend/.env`.

## Replay the demo day

The clock is simulated (`SIM_MODE=true`). Load the data pack, then move the clock forward. Every pack event due by then is released, and the engine reacts as it would live.

```sh
make -C backend sim-load
make -C backend sim-advance
make -C backend sim-advance SIM_ADVANCE='{"to":"2026-11-28T16:20:00+01:00"}'
```

## Development

Run these from `backend/`.

| Command | Action |
| --- | --- |
| `make sync` | Install the dependencies |
| `make migrate` | Apply the migrations |
| `make seed` | Migrate, then seed the data pack and the operational seed records |
| `make dev` | Migrate, then run the backend with reload |
| `make test` | Run the test suite |
| `make lint` | Run `ruff check` and `ruff format --check` |

The tests create and migrate their own database, named by `TEST_DATABASE_URL`. Its default expects PostgreSQL on `127.0.0.1:55432`, so set it to match your database. A full run takes about 10 minutes. Tests that call Gemini or Tavily run only when their key is set.

In `arbio-ui/`, `bun run typecheck` checks the frontend and `bun run build` builds it.
