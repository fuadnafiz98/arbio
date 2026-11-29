# Backend architecture

The diagrams are written in Mermaid, which GitHub renders in place.

## 1. System overview

One backend, two stores, one model provider for text and voice, a web search, and three out-of-scope services behind ports (plan sections 1 and 25). The frontend, `arbio-ui`, is an existing app that is not finished and is out of scope for now. The backend serves the paths it already calls.

```mermaid
flowchart TB
  FE["arbio-ui"]
  CLI["Scripts, tests and replay"]

  subgraph BE["backend"]
    UIL["Frontend contract layer: the paths arbio-ui calls"]
    API["Native API and identity scope"]
    VOI["Voice: Gemini Live sessions"]
    INT["Intake: scrub credentials into handles"]
    SCH["Scheduler"]
    QL[("Live queue, first in first out")]
    QB[("Background queue, first in first out")]
    ROU["Routing: identify, read the message, attach"]
    DNG["Danger screen"]
    SNA["Fact snapshot"]
    RAN["Ranking of cases, tickets and faults"]
    LAN{"Lane select"}
    RUL["Rule evaluator"]
    MOD["Model, inside its lane"]
    GAT["Gate: hard rules, fact status, audience, quiet hours, consent, permission"]
    EFF["Effects: tickets, holds, inventory, stay changes, payouts, tasks"]
    ONT["Operational Auto-Ontology: Discover, Certify, Tier-0 Ground, Learn"]
    INV["Inventory: in-room and extra stock with holds and returns"]
    MCP["Read-only MCP endpoint (/mcp)"]
    REP["Reply pipeline: one reply per turn"]
    DIS["Dispatcher: delivery and credential handles"]
    LEA["Learning: propose, check, backtest, shadow"]
    ASS["Assist panel in person mode"]
    VAULT[("Credentials")]
  end

  PG[("Postgres: records, sessions, rules, inventory, ontology")]
  CH[("ClickHouse: logs and metrics")]
  LLM["Gemini, three tiers"]
  LIVE["Gemini Live"]
  WEB["Tavily web search"]
  AUTH["Auth service, out of scope"]
  PERM["Permission service, out of scope"]
  NOTI["Notification service, out of scope"]

  FE -->|"REST, SSE, WebSocket"| UIL
  CLI -->|"REST, SSE"| API
  UIL --> API
  UIL --> VOI
  API --> INT --> QL
  API --> ONT
  API --> INV
  VOI -->|"finished sentences"| QL
  VOI -->|"tool calls"| GAT
  VOI --- LIVE
  SCH -->|"findings"| QB
  SCH -->|"timers for a case"| QL
  QL --> ROU
  QB --> ROU
  ROU --> DNG --> SNA --> LAN
  ONT -->|"certified predicates, systems, edges"| SNA
  ONT -->|"Hard Rule 9 ownership"| GAT
  ONT -->|"Tier-0 cascades"| EFF
  ONT -.->|"disputed warnings & contacts"| ASS
  ONT -.-> MCP
  SNA --> RAN
  SNA --> ASS
  LAN -->|"rule lane"| RUL
  LAN -->|"constrained or open lane"| MOD
  RUL --> GAT
  MOD --> GAT
  GAT --> EFF
  EFF --> INV
  GAT --> REP --> DIS
  EFF --> LEA --> RUL
  LEA -->|"paired draft predicate + rule"| ONT
  INT --- VAULT
  DIS --- VAULT
  MOD --- LLM
  MOD --- WEB
  EFF --- PG
  ONT --- PG
  INV --- PG
  EFF --- CH
  ONT --- CH
  API -.->|"AuthPort"| AUTH
  GAT -.->|"PermissionPort"| PERM
  DIS -.->|"NotificationPort"| NOTI
```

Each port has a local stub and an HTTP client. This repo runs on the stubs.

## 2. One turn

What happens to one event (plan sections 7 and 8). Code owns the path; the model reads free text, writes text, and chooses an action only where no rule matches.

A work item is an open need of a case, or the fault itself in a fault session.

```mermaid
sequenceDiagram
  participant Q as Queue
  participant W as Worker
  participant R as Routing
  participant S as Fact snapshot
  participant K as Ranking
  participant L as Lane select
  participant E as Rule evaluator
  participant M as Model
  participant G as Gate
  participant P as Reply pipeline
  participant D as Records

  Q->>W: oldest unclaimed event of this queue
  W->>R: identify sender, attach
  R->>M: read the message, one call, fixed lists only
  M-->>R: needs, situation types, flags, observations
  alt danger flag
    R->>D: safety template, band 1, person mode, page on-call
  end
  R-->>W: case or fault, work items, session
  W->>S: build snapshot from records and observations
  W->>K: rank the case and its linked tickets and faults
  Note over W,D: Phase A, for each work item
  loop until waiting or out of budget
    W->>L: pick the lane for the current step
    alt rule lane
      L->>E: evaluate the step's rules
      E-->>W: next action
    else constrained or open lane
      L->>M: this step's tools with reads and reply tools, or all tools
      M-->>W: tool calls
    end
    W->>G: submit the action
    G-->>W: done, pending or refused
    W->>D: commit the step and publish it
    W->>S: rebuild snapshot
  end
  Note over W,D: Phase B, once per turn
  W->>P: one reply from the staged lines
  P->>D: re-read the case mode, then send or turn into a suggestion
  W->>D: decision record with lane, rule ids and snapshot hash
```

A rule fires at most once per snapshot in a turn. If the gate refuses its action, the rule is set aside for that turn and the step drops to the constrained lane.

## 3. Lanes

How code decides who chooses the next action (plan section 8).

