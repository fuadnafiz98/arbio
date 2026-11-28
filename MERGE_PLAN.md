# Merge plan: `backend/` with `arbio-ui/`

Revision 3, 28 Nov 2026. Written from a read of the three codebases. Nothing was run.

Four decisions fix the shape of this plan:

1. **The frontend is not changed.** Not one file in `arbio-ui/`. The backend serves the paths, shapes and port the frontend already uses.
2. **Everything moves into `backend/`**, voice included. `arbio-backend/` is deleted at the end.
3. **Voice is Gemini Live.** The Gradium socket is retired, and the Gradium challenge is not entered.
4. **The frontend is out of scope for now.** `arbio-ui/` is not finished. Finishing it, including wiring the actions that stay in the browser, is not part of this plan.

## Implementation status

- `backend/` serves the browser contract at port 4000. It loads the demo pack from `backend/data/pack/`, and the native event stream is at `/api/v1/engine/stream`.
- The implementation covers bootstrap, guest messages and photos, checked staff replies, Copilot, read flags, existing consent tickets, mock lock actions, voice notes, and live call sessions. PostgreSQL stores the call lifecycle and transcript events.
- Gemini Live supplies input transcription. The decision engine handles the finished turns and supplies the checked text for speech synthesis. Typed turns and human audio relay work locally. The Gemini provider paths need configured model IDs and a key for live verification.
- The browser stream emits checked reply chunks before the completion event. The current store uses completion to associate the trace with the reply and clear the typing state.
- The demo API returns only vault handles for credential values. The native guest access endpoint handles scoped credential disclosure.
- The separate pack checkout remains available. The legacy backend and its unused routes have been retired.
- The rebased branch uses the guest message scroller and frontend routing from `main`.

## 1. Where things stand

| Part | What it is | State |
|---|---|---|
| `arbio-ui/` | React 19, Vite, Bun and Turbo. 18 screens, about 32,000 lines | In git. Built against `arbio-backend/`. Frozen |
| `arbio-backend/` | The "Baton" FastAPI service on port 4000: in-memory store, Gemini Live voice, dictation | In git. Described in `ARBIO-BE-CONTEXT.md`. To be retired |
| `backend/` | The decision engine from `IMPLEMENTATION_PLAN.md`: Postgres, event queue, gate, playbooks, vendors. About 33,000 lines, 26 test files, port 8000 | **Not in git yet**. Becomes the only server |

What the frontend expects, read from `src/lib/api-client.ts`, `src/data/store.tsx` and `src/hooks/use-live-call.ts`:

- 13 REST calls under `/api/v1`, sent with no identity header.
- One event stream, `GET /api/v1/stream?heartbeatSec=15`, with 13 event names and whole objects in each event.
- One WebSocket, `/api/v1/voice/live/{sessionId}?role=…`, with binary audio frames and JSON control messages.
- The dev proxy sends `/api` to `127.0.0.1:4000`.
- camelCase field names, as in `src/data/types.ts`.

Both backends load the same data pack, so `rsv-…`, `unt-…` and `sml-…` ids already match. `backend/` also keeps the pack ids of conversations, messages and jobs.

## 2. What a frozen frontend costs

These follow directly from decision 1. None of them can be fixed in the backend.

| Consequence | Detail |
|---|---|
| Fourteen actions stay in the browser | Creating a case, changing its status or team, adding or ticking a task, recording a decision, completing or blocking a job, answering an owner approval, sending an owner message and "simulate next event" only edit the store. The frontend makes no call for them, so the engine never hears of them and they are lost on reload |
| The screens for jobs, approvals and the case board are read-mostly | They show engine data, and updates arrive live. Their buttons change only the browser's copy until the next engine update overwrites it |
| Sample data can appear | The store starts from a bundled snapshot and hard-coded cases. It keeps the hard-coded cases whenever the bootstrap returns no case, and keeps the whole snapshot if the bootstrap fails. A broken backend can look like a working one |
| No persona switcher and no simulation controls | The simulation is loaded and advanced from the command line (section 9) |
| Engine features without a screen stay without one | Playbooks and rules, fact resolution, vendor directory, findings, metrics, decision undo and feedback are reachable through the API only |
| One browser holds every role's data | The store loads one data set for all screens. This is how the frontend works today |

