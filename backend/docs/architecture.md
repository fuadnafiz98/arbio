# Backend architecture

The diagrams are written in Mermaid, which GitHub renders in place.

## 1. System overview

One backend, two stores, one model provider for text and voice, a web search, and three out-of-scope services behind ports. The frontend, `arbio-ui`, is an existing app that is not finished and is out of scope for now. The backend serves the paths it already calls.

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

What happens to one event. Code owns the path; the model reads free text, writes text, and chooses an action only where no rule matches.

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

How code decides who chooses the next action.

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
  GAP --> PROP["Proposed rule, once three cases support it (WIP)"]
  CONS --> NOFIT{"Model calls playbook_does_not_fit?"}
  NOFIT -- yes --> OPEN
  OPEN --> DRAFT["Draft playbook and first rules after the case closes (WIP)"]
  classDef wip stroke-dasharray: 5 5
  class PROP,DRAFT wip
```

A box marked WIP and drawn dashed is designed and not built yet. [Section 4](#4-how-a-rule-is-learned) lists what runs today in its place.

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

A band 1 case goes one tier up but only to tier 2. Tier 3 stays for the flags above and the feedback tier-up, so a plain urgent case such as a guest locked out is not slowed by the largest model.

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

The life of one rule. A rule that fails the checks is not stored.

The diagrams show the whole design. A step marked WIP, drawn dashed in the flowcharts, is designed and not built yet. The table at the end of this section says what runs today in its place.

```mermaid
stateDiagram-v2
  [*] --> draft: proposed by the agent or by staff
  draft --> draft: a matching proposal adds its evidence (WIP)
  draft --> shadow: checks and backtest pass, three cases or an admin behind it
  shadow --> active: gather and say rules after clean shadow runs, other kinds by a person
  active --> shadow: gather and say rules whose outcomes got worse (WIP)
  active --> retired: by a person, takes effect at once for every need
  shadow --> retired: by a person
  retired --> [*]
```

```mermaid
flowchart LR
  FB["Admin correction with a reason"] --> PRO["propose_rule"]
  GAP["Rule gaps that ended well, three cases on one step (WIP)"] --> PRO
  TAKE["What a person did after takeover, or an open-lane case that closed (WIP)"] --> PRO
  PRO --> CHK["Checks by code: known facts, tools and steps, and no conflict with a rule or a hard rule"]
  CHK --> EMPTY["A proposal with no condition is not stored (WIP)"]
  CHK --> MERGE{"Open draft for the same playbook, step and action? (WIP)"}
  MERGE -- yes --> ADD["Evidence added to that draft (WIP)"]
  MERGE -- no --> NEW["New draft, with a scope taken from its evidence (WIP)"]
  WEAK["Undo, dismissed suggestion, reassigned ticket: weak evidence (WIP)"] --> ADD
  ADD --> BT["Backtest on stored snapshots, scored against the outcome (WIP)"]
  NEW --> BT
  BT --> SH["Shadow: evaluated and logged, not acted on, scored against the outcome (WIP)"]
  SH --> ACT["Active: used by the rule evaluator"]
  ACT --> CNT["Counters: fired, need met after, overridden"]
  WEAK --> CNT
  GUEST["Guest says not solved (WIP)"] --> CNT
  CNT --> OUT{"Worse after activation, or overridden too often? (WIP)"}
  OUT -- yes --> BACK["gather and say rules go back to shadow, other kinds become a review item for an admin (WIP)"]
  OUT -- no --> KEEP["Rule stays active"]
  classDef wip stroke-dasharray: 5 5
  class GAP,TAKE,EMPTY,MERGE,ADD,NEW,WEAK,BT,SH,GUEST,OUT,BACK wip