```mermaid
flowchart TD
  ITEM["Work item: an open need, or a fault"] --> DANGER{"Danger flag?"}
  DANGER -- yes --> SAFE["Safety template with 112 for the kind of danger, band 1, person mode, urgent handover"]
  DANGER -- no --> KNOWN{"Situation type known, with enough confidence?"}
  KNOWN -- no --> OPEN["Open lane: model, all tools, every change needs a person"]
  KNOWN -- yes --> STEP["Playbook and current step, found by code"]
  STEP --> MATCH{"Does a rule in this step match the snapshot?"}
  MATCH -- yes --> RULE["Rule lane: code acts, model only fills text"]
  MATCH -- no --> CONS["Constrained lane: model picks among this step's tools, the safe reads and the reply tools"]
  RULE --> STALL{"Action refused, no progress, or step not done after three turns?"}
  STALL -- yes --> CONS
  CONS --> GAP["Turn logged as a rule gap"]
  GAP --> PROP["Proposed rule, once three cases support it"]
  CONS --> NOFIT{"Model calls playbook_does_not_fit?"}
  NOFIT -- yes --> OPEN
  OPEN --> DRAFT["Draft playbook and first rules after the case closes"]
```

| Case | Lane it mostly runs in |
|---|---|
| Common, with learned rules | Rule |
| Less common, playbook with few rules | Constrained |
| New, no playbook | Open |

### What the model is offered, and when a turn ends

The constrained lane never leaves the model without a way to look or to answer:

- It offers the step's tools, the safe reads (`get_stay`, `get_unit`, `get_facts`, `search_knowledge`, `get_jobs`, `find_availability`) and, in a case, `message_guest`, `make_promise` and `ask_clarifying_question`.
- Only a `done` rule moves a need to its next step. A step that no rule can move also offers the tools of the steps after it, so the playbook is the boundary, not the step.
- `playbook_does_not_fit` holds for the need: later turns start in the open lane without asking again.

The context pack already holds the stay (dates, times, payment, verification, paid extras and `garage_paid`), the unit, its facts and the open faults, so most turns need no read at all.

