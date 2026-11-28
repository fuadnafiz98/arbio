# Backend data model

The main Postgres tables and how they relate, covering `IMPLEMENTATION_PLAN.md` (revisions 10–12), `MERGE_PLAN.md`, the inventory database (`0006_inventory`), and the Operational Auto-Ontology (`0007_ontology`). Only key columns are shown.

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
  ONTOLOGY_PREDICATES ||--o{ PLAYBOOK_RULES : "gates activation of"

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
    int ontology_predicate_id FK
  }
```

A `rank` rule has no playbook. A need pins the `ruleset_seq` it started under, so a rule activated later does not change a need in progress. A retired rule stops firing at once for every need. A fault runs through a playbook the same way a need does. When `ontology_predicate_id` is set, the rule cannot move `draft → shadow` until that ontology predicate is `certified`.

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

A voice call on Gemini Live is one `call_sessions` row, and its sentences, tool calls and handoffs are `call_events` rows. Each finished guest sentence is also appended to the case's agent session, and the call summary is stored as a message. `conversations.staff_read_at` backs the inbox's read flag.

## Inventory and allocations

```mermaid
erDiagram
  UNITS ||--o{ INVENTORY_ITEMS : "stocks (unit/building/property scope)"
  INVENTORY_ITEMS ||--o{ INVENTORY_ALLOCATIONS : "is held or allocated by"
  CASES ||--o{ INVENTORY_ALLOCATIONS : "requests"
  RESERVATIONS ||--o{ INVENTORY_ALLOCATIONS : "borrows for stay"
  TICKETS ||--o{ INVENTORY_ALLOCATIONS : "approves or delivers"

  INVENTORY_ITEMS {
    int id PK
    string scope_type
    string scope_id
    string inventory_type
    string name
    string slug
    string aliases
    string category
    int quantity_total
    int quantity_available
    string status
    string delivery_mode
    bool requires_approval
    numeric fee_eur
    string source
  }
  INVENTORY_ALLOCATIONS {
    int id PK
    int item_id FK
    int case_id FK
    int need_id FK
    string reservation_id FK
    string unit_id FK
    int quantity
    string status
    daterange nights
    int decision_ticket_id FK
    int delivery_ticket_id FK
    numeric fee_eur
    timestamptz released_at
  }
```

`inventory_items` is unique per `(organisation_id, scope_type, scope_id, slug, inventory_type)` and distinguishes `in_room` stock from requestable `extra` stock (`requires_approval`, `delivery_mode`, `fee_eur`). `inventory_allocations` tracks reservation-scoped holds (`held → approved → fulfilled`, or `released` on decline, expiry, checkout, or cancellation) while keeping `quantity_available` consistent.

## Operational Auto-Ontology

```mermaid
erDiagram
  ONTOLOGY_PREDICATES ||--o{ PLAYBOOK_RULES : "gates draft -> shadow"
  ONTOLOGY_PREDICATES ||--o{ FACTS : "resolves disputed conflicts"
  FACTS ||--o{ KNOWLEDGE_FIXES : "proposes fixes for losing sources"
  VENDORS ||--o{ ONTOLOGY_SYSTEMS : "is preferred vendor for"

  ONTOLOGY_PREDICATES {
    int id PK
    string slug UK
    string value_type
    jsonb allowed_values
    string resolver_kind
    jsonb resolver_spec
    string scope_level
    string visibility
    string status
    jsonb evidence
    string certified_by
    timestamptz certified_at
  }
  ONTOLOGY_SYSTEMS {
    int id PK
    string scope_type
    string scope_id
    string system_kind
    string owner_party
    string owner_ref
    bool hard_no_touch
    string preferred_trade
    int preferred_vendor_id FK
    jsonb attributes
    string status
    jsonb evidence
    string certified_by
    timestamptz certified_at
  }
  ONTOLOGY_EDGES {
    int id PK
    string from_type
    string from_key
    string relation
    string to_type
    string to_key
    string scope_type
    string scope_id
    jsonb conditions
    jsonb params
    string status
    jsonb evidence
    string certified_by
    timestamptz certified_at
  }
```

Stewardship status (`ontology_*.status`: `draft | certified | disputed | retired`) is separate from runtime truth (`facts.status`: `confirmed | conflicting | claimed | unknown`). Only `certified` ontology rows enter the Tier-0 grounding cache for `FactSnapshot`, Gate Hard Rule 9 (`unit → building → property → city` system inheritance), and deterministic ticket/message cascades. All three tables store `vault:` credential handles only (never plaintext codes) and are cleared per organisation on `/sim/reset` and re-seeded idempotently from `backend/config/ontology.seed.json` during `load_pack()` and `make seed`.