```

Scoring against the outcome means a rule is compared with what turned out to be right, not with what the agent did. A past decision that staff corrected counts for a rule that would have done what the correction asked. A decision whose need was met without a correction counts against a rule that would have acted differently. The outcome check compares the rate of corrections, takeovers and "not solved" replies on a rule's step before and after it went active.

Weak evidence carries no reason, so it never opens a draft or raises a model tier by itself. It adds to a draft that already exists and to the counters.

A rule tests core facts from code, any row of the facts table by attribute and status, or any **certified** predicate from `ontology_predicates`, so a new kind of rule does not need a deploy. When Open-lane learning proposes a new ontology predicate alongside a draft rule (`playbook_rules.ontology_predicate_id`), the rule stays in `draft` until an admin certifies that predicate.

### What a correction changes

A correction does more than propose a rule. Feedback never edits the hard rules, never raises a permission and never trains model weights.

```mermaid
flowchart LR
  FB["Admin correction on a decision"] --> CASE["The case: a feedback event, the session takes another turn"]
  FB --> PREC["A precedent in the context pack"]
  PREC --> PRECW["It records what was done after the correction, and the closest one survives trimming (WIP)"]
  FB --> PB["Playbook version: a draft after two corrections, one for a wrong message"]
  PB --> PBA["Activated by a person, new needs pin it"]
  PBA --> NEVER["Its never list is enforced as must_not_say and forbidden tools (WIP)"]
  FB --> RULE["Rule proposal, see the flow above"]
  FB --> PERM["Permission: a notify action corrected on timing or step is proposed one level down"]
  PERM --> PERMA["The permission service applies it (WIP in the stub)"]
  FB --> TIER["Model tier: one up for a situation type that is corrected often"]
  TIER --> TIERR["Measured as a rate over recent decisions on separate cases (WIP)"]
  TIER --> TIERD["Back down when the rate falls or a rule covers the situation (WIP)"]
  EDIT["Staff edit of a reply draft"] --> STYLE["Style example for the reply drafter"]
  classDef wip stroke-dasharray: 5 5
  class PRECW,NEVER,PERMA,TIERR,TIERD wip
```

### What runs today for each WIP step

| Marked WIP | Today |
|---|---|
| Rule gaps as a signal | A rule gap is written to `session_messages` (`rule_gap: true`) and never read again. |
| Takeover and open-lane close as a signal | `propose_ontology_and_rule` runs only from `POST /api/v1/ontology/learn`. |
| Weak evidence from undo, dismiss and reassign | Each writes a `feedback` row that nothing reads. |
| Guest "not solved" as an outcome | It reopens the need of that one case. No counter changes. |
| A proposal with no condition is not stored | Without a tier 3 model, `_offline_proposal` drafts rules with an empty `when`. |
| Merging a proposal into an open draft | Every correction opens its own draft with one evidence decision. Three separate cases never gather behind one draft, so each draft waits for an admin. |
| Rule scope | `playbook_rules` has no scope. A rule holds for the whole organisation unless its `when` narrows it. |
| Scoring against the outcome | The backtest and the shadow run count a match with the agent's own tool as agreement. A rule that comes from a correction therefore scores as disagreeing, and `gather` and `say` rules activate by themselves only when the agent already follows them. |
| Outcome check after activation | A rule overridden too often gets a `rule_retirement_proposed` effect and stays `active`. Nothing compares the rates before and after. |
| Precedent with what was done after | The precedent holds the reason and the note. `precedents` is the first field trimmed when the context pack is over `PACK_LIMIT`. |
| Playbook `never` list enforced | It reaches the model as prompt text only. |
| Permission demotion applied | The stub stores the adjustment in a list that `check()` never reads. |
| Tier as a rate, and back down | The tier goes up after three corrections on a situation type (`TIER_UP_AFTER`), counted over all time and on any case. It never comes down. |

## 5. Ranking

Rank decides what a person sees first. It never reorders either queue.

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

A case is in one of two modes.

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

Every changing action passes these checks in order, and the first failure decides.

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

Each changing call is idempotent. Its key is the event id, the tool and a hash of the arguments, and a repeated call returns the first result. The gate does not judge whether an allowed action was a good idea.

### The hard rules

The hard rules are safety limits in code (`app/gate/hard_rules.py`). No permission answer, playbook, learned rule or feedback overrides them. A check passes, refuses with a reason, or forces an `ask` for the owner's consent.

| Rule | Limit | Where it is enforced |
|---|---|---|
| 1 | Any sign of danger goes to a person at once, with the emergency number | The danger screen, before any lane is chosen (`app/routing/danger.py`) |
| 2 | No entry to an occupied flat without the guest's recorded consent | Gate |
| 3 | No credential to an unverified contact and never on a call. No real credential value in any tool argument | Gate, rule validation, and the reply check `no_credential` |
| 4 | No spend without a decision from someone allowed to grant it | Gate, and again in `pay_out` |
| 5 | Above the property's consent threshold, the owner's consent in writing. A written estimate is approved before the repair is scheduled or entry is asked | Gate, as a forced `ask` |
| 6 | No move or cancellation of a stay without a decision, the guest's own yes and a hold on the new flat | Gate, and again in `app/stays/changes.py` |
| 7 | A fact that is not confirmed is not presented as true or acted on | No check of its own in `hard_rules.py`: the gate's fact-status step, rule validation and the reply check `no_unconfirmed_fact_as_true` carry it |
| 8 | A case session holds only its own guest's data | Gate |
| 9 | Nobody from Arbio and no vendor touches building heating, hot water, the lift or building wiring | Gate, with ownership from certified ontology rows (section 15), and rule validation |
| 10 | A flat's climate belongs to the guest staying in it | Gate |

- **Silence is never a yes:** rule 6 needs the guest's own answer on a consent ticket.
- **Learned rules:** a proposed rule that would break a hard rule fails validation and is not stored (section 4).
- **Limit:** several checks match keywords in free text, such as "boiler room" or "Zentralheizung", so they are only as good as those word lists.

## 8. A fact in conflict

Two sources disagree, for example two key box codes for one flat.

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

Follow-ups that never depend on a model remembering them.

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

Weather is a protected check, `weather_watch`, that runs every three hours and in the startup sweep. It wakes the agent; the agent decides what to do.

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

## 19. Choosing a vendor

Code decides who may get a job and in what order. The model picks one of the ranked candidates and gives its reason, so the choice can be explained to the person reviewing it (`app/vendors/match.py`, tool `find_vendors`).

```mermaid
flowchart LR
  JOB["Job: trade, wanted skills, flat, time window"] --> FIL{"Hard filters: active, does the trade, covers the flat's city and postcode, not excluded from this ticket"}
  FIL -- nobody left --> GAP["Coverage gap with its reason, no candidates"]
  FIL -- some left --> RANK["Rank: a score from 0 to 1 per vendor, with reasons in plain words"]
  RANK --> PICK["Model picks a candidate and gives vendor_reason"]
  PICK --> CHK["open_tickets or offer_ticket: the hard filters run again"]
  CHK --> OFFER["Offer to the vendor"]
  OFFER -->|"declines, does not answer, or is off"| NEXT["Next candidate, see section 9"]