The pack, `get_facts`, `search_knowledge` and the offline policy read facts through `facts.store.agent_view`. A fact whose ontology predicate is `disputed` (for the flat's scope chain) reads `conflicting` with no value and a `disputed` note, and knowledge items cited as that predicate's evidence are tagged `disputed`; once a person certifies the predicate the fact reads `confirmed` again. Garage entry and remote location (`PAID_ACCESS`) read `withheld` unless the booking is paid and has a garage or parking extra, and knowledge lines with those values are left out. `send_brief` backs this up: a point citing a disputed fact becomes "we are finding out" with a time `DISPUTED_ANSWER_MINUTES` (120) ahead and a promise, and withheld values go into `must_not_say`, which blocks the reply. `send_brief` also moves the next update 15 minutes on (at most four times) while it falls on a time an unconfirmed point claims, so "we will update you by 16:00" never reads as the claimed end time. Context-pack times are local ISO with offset, like `now`.

A turn's tool loop has these limits (`app/agent/turn.py`, `Budget`):

| Limit | Default | Setting |
|---|---|---|
| Model calls | 5 (3 on an assist turn) | `TURN_MODEL_CALLS`, `ASSIST_TURN_MODEL_CALLS` |
| Wall-clock time of the loop | 90 s (45 s on an assist turn) | `TURN_SECONDS`, `ASSIST_TURN_SECONDS` |
| Changing calls | 12 (4 on a voice turn) | fixed |

- The limits decide whether the model is asked again. Calls it already returned always run; only the cap on changing calls can skip one, and a skipped call is written to the transcript.
- The last allowed call offers no reads and tells the model to reply now.
- A reply to the guest ends the turn, and so does `finish_turn`, after the calls that came with it have run.
- Writing the reply is not loop time.
- If a limit ends the loop while the guest waits, the guest first gets a holding reply with a clock time, then the case goes to a person.
- `message_guest` with one need tags untagged points with it. A `custom` or `tip` point with only `text_en` gets it as `params.text`, so the offline writer renders it too. A reply that is blocked or goes to staff is recorded as a `held` `message_guest` result, and the guest still gets the holding reply, also after an intake receipt (agent-led cases only). A turn started only by a scheduler check does not hand the case over.
- A check whose whole plan is a code handler (`weather_prep`) runs without the model.

A health, legal or money flag puts an agent-led turn on tier 3. A danger flag puts the turn on tier 2, also when a health flag comes with it: the fixed 112 template has already reached the guest and a person takes over, so the turn only files tickets and hands over, and speed matters more than depth. An assist turn (a person leads) only drafts suggestions, so it stays on tier 2 or below and skips the feedback tier-up.

A band 1 case goes one tier up but only to tier 2 (plan section 14 says one tier up with no cap). Tier 3 stays for the flags above and the feedback tier-up, so a plain urgent case such as a guest locked out is not slowed by the largest model.

The `unanswered` check wakes at most `unanswered_wake_limit` threads per sweep (default 5; 0 means no cap), most urgent first: critical cases, then stays that have not ended, then the newest message. The rest are found by the next sweep five minutes later, so a backlog after a seed or an outage does not swamp the background workers or delay live guests.

An `unanswered` finding reads the thread as of its `last_message_id`. If a reply followed that message with no guest message in between, the finding is stale and routes nowhere. Otherwise the guest messages up to that one, after the last reply before it, are split as if they had just arrived, and the turn works on the needs they opened or joined. They make a reply owed only when they are newer than the case's last reply.

When a guest message or `unanswered` turn ends on a `pending_approval` for an item request and nothing is staged for the guest, code stages `inventory_pending_approval` with the decision time as the next update, as the offline policy does. The guest always hears that the item waits for the owner.

A turn started only by background events (findings, timers) yields while its stay has a guest message or voice turn queued or in a turn: it checks before it starts, before each model call and before Phase B, drops its staged reply, writes "yielded: guest wrote" in the session and raises `SessionBusy`, so the worker queues its events again. The background queue does not hand out events for such a stay, and the `unanswered` check raises no finding for a message whose live turn is still pending. The reply pipeline checks once more at send time, after it re-reads the case mode under the row lock: if the guest wrote while the reply was being drafted it stores no draft, sends nothing and returns `superseded`, and the turn yields with "yielded: guest wrote; staged reply not sent". The gate does not replay a stored `message_guest` result that was only `staged`, so the retried turn stages its reply again (it is still sent once: the flush keys on `turn_reply:s{session}:e{event}`).

The guest's reply language is set by code in `send_brief`: `cases.language` (an explicit "please answer in …" from the split, else the language the guest writes in), else the booking's. The brief's own `language` is ignored for the guest.

Each model call in a turn gets the time left in the turn (`TURN_SECONDS` or `ASSIST_TURN_SECONDS`), capped at `LLM_TIMEOUT_SECONDS` and never less than `LLM_MIN_CALL_SECONDS` (8 s). Other provider errors are retried once on the same tier; a timeout is not, because the same prompt would time out again: the next tier up gets it. When the top tier times out, tier 1 gets one try before the offline policy answers.

Each tier has a thinking level (`LLM_TIER1_THINKING`, `LLM_TIER2_THINKING`, `LLM_TIER3_THINKING`; default `low`, `low`, `medium`). Thinking tokens are most of a call's latency and are counted in `tokens_out`. The first draft of a reply is written on `LLM_REPLY_DRAFT_TIER` (default 1), a rewrite on tier 2; the after-send critic runs after the message is committed. A rewrite runs for a failed check other than `needs_answered`, or a critic score under the bar; a missing need answer alone goes to staff without a rewrite.

`values_in_brief` licenses the values in each point's `text_en`, and `send_brief` adds the stay's check-in and check-out times to `allowed_values`. The drafter and the critic read a point with no `text_en` as its English phrase-table sentence, never the bare key. `no_internal_terms` (not blocking) fails on gate words ("pending approval", "owner consent", "decision ticket", "playbook") and on snake_case keys outside links, credential handles and `fact_answer` values; the offline rewrite drops such sentences.

`POST /sim/advance?wait=false` (or `"wait": false` in the body) drains only the live queue at each moment and leaves background findings such as sweeps to the background workers (`WORKERS_BACKGROUND`); the default drains both.

## 4. How a rule is learned

The life of one rule (plan section 15). A rule that fails the checks is not stored.

```mermaid
stateDiagram-v2
  [*] --> draft: proposed by the agent or by staff
  draft --> shadow: checks and backtest pass, three cases or an admin behind it
  shadow --> active: gather and say rules after clean shadow runs, other kinds by a person
  active --> retired: by a person, takes effect at once for every need
  shadow --> retired: by a person
  retired --> [*]
```

```mermaid
flowchart LR
  SIG["Signals: rule gap that ended well, feedback, what a person did after takeover"] --> PRO["propose_rule"]
  PRO --> CHK["Checks by code: known facts, tools and steps, and no conflict with a rule or a hard rule"]
  CHK --> BT["Backtest on stored snapshots of past decisions"]
  BT --> SH["Shadow: evaluated and logged, not acted on"]
  SH --> ACT["Active: used by the rule evaluator"]
  ACT --> CNT["Counters: fired, need met after, overridden"]
  CNT --> SIG
```

A rule tests core facts from code, any row of the facts table by attribute and status, or any **certified** predicate from `ontology_predicates`, so a new kind of rule does not need a deploy. When Open-lane learning proposes a new ontology predicate alongside a draft rule (`playbook_rules.ontology_predicate_id`), the rule stays in `draft` until an admin certifies that predicate.

## 5. Ranking

Rank decides what a person sees first. It never reorders either queue (plan section 7).

```mermaid
flowchart LR
  SNAP["Fact snapshot"] --> BAND{"Band, fixed in code"}
  BAND --> B1["1 Stuck or unsafe"]
  BAND --> B2["2 About to be stuck"]
  BAND --> B3["3 Problem during the stay"]
  BAND --> B4["4 Before arrival"]
  BAND --> B5["5 After the stay"]
  SNAP --> SCORE["Score inside the band: sum of rank rule weights"]
  B1 --> CRANK["Case rank with its reasons"]
  B2 --> CRANK
  B3 --> CRANK
  B4 --> CRANK
  B5 --> CRANK
  SCORE --> CRANK
  CRANK --> TRANK["Ticket rank: best band of its linked cases, plus its own deadlines"]
  CRANK --> FRANK["Fault rank: best band of its impacted stays"]
  OWN["No case linked yet: band from the ticket's own deadline"] --> TRANK
  CRANK --> BOARD["Admin board"]
  TRANK --> DEC["Decisions and hand-overs"]
  TRANK --> LISTS["Vendor and property manager lists"]
  FRANK --> BOARD
  CRANK --> PAGE["Paging the on-call person, band 1 only"]
  QUEUE[("Live queue")] -.->|"wait alarm assigns the case to a person"| CRANK
```

## 6. Who talks to the guest

A case is in one of two modes (plan section 20).

```mermaid
stateDiagram-v2
  [*] --> agent
  agent --> person: an admin takes over, the agent hands over, danger is flagged, or the guest asks for a person
  person --> agent: the admin hands back

  note right of agent
    The agent replies through the reply pipeline.
  end note
  note right of person
    The agent sends nothing to the guest.
    A reply in progress at takeover becomes a suggestion.
    Each new event updates the assist panel.
    Allow-level back-office work still runs.
    Notify-level actions wait as cards for the person.
  end note
```

- **Danger:** code sends the safety template before the hand-over. Its wording is chosen by code from the guest's words, not by the model: gas, fire or smoke, water near electrics, a person locked in or hurt, else generic (`app/routing/danger.py`, `danger_kind`). Every kind names 112; the kind is stored on the `danger_screen` decision.
- **Health:** when a guest message on an agent-led case reports a health concern, the guest gets one receipt (category `intake_ack`) before the hand-over: a person takes over, a reply time (now plus the critical update interval), and 112. It does not count as the reply the person owes. Nothing is sent when the case is already person-led, for sweep findings, or with the offline policy off and no model.
- **Bed bugs:** a report of bed bugs opens one `bed_bugs` unit fault (with or without a health word), whose certified ontology edges hold the departure clean and the check-in guide.

## 7. The gate

Every changing action passes these checks in order, and the first failure decides (plan section 11).

```mermaid
flowchart LR
  ACT["Action from a rule or the model"] --> HR{"Hard rules"}
  HR -- pass --> FS{"Fact status"}
  FS -- pass --> AU{"Audience"}
  AU -- pass --> QH{"Quiet hours"}
  QH -- pass --> CO{"Consent"}
  CO -- pass --> VC{"Vendor and unit-night checks"}
  VC -- pass --> PP{"Permission port"}
  PP -- allow --> RUN["Runs, logged"]
  PP -- notify --> UNDO["Runs, a person can undo, delivery waits for the undo window"]
  PP -- ask --> DT["Decision ticket, the call waits"]
  PP -- deny --> REF["Refused, reason returned"]
  QH -- hold --> LATER["Sent at 07:00 local time"]
  HR -- fail --> REF
  FS -- fail --> REF
  AU -- fail --> REF
  CO -- fail --> REF
  VC -- fail --> REF
  DT --> ANS["Decided by a person"]
  ANS --> RECHECK{"Still valid: hard rules, facts, hold or slot, decider?"}
  RECHECK -- yes --> RUN
  RECHECK -- no --> STALE["Not run, session plans again"]
```

## 8. A fact in conflict

Two sources disagree, for example two key box codes for one flat (plan section 12).

```mermaid
flowchart LR
  SRC["Sources disagree"] --> CONF["Fact is conflicting: steps that need it are blocked"]
  CONF --> T["Fact-check ticket, proof by reading on site"]
  CONF --> ADM["An admin resolves it"]
  CONF --> NEW["A newer authoritative source arrives"]
  T --> OK["Fact is confirmed"]
  ADM --> OK
  NEW --> OK
  OK --> FIX["Knowledge fix proposed for the losing source"]
  OK --> WAKE["Sessions waiting on the fact are woken"]
  CONF -->|"guest at the door before it is resolved"| PERSON["No guessing: on-call person sent, case goes to a person"]
```

## 9. Reactions in code

Follow-ups that never depend on a model remembering them (plan sections 17 and 18).

```mermaid
flowchart LR
  BLK["Ticket blocked, or its estimate changes"] --> ETA["Fault estimate updated"]
  ETA --> PROM["Promises that cannot be kept are flagged"]
  PROM --> WK["Linked cases woken and re-ranked"]
  STAY["Stay moved, extended or cancelled"] --> PLAN["Cleans, access window, check-in message and reusable inventory updated"]
  FAULT["Fault opened or stay changed"] --> ONTCAS["Certified ontology_edges Tier-0 cascades: hold tickets/messages, spawn jobs, re-rank blast radius"]
  DECL["Vendor declines, does not answer, or is off"] --> NEXT["Next candidate offered"]
  NEXT --> TWO{"Two failed offers, or no candidate?"}
  TWO -- yes --> HAND["Ticket goes to the person behind the case"]
  BOOK["New booking lands on held nights"] --> HOLD["Hold marked contested, holding case woken"]
```

## 10. Frontend contract layer and voice

The browser reads a snapshot and receives committed changes over a server-sent event stream. Guest chat uses the local demo identity adapter. Owner and vendor actions use their scoped native endpoints.

```mermaid
flowchart LR
  UI["arbio-ui"] -->|"GET bootstrap"| MAP["Mappers: tables to the frontend's shapes"]
  UI -->|"guest message, staff reply, consent, unlock"| ID["Identity from the call itself, dev mode only"]
  UI -->|"GET stream"| TR["Stream translator"]
  UI -->|"voice sessions and live socket"| CALLS["Call manager"]
  UI -->|"owner consent, vendor acceptance and proof"| OPS["Scoped property and vendor APIs"]
  OPS --> NAT
  ID --> NAT["Engine: intake, queue, gate, reply checks"]
  NAT --> BUS(("Engine bus"))
  BUS --> TR
  TR --> MAP
  MAP --> PG[("Postgres")]
  CALLS --> BRIDGE["Gemini Live bridge"]
  BRIDGE -->|"tool calls, short allowed list"| GATE["Gate"]
  BRIDGE -->|"finished sentences, call summary"| SESS["Case session"]
  BRIDGE -->|"spoken output"| RED["Redaction: a code is never spoken"]
  CALLS -->|"handoff"| MODE["Case in person mode, call rings in the inbox"]
  CALLS --> BUS
```

| Point | Detail |
|---|---|
| Paths and port | The layer serves the frontend's paths under `/api/v1` on port 4000. The native stream is `/api/v1/engine/stream` |
| Door codes | Sent as `vault:` handles, which the frontend already shows as protected |
| Repair updates | Owner decisions emit `approval.updated`. Jobs emit `job.updated`. Both carry the same record shape as bootstrap. |
| Browser-only actions | Some case board actions still edit local state, including priority and team reassignment. |


## 11. Owner-approved repair

A guest message opens or updates the case and its needs. For a new routine repair, intake can save a short receipt and send it to the guest chat before the live planner finishes. The receipt leaves the substantive reply due. The planner selects a vendor and specifies the proof required to finish the job. If the guest reports an unpriced problem, the technician supplies the quote. The guest gives permission to enter the flat separately from the owner's spending decision.

| Action | What the engine records |
| --- | --- |
| Owner approves, declines, or requests a call | The property endpoint checks the actor's property scope. Monetary approval requires step-up confirmation. A callback keeps the decision open. A decline prevents the pending job from starting. |
| Approved work resumes | A decision event wakes the waiting session. The gate rechecks the unit, owner, quote and applicable limits before it creates the job. Each quote in a multi-property request retains its own decision. |
| Vendor accepts and reports completion | The vendor acts on the raw ticket ID. Job display IDs can differ from ticket IDs. A note or photo counts according to the job's proof requirement. A photo uploaded before completion remains visible as a progress update. |
| Guest receives the outcome | Once linked repair work is proven, the guest is asked whether the repair worked. During staff takeover the same update becomes a suggested reply in the inbox. The need can stay open until the guest confirms. |

Reloading the browser reads these records from PostgreSQL. The repair API test submits guest text through the normal browser endpoint, uses a scripted model, submits the owner and vendor actions over HTTP, fetches the persisted photo, and checks both automatic replies and staff takeover. The browser recording tests the actual controls. The live Gemini run also showed that a planner can request a property-manager handover before proposing the vendor job. A handover approval applies only to that handover.

See [repair workflow tests](../tests/test_repair_workflow.py) and [consent gate tests](../tests/test_repair_consent.py).

### Who prices an unquoted repair

The guest describes the problem. The planner consults the vendor directory and requests an estimate from an eligible technician. The request starts with no spending authority. The technician accepts it, enters a total and describes the work it covers. The vendor endpoint records the estimate with the technician’s identity on the original job. The property’s consent policy determines who can release the work. The owner sees the price, scope and vendor before deciding an over-limit quote. For an occupied flat, the technician can request entry for a specific visit. The guest answers separately from the owner. The consent record identifies the stay, job, quote and vendor. Once the required decisions are in place, the same job proceeds to work, proof and guest confirmation.

After approval, the guest chat reports which firm can proceed. The technician requests entry from the open job. The guest answers in that chat using the visit card. The API checks the stay and decision ticket together. The guest and technician screens receive the saved decision over the live event stream. Each card carries a revision so that an older pending update cannot replace a saved answer. Completion with the required proof dismisses the technician's drawer and prompts the guest to confirm the repair.

After recording proof, the worker checks whether it can close the case before it creates a handover for a slow model turn. Open needs, promises, tickets or an outstanding guest reply keep the case open. If a team handover already exists, a member of the assigned team can complete it with a staff note. That ticket update wakes the worker to check the same closure conditions again.

## 12. Operational investigation

Services and admins can submit a plain report to `POST /api/v1/events` with `kind: operational_message` and `text`. Asset and reservation references are optional. The same worker investigates unstructured external advisories and plain reports on the external communication routes. The worker keeps the source event and its dedupe key. `GET /api/v1/events` and `GET /api/v1/events/{id}` expose the saved decision, cited records, owner, question or next step, review history and handover ticket ID. The admin stream signals `investigation.updated` when the saved decision changes.

The first live model call selects a small set of locations and read types from matching portfolio labels. The backend validates every selected location and applies organisation scope and read limits. It reads open work, stays, equipment observations, property knowledge and mailbox evidence only in the selected areas. The second model call compares the incoming report with those records. It chooses a disposition, cites record IDs and proposes a next move. The backend stores the evidence shown to staff with its source and available timestamps. The model receives appointment windows without guest contact details. The intake removes known credentials and masks direct contact information in the model payload.

An unambiguous update to existing work can add an internal observation to the matching open ticket or fault. New work, conflicting facts, an unclear target or a sensitive report creates a standard team handover in the work queue. The handover carries the next step or specific question and the evidence that explains it. A report that needs no action keeps its disposition on the event. A provider timeout or invalid response creates a human review with the available scope. An event can be redelivered without creating a second handover.

The owning team and Central Ops can retry with a verified correction, link a confirmed open target, record a decision that no action is needed or resolve completed work with proof. `POST /api/v1/events/{id}/investigation/review` checks the review permission each time. Resolving a sensitive report requires step-up authentication. A retry uses the same source event and updates its open handover. Resolution with proof requires a proven job that matches the linked target and meets its proof requirement. Photo proof must reference a stored image upload. An operator can resume a confirmed case or fault through the existing engine, which applies its usual permissions. Sensitive and person-owned work stays on its existing human response path. Guest messages, vendor dispatch, access and booking changes stay behind their existing permissions.

See [operational investigation tests](../tests/test_operational_investigation.py).

## 13. Peak-season planning

The protected hourly operations sweep queues one planner run. Confirmed checkout, a new booking, a changed booking window, a booking move or cancellation, a worker decline or absence, and job proof can request an earlier scoped run. The administrator can also run one through `POST /api/v1/operations/plan/replan`. `GET /api/v1/operations/plan` reads the resulting tickets, windows, workers, blockers, proof and decision history.

The same calendar covers departure cleaning, pre-arrival checks, maintenance required before an arrival, and older unproven jobs. A scheduled departure supplies a planning bound. A checkout event or a completed stay in the property management system establishes vacancy, and the projection shows an exact checkout timestamp when a confirmation event supplies one. Work fits the available shift and ends at least 30 minutes before the next arrival. A required repair must finish before the clean, and the pre-arrival check requires proven completion of both. A repair waiting for parts stays visible as a blocker. Staff record a note for the pre-arrival check and upload a photo for the clean.

Code generates feasible schedules using the existing directory, trade and skill records, vendor and worker shifts, time off, active jobs, travel between units, and provider capacity. A configured model selects a schedule and supplies the recorded reason. The enabled offline policy uses the first feasible schedule and labels its run `offline-policy`. With the offline policy disabled, a provider outage records a run for review. A scope without open planning work records no change and skips the model call. The planner refreshes demand and recomputes available schedules under a PostgreSQL transaction lock before committing the selection. PostgreSQL excludes overlapping planner reservations for both the person and the unit. A booking or absence can release an affected commitment. Work already started stays assigned for staff follow-up.

When required work has no feasible slot, the planner opens a Central Ops handover due for immediate review. It records the blocked jobs, reasons, latest work deadline and the on-shift Central Ops lead when available. The lead can confirm more qualified cover or a different arrival window, record the confirmed change, then replan the affected flat. Central Ops uses the existing handover completion with a staff note to record the decision. Repeat runs keep one open handover per affected arrival. A replan clears an open handover when the blockers clear.

Worker actions use the current offer generation. The vendor route checks the assigned actor, current vacancy, earlier proof and the remaining time before work starts. It reserves the actual start and duration. The existing proof endpoint stores a report of completion and checks the required evidence before recording readiness. A checkout retry preserves the original event and cannot open a second clean for the same departure. A repeated manual run with the same idempotency key returns its recorded run.

A joint late-checkout approval can move an existing departure clean. The move and its undo check the current worker and flat calendar under the same lock. They update the scheduled checkout and reserved cleaning slot together, then queue a replan for the flat. The scheduled checkout still needs actual vacancy confirmation before work starts.

To reproduce the two-flat scenario in a separate demo database, generate the alternate pack with `python backend/scripts/prepare_peak_planning_pack.py` and load the printed path with `POST /api/v1/sim/load`. It starts at 10:00 Berlin time on 28 November 2026. The timeline is empty so operators, workers and the authorised booking feed supply the scenario events themselves.

## 14. Inventory and extra-item approvals

The backend tracks two inventory types across `unit`, `building`, and `property` scopes (`inventory_items` and `inventory_allocations`, seeded from pack units and `backend/data/seed.json` via `app/inventory/seed.py`):

- **Building features:** the lift is a unit `in_room` item (slug `lift`), seeded from the unit profile (`_lift_item` in `app/inventory/seed.py`): "no lift" gives an `unavailable` item, any other mention an `available` one, and a unit whose profile says nothing gets no item. `check_inventory` then answers `unavailable` or `not_found`; `not_found` means the agent finds out and promises a time instead of guessing.
- **`in_room`**: items already inside the apartment. When a guest asks whether an item exists (`inventory_request` playbook + `check_inventory`), the agent answers directly from stock without creating a ticket or approval.
- **`extra`**: items kept in building/property storage (such as baby cots, extra linen, or portable fans) that can be requested on demand via `request_extra_inventory`.

```mermaid
flowchart LR
  ASK["Guest asks for item"] --> CHK["check_inventory (unit -> building -> property)"]
  CHK -->|"in_room available"| ANS["Answer guest directly"]
  CHK -->|"extra available"| REQ["request_extra_inventory"]
  REQ --> HLD["Hold stock in inventory_allocations"]
  HLD -->|"requires_approval = true"| OWN["Gate asks property_manager (owner_consent)"]
  HLD -->|"requires_approval = false, or missing_restock"| FUL["Approve & open delivery job"]
  OWN -->|"approved (freshness rechecked)"| FUL
  OWN -->|"declined or expired"| REL["Release hold & restore quantity_available"]
  FUL --> RET["Reusable items auto-returned on checkout or stay cancellation"]
```

- **Missing standard items:** the split sets the `missing_item` flag on a need when the guest says towels or bed linen are missing ("no towels", "keine Handtücher", "mancano asciugamani"). On such a need, `check_inventory` returns `missing_restock` for an essential extra (`ESSENTIAL_SLUGS` in `app/inventory/service.py`), and `request_extra_inventory` runs without owner approval for up to one set per guest. It opens a restock job for the cleaning partner and returns `restock: true` and `deliver_by`; the guest gets `inventory_restock` (an apology and the time). A plain request for extra towels still asks the owner.
- **Scoped API:** `/api/v1/inventory` exposes item CRUD, stock inspection, and allocation management.
- **Seed/reset safety & worker recovery:** `seed_database()` and `reset_database_identities()` acquire PostgreSQL advisory activity locks (`db.activity(exclusive=True)`), and `events/worker.py` requeues in-flight event batches if a worker task is cancelled during maintenance.

See [inventory tests](../tests/test_inventory.py) and [event recovery tests](../tests/test_event_recovery.py).

## 15. Operational Auto-Ontology

The native Operational Auto-Ontology (`backend/app/ontology/`) turns messy operational notes, policies, and pack records into a steward-certified decision graph using a **Discover → Certify → Ground → Learn** lifecycle on the existing Postgres + FastAPI + Gemini + ClickHouse stack:

```mermaid
flowchart TB
  SRC["Scrubbed Sources: HOW_WE_WORK.md, knowledge, units, emails, facts"] --> DIS["1. Discover (POST /api/v1/ontology/discover, Gemini Tier 3 + offline fallback)"]
  SEED["ontology.seed.json (loaded idempotently in load_pack & make seed)"] --> DB[("Postgres: ontology_predicates, ontology_systems, ontology_edges")]
  DIS -->|"draft & disputed only"| DB
  DB <--> CER["2. Certify (POST /api/v1/ontology/{kind}/{id}/certify, ontology:certify)"]
  DB -->|"certified only"| GRD["3. Ground (Tier-0 per-org in-memory cache)"]
  DB -.->|"disputed warnings & guardrails"| ASS["Layer-2 Assist Panel"]
  GRD --> SNA["Fact Snapshot & Dynamic Vocabulary"]
  GRD --> HR9["Gate Hard Rule 9 (unit -> building -> property -> city ownership)"]
  GRD --> CAS["Tier-0 Cascades (blocks/mutates/spawns tickets, holds messages, blast-radius re-rank)"]
  GRD -.-> MCP["Read-only MCP JSON-RPC (/mcp)"]
  OPEN["Open-lane / takeover traces"] --> LRN["4. Learn (POST /api/v1/ontology/learn)"] -->|"draft predicate/edge + paired playbook_rule"| DB
```

- **Learn writes a proposal whole:** the model's predicate, edge and rule are written together in a savepoint. A proposal whose rule names no `when` leaf for its predicate, or that fails rule validation, is rolled back and the code baseline is written instead (`model: offline-ontology-learn`, `rejected: [...]`). A baseline that still fails returns 422.
- **Safety invariant:** Only **`certified`** ontology rows can enter `FactSnapshot`, dynamic `vocabulary.py`, Gate Hard Rule 9 (`_building_runs_heating_detail`), or Tier-0 cascades (`run_cascades`). **`draft`** and **`disputed`** rows never auto-act; disputed items and `never_guest_action` guardrails appear as warnings in the Assist Panel alongside certified system contacts.
- **Certification side effects:** Certifying a `disputed` predicate resolves the backing `facts` row (`conflicting → confirmed`), proposes `knowledge_fixes` for losing sources, re-backtests and unblocks any paired `draft` `playbook_rules` linked via `ontology_predicate_id`, invalidates the Tier-0 cache immediately, and logs `ontology.certify` to ClickHouse `decision_log`. Open cases on the fact's flats that told a guest "we are finding out" get a staff note in their session, their hand-over tickets for those needs cancelled and a background `timer` event (`certified:{predicate}:{case}`) so a turn answers from the confirmed fact. A later reply with a confirmed `fact_answer` for that need marks the earlier "finding out" promises kept. Retiring any item acts as an immediate kill switch.
- **REST & MCP surface:** Admin endpoints live under `/api/v1/ontology/*` (`summary`, `predicates`, `systems`, `edges`, `{kind}/{id}/certify`, `discover`, `learn`, `unit/{unit_id}/effective`). A read-only JSON-RPC 2.0 MCP endpoint at `/mcp` exposes `get_system_ownership`, `list_certified_predicates`, `get_operational_edges`, and `list_disputed_items`.

See [ontology tests](../tests/test_ontology.py).

## 16. Weather before arrival

The plan left the weather task out (section 2). It is now a protected check, `weather_watch`, that runs every three hours and in the startup sweep. It wakes the agent; the agent decides what to do.

```mermaid
flowchart LR
  CHK["weather_watch: arrivals in the next 36 h"] --> FC["Forecast for the flat's city, first nights"]
  FC --> SIG{"cold, ice, snow, heat, storm, heavy rain?"}
  SIG -- no --> NONE["Nothing"]
  SIG -- yes --> FIND["Finding, deduplicated per stay and signals"]
  FIND --> NEED["Case need weather_prep"]
  NEED --> AG["Agent: get_weather, get_climate"]
  AG --> T{"Smart thermostat?"}
  T -- yes --> SET["set_climate heat 21 °C, early enough for check-in, never before the guest in the flat leaves"]
  T -- no --> CHECK["Warm-up check for the city's Property Management team"]
  AG --> TIP["One tip to the guest when snow, ice or a storm changes their arrival"]
```

| Piece | Where | Notes |
| --- | --- | --- |
| Forecast | `app/integrations/weather.py` | `WEATHER_MODE=fixture` (default, `config/weather.fixture.json`), `live` (Open-Meteo, no key; only city coordinates are sent) or `off` |
| Thermostats | `climate_devices`, `app/adapters/climate.py` | Mock devices from `config/climate_devices.seed.json`. Each warms the flat at its own rate, so floor heating and storage heaters must start hours ahead. A program with a later start is stored and takes over at its time |
| Tools | `app/tools/climate.py` | `get_weather` and `get_climate` read. `set_climate` changes and goes through the gate at level `notify` with undo |
| Hard rule 10 | `app/gate/hard_rules.py` | No climate change while another guest is in the flat. The agent plans from their check-out instead |
| Playbook | `app/playbooks/seed/weather_prep.json` | Found by the scheduler only, never from a guest's words. Proof is a device reading, a staff note or a proven check |
| Without a model | `h_weather_prep` in `app/agent/offline.py` | The same decisions in code |

On the pack at the snapshot (Sat 10:00), the check finds four arrivals. Kanalblick Loft's slow floor heating is scheduled from the 11:00 check-out. Stadtbahn Studio's storage heaters start at Sunday's 10:00 check-out, and the guest hears the flat is fully warm by about 16:15. Hofgarten Family 7 has building heating and no thermostat, so the Vienna team gets a warm-up check. Lindenhof Studio 11 sits in a building with an open heating fault, so the agent leaves it to that fault's owner.

See [weather tests](../tests/test_weather_watch.py).

## 17. Private operator work and assignment lessons

The support inbox shows a guest thread alongside a private operator conversation. Each operator chat belongs to one staff identity and carries its case or reservation scope. A turn looks up guest commitments, the next arrival for that unit, or selected tickets. Its progress events, answer and record references appear in the private panel. The guest receives messages through the existing guest conversation flow.

The planner checks selected tickets against the same calendar used by the Day Planner. A proposal lists a worker and time for feasible jobs and a reason for every unresolved job. Applying a proposal checks the current tickets, calendar and permissions. A saved offer still requires the worker's acceptance. The UI also supports an explicit assignment request for the selected tickets.

Day Planner → Work shows team handovers and the evidence for their assignment. New kinds of coordination work use a subject and action grounded in the guest report. A lead can record a one-ticket correction or identify a practice for that property. The learning review considers property-scoped corrections with a matching acceptance and completion observation. The scheduler and the manual review button call the same review service. The default policy requires matching, proven corrections on three independent stays. The lead reviews the evidence before activating the lesson. A subsequent matching ticket reads the approved lesson, verifies current coverage and cites the source ticket. Jobs outside the lesson's property and work type retain their own routing. Reuse changes the team that coordinates the work. The system still requires separate approval and proof for field work.

The 02:00 Europe/Berlin job reviews recorded assignment corrections. It does not retrain the language model. Admins can start ontology discovery. A specific correction to a rule that actually fired can also produce a draft property-scoped concept and linked rule. The evidence comes from facts recorded in that decision, and replay compares historical tool choices for the same property. A human certifies a new concept before it can participate in routing.

The reproducible demo inputs are in `backend/tests/fixtures/six-milestones.json`. The comparison uses the same guest wording at two properties, plus a different kind of lock at the original property. Browser tests must observe the stored assignment, its source and the guest's actual message.

### Run the two demo cases

Open `/demo?mode=six-milestones`. The guest and field worker each have a phone. The center Safari pane has the inbox, owner portal and planner.

- For the mixed repair, select Sarah Whitfield at Lindenhof Balcony 21. The report opens a plumbing estimate and a separate lock ticket. It also updates the existing departure clean. The technician enters the quote and the owner approves it in the portal. The lead can then select all three tickets in the private inbox. The scheduler checks the approved vendor and the actual next arrival. A clean can receive a slot after the repair. Its worker still needs the repair completion before starting it.
- For learning, open the lock ticket in the planner and choose whether the correction applies once or to the property. Have the receiving team accept it and record the completed work. Run the review and inspect the evidence. After approval, use Camille Moreau for a new report at the same property and Henrik Lund for the other-property control. The [operating lesson guide](operating-lessons.md) describes the checks and their limits.
- For a back-to-back turnover, open `/demo?mode=peak-season` and select Kanalblick Loft. The 28 November pack has Tobias checking out at 11:00 and Carlos arriving at 15:00 Berlin time. The planner reserves time for both a clean and a dependent arrival check.

## 18. Stay lifecycle & declarative device readiness

Pre-arrival and post-departure device checks run through a **single generic Stay Lifecycle Watcher** (`stay_lifecycle`, every 15 minutes) paired with **declarative playbook triggers** (`PlaybookBody.triggers`) so adding future before/after workflows requires only a playbook JSON rather than new scheduler/routing plumbing.

```mermaid
flowchart LR
  TRIG["15m tick OR stay time change\n(early check-in, late check-out,\nguest checkout, arrival)"] --> WATCH["Stay Lifecycle Watcher\neffective_checkin_at /\neffective_checkout_at"]
  WATCH --> GUARD{"Post-departure &\nflat still occupied?"}
  GUARD -- "≤ 30 min" --> DEF["Defer to next tick"]
  GUARD -- "> 30 min" --> OVR["Emit live overstay finding\n→ Guest Comm"]
  GUARD -- "no (or pre-arrival)" --> SUB["Match active playbooks\nwith matching triggers"]
  SUB --> CHK["Run check_tool in code\n(get_unit_devices: locks +\nclimate + unit_sensors)"]
  CHK -- "ok = true" --> NOOP["No finding (0 LLM calls)"]
  CHK -- "issues found" --> FND["Deduped finding → live/bg queue\n→ device_readiness playbook\n→ Ontology + Gate → proper owner"]
```

| Piece | Where | Notes |
| --- | --- | --- |
| Sensors & timestamps | `unit_sensors`, `reservations.{approved,actual}_{checkin,checkout}_at` | Migration `0012_stay_lifecycle_and_sensors`, seeded from `config/sensors.seed.json` |
| Unified sweep & tool | `app/devices/sweep.py`, `app/tools/devices.py` (`get_unit_devices`) | Aggregates `locks`, `climate_devices`, `unit_sensors` and resolves ownership via `ontology.ground.system_owner` |
| Stay Lifecycle Watcher | `app/stays/lifecycle.py`, `app/scheduler/handlers/stay_lifecycle.py` | Single watcher + `record_stay_time_change()` for instant reaction on early check-in, late check-out, or actual checkout |
| Declarative triggers | `PlaybookTrigger` in `app/playbooks/schema.py`, `app/playbooks/seed/device_readiness.json` | Subscribes to `stay.before_arrival` (4h lead) and `stay.after_departure` (15m delay / instant on checkout) |
| API & tools | `app/api/devices.py`, `POST /api/v1/guest/checkout`, `update_stay_times` tool | Inspect devices, patch sensor telemetry, or record early check-in / late check-out / checkout live |

See [stay lifecycle & device tests](../tests/test_stay_lifecycle_devices.py).
