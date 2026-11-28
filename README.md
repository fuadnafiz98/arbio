# Arbio — Operations & Guest Experience Platform

Full-stack monorepo containing the **Arbio Frontend** (`arbio-ui/`) and the **Baton FastAPI Backend** (`arbio-backend/`).

```text
.
├── arbio-ui/            # Frontend monorepo (Bun + Turborepo + Vite 8 + React 19 + Tailwind CSS v4)
│   ├── apps/web/        # Main web application (Operator Inbox, Guest Portal, Teams, Admin, Live Calls)
│   └── packages/ui/     # Shared @workspace/ui component library (shadcn/ui + Base UI)
├── arbio-backend/       # FastAPI backend (Python 3.12–3.13 + uv + Gemini + Tavily + Postgres/ClickHouse)
│   ├── apps/api/        # FastAPI routes, SSE bus, WebSockets (Voice/Video + STT)
│   ├── packages/        # Domain models, storage (Postgres/ClickHouse/memory), AI clients, action catalogue
│   ├── services/        # FrameGate, OutboundInterceptor, InheritanceResolver, RuntimeAgentLoop, Voice, STT
│   └── tests/           # Pytest suite (Hard Rules, Claim Check, Voice, STT, API)
└── .env.example         # Root environment template for the backend
```

---

## Prerequisites & Required Versions

### Frontend (`arbio-ui/`)

| Tool / Runtime | Required Version | Notes |
| :--- | :--- | :--- |
| **Bun** | **`1.4.3`** (recommended) | Pinned via `"packageManager": "bun@1.4.3"` and `bun.lock` |
| **Node.js** | **`>= 20.19.0`** | Required by `engines.node` in `arbio-ui/package.json` |
| **Package Manager** | **Bun** | Workspace uses `workspace:*` protocol (`bun.lock`) |

Core frontend stack versions (installed automatically by `bun install`):
- **Vite** `8` + `@vitejs/plugin-react` `6`
- **React / React DOM** `19.3.1`
- **TypeScript** `~6.0.2`
- **Tailwind CSS** `4` (`@tailwindcss/vite`)
- **Turborepo** `2.11.11`
- **UI Library (`@workspace/ui`)**: `@base-ui/react` `1.9.0`, `shadcn` `4.23.1`, `recharts` `3.8.0`, `cmdk` `1.1.1`

### Backend (`arbio-backend/`)

| Tool / Runtime | Required Version | Notes |
| :--- | :--- | :--- |
| **Python** | **`>= 3.12, < 3.14`** | Strict range in `arbio-backend/pyproject.toml` (Python 3.12 recommended) |
| **uv** | **`>= 0.5`** (tested on `0.13.7`) | Manages `.venv` and auto-downloads Python 3.12 if your system Python is newer/older |
| **PostgreSQL / ClickHouse** | Optional | Connects to Postgres 18/19 + ClickHouse when configured; automatically falls back to seeded in-memory storage if omitted |

### Installing Required Tools (macOS / Linux)

```bash
# 1. Install Bun (frontend package manager & task runner)
curl -fsSL https://bun.sh/install | bash
bun --version   # should be >= 1.4.x

# 2. Install Node.js >= 20.19.0 (e.g. via Homebrew or nvm)
brew install node
node --version  # must be >= v20.19.0

# 3. Install uv (Python environment & dependency manager for backend)
curl -LsSf https://astral.sh/uv/install.sh | sh
uv --version
```

---

## Frontend Setup (`arbio-ui/`)

### 1. Install Dependencies

Run `bun install` from the `arbio-ui/` workspace root (this installs dependencies for both `apps/web` and `packages/ui`):

```bash
cd arbio-ui
bun install
```

### 2. Start the Frontend Dev Server

```bash
cd arbio-ui
bun run dev
```

- Starts Vite via Turborepo on **`http://localhost:5173`** (default Vite port).
- Vite pre-warms `./src/main.tsx` and `./src/pages/**/*.tsx` for fast initial navigation.

### 3. Available Frontend Scripts

Run from `arbio-ui/`:

| Command | Description |
| :--- | :--- |
| `bun run dev` | Starts the Vite dev server (`apps/web`) via Turborepo |
| `bun run build` | Type-checks (`tsc -b`) and creates a production bundle (`arbio-ui/apps/web/dist/`) |
| `bun run typecheck` | Runs `tsc --noEmit` across all workspace packages |
| `bun run lint` | Runs ESLint across `apps/web` and `packages/ui` |
| `bun run format` | Formats all `.ts`/`.tsx` files with Prettier + Tailwind plugin |