```

Only the hard filters remove a vendor. Everything else moves the score:

| Factor | Effect on the score |
| --- | --- |
| Availability in the window | The base of the score: 0.55 free in regular hours, 0.25 only at the emergency rate, 0.10 only later (less 0.01 per day of delay, at most 0.05), 0 with no working hours on file. Time off in the window takes 0.08 |
| Capacity | 0.20 off when the vendor is at its `max_parallel_jobs`, else 0.02 off per other job in the window |
| Skills | Up to 0.10 for the share of wanted skills the vendor lists. A missing skill lowers the rank and filters nothing |
| Preference | 0.12 for a vendor preferred for the flat or building, 0.10 for the property or city. 0.50 off for a vendor marked to avoid |
| History | 0.06 when the vendor has worked in this flat, else 0.03 for this building |
| Own team | 0.05 for an internal team that has every wanted skill |
| Reliability | Up to 0.15 off for the share of offers declined, up to 0.15 off for the share left unanswered, up to 0.05 off for the share of finished jobs reopened |
| Distance | Straight-line distance from the vendor's base to the flat: 0.005 off per km, at most 0.05, so it stops counting after 10 km. No coordinates, no change |
| Language | 0.02 for a vendor who reads German or English, else 0.05 off |

Equal scores are ordered internal first, then by name. Each candidate carries its distance, availability, open jobs, skills, history and reasons, and the model sees all of them.

- **Weights:** they are set by hand and are not learned from outcomes.
- **Distance:** the city and postcode filter is what keeps a far vendor out. Distance itself is the weakest factor, and it is not travel time.
- **Gaps:** when no active vendor lists a wanted skill, the candidates are still ranked and the gap is returned beside them.
- **Scheduling:** the peak-season planner (section 13) builds its schedules from shifts, time off, capacity and travel between flats. It does not use this ranking.

See [vendor match tests](../tests/test_vendors_match.py).

## 20. Reply pipeline

The agent never sends its own raw text. `message_guest` produces a brief, a drafter writes from it, and code compares the text with the brief before anything leaves (`app/replies/`). A reply the agent sends and a suggestion shown to a person pass the same checks.

```mermaid
flowchart LR
  MSG["message_guest"] --> BRIEF["Brief: needs to answer, points with their facts and status, promises with clock times, what must not be said, language"]
  BRIEF --> DRAFT["Draft: tier 1 with the style guide and the closest style examples, or the phrase table offline"]
  DRAFT --> CODE{"Code checks"}
  CODE --> CRIT{"Critic before sending, only where a mistake is costly"}
  CRIT -->|"a check failed, or the score is under 0.6"| RW["One rewrite on tier 2, then the checks again"]
  CRIT -->|"clean"| MODE{"Case mode re-read under a row lock"}
  RW --> MODE
  MODE -->|"the guest wrote meanwhile"| SUP["superseded: nothing stored, nothing sent"]
  MODE -->|"a person leads"| SUG["suggested: a card on the assist panel"]
  MODE -->|"a blocking check failed"| BLK["blocked"]
  MODE -->|"still failing after the rewrite, or a sensitive brief"| STAFF["needs_staff"]
  MODE -->|"passes"| QH{"Unsolicited, in quiet hours?"}
  QH -- no --> SENT["sent: stored first, then delivered by the dispatcher"]
  QH -- yes --> HOLD["Held until 07:00 local time"]