What does reach the engine from the frontend: guest messages with photos, voice notes, staff replies, the copilot request, the read flag, guest consent, remote unlock, and voice calls. That covers the guest screen and the inbox, which are the two screens of the demo story.

## 3. Approach

`backend/` gains a **frontend contract layer**: a package `backend/app/api/ui/` that serves exactly the paths the frontend calls, at `/api/v1`, on port 4000.

- It translates between the frontend's shapes and the engine's tables and services. It holds no business logic: every change goes through the engine's queue, gate and reply checks.
- `arbio-backend/packages/domain/models.py` already states the contract as Pydantic models with camelCase aliases (`BootstrapPayload`, `CaseRecord`, `ChatMessage`, `CopilotCard`, `CallSession` and the rest). It moves to `backend/app/api/ui/schema.py` and becomes the single definition of what the frontend receives.
- Where a frontend path collides with a native engine path, the native path moves (section 4).
- The engine's own API stays, for tests, scripts and any later screen.

## 4. Paths

The contract layer owns these paths, unchanged from what the frontend calls.

| Frontend call | Served by |
|---|---|
| `GET /api/v1/health` | Exists |
| `GET /api/v1/bootstrap` | New, section 6 |
| `POST /api/v1/conversations/{reservationId}/messages` | New, wraps the guest message intake |
| `POST /api/v1/conversations/{reservationId}/voice-notes` | New, section 8 |
| `POST /api/v1/conversations/{conversationId}/agent-reply` | New, wraps takeover and the staff message |
| `POST /api/v1/conversations/{conversationId}/copilot-draft` | New, wraps the assist panel |
| `POST /api/v1/conversations/{conversationId}/read` | New |
| `POST /api/v1/locks/{lockId}/unlock` | New, section 7 |
| `POST /api/v1/cases/{caseId}/consent` | New, wraps the guest consent decision |
| `POST /api/v1/voice/sessions`, and `/{id}/accept`, `/decline`, `/handoff` | Moved from `arbio-backend/`, section 8 |
| `WS /api/v1/voice/live/{sessionId}` | Moved from `arbio-backend/`, section 8 |
| `GET /api/v1/stream` | New, section 5 |

Changes to native paths:

| Native path today | Becomes | Why |
|---|---|---|
| `GET /api/v1/stream` | `GET /api/v1/engine/stream` | The only real collision: same path, different payload and identity. The native tests are updated to the new path |
| `GET /api/v1/cases…`, `GET /api/v1/uploads/{token}` | Unchanged | The frontend calls neither. `POST /cases/{caseId}/consent` sits beside the native case routes without a clash |
| `WS /api/v1/voice/ws` | Removed after M5 | Voice is Gemini Live (section 8) |

**Port.** `backend/` listens on 4000: the default in the Makefile, the compose port mapping and `.env.example`. The frontend proxy is untouched.

**Ids.** The contract layer sends the pack id where a row has one, and the row id as text otherwise. It accepts both on the way in. A job the engine opened gets `jobId` 100000 plus its ticket id, because the frontend types `jobId` as a number.

## 5. Identity without a header

The frontend sends no identity, and the engine refuses a request without claims. The contract layer works out the claims from the call itself. This is active only when `AUTH_MODE=dev`.

| Call | Claims used |
|---|---|
| Guest message, voice note, consent | Guest of the reservation in the path or body |
| Unlock | Guest of `reservationId` when `actor` is `guest`, otherwise staff |
| Staff reply | The staff member whose name is `senderName` in the body. The frontend sends "Lena Hartmann", who is in the pack |
| Copilot, read flag, bootstrap, stream | The default staff persona, set by `UI_STAFF_SUB` |
| Voice session | Guest or staff, from `initiatedBy` and the socket's `role` |