To preview a production build locally:

```bash
cd arbio-ui/apps/web
bun run preview
```

---

## Backend Setup (`arbio-backend/`)

Start the backend **before** (or alongside) the frontend so live hydration, AI responses, SSE streaming, voice/video calls, and real-time STT work end-to-end.

### 1. Configure Environment Variables

Copy `.env.example` at the repository root to `.env` and fill in your API keys:

```bash
cp .env.example .env
```

Minimum variables for full AI + Web Grounding + Voice/STT functionality:

```dotenv
PORT=4000
CORS_ORIGIN=http://localhost:5173

# Required for live Gemini AI, Decisions, Voice/Video Calls, and Context-Aware STT
GEMINI_API_KEY=<YOUR_GEMINI_API_KEY>

# Required for live web grounding (local laundromats, pharmacies, ISP outages)
TAVILY_API_KEY=<YOUR_TAVILY_API_KEY>

# Optional: Leave DATABASE_URL / CLICKHOUSE_URL blank (or set STORAGE_BACKEND=memory)
# to run immediately with seeded in-memory storage, or configure Postgres 18/19 + ClickHouse:
# DATABASE_URL=postgresql://...
# CLICKHOUSE_URL=http://127.0.0.1:8123
```

### 2. Install Backend Dependencies

```bash
cd arbio-backend
uv sync --python 3.12
```

> Using `--python 3.12` guarantees compatibility even if your machine's global `python3` is 3.14 or 3.15.

### 3. Start the FastAPI Server

```bash
cd arbio-backend
uv run uvicorn apps.api.server:app --host 127.0.0.1 --port 4000 --reload
```

Verify the backend is healthy:

```bash
curl http://127.0.0.1:4000/api/v1/health
```

Run the backend test suite:

```bash
cd arbio-backend
uv run pytest -q
```

---

## Connecting Frontend to Backend

The frontend is already pre-wired to talk to the FastAPI backend via [`arbio-ui/apps/web/src/lib/api-client.ts`](arbio-ui/apps/web/src/lib/api-client.ts) and [`arbio-ui/apps/web/vite.config.ts`](arbio-ui/apps/web/vite.config.ts).

### Option A: Local Development (Zero Configuration — Recommended)

When both servers run locally:
- **Backend:** `http://127.0.0.1:4000`
- **Frontend:** `http://localhost:5173`

`arbio-ui/apps/web/vite.config.ts` automatically proxies **all `/api` HTTP requests, SSE streams, and WebSockets (`ws: true`)** to `http://127.0.0.1:4000`:

```ts
// arbio-ui/apps/web/vite.config.ts
server: {
  proxy: {
    "/api": {
      target: "http://127.0.0.1:4000",
      changeOrigin: true,
      ws: true,
    },
  },
}
```

Because `API_ORIGIN` defaults to `""` (same-origin), **no `.env` file is required inside `arbio-ui/`** for local development, and there are zero browser CORS issues.

### Option B: Connecting to a Remote or Custom Backend URL

To point the frontend at a backend running on a different host/port (or in a production build without the Vite dev proxy), create `arbio-ui/apps/web/.env.local`:

```dotenv
VITE_API_BASE_URL=http://127.0.0.1:4000
# or for a deployed backend:
# VITE_API_BASE_URL=https://api.your-domain.com
```

How `api-client.ts` resolves URLs when `VITE_API_BASE_URL` is set:
- **REST & SSE:** `${VITE_API_BASE_URL}/api/v1/...`
- **Media / Audio URLs:** `resolveMediaUrl(url)` prepends `VITE_API_BASE_URL` to relative `/api/v1/...` paths
- **WebSockets:** `buildWsUrl(path)` automatically converts `http://` → `ws://` and `https://` → `wss://`

When using a separate origin without the Vite proxy, also include your frontend origin in the backend root `.env`:

```dotenv
CORS_ORIGIN=http://localhost:5173,https://app.your-domain.com
```

### How Data & Realtime Channels Flow

1. **Initial Hydration (`GET /api/v1/bootstrap`)**
   - On mount, `arbio-ui/apps/web/src/data/store.tsx` fetches `/api/v1/bootstrap` (GZip-compressed) to hydrate units, smart locks, access codes, reservations, conversations, field jobs, cases, emails, knowledge entries, people, approvals, and active calls.
   - If the backend is offline, the UI gracefully falls back to its built-in static snapshot so you can still inspect the UI.