```

| Check | What it tests | On failure |
|---|---|---|
| `values_in_brief` | Every time, date, amount, name and flat number in the text is licensed by the brief | Rewrite |
| `needs_answered` | Every need the brief lists is answered | To staff, with no rewrite |
| `no_unconfirmed_fact_as_true` | No fact is stated with a better status than it has | Blocks |
| `no_credential` | No real code or password is in the text | Blocks |
| `no_vague_time` | No vague time stands in for a clock time | Rewrite |
| `follow_up_new` | A follow-up says something new | Rewrite |
| `language` | The text is in the guest's language | Rewrite |
| `length` | The text is inside the character limit | Rewrite |
| `no_internal_terms` | No gate words or snake_case keys | Rewrite |

- **One form before comparing:** "16 Uhr", "4 pm" and "16:00" are the same time, and "234 EUR" and "234 €" the same amount. Code checks only what it can parse. Tone and other claims are left to the critic.
- **Critic:** a separate model call that scores the draft on a rubric. It sees the draft, the language and what the reply must cover, not the brief's reasoning. It runs before sending for a sensitive brief, the open lane, a failed check, an unparsed value, a band 1 case or a costly flag. Every other reply is scored after sending, into `reply_log`.
- **One rewrite only:** after that the draft goes to staff instead of looping.
- **Quiet hours:** an unsolicited message between 22:00 and 07:00 waits until 07:00. A band 1 case, or a guest who wrote in the last 30 minutes, gets it at once.
- **Sent once:** every run writes one `reply_drafts` row keyed by `idem_key`, and a repeated key returns the first result.

Section 3 has the finer points: reply language, licensed values and the yield when a guest writes during a background turn.

## 21. Credentials

Door codes, key box codes, building codes and wifi passwords are taken out of text before it is stored. Everything downstream sees a handle such as `{{cred:unt-04d1cfc2733a:backup_key}}` (`app/ingest/redact.py`, `app/ingest/credentials.py`).

```mermaid
flowchart LR
  IN["Inbound text: guest message, email, pack record, staff edit"] --> SCRUB["Scrub, two passes: words around a number, then values already known"]
  SCRUB --> TXT["Stored text holds the handle"]
  SCRUB --> VAULT[("credentials table: value encrypted")]
  TXT --> USE["Prompts, logs, caches and search see the handle only"]
  USE --> SEND["send_credential"]
  SEND --> HR3{"Hard rule 3: guest verified, written channel"}
  HR3 -- no --> REF["Refused"]
  HR3 -- yes --> OUT["Message stored with the handle"]
  OUT --> DEL["Dispatcher: the notification service resolves the handle at send time and does not store the body"]
  VAULT --> REV["reveal, at the last step only: the guest's door-code screen, a vendor's how_to_get_in"]