The native API keeps requiring `X-Dev-Actor`. Anyone who can reach the port can act as anyone, as in dev mode today. This is for the demo only.

## 6. Data and stream

### Bootstrap

One mapper per type in `backend/app/api/ui/mappers.py`. The same mappers build the stream payloads, so the two cannot drift.

| Frontend type | Source in `backend/` | Notes |
|---|---|---|
| `ArbioUnit`, `Reservation`, `KnowledgeEntry`, `PersonRecord`, `OpsEmail` | `units`, `properties`, `reservations`, `knowledge`, `people`, `emails` | Mostly renames. A pack field the loader dropped is added to the loader, not invented |
| `SmartLockDevice`, `AccessCode` | `locks`, `access_codes` | `code` is a `vault:` handle, as below |
| `Conversation`, `ChatMessage` | `conversations`, `messages` | `isIncoming` from `direction`, `body` from `text`, `speaker` from `cases.mode`. Held and scheduled messages are left out |
| `FieldJob` | `tickets` of type `job` | Status, checklist and blocker from the ticket and its brief |
| `CaseRecord` | `cases` with needs, tickets, promises, facts and session messages | Table below |
| `OwnerApproval` | Decision tickets owned by a property manager | Amount and vendor from the decision body |
| `OwnerMessage` | Conversations with an owner as counterpart | To confirm the loader stores these |
| `SituationRecord` | `replay/situations.py` | Already parsed for the simulation |
| `CopilotCard` | `assist_items`, `promises` | `owed` from open promises, `doNext` from `next_action`, `dont` and `warnings` from `warning`, `draftReply` from `suggested_reply` |
| `CallSession` | New `call_sessions` table | Section 8 |

`CaseRecord`:

| Field | Source |
|---|---|
| `id` | Case id as text |
| `priority` | Rank band: 1 is urgent, 2 is high, 3 is medium, 4 and 5 are low |
| `status` | Closed is `resolved`. Otherwise from what the open needs wait on: guest, owner, team, or `open` |
| `title`, `summary`, `scope`, `city` | Case title, need summaries, fault scope if linked, unit city |
| `ownerTeam`, `accountableLead` | `behind_team` mapped to the frontend's seven team names, `behind_person_name` |
| `slaLabel` | The next deadline as text, and the overdue flag |
| `guestFacingStatus` | The status sentence the guest endpoint already builds |
| `contradiction` | Facts with status `conflicting` |
| `aiNextMove`, `aiDraftReply` | Latest `next_action` assist item or decision, latest reply draft |
| `safetyChecks` | Case flags and failed reply checks |
| `tasks` | Linked tickets: title, team or assignee, done when proven or closed, due label |
| `timeline` | Session messages, mapped to the five actor kinds |
| `situationId`, `replayedCount` | From the simulation state |

**Door codes.** The frontend already understands a code that starts with `vault:` and shows it as "vault-protected". `arbio-backend/` sends codes that way today. The contract layer does the same for access codes, check-in steps, knowledge, notes, timelines and the copilot card, so no real code is in the bootstrap. A code reaches the guest only inside the message that `send_credential` delivered to their own thread (open decision 2).

### Stream

`GET /api/v1/stream` subscribes to the engine's in-process bus and turns each item into the event the frontend expects. It sends `connected` on open and honours `heartbeatSec`.

| Frontend event | Built from | Note |
|---|---|---|
| `message.created` | Bus `message.created`, with the row loaded and mapped | |
| `conversation.updated` | The same items, and the read flag | |
| `case.updated` | Bus `case.updated`, `ticket.updated`, `decision.*` | Sends the full `CaseRecord` |
| `agent.activity` | Bus `session.step` | Routing is phase `intake`, a tool call is `tool`, a model call is `reasoning`, the reply checks are `verify`. A new bus item at the end of a turn gives `complete` |
| `agent.stream` | The reply after it passed the checks, in chunks of two or three words | Same as today: unchecked text never reaches the guest |
| `copilot.updated` | A new assist item | |
| `claim.warning` | Bus `reply.blocked`, `reply.needs_staff` | |
| `lock.updated` | Bus `device.flagged`, and the unlock action | |
| `call.incoming`, `call.status`, `call.transcript`, `call.keyframe` | The call manager, section 8 | |