2. **Live Event Stream (`GET /api/v1/stream`)**
   - `store.tsx` opens an `EventSource("/api/v1/stream")` SSE connection to receive real-time updates for incoming/outgoing messages, AI replies, Claim Check verdicts, Copilot cards, case mutations, lock state changes, and active call updates.
3. **Live Voice & Video Calls (`WS /api/v1/voice/live/{sessionId}?role=guest|staff`)**
   - Managed by `arbio-ui/apps/web/src/hooks/use-live-call.ts`.
   - Streams 16 kHz mono PCM microphone audio (and optional video frames) to the backend and plays 24 kHz AI audio / 16 kHz peer audio, supporting AI calls, direct human calls, warm AI-to-human handoff, live transcription, and live translation.
4. **Universal Context-Aware Speech-to-Text (`STT`)**
   - **Realtime streaming dictation:** `WS /api/v1/stt/live?reservationId=<id>&role=guest&mode=SMART`
   - **Audio file / voice-note transcription:** `POST /api/v1/stt/transcribe` (multipart `audio`)
   - **Context-aware ramble/entity polish:** `POST /api/v1/stt/polish`
   - **Scoped domain vocabulary inspection:** `GET /api/v1/stt/vocabulary?reservationId=<id>&role=guest`

### Key Backend API Endpoints Used by the Frontend

| Category | Method & Path | Purpose |
| :--- | :--- | :--- |
| Health & Bootstrap | `GET /api/v1/health`, `GET /api/v1/bootstrap` | Backend status & full initial state snapshot |
| Realtime Events | `GET /api/v1/stream` | Server-Sent Events (SSE) live push bus |
| Messaging & AI | `POST /api/v1/conversations/{reservationId}/messages` | Send guest/staff message & trigger Baton AI + Claim Check |
| Voice Notes | `POST /api/v1/conversations/{reservationId}/voice-note` | Upload voice note → transcribe → AI reply + TTS audio |
| Cases & Copilot | `GET /api/v1/cases`, `POST /api/v1/cases/{caseId}/copilot` | Manage cases & generate grounded Operator Copilot cards |
| Smart Locks | `GET /api/v1/locks`, `POST /api/v1/locks/{lockId}/health` | Lock status, battery diagnostics, and vault access release |
| Live Calls | `POST /api/v1/voice/sessions`, `WS /api/v1/voice/live/{sessionId}` | Start/handoff/end live audio & video calls |
| Smart Dictation | `WS /api/v1/stt/live`, `POST /api/v1/stt/transcribe`, `POST /api/v1/stt/polish` | Context-aware voice-to-text across any input box |
| Analytics | `GET /api/v1/analytics/traces`, `GET /api/v1/analytics/ocel` | AI latency/token traces & OCEL 2.0 audit trail |

---

## Running Both Together (Quickstart)

Open two terminals from the repository root:

```bash
# Terminal 1 — Backend (http://127.0.0.1:4000)
cd arbio-backend
uv sync --python 3.12
uv run uvicorn apps.api.server:app --host 127.0.0.1 --port 4000 --reload
```

```bash
# Terminal 2 — Frontend (http://localhost:5173)
cd arbio-ui
bun install
bun run dev
```

Open **`http://localhost:5173`** in your browser.

---

## Troubleshooting

- **Frontend loads static fallback data instead of live backend data:** Verify FastAPI is running on `http://127.0.0.1:4000` (`curl http://127.0.0.1:4000/api/v1/health`) and refresh the page.
- **`uv sync` fails with Python version mismatch (`>=3.12,<3.14`):** Run `uv sync --python 3.12` so `uv` provisions an isolated Python 3.12 interpreter.
- **WebSocket calls or live STT fail to connect:** Ensure you are either visiting via the Vite dev server (`http://localhost:5173`, which proxies `/api` with `ws: true`) or have set `VITE_API_BASE_URL` properly (using `https://` for `wss://` on TLS deployments).
- **CORS errors when using a custom frontend port:** Add your origin to `CORS_ORIGIN` in root `.env` (comma-separated) and restart `uvicorn`.
- **Microphone / camera permissions in browser:** Live Voice/Video calls and WebSocket STT require `localhost` (secure context) or `https://` so `navigator.mediaDevices.getUserMedia` is available.