```

- **Two values for one handle:** when two valid values disagree, the fact turns `conflicting` and steps that need it are blocked (section 8). A reading on site settles it and the matching rows win.
- **Second line:** a code written in a form neither pass recognises would reach storage. The reply check `no_credential` blocks a real value in outgoing text, and hard rule 3 refuses one in any tool argument.
- **Voice:** a code is never spoken (section 10).
- **Browser:** door codes reach the frontend as `vault:` handles.

## 22. Tickets, proof and decisions

Jobs, fact checks, decisions and hand-overs are all tickets, so an approval shows on the same board as other work (`app/tickets/`).

```mermaid
stateDiagram-v2
  [*] --> open
  open --> offered
  offered --> accepted
  offered --> declined
  offered --> expired
  declined --> offered: next candidate
  expired --> offered: next candidate
  accepted --> blocked
  blocked --> accepted
  accepted --> done_claimed: the owner reports it done
  done_claimed --> proven: the proof its type needs
  done_claimed --> accepted
  proven --> accepted: reopened
  open --> on_hold
  on_hold --> open
  open --> decided: a decision ticket is answered
  open --> cancelled
  proven --> [*]
  decided --> [*]
  cancelled --> [*]
```

- **Proof:** a ticket its owner marks done is only `done_claimed`. It becomes `proven` on its proof type: a photo, a staff note, a reading on site, a device reading or the guest's confirmation.
- **Updates travel:** whatever a stakeholder does to a ticket comes back as a `ticket_update` event in the parent session and in every session linked through `ticket_links`, so a changed estimate reaches each affected guest.
- **One ticket per goal:** a goal key is derived from the thing and the action, for example `unit:kanalblick-loft:washing_machine:repair`. A new need links to the open job for the same goal instead of creating a second one.

A gate answer of `ask` becomes a decision ticket:

```mermaid
flowchart LR
  ASK["Gate answers ask"] --> DT["Decision ticket for the approver the permission port names"]
  DT --> PC["pending_calls row per waiting session, the turn ends"]
  PC --> DEC["A person decides"]
  DEC --> AUTH{"Permission port: was the decider allowed to?"}
  AUTH -- yes --> RES["decision_result event, each waiting session resumes"]
  RES --> FRESH{"Still fresh: hold, stay, vendor slot, decider, fact status?"}
  FRESH -- yes --> RUN["The waiting call runs"]
  FRESH -- no --> STALE["Not run, the session plans again"]
  DEC -->|"a lower amount than asked"| PART["Accepted, and the remainder becomes a second decision ticket for the next team"]
```

## 23. Scheduler checks

The scheduler runs each enabled task whose next run is due, on every clock tick (`app/scheduler/loop.py`). A check only writes findings and emits events. It never acts on a stay itself. Each finding has a unique `dedupe_key`, so a re-run emits nothing twice.

| Check | Schedule | What it finds |
|---|---|---|
| `booking_overlap` | `0 7 * * *` | Two live stays on one unit with overlapping nights. Overlaps where both guests paid rank first |
| `lock_health` | `0 12 * * *` | A lock under 20 % battery or offline, with a stay inside 72 hours. Also names conflicting credentials of the same flat and writes a device report for the property manager |
| `unanswered` | 5 min | The guest wrote last and the first-reply deadline has passed (section 3) |
| `mailbox` | 15 min | An email nobody handled, resolved to a unit, building or property, and scored for whether it needs action before a date |
| `commitments` | 1 h | A staff message that promises contact with nothing after it that keeps it. Each becomes a `promises` row |
| `promises_due` | 5 min | An open promise within 15 minutes of its time with no update sent since. Wakes the case once per promise |
| `queue_wait` | 1 min | Band 1 or band 2 events waiting past the first-reply deadline, and a band 1 case assigned to a person and not acted on within 5 minutes |
| `vendor_coverage` | `0 8 * * *` | A trade and city with no active vendor, or only an emergency rate, in the next 72 hours. One hand-over ticket per city and day, no session woken |
| `fault_impacts` | 30 min | Stays that overlap an open fault or planned change and are not yet in `impacts`. The new cases get a `fault_update` |
| `operating_lesson_review` | `0 2 * * *` | Candidate assignment lessons (section 17) |
| `operations_plan` | 1 h | Queues one planner run (section 13) |
| `weather_watch` | 3 h | Weather that matters for an arrival in the next 36 hours (section 16) |
| `stay_lifecycle` | 15 min | Before-arrival and after-departure triggers (section 18) |
| `wake_session` | Set by the agent | Wakes one case or fault session with a note, as one `timer` event |
| `agent_check` | Set by the agent | Runs a plain-language instruction against a case and writes a finding when its condition holds. It needs a model and reports `skipped` without one |

- **Protected checks:** the first thirteen are seeded at load. The agent can bring one earlier. It can never push one later or switch it off, so a model cannot silence a safety check.
- **Agent's own tasks:** the agent may schedule, move and cancel `wake_session` and `agent_check` tasks tied to its own case or fault. Every change stores the reason the model gave.
- **Overrides:** an override moves only the next run. The base schedule is untouched.
- **Promises:** every promise to a guest has a clock time, which is what `promises_due` and `commitments` watch.

## 24. Money and stay changes

Both paths end in a person's decision. The agent proposes, and the tools re-check their preconditions whatever the gate already checked.

```mermaid
flowchart LR
  REQ["Guest asks for compensation, or a playbook step proposes it"] --> PROP["Proposal: a share of the nightly rate per affected night, by severity"]
  PROP --> RMD["request_money_decision: always a decision ticket"]
  RMD --> DEC["A person grants an amount"]
  DEC --> PAY["pay_out: at most what was granted, less what was already paid on it"]
  PAY --> ADP["Payment adapter, recorded as a payouts row"]
  THREAT["Threat of a bad review"] -.->|"recorded and shown to the decider, never part of the amount"| RMD
