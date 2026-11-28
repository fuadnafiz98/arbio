# Backend data model

The main Postgres tables and how they relate, from `IMPLEMENTATION_PLAN.md`, revision 12, section 5, and `MERGE_PLAN.md`, revision 3. This is the target design; the migrations may not cover all of it yet. Only key columns are shown.

Every table also carries `organisation_id`.

## Cases, needs and the agent's memory

```mermaid
erDiagram
  UNITS ||--o{ RESERVATIONS : "is booked by"
  RESERVATIONS ||--o| CASES : "has"
  CASES ||--o{ NEEDS : "has"
  CASES ||--o{ PROMISES : "owes"
  CASES ||--o{ ASSIST_ITEMS : "shows"
  CASES ||--o| AGENT_SESSIONS : "is remembered in"
  FAULTS ||--o| AGENT_SESSIONS : "is remembered in"
  FAULTS ||--o{ IMPACTS : "affects"
  RESERVATIONS ||--o{ IMPACTS : "is affected by"
  AGENT_SESSIONS ||--o{ SESSION_MESSAGES : "holds"
  AGENT_SESSIONS ||--o{ DECISIONS : "records"
  DECISIONS ||--o{ FEEDBACK : "receives"

  CASES {
    int id PK
    string reservation_id FK
    int rank_band
    int rank_score
    jsonb rank_reasons
    string mode
    string behind_person
    timestamptz first_reply_due_at
  }
  NEEDS {
    int id PK
    int case_id FK
    string situation_type
    int playbook_version_id FK
    int ruleset_seq
    string step
    string lane
    string status
  }
  FAULTS {
    int id PK
    string kind
    string scope
    string owner_team
    timestamptz eta_at
    string eta_status
    int playbook_version_id FK
    string step
    string lane
    int rank_band
    int rank_score
    string status
  }
  AGENT_SESSIONS {
    int id PK
    string subject_type
    int subject_id
    string lease_owner
    timestamptz lease_until
  }
  DECISIONS {
    int id PK
    int session_id FK
    int need_id FK
    string lane
    string rule_ids
    string snapshot_hash
    string level
  }
```

## Playbooks and rules

```mermaid
erDiagram
  PLAYBOOKS ||--o{ PLAYBOOK_VERSIONS : "has"
  PLAYBOOKS ||--o{ PLAYBOOK_RULES : "has"
  PLAYBOOK_VERSIONS ||--o{ NEEDS : "is run by"

  PLAYBOOKS {
    string id PK
    string situation_types
    string owner_team
    int active_version_id FK
  }
  PLAYBOOK_VERSIONS {
    int id PK
    string playbook_id FK
    int version
    jsonb body
    string status
  }
  PLAYBOOK_RULES {
    int id PK
    string playbook_id FK
    string step
    string kind
    int priority
    jsonb when
    jsonb then
    string status
    int active_from_seq
    int retired_at_seq
    int fired
    int overridden
  }
```

A `rank` rule has no playbook. A need pins the `ruleset_seq` it started under, so a rule activated later does not change a need in progress. A retired rule stops firing at once for every need. A fault runs through a playbook the same way a need does.

## Tickets, decisions and vendors

```mermaid
erDiagram
  TICKETS ||--o{ TICKET_LINKS : "is needed by"
  NEEDS ||--o{ TICKET_LINKS : "depends on"
  FAULTS ||--o{ TICKET_LINKS : "depends on"
  TICKETS ||--o{ TICKET_UPDATES : "has"
  TICKETS ||--o{ PENDING_CALLS : "wakes when decided"
  AGENT_SESSIONS ||--o{ PENDING_CALLS : "waits in"
  VENDORS ||--o{ TICKETS : "owns as a job"
  VENDORS ||--o{ VENDOR_SERVICES : "does"
  VENDORS ||--o{ VENDOR_AREAS : "covers"
  VENDORS ||--o{ VENDOR_WORKERS : "employs"
  VENDORS ||--o{ VENDOR_HOURS : "is open"
  VENDORS ||--o{ VENDOR_TIME_OFF : "is away"
  VENDORS ||--o{ VENDOR_PREFERENCES : "is preferred or avoided"

  TICKETS {
    int id PK
    string type
    string owner_type
    string owner_ref
    string trade
    string goal_key
    timestamptz answer_by
    string proof_type
    int rank_band
    int rank_score
    jsonb rank_reasons
    string status
  }
  VENDORS {
    int id PK
    string name
    bool internal
    string status
    string base_city
    int max_parallel_jobs
  }
```

A ticket of type `decision` is how a person approves something. One decision can wake several sessions, one `pending_calls` row each. A ticket carries its own rank, taken from the cases linked to it and from its own deadlines.

## Stays, money, credentials and messages

```mermaid
erDiagram
  UNITS ||--o{ HOLDS : "is held by"
  RESERVATIONS ||--o{ RESERVATION_CHANGES : "is moved or cancelled by"
  RESERVATIONS ||--o{ PAYOUTS : "is paid"
  TICKETS ||--o{ RESERVATION_CHANGES : "authorises"
  TICKETS ||--o{ PAYOUTS : "authorises"
  RESERVATIONS ||--o{ CONVERSATIONS : "has"
  CONVERSATIONS ||--o{ MESSAGES : "holds"
  RESERVATIONS ||--o{ CALL_SESSIONS : "is called about"
  CONVERSATIONS ||--o{ CALL_SESSIONS : "has"
  CASES ||--o{ CALL_SESSIONS : "is discussed in"
  CALL_SESSIONS ||--o{ CALL_EVENTS : "records"
  UNITS ||--o{ CREDENTIALS : "is opened with"

  HOLDS {
    int id PK
    string unit_id FK
    daterange nights
    int for_case FK
    string status
  }
  CREDENTIALS {
    string handle PK
    string kind
    string scope_id
    string value
    timestamptz valid_from
    string status
  }
  CONVERSATIONS {
    int id PK
    string reservation_id FK
    string counterpart_type
    string channel
    string pack_id
    timestamptz staff_read_at
  }
  CALL_SESSIONS {
    string id PK
    int conversation_id FK
    string reservation_id FK
    int case_id FK
    string call_kind
    string initiated_by
    string status
    string operator_id
    string language
    string summary
    timestamptz started_at
    timestamptz ended_at
  }
  CALL_EVENTS {
    int id PK
    string session_id FK
    int seq
    string kind
    string speaker
    string text
    jsonb payload
  }
  MESSAGES {
    int id PK
    int conversation_id FK
    string direction
    string text
    timestamptz at
    string delivery_status
  }
```

`holds` has an exclusion constraint, so two active holds cannot cover the same night of one flat. `credentials.value` is the only place a real code is stored; every other text carries a handle.

A voice call on Gemini Live is one `call_sessions` row, and its sentences, tool calls and handoffs are `call_events` rows. Each finished guest sentence is also appended to the case's agent session, and the call summary is stored as a message. `conversations.staff_read_at` backs the inbox's read flag. These three additions come from the merge plan and are not in the migrations yet.