## 7. REST behaviour

| Call | Behaviour |
|---|---|
| Guest message | Accepts JSON `{body}` or a form with `body` and `files`. Files go through the upload store. The text is scrubbed, stored and queued as the native guest endpoint does. The call then waits for the turn to finish, at most 25 seconds, and returns `guestMessage`, `aiReply`, `case`, `copilotCard` and `escalatedToHuman`. On timeout `aiReply` is null and the reply arrives on the stream, which the frontend handles |
| Staff reply | Takes the case over if it is in agent mode, then sends through the reply checks. A reply the checks stop returns 400 with `claimCheck.refusedReasons`, which the frontend shows |
| Copilot draft | Returns the current assist items as a `CopilotCard`. Runs an assist turn first when the panel is empty |
| Read flag | Sets a new column, `conversations.staff_read_at` |
| Consent | Decides the open guest consent ticket of that case and kind. 409 when none is open |
| Unlock | New in the engine: a lock adapter call behind the gate, allowed for a verified guest inside the stay window or for staff, logged as a decision. The answer carries `unlocked`, `reason`, `suggestBackupKeybox` and `vaultHandle` as the frontend expects |

New engine work these calls need:

- remote unlock behind the gate;
- a per-event "finished" signal, so the message call can wait for its turn;
- a bus item at the end of each turn;
- the column `conversations.staff_read_at`.

## 8. Voice

The frontend's voice paths move into `backend/app/voice/`.

| From `arbio-backend/` | To | Lines |
|---|---|---|
| `services/voice/gemini_live_bridge.py` | `app/voice/live_bridge.py` | 976 |
| `services/voice/call_manager.py` | `app/voice/calls.py` | 990 |
| `services/voice/copilot_listener.py` | `app/voice/copilot_listener.py` | 411 |
| `services/voice/provider.py`, `phone_adapter.py` | `app/voice/provider.py` | 354 |
| `packages/models/gemini_live.py`, `gemini_audio.py` | `app/voice/models.py` | 463 |
| `apps/api/routes/voice.py`, and the voice-note route | `app/api/ui/voice.py` | about 350 |

The code moves as it is, and its five seams are re-pointed at the engine:

| Seam in the old code | Replaced by |
|---|---|
| `packages.config` settings | `app/settings.py`. Model ids come from the environment, as for the other tiers |
| `packages.domain.models` | `app/api/ui/schema.py` |
| The in-memory repository for sessions and call events | Two tables, `call_sessions` and `call_events`, in a new migration |
| The old event bus | The engine bus, through the stream mapping in section 6 |
| Tool calls through FrameGate | The engine's tool registry and gate, with a short list of tools allowed in a call. A code is never spoken: the bridge's redaction stays, and it uses the engine's redactor |

What a call writes into the engine:

- Each finished guest sentence is appended to the case session as a `voice_turn`, so the case, its rank and the assist panel see it.
- A handoff sets the case to person mode and raises `call.incoming` in the inbox.
- The call summary is stored as a message with modality `call_summary`.

A voice note is transcribed, stored as a guest message with modality `voice_note`, and then follows the guest message path. The spoken reply is generated from the checked reply text.

The engine's existing Gradium socket, `/api/v1/voice/ws`, and `integrations/gradium.py` are removed once the Gemini Live path passes its checks. The listen-only mode it offered is covered by the moved copilot listener.

Not moved, because the frontend never calls them: dictation (`/stt/*`, about 1,400 lines), the outbound partner call, the ephemeral token route and the analytics routes. They are deleted with `arbio-backend/` (open decision 1).

## 9. Repository and run setup