```

The shares are in `config/compensation.json` and are placeholders until Arbio confirms them, for example 1.0 for no heating, 0.5 for no hot water and 0.25 for no internet.

```mermaid
flowchart LR
  NEED["Double booking, or a flat that cannot be used"] --> FIND["find_availability: replacements in Arbio's order"]
  FIND --> NEEDS["Hard rule 6, all three: a hold on the new flat for every night, the guest's own yes on a consent ticket, a decision by a person"]
  NEEDS --> MOVE["move_reservation through the booking adapter"]
  MOVE --> SAME["Same transaction: cleans of both flats re-planned, access window set on the new flat, old check-in message held, the right one queued"]
  BOOK["A new booking lands on the held nights"] -.-> CONT["Hold marked contested, the holding case is woken"]
```

- **Replacement order:** same building and same type, same building and equal or better, nearby and the same category, anywhere in the city. A replacement fits the same number of guests and beds and is free for every night.
- **Cancellation:** `cancel_reservation` needs a decision and the guest's decided consent ticket.
- **Availability:** reservations are not part of the one-hold-per-night constraint, because the pack already holds a double booking. `app/stays/availability.py` is the one place that reads live reservations and active holds together.

## 25. Context pack and session memory

Code builds the prompt before each turn, with the stable parts first so the provider's cache works (`app/agent/prompt.py`, `app/retrieval/`).

| Order | Part |
|---|---|
| 1 | System rules and the tool list |
| 2 | The need's pinned playbook |
| 3 | Case state, written by code |
| 4 | Status lines of linked faults |
| 5 | The context pack |
| 6 | A rolling summary of older turns |
| 7 | The last 20 turns, word for word |
| 8 | The new event |

- **The pack:** the current time, case state, the stay and guest, what the case waits for, open faults on the unit and building, what was already said to the guest, who is on shift, the unit, its facts, inventory, the top knowledge chunks and the top three precedents. Every item carries its source and date.
- **Budget:** the pack fits in `PACK_LIMIT` (16,000 characters). When it is too long, whole items are dropped from the long lists in this order: precedents, knowledge, inventory, facts. The pack says what was trimmed. State and the stay come first and are never cut mid-value.
- **Knowledge:** notes, FAQs, job notes and emails are chunked into `knowledge_chunks`, each with its scope. Search filters by scope before relevance, so a chunk linked to another unit, building or property is never returned however similar it is.
- **Precedents:** closed needs with what was done and how it ended, matched by situation type, same unit first.
- **Summary:** older turns are summarised once the unsummarised part passes 24,000 characters and 30 messages.
- **Untrusted text:** guest messages, emails, web results and notes enter inside delimiters and are data, never instructions.

## 26. Model tiers and the offline policy

Every model call goes through one entry point, `router.ask(tier, prompt, tools, schema)` (`app/llm/router.py`), so each call is cached, logged and swappable by tier.

```mermaid
flowchart LR
  CALL["router.ask"] --> CFG{"Model configured for the tier?"}
  CFG -- no --> OFF["Offline policy: tier 0, model offline-policy"]
  CFG -- yes --> CACHE{"In llm_cache?"}
  CACHE -- yes --> OUT["Answer"]
  CACHE -- no --> PROV["Provider call"]
  PROV -->|"answer"| OUT
  PROV -->|"other error"| RETRY["One retry on the same tier"]
  PROV -->|"timeout"| UP["Next tier up"]
  UP -->|"top tier timed out"| T1["One try on tier 1, then the offline policy"]
  OUT --> LOG["Logged to ClickHouse llm_calls"]
  OFF --> LOG
```

- **Tiers:** model ids come only from `LLM_TIER1_MODEL`, `LLM_TIER2_MODEL` and `LLM_TIER3_MODEL`. Section 3 says which tier a turn gets and how hard each tier thinks.
- **Cache:** `LLM_CACHE_MODE` is `off`, `record` (default) or `replay`. In `replay` a missing recorded answer fails the run, so a replay is repeatable.
- **Offline policy:** a deterministic stand-in for the model inside the same harness (`app/agent/offline.py`). It reads through read tools, changes things only through the gate and answers the guest only through a brief and the reply pipeline. It follows the pinned playbook's steps with one handler per playbook, so it covers only the playbooks it has handlers for.
- **When it answers:** no model is configured for the tier, `LLM_ENABLED=false`, or every tier timed out. `OFFLINE_POLICY=false` turns it off.

## 27. Replay and simulation

The engine is tested and shown by replaying the Arbio data pack on a simulated clock (`app/replay/`). The `/sim` endpoints exist only with `SIM_MODE=true`, for the roles `admin` and `service`.

```mermaid
flowchart LR
  LOAD["POST /sim/load"] --> PACK["Pack loader: organisation id on every row, credentials scrubbed, goal keys on open jobs"]
  PACK --> PG[("Postgres")]
  ADV["POST /sim/advance to a target time"] --> STEP["Every moment that matters: pack events, due tasks, queued events"]
  STEP --> CLOCK["Set the clock"]
  CLOCK --> REL["Release due pack events, checking conditions and the world"]
  REL --> TASK["Run due tasks"]
  TASK --> WORLD["The world reacts"]
  WORLD --> DRAIN["Drain the queue"]
  DRAIN --> STEP
```

- **Conditional events:** a pack event whose text starts with "If" is released only when a hand-written predicate holds in the engine's records at that time. A predicate reads records, never the agent's own notes.
- **The world:** it keeps the pack's timeline consistent with what the engine did. It plays the vendors (an offer is accepted after a short while, work is reported done at its planned time with the proof its type needs), and it withholds pack events the engine made moot, such as a "lock not reachable" report after the battery job was proven.
- **Other endpoints:** `POST /sim/reset`, `GET /sim/state` and `GET /sim/personas`.
- **Repeatable:** with `LLM_CACHE_MODE=replay`, or with the offline policy, a replay gives the same result each time.

## 28. Observability

Records live in Postgres. Logs and metrics go to ClickHouse when it is on (`CLICKHOUSE_ENABLED`, `app/integrations/clickhouse.py`).

| ClickHouse table | What it holds |
|---|---|
| `event_log` | Each event with its kind, source, case and status |
| `decision_log` | Each decision with its tool, lane, rule ids, permission level and verdict. Ontology certifications are logged here too |
| `llm_calls` | Every model call with its tier, model, purpose, tokens, latency, cache hit and retries. The offline policy is tier 0 |
| `reply_log` | Each reply with its language, critic score, failed checks, whether staff edited it and whether the guest asked again |
| `task_runs_log` | Each scheduler run with its handler, outcome, events and findings |

- **Decision record:** every turn writes one with its lane, rule ids and snapshot hash (section 2). The backtest reads these snapshots (section 4).
- **Metrics:** the metrics summary (`app/api/metrics.py`, role `admin`) reads ClickHouse. When ClickHouse is off or unreachable, the same numbers are computed from Postgres and the response says `"source": "postgres"`. Minutes to first answer and cases closed without staff come from Postgres either way.
- **Tracing:** model calls are traced to Langfuse when its keys are set (`app/tracing.py`).
- **Live stream:** one in-process bus. Each published item names its audience, the stream endpoint filters by the caller's claims, and a short ring buffer lets a client resume with `Last-Event-ID`.

## 29. Identity and scope

A caller has one role: `guest`, `admin`, `vendor`, `property_manager` or `service` (`app/identity/`).

| Piece | How it works |
|---|---|
| Claims in `AUTH_MODE=dev` | Read as JSON from the `X-Dev-Actor` header, set by the frontend's persona switcher. The stream also takes `?dev_actor=`, because `EventSource` cannot set headers. Anyone can be anyone, so this mode is for the demo only |
| Claims in `AUTH_MODE=jwt` | The auth port checks a bearer token. It is not enabled until the auth service exists |
| Scope filters | Every endpoint that lists or reads for a non-admin role builds its query through `app/identity/scope.py`. Something outside the caller's scope is a 404, so ids cannot be probed |
| Changes by a user | Every user action that changes something asks the permission port |
| Permission stub | Answers from `config/policy.stub.json` with the levels `allow`, `notify`, `ask` and `deny`. Rules are tried in order and the first whose `when` holds wins. The limits in it are placeholders until Arbio confirms them |
| Step-up | Monetary approval and resolving a sensitive report need a second confirmation (sections 11 and 12) |
| The agent | A case session holds only its own guest's data (hard rule 8) |

## 30. Runtime

One FastAPI process serves the API and runs the workers (`app/main.py`).

```mermaid
flowchart LR
  subgraph PROC["Backend process, port 4000"]
    API["API under /api/v1, MCP at /mcp"]
    WL["Live queue workers, 3 by default"]
    WB["Background queue workers, 1 by default"]
    TICK["Scheduler tick"]
  end
  API --> EV[("events table in Postgres")]
  TICK --> EV
  EV -->|"SELECT ... FOR UPDATE SKIP LOCKED"| WL
  EV --> WB
  WL --> PG[("Postgres")]
  WB --> PG
  WL --> CH[("ClickHouse")]