| Step | Detail |
|---|---|
| Put `backend/` in git | It is untracked today. `backend/.env` stays out |
| Data pack | The root `arbio-bbh-2026/` is git-ignored, and compose mounts it, so a fresh clone has no data. Move the pack to `backend/data/pack/` and point `PACK_PATH` and the compose mount at it |
| Ignore rules | `.gitignore` ignores `**/README.md`. Narrow that rule: the Gemini challenge asks for documentation in a public repo |
| Port | 4000 for `backend/`, as in section 4 |
| Simulation from the command line | Two Make targets, `sim-load` and `sim-advance`, that call the native endpoints with a service identity. They replace the controls the frontend does not have |
| Sample cases | The startup sweep must leave at least one open case after `sim-load`, otherwise the frontend shows its hard-coded cases |
| Secrets | Scan both trees for keys before the first push. The challenge requires zero exposed keys |
| Remove | `arbio-backend/backend/` now, so there is one package named `backend`. All of `arbio-backend/` after M5 |

## 10. Phases

| Phase | Work | What can be shown after it |
|---|---|---|
| M0 | Git, pack path, port 4000, native stream path, Make targets, key scan | The frontend starts against `backend/` and falls back to its snapshot |
| M1 | `schema.py`, mappers, `GET /bootstrap`, identity from the call | Every screen shows Postgres data |
| M2 | Guest message call, `GET /stream` with messages, cases, activity and reply text, consent | S04 from the guest screen, end to end, with the live trace |
| M3 | Staff reply with takeover, copilot card, read flag, warnings | The inbox: reply as staff, see the assist panel update |
| M4 | Remote unlock behind the gate, lock events | The unlock button works and is logged |
| M5 | Voice: sessions, live socket, call events, voice notes, handoff | Calls and voice notes run on the engine |
| M6 | Delete `arbio-backend/`, contract tests in CI, docs | One backend |

M1 to M3 are one line of work. M4 and M5 can run beside them with a second person, because they share only `schema.py`.

If time runs short, cut in this order: M4 (the unlock answers "not available" and suggests the backup key, which the frontend supports), the live call in M5 (voice notes stay), M3.

## 11. Checks

The frontend cannot be adjusted to fit, so compatibility is tested in the backend.

| Check | What it proves |
|---|---|
| Snapshot comparison | For every object in `arbio-ui/apps/web/src/data/arbio-snapshot.json`, the bootstrap object with the same id has at least the same fields with the same types. Static pack data is equal, apart from door codes |
| Schema | Every bootstrap and stream payload validates against `schema.py` |
| No code leaks | No bootstrap or stream payload contains a door code from the pack |
| Old contract tests | The request and response assertions of `arbio-backend/tests/test_api_and_voice.py` are ported and pass against `backend/` |
| Stream | After one guest message, the stream yields `message.created`, `agent.activity` ending in `complete`, `agent.stream` ending in `done`, and `case.updated`, in that order |
| Frontend untouched | `git diff --stat arbio-ui/` is empty at every phase |
| Native suite | Stays green, with the stream path updated |
| By hand | S04 through the guest screen and the inbox with `bun dev`, starting from a fresh `sim-load` |

## 12. Risks

| Risk | Handling |
|---|---|
| A turn takes longer than the message call waits | The call returns without a reply and the stream delivers it |
| The frontend hides a failed bootstrap behind its snapshot | The snapshot comparison test, and a check of the browser's network tab at each phase |
| A screen needs a field the engine does not keep | Extend the loader from the pack. Do not synthesise values |
| Buttons on the read-mostly screens look like they work | Named in section 2. Keep the demo on the guest screen and the inbox |
| The moved voice code depends on more of the old backend than its imports show | Move it first with the old in-memory store behind the same interface, then switch to the tables |
| Voice model ids in the old settings may not match what the team's key can use | Ids come from the environment, and the live call is second on the cut list |

## 13. Open decisions

1. **Dictation and the other unused routes of `arbio-backend/`.** Deleted as planned, or moved too.
2. **Door codes in the guest's own thread.** Shown in the one message that delivered them, as recommended, or never shown in this frontend.
3. **Where the pack lives in git**, given it is ignored at the root today.