```

- **The queue is a table:** an event is stored in the caller's transaction and there is no broker to run. The trade is throughput: a handful of workers polling a table suits a guest inbox, not a high-volume stream.
- **Dedupe:** a repeated `dedupe_key` returns the original event and processes nothing twice.
- **Batching:** guest messages from one sender within 60 seconds are handled in one turn and get one reply.
- **Workers:** `WORKERS_LIVE` and `WORKERS_BACKGROUND` set the counts. `RUN_BACKGROUND=false` starts the API with no workers and no scheduler.
- **Shutdown:** the workers are cancelled, after-send critic scores still being written are settled, and analytics are flushed.
- **Local setup:** `docker-compose.yml` starts Postgres 17, ClickHouse and pgAdmin. The backend runs beside them with `make dev`, which migrates first. `make seed` seeds the database, and `make sim-load` and `make sim-advance` load the pack and step the simulated clock.

## 31. Playbook catalogue

A playbook is a validated JSON row with steps, tools per step, guidance and a `never` list (`app/playbooks/seed/`). A need pins the version it started on. A version goes from draft to active to retired.

| Playbook | Situation | Steps |
|---|---|---|
| `cannot_get_in` | Guest cannot get in | `resend_code`, `backup_key`, `return_key_check`, `person_on_site`, `move` |
| `lock_battery_low` | Smart lock battery low | `battery_job`, `fact_check_keybox`, `recheck_lock` |
| `building_outage` | Building outage or building work | `inform_from_source`, `verify_new_estimate`, `interim_help`, `compensation` |
| `planned_change` | Planned change to access or the building | 2 |
| `something_broken` | Something in the flat is broken | 5 |
| `dirty_flat` | Flat not clean on arrival | 4 |
| `double_booking_move` | Double booking: move one guest | 4 |
| `compensation_request` | Compensation request | `acknowledge_with_time`, `propose_compensation`, `pay_and_inform` |
| `late_checkout_early_checkin` | Late check-out or early check-in | 2 |
| `inventory_request` | Guest asks whether an item is available | `check_and_answer`, `deliver_or_convey` |
| `guest_question` | A question the records answer | 2 |
| `weather_prep` | Get the flat ready for the weather before arrival | `preheat`, `warm_up_check`, `guest_tip` |
| `device_readiness` | Device and sensor checks before arrival and after departure | `inspect_and_auto_fix`, `route_to_proper_person` |
| `default_unknown` | No playbook fits | 3, in the open lane |

- **Seeded rules:** `rules.seed.json` holds 25 rules, for `cannot_get_in`, `lock_battery_low`, `building_outage`, `compensation_request` and ranking. The other playbooks start in the constrained lane and gain rules through learning (section 4).
- **Started by a check:** `weather_prep` is found by the scheduler only, never from a guest's words (section 16). `device_readiness` runs from stay triggers (section 18).
- **Triggers:** a playbook can subscribe to `stay.before_arrival` and `stay.after_departure` (section 18), so a new before or after workflow needs only a playbook JSON.
