"""Every Postgres table of the decision engine.

Each table carries ``organisation_id`` and every query filters on it through
``app.db.session.Tx``. Pack records keep their resource ids as text keys; engine
records use integer identities.
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import (
    ARRAY,
    DATERANGE,
    JSONB,
    TSTZRANGE,
    TSVECTOR,
    ExcludeConstraint,
)

metadata = sa.MetaData(
    naming_convention={
        "ix": "ix_%(column_0_label)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)

TS = sa.DateTime(timezone=True)


def _org() -> sa.Column:
    return sa.Column("organisation_id", sa.Uuid, nullable=False, index=True)


def _id() -> sa.Column:
    return sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True)


def _created() -> sa.Column:
    return sa.Column("created_at", TS, nullable=False, server_default=sa.func.now())


# --------------------------------------------------------------------------- events

events = sa.Table(
    "events",
    metadata,
    sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
    sa.Column("organisation_id", sa.Uuid, nullable=False),
    sa.Column("at", TS, nullable=False),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("queue", sa.Text, nullable=False, server_default="live"),
    sa.Column("source", sa.Text, nullable=False),
    sa.Column("sender_type", sa.Text),
    sa.Column("refs", JSONB, nullable=False),
    sa.Column("text", sa.Text),
    sa.Column("dedupe_key", sa.Text, nullable=False),
    sa.Column("status", sa.Text, nullable=False, server_default="queued"),
    sa.Column("by_name", sa.Text),
    sa.Column("attachments", JSONB, nullable=False, server_default="[]"),
    sa.Column("case_ids", ARRAY(sa.BigInteger), nullable=False, server_default="{}"),
    sa.Column("investigation", JSONB),
    sa.Column("fault_id", sa.BigInteger),
    sa.Column("vendor_id", sa.BigInteger),
    sa.Column("processed_at", TS),
    sa.Column("error", sa.Text),
    sa.UniqueConstraint("organisation_id", "dedupe_key", name="uq_events_org_dedupe"),
)
sa.Index("ix_events_queue", events.c.organisation_id, events.c.status, events.c.at, events.c.id)
sa.Index(
    "ix_events_queue_lane",
    events.c.organisation_id,
    events.c.queue,
    events.c.status,
    events.c.at,
    events.c.id,
)

# --------------------------------------------------------------------------- pack mirror

properties = sa.Table(
    "properties",
    metadata,
    sa.Column("resource_id", sa.Text, primary_key=True),
    _org(),
    sa.Column("layer", sa.Text, nullable=False),
    sa.Column("pms_id", sa.Text, nullable=False),
    sa.Column("parent_pms_id", sa.Text),
    sa.Column("name", sa.Text),
    sa.Column("city", sa.Text),
    sa.Column("timezone", sa.Text, nullable=False, server_default="Europe/Berlin"),
    sa.Column("postcode", sa.Text),
    sa.Column("lat", sa.Float),
    sa.Column("lon", sa.Float),
    sa.Column("raw", JSONB, nullable=False),
)

units = sa.Table(
    "units",
    metadata,
    sa.Column("resource_id", sa.Text, primary_key=True),
    _org(),
    sa.Column("pms_id", sa.Text, nullable=False),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("slug", sa.Text, nullable=False),
    sa.Column("building_id", sa.Text),
    sa.Column("property_id", sa.Text),
    sa.Column("city_id", sa.Text),
    sa.Column("city", sa.Text),
    sa.Column("max_occupancy", sa.Integer),
    sa.Column("bedrooms", sa.Integer),
    sa.Column("unit_type", sa.Text),
    sa.Column("raw", JSONB, nullable=False),
)

reservations = sa.Table(
    "reservations",
    metadata,
    sa.Column("resource_id", sa.Text, primary_key=True),
    _org(),
    sa.Column("unit_id", sa.Text, nullable=False, index=True),
    sa.Column("lifecycle_state", sa.Text, nullable=False),
    sa.Column("payment_state", sa.Text),
    sa.Column("channel", sa.Text),
    sa.Column("arrival_date", sa.Date, nullable=False),
    sa.Column("departure_date", sa.Date, nullable=False),
    sa.Column("check_in_time", sa.Text),
    sa.Column("check_out_time", sa.Text),
    sa.Column("approved_checkin_at", TS),
    sa.Column("approved_checkout_at", TS),
    sa.Column("actual_checkin_at", TS),
    sa.Column("actual_checkout_at", TS),
    sa.Column("guest_first_name", sa.Text),
    sa.Column("guest_last_name", sa.Text),
    sa.Column("guest_name", sa.Text),
    sa.Column("guest_phone", sa.Text),
    sa.Column("guest_email", sa.Text),
    sa.Column("language", sa.Text),
    sa.Column("identity_verified", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("num_guests", sa.Integer),
    sa.Column("total_price", sa.Numeric(10, 2)),
    sa.Column("total_paid", sa.Numeric(10, 2)),
    sa.Column("created_at", TS),
    sa.Column("raw", JSONB, nullable=False),
)

locks = sa.Table(
    "locks",
    metadata,
    sa.Column("resource_id", sa.Text, primary_key=True),
    _org(),
    sa.Column("provider", sa.Text),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("kind", sa.Text),
    sa.Column("status", sa.Text),
    sa.Column("battery", sa.Integer),
    sa.Column("lock_state", sa.Text),
    sa.Column("last_seen_at", TS),
    sa.Column("scope_type", sa.Text),
    sa.Column("scope_id", sa.Text),
    sa.Column("unit_id", sa.Text),
    sa.Column("raw", JSONB, nullable=False),
)

climate_devices = sa.Table(
    "climate_devices",
    metadata,
    sa.Column("resource_id", sa.Text, primary_key=True),
    _org(),
    sa.Column("unit_id", sa.Text, nullable=False, index=True),
    sa.Column("provider", sa.Text),
    sa.Column("name", sa.Text, nullable=False),
    # thermostat | floor_heating | storage_heater | ac
    sa.Column("kind", sa.Text, nullable=False),
    # Modes the device can run: heat, cool, eco, off.
    sa.Column("capabilities", JSONB, nullable=False, server_default="[]"),
    sa.Column("status", sa.Text, nullable=False, server_default="online"),
    sa.Column("mode", sa.Text, nullable=False, server_default="eco"),
    sa.Column("setpoint_c", sa.Float),
    sa.Column("current_c", sa.Float),
    # Degrees per hour the flat warms (or cools) while the device runs.
    sa.Column("rate_c_per_h", sa.Float, nullable=False, server_default="1.5"),
    # A program that starts later: {mode, setpoint_c, start_at, reason, by}.
    sa.Column("scheduled", JSONB),
    sa.Column("changed_at", TS),
    sa.Column("last_seen_at", TS),
    sa.Column("raw", JSONB, nullable=False, server_default="{}"),
)

unit_sensors = sa.Table(
    "unit_sensors",
    metadata,
    sa.Column("resource_id", sa.Text, primary_key=True),
    _org(),
    sa.Column("unit_id", sa.Text, nullable=False, index=True),
    sa.Column("provider", sa.Text),
    sa.Column("name", sa.Text, nullable=False),
    # smoke_detector | leak_sensor | wifi_router | window_contact | occupancy
    sa.Column("kind", sa.Text, nullable=False),
    # online | offline | alert | tampered
    sa.Column("status", sa.Text, nullable=False, server_default="online"),
    sa.Column("battery", sa.Integer),
    # Sensor-specific telemetry, e.g. {"occupied": false}, {"open": false}, {"chirping": true}.
    sa.Column("reading", JSONB, nullable=False, server_default="{}"),
    sa.Column("last_seen_at", TS),
    sa.Column("raw", JSONB, nullable=False, server_default="{}"),
)

access_codes = sa.Table(
    "access_codes",
    metadata,
    sa.Column("resource_id", sa.Text, primary_key=True),
    _org(),
    sa.Column("lock_id", sa.Text, nullable=False),
    sa.Column("reservation_id", sa.Text, index=True),
    sa.Column("handle", sa.Text, nullable=False),
    sa.Column("valid_from", TS),
    sa.Column("valid_until", TS),
    sa.Column("status", sa.Text),
)

people = sa.Table(
    "people",
    metadata,
    sa.Column("id", sa.Text, primary_key=True),
    _org(),
    sa.Column("type", sa.Text, nullable=False),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("parent_id", sa.Text),
    sa.Column("team", sa.Text),
    sa.Column("languages", ARRAY(sa.Text), nullable=False, server_default="{}"),
    sa.Column("city", sa.Text),
    sa.Column("availability", sa.Text),
    sa.Column("description", sa.Text),
    sa.Column("raw", JSONB, nullable=False),
)

knowledge = sa.Table(
    "knowledge",
    metadata,
    sa.Column("resource_id", sa.Text, primary_key=True),
    _org(),
    sa.Column("title", sa.Text, nullable=False),
    sa.Column("body", sa.Text, nullable=False),
    sa.Column("tags", ARRAY(sa.Text), nullable=False, server_default="{}"),
    sa.Column("created_at", TS),
    sa.Column("created_by", sa.Text),
    sa.Column("links", JSONB, nullable=False, server_default="[]"),
    sa.Column("raw", JSONB, nullable=False),
)

emails = sa.Table(
    "emails",
    metadata,
    sa.Column("id", sa.Text, primary_key=True),
    _org(),
    sa.Column("received_at", TS, nullable=False),
    sa.Column("from_name", sa.Text),
    sa.Column("from_email", sa.Text),
    sa.Column("to", JSONB, nullable=False, server_default="[]"),
    sa.Column("subject", sa.Text),
    sa.Column("body", sa.Text),
    sa.Column("attachments", JSONB, nullable=False, server_default="[]"),
    sa.Column("scope_type", sa.Text),
    sa.Column("scope_id", sa.Text),
    sa.Column("status", sa.Text, nullable=False, server_default="unread"),
    sa.Column("raw", JSONB, nullable=False),
)

# --------------------------------------------------------------------------- records

cases = sa.Table(
    "cases",
    metadata,
    _id(),
    _org(),
    sa.Column("reservation_id", sa.Text, index=True),
    sa.Column("sender_ref", sa.Text),
    sa.Column("sender_type", sa.Text, nullable=False, server_default="guest"),
    sa.Column("unit_id", sa.Text),
    sa.Column("title", sa.Text),
    sa.Column("language", sa.Text),
    sa.Column("status", sa.Text, nullable=False, server_default="open"),
    sa.Column("priority", sa.Text, nullable=False, server_default="normal"),
    sa.Column("priority_rank", sa.Integer, nullable=False, server_default="50"),
    sa.Column("rank_band", sa.Integer, nullable=False, server_default="3"),
    sa.Column("rank_score", sa.Integer, nullable=False, server_default="0"),
    sa.Column("rank_reasons", JSONB, nullable=False, server_default="[]"),
    sa.Column("ranked_at", TS),
    sa.Column("mode", sa.Text, nullable=False, server_default="agent"),
    sa.Column("behind_person", sa.Text),
    sa.Column("behind_person_name", sa.Text),
    sa.Column("behind_team", sa.Text),
    sa.Column("taken_over_at", TS),
    sa.Column("first_reply_due_at", TS),
    sa.Column("next_update_due_at", TS),
    sa.Column("last_guest_message_at", TS),
    sa.Column("last_reply_at", TS),
    sa.Column("overdue", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("missed_deadlines", sa.Integer, nullable=False, server_default="0"),
    sa.Column("stuck", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("staff_actions", sa.Integer, nullable=False, server_default="0"),
    sa.Column("flags", ARRAY(sa.Text), nullable=False, server_default="{}"),
    _created(),
    sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
    sa.Column("closed_at", TS),
)

needs = sa.Table(
    "needs",
    metadata,
    _id(),
    _org(),
    sa.Column("case_id", sa.BigInteger, nullable=False, index=True),
    sa.Column("summary", sa.Text, nullable=False),
    sa.Column("situation_type", sa.Text, nullable=False),
    sa.Column("flags", ARRAY(sa.Text), nullable=False, server_default="{}"),
    sa.Column("playbook_id", sa.Text),
    sa.Column("playbook_version_id", sa.BigInteger),
    sa.Column("ruleset_seq", sa.Integer, nullable=False, server_default="0"),
    sa.Column("step", sa.Integer, nullable=False, server_default="0"),
    sa.Column("step_id", sa.Text),
    sa.Column("step_turns", sa.Integer, nullable=False, server_default="0"),
    sa.Column("lane", sa.Text, nullable=False, server_default="constrained"),
    sa.Column("hypothesis", sa.Text),
    sa.Column("assignment_identity", JSONB),
    sa.Column("changes_if", sa.Text),
    sa.Column("proof", JSONB),
    sa.Column("proof_seen", JSONB, nullable=False, server_default="[]"),
    sa.Column("waiting_on", sa.Text),
    sa.Column("fault_id", sa.BigInteger),
    sa.Column("status", sa.Text, nullable=False, server_default="open"),
    sa.Column("reopened", sa.Integer, nullable=False, server_default="0"),
    sa.Column("source_event_id", sa.BigInteger),
    sa.Column("compensation_decision", JSONB),
    _created(),
    sa.Column("closed_at", TS),
)

faults = sa.Table(
    "faults",
    metadata,
    _id(),
    _org(),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("scope", sa.Text, nullable=False),
    sa.Column("scope_id", sa.Text, nullable=False),
    sa.Column("title", sa.Text),
    sa.Column("symptom", sa.Text, nullable=False),
    sa.Column("family", sa.Text),
    sa.Column("owner_party", sa.Text),
    sa.Column("owner_team", sa.Text),
    sa.Column("eta_at", TS),
    sa.Column("eta_status", sa.Text, nullable=False, server_default="unknown"),
    sa.Column("claimed_eta_at", TS),
    sa.Column("effective_from", TS),
    sa.Column("effective_to", TS),
    sa.Column("cost_eur", sa.Numeric(10, 2)),
    sa.Column("playbook_id", sa.Text),
    sa.Column("playbook_version_id", sa.BigInteger),
    sa.Column("ruleset_seq", sa.Integer, nullable=False, server_default="0"),
    sa.Column("step", sa.Text),
    sa.Column("step_turns", sa.Integer, nullable=False, server_default="0"),
    sa.Column("lane", sa.Text, nullable=False, server_default="constrained"),
    sa.Column("rank_band", sa.Integer, nullable=False, server_default="3"),
    sa.Column("rank_score", sa.Integer, nullable=False, server_default="0"),
    sa.Column("rank_reasons", JSONB, nullable=False, server_default="[]"),
    sa.Column("status", sa.Text, nullable=False, server_default="open"),
    sa.Column("source_ref", sa.Text),
    sa.Column("goal_key", sa.Text),
    _created(),
    sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
    sa.Column("closed_at", TS),
)

impacts = sa.Table(
    "impacts",
    metadata,
    _id(),
    _org(),
    sa.Column("fault_id", sa.BigInteger, nullable=False),
    sa.Column("reservation_id", sa.Text, nullable=False),
    sa.Column("case_id", sa.BigInteger),
    sa.Column("state", sa.Text, nullable=False, server_default="possible"),
    sa.Column("last_told_eta", TS),
    _created(),
    sa.UniqueConstraint("fault_id", "reservation_id", name="uq_impacts_fault_reservation"),
)

promises = sa.Table(
    "promises",
    metadata,
    _id(),
    _org(),
    sa.Column("case_id", sa.BigInteger, index=True),
    sa.Column("reservation_id", sa.Text),
    sa.Column("to_whom", sa.Text, nullable=False),
    sa.Column("text", sa.Text, nullable=False),
    sa.Column("due_at", TS),
    sa.Column("made_by", sa.Text, nullable=False),
    sa.Column("source_ref", sa.Text),
    sa.Column("status", sa.Text, nullable=False, server_default="open"),
    _created(),
    sa.Column("kept_at", TS),
)

facts = sa.Table(
    "facts",
    metadata,
    _id(),
    _org(),
    sa.Column("subject", sa.Text, nullable=False),
    sa.Column("attribute", sa.Text, nullable=False),
    sa.Column("value", sa.Text),
    sa.Column("status", sa.Text, nullable=False, server_default="unknown"),
    sa.Column("visibility", sa.Text, nullable=False, server_default="guest"),
    sa.Column("is_credential", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("confirmed_by", sa.Text),
    sa.Column("confirmed_how", sa.Text),
    sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
    sa.UniqueConstraint("organisation_id", "subject", "attribute", name="uq_facts_subject_attr"),
)

fact_sources = sa.Table(
    "fact_sources",
    metadata,
    _id(),
    _org(),
    sa.Column("fact_id", sa.BigInteger, nullable=False, index=True),
    sa.Column("value", sa.Text),
    sa.Column("source_type", sa.Text, nullable=False),
    sa.Column("source_ref", sa.Text, nullable=False),
    sa.Column("source_at", TS),
    sa.Column("note", sa.Text),
    _created(),
    sa.UniqueConstraint("fact_id", "source_ref", name="uq_fact_sources_fact_ref"),
)

holds = sa.Table(
    "holds",
    metadata,
    _id(),
    _org(),
    sa.Column("unit_id", sa.Text, nullable=False),
    sa.Column("nights", DATERANGE, nullable=False),
    sa.Column("for_case", sa.BigInteger),
    sa.Column("for_reservation", sa.Text),
    sa.Column("status", sa.Text, nullable=False, server_default="active"),
    sa.Column("reason", sa.Text),
    _created(),
    sa.Column("released_at", TS),
)

# --------------------------------------------------------------------------- inventory

INVENTORY_TYPES = ("in_room", "extra")
INVENTORY_STATUSES = ("available", "out_of_order", "out_of_stock", "unavailable")
INVENTORY_CATEGORIES = ("consumable", "reusable", "fixed")
INVENTORY_DELIVERY_MODES = ("in_room", "self_pickup", "staff_delivery")
ACTIVE_ALLOCATION_STATUSES = ("held", "approved", "fulfilled")

inventory_items = sa.Table(
    "inventory_items",
    metadata,
    _id(),
    _org(),
    sa.Column("scope_type", sa.Text, nullable=False),  # unit | building | property
    sa.Column("scope_id", sa.Text, nullable=False),
    sa.Column("inventory_type", sa.Text, nullable=False),  # in_room | extra
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("slug", sa.Text, nullable=False),
    sa.Column("aliases", ARRAY(sa.Text), nullable=False, server_default="{}"),
    sa.Column("category", sa.Text, nullable=False, server_default="reusable"),
    sa.Column("quantity_total", sa.Integer, nullable=False, server_default="1"),
    sa.Column("quantity_available", sa.Integer, nullable=False, server_default="1"),
    sa.Column("status", sa.Text, nullable=False, server_default="available"),
    sa.Column("location", sa.Text),
    sa.Column("instructions", sa.Text),
    sa.Column("delivery_mode", sa.Text, nullable=False, server_default="in_room"),
    sa.Column("requires_approval", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("fee_eur", sa.Numeric(10, 2)),
    sa.Column("notes", sa.Text),
    sa.Column("source", sa.Text, nullable=False, server_default="pack"),
    _created(),
    sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
    sa.UniqueConstraint(
        "organisation_id",
        "scope_type",
        "scope_id",
        "slug",
        "inventory_type",
        name="uq_inventory_items_scope_slug_type",
    ),
)
sa.Index(
    "ix_inventory_items_scope",
    inventory_items.c.organisation_id,
    inventory_items.c.scope_type,
    inventory_items.c.scope_id,
)

inventory_allocations = sa.Table(
    "inventory_allocations",
    metadata,
    _id(),
    _org(),
    sa.Column(
        "item_id",
        sa.BigInteger,
        sa.ForeignKey("inventory_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    ),
    sa.Column("case_id", sa.BigInteger, index=True),
    sa.Column("need_id", sa.BigInteger),
    sa.Column("reservation_id", sa.Text, index=True),
    sa.Column("unit_id", sa.Text),
    sa.Column("quantity", sa.Integer, nullable=False, server_default="1"),
    sa.Column("status", sa.Text, nullable=False, server_default="held"),
    sa.Column("nights", DATERANGE),
    sa.Column("decision_ticket_id", sa.BigInteger, index=True),
    sa.Column("delivery_ticket_id", sa.BigInteger),
    sa.Column("fee_eur", sa.Numeric(10, 2)),
    sa.Column("note", sa.Text),
    _created(),
    sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
    sa.Column("released_at", TS),
)

credentials = sa.Table(
    "credentials",
    metadata,
    _id(),
    _org(),
    sa.Column("handle", sa.Text, nullable=False, index=True),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("scope_type", sa.Text, nullable=False),
    sa.Column("scope_id", sa.Text, nullable=False),
    sa.Column("value_enc", sa.Text, nullable=False),
    sa.Column("fingerprint", sa.Text, nullable=False),
    sa.Column("valid_from", TS),
    sa.Column("valid_to", TS),
    sa.Column("source_ref", sa.Text, nullable=False),
    sa.Column("source_at", TS),
    sa.Column("status", sa.Text, nullable=False, server_default="confirmed"),
    _created(),
    sa.UniqueConstraint("handle", "source_ref", name="uq_credentials_handle_source"),
)

reservation_changes = sa.Table(
    "reservation_changes",
    metadata,
    _id(),
    _org(),
    sa.Column("reservation_id", sa.Text, nullable=False),
    sa.Column("case_id", sa.BigInteger),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("from_unit", sa.Text),
    sa.Column("to_unit", sa.Text),
    sa.Column("nights", DATERANGE),
    sa.Column("decision_ticket_id", sa.BigInteger),
    sa.Column("consent_ticket_id", sa.BigInteger),
    sa.Column("hold_id", sa.BigInteger),
    sa.Column("adapter_ref", sa.Text),
    sa.Column("at", TS, nullable=False),
    sa.Column("undone_at", TS),
)

payouts = sa.Table(
    "payouts",
    metadata,
    _id(),
    _org(),
    sa.Column("reservation_id", sa.Text, nullable=False),
    sa.Column("case_id", sa.BigInteger),
    sa.Column("decision_ticket_id", sa.BigInteger, nullable=False),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("amount_eur", sa.Numeric(10, 2), nullable=False),
    sa.Column("status", sa.Text, nullable=False, server_default="recorded"),
    sa.Column("adapter_ref", sa.Text),
    sa.Column("at", TS, nullable=False),
)

assist_items = sa.Table(
    "assist_items",
    metadata,
    _id(),
    _org(),
    sa.Column("case_id", sa.BigInteger, nullable=False, index=True),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("body", JSONB, nullable=False),
    sa.Column("source_refs", JSONB, nullable=False, server_default="[]"),
    sa.Column("event_id", sa.BigInteger),
    sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
    sa.Column("dismissed_at", TS),
    sa.Column("dismiss_reason", sa.Text),
    sa.Column("used_at", TS),
)

decisions = sa.Table(
    "decisions",
    metadata,
    _id(),
    _org(),
    sa.Column("session_id", sa.BigInteger),
    sa.Column("seq", sa.Integer),
    sa.Column("event_id", sa.BigInteger),
    sa.Column("case_id", sa.BigInteger, index=True),
    sa.Column("fault_id", sa.BigInteger),
    sa.Column("need_id", sa.BigInteger),
    sa.Column("actor", sa.Text, nullable=False, server_default="agent"),
    sa.Column("tool", sa.Text),
    sa.Column("args", JSONB),
    sa.Column("decided", sa.Text, nullable=False),
    sa.Column("lane", sa.Text),
    sa.Column("rule_ids", ARRAY(sa.BigInteger), nullable=False, server_default="{}"),
    sa.Column("snapshot", JSONB),
    sa.Column("snapshot_hash", sa.Text),
    sa.Column("verdict", sa.Text),
    sa.Column("level", sa.Text),
    sa.Column("policy_version", sa.Text),
    sa.Column("permission", JSONB),
    sa.Column("facts", JSONB, nullable=False, server_default="[]"),
    sa.Column("context_items", JSONB, nullable=False, server_default="[]"),
    sa.Column("rejected", JSONB, nullable=False, server_default="[]"),
    sa.Column("result", JSONB),
    sa.Column("undo", JSONB),
    sa.Column("undo_until", TS),
    sa.Column("undone_at", TS),
    sa.Column("situation_type", sa.Text),
    sa.Column("at", TS, nullable=False),
)

feedback = sa.Table(
    "feedback",
    metadata,
    _id(),
    _org(),
    sa.Column("decision_id", sa.BigInteger),
    sa.Column("case_id", sa.BigInteger),
    sa.Column("ticket_id", sa.BigInteger),
    sa.Column("from_type", sa.Text, nullable=False),
    sa.Column("from_sub", sa.Text),
    sa.Column("reason", sa.Text, nullable=False),
    sa.Column("note", sa.Text),
    sa.Column("effects", JSONB, nullable=False, server_default="[]"),
    sa.Column("at", TS, nullable=False),
)

llm_cache = sa.Table(
    "llm_cache",
    metadata,
    sa.Column("key", sa.Text, primary_key=True),
    _org(),
    sa.Column("response", JSONB, nullable=False),
    _created(),
)

findings = sa.Table(
    "findings",
    metadata,
    _id(),
    _org(),
    sa.Column("check", sa.Text, nullable=False),
    sa.Column("task_id", sa.BigInteger),
    sa.Column("summary", sa.Text, nullable=False),
    sa.Column("situation_type", sa.Text),
    sa.Column("subject_ref", sa.Text),
    sa.Column("proof", JSONB, nullable=False, server_default="[]"),
    sa.Column("affected_stays", JSONB, nullable=False, server_default="[]"),
    sa.Column("deadline_at", TS),
    sa.Column("city", sa.Text),
    sa.Column("property_id", sa.Text),
    sa.Column("severity", sa.Integer, nullable=False, server_default="50"),
    sa.Column("case_id", sa.BigInteger),
    sa.Column("fault_id", sa.BigInteger),
    sa.Column("event_id", sa.BigInteger),
    sa.Column("status", sa.Text, nullable=False, server_default="open"),
    sa.Column("dedupe_key", sa.Text, nullable=False),
    sa.Column("at", TS, nullable=False),
    sa.UniqueConstraint("organisation_id", "dedupe_key", name="uq_findings_dedupe"),
)

reports = sa.Table(
    "reports",
    metadata,
    _id(),
    _org(),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("period", sa.Text, nullable=False),
    sa.Column("property_id", sa.Text),
    sa.Column("summary", sa.Text, nullable=False),
    sa.Column("items", JSONB, nullable=False, server_default="[]"),
    sa.Column("at", TS, nullable=False),
)

uploads = sa.Table(
    "uploads",
    metadata,
    _id(),
    _org(),
    sa.Column("token", sa.Text, nullable=False, unique=True),
    sa.Column("mime", sa.Text, nullable=False),
    sa.Column("size", sa.Integer, nullable=False),
    sa.Column("path", sa.Text, nullable=False),
    sa.Column("created_by", sa.Text),
    _created(),
)

sim_state = sa.Table(
    "sim_state",
    metadata,
    sa.Column("organisation_id", sa.Uuid, primary_key=True),
    sa.Column("now", TS, nullable=False),
    sa.Column("snapshot_at", TS, nullable=False),
    sa.Column("pack_path", sa.Text),
    sa.Column("branch", JSONB, nullable=False, server_default="{}"),
    sa.Column("withheld", JSONB, nullable=False, server_default="[]"),
    sa.Column("loaded_at", TS),
)

# --------------------------------------------------------------------------- tickets

OPEN_TICKET_STATUSES = ("open", "offered", "accepted", "blocked", "on_hold", "done_claimed")

tickets = sa.Table(
    "tickets",
    metadata,
    _id(),
    _org(),
    sa.Column("type", sa.Text, nullable=False),
    sa.Column("kind", sa.Text),
    sa.Column("parent_type", sa.Text),
    sa.Column("parent_id", sa.BigInteger),
    sa.Column("case_id", sa.BigInteger, index=True),
    sa.Column("fault_id", sa.BigInteger, index=True),
    sa.Column("need_id", sa.BigInteger),
    sa.Column("unit_id", sa.Text),
    sa.Column("reservation_id", sa.Text),
    sa.Column("title", sa.Text, nullable=False),
    sa.Column("brief", JSONB, nullable=False, server_default="{}"),
    sa.Column("brief_language", sa.Text),
    sa.Column("owner_type", sa.Text, nullable=False),
    sa.Column("owner_ref", sa.Text, nullable=False),
    sa.Column("trade", sa.Text),
    sa.Column("skills", ARRAY(sa.Text), nullable=False, server_default="{}"),
    sa.Column("worker_id", sa.BigInteger),
    sa.Column("vendor_reason", sa.Text),
    sa.Column("candidates", JSONB, nullable=False, server_default="[]"),
    sa.Column("excluded_vendor_ids", ARRAY(sa.BigInteger), nullable=False, server_default="{}"),
    sa.Column("answer_by", TS),
    sa.Column("offer_count", sa.Integer, nullable=False, server_default="0"),
    sa.Column("accepted_by", sa.Text),
    sa.Column("accepted_at", TS),
    sa.Column("planned_at", TS),
    sa.Column("due_at", TS),
    sa.Column("depends_on", ARRAY(sa.BigInteger), nullable=False, server_default="{}"),
    sa.Column("goal_key", sa.Text),
    sa.Column("linked_job_id", sa.BigInteger),
    sa.Column("pack_job_id", sa.BigInteger),
    sa.Column("proof_type", sa.Text),
    sa.Column("proof", JSONB, nullable=False, server_default="[]"),
    sa.Column("budget_ceiling_eur", sa.Numeric(10, 2)),
    sa.Column("cost_estimate_eur", sa.Numeric(10, 2)),
    sa.Column("decision", JSONB),
    sa.Column("decide_by", TS),
    sa.Column("result", JSONB),
    sa.Column("decided_by", sa.Text),
    sa.Column("decided_at", TS),
    sa.Column("case_ids", ARRAY(sa.BigInteger), nullable=False, server_default="{}"),
    sa.Column("rank_band", sa.Integer, nullable=False, server_default="3"),
    sa.Column("rank_score", sa.Integer, nullable=False, server_default="0"),
    sa.Column("rank_reasons", JSONB, nullable=False, server_default="[]"),
    sa.Column("status", sa.Text, nullable=False, server_default="open"),
    sa.Column("source", sa.Text, nullable=False, server_default="engine"),
    sa.Column("seen_by_owner_at", TS),
    _created(),
    sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
)
sa.Index(
    "uq_tickets_open_goal_key",
    tickets.c.organisation_id,
    tickets.c.goal_key,
    unique=True,
    postgresql_where=sa.and_(
        tickets.c.goal_key.isnot(None), tickets.c.status.in_(OPEN_TICKET_STATUSES)
    ),
)

ticket_updates = sa.Table(
    "ticket_updates",
    metadata,
    _id(),
    _org(),
    sa.Column("ticket_id", sa.BigInteger, nullable=False, index=True),
    sa.Column("at", TS, nullable=False),
    sa.Column("by", sa.Text, nullable=False),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("body", JSONB, nullable=False, server_default="{}"),
)

ticket_links = sa.Table(
    "ticket_links",
    metadata,
    _id(),
    _org(),
    sa.Column("ticket_id", sa.BigInteger, nullable=False, index=True),
    sa.Column("subject_type", sa.Text, nullable=False),
    sa.Column("subject_id", sa.BigInteger, nullable=False),
    sa.UniqueConstraint("ticket_id", "subject_type", "subject_id", name="uq_ticket_links"),
)

pending_calls = sa.Table(
    "pending_calls",
    metadata,
    _id(),
    _org(),
    sa.Column("session_id", sa.BigInteger, nullable=False),
    sa.Column("tool_call_seq", sa.Integer),
    sa.Column("tool", sa.Text, nullable=False),
    sa.Column("args", JSONB, nullable=False),
    sa.Column("idem_key", sa.Text),
    sa.Column("waiting_for", sa.Text, nullable=False),
    sa.Column("ref_id", sa.BigInteger, nullable=False),
    sa.Column("decision_id", sa.BigInteger),
    sa.Column("created_at", TS, nullable=False),
    sa.Column("resolved_at", TS),
    sa.Column("outcome", JSONB),
)

# --------------------------------------------------------------------------- vendors

trades = sa.Table(
    "trades",
    metadata,
    sa.Column("organisation_id", sa.Uuid, primary_key=True),
    sa.Column("slug", sa.Text, primary_key=True),
    sa.Column("title", sa.Text, nullable=False),
)

vendors = sa.Table(
    "vendors",
    metadata,
    _id(),
    _org(),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("legal_name", sa.Text),
    sa.Column("internal", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("status", sa.Text, nullable=False, server_default="active"),
    sa.Column("languages", ARRAY(sa.Text), nullable=False, server_default="{}"),
    sa.Column("contacts", JSONB, nullable=False, server_default="[]"),
    sa.Column("base_city", sa.Text),
    sa.Column("base_lat", sa.Float),
    sa.Column("base_lon", sa.Float),
    sa.Column("max_parallel_jobs", sa.Integer, nullable=False, server_default="2"),
    sa.Column("hours_text", sa.Text),
    sa.Column("notes", sa.Text),
    sa.Column("pack_ref", sa.Text),
    sa.Column("source", sa.Text, nullable=False, server_default="pack"),
    _created(),
)

vendor_services = sa.Table(
    "vendor_services",
    metadata,
    _id(),
    _org(),
    sa.Column("vendor_id", sa.BigInteger, nullable=False, index=True),
    sa.Column("trade", sa.Text, nullable=False),
    sa.Column("skills", ARRAY(sa.Text), nullable=False, server_default="{}"),
    sa.Column("lead_time_days", sa.Integer, nullable=False, server_default="0"),
    sa.Column("notes", sa.Text),
)

vendor_areas = sa.Table(
    "vendor_areas",
    metadata,
    _id(),
    _org(),
    sa.Column("vendor_id", sa.BigInteger, nullable=False, index=True),
    sa.Column("city", sa.Text, nullable=False),
    sa.Column("postcodes", ARRAY(sa.Text)),
)

vendor_workers = sa.Table(
    "vendor_workers",
    metadata,
    _id(),
    _org(),
    sa.Column("vendor_id", sa.BigInteger, nullable=False, index=True),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("languages", ARRAY(sa.Text), nullable=False, server_default="{}"),
    sa.Column("pack_ref", sa.Text),
    sa.Column("status", sa.Text, nullable=False, server_default="active"),
    sa.Column("skills", ARRAY(sa.Text), nullable=False, server_default="{}"),
    sa.Column("base_lat", sa.Float),
    sa.Column("base_lon", sa.Float),
)

vendor_hours = sa.Table(
    "vendor_hours",
    metadata,
    _id(),
    _org(),
    sa.Column("vendor_id", sa.BigInteger, nullable=False, index=True),
    sa.Column("worker_id", sa.BigInteger),
    sa.Column("weekday", sa.Integer, nullable=False),
    sa.Column("from_time", sa.Time, nullable=False),
    sa.Column("to_time", sa.Time, nullable=False),
    sa.Column("mode", sa.Text, nullable=False, server_default="regular"),
    sa.Column("callout_eur", sa.Numeric(10, 2)),
    sa.Column("price_note", sa.Text),
    sa.Column("valid_on", DATERANGE),
)

vendor_time_off = sa.Table(
    "vendor_time_off",
    metadata,
    _id(),
    _org(),
    sa.Column("vendor_id", sa.BigInteger, nullable=False, index=True),
    sa.Column("worker_id", sa.BigInteger),
    sa.Column("period", TSTZRANGE, nullable=False),
    sa.Column("reason", sa.Text),
    sa.Column("set_by", sa.Text),
)

vendor_preferences = sa.Table(
    "vendor_preferences",
    metadata,
    _id(),
    _org(),
    sa.Column("scope_type", sa.Text, nullable=False),
    sa.Column("scope_id", sa.Text, nullable=False),
    sa.Column("trade", sa.Text, nullable=False),
    sa.Column("vendor_id", sa.BigInteger, nullable=False),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("reason", sa.Text),
    sa.Column("set_by", sa.Text),
    sa.UniqueConstraint(
        "organisation_id", "scope_type", "scope_id", "trade", "vendor_id", name="uq_vendor_prefs"
    ),
)

# --------------------------------------------------------------------------- conversations

conversations = sa.Table(
    "conversations",
    metadata,
    _id(),
    _org(),
    sa.Column("reservation_id", sa.Text, index=True),
    sa.Column("counterpart_type", sa.Text, nullable=False),
    sa.Column("counterpart_ref", sa.Text, nullable=False),
    sa.Column("channel", sa.Text),
    sa.Column("pack_id", sa.Text),
    sa.Column("staff_read_at", TS),
    sa.Column("staff_read_message_id", sa.BigInteger),
    sa.Column("pack_metadata", JSONB, nullable=False, server_default="{}"),
    _created(),
)

messages = sa.Table(
    "messages",
    metadata,
    _id(),
    _org(),
    sa.Column("conversation_id", sa.BigInteger, nullable=False, index=True),
    sa.Column("case_id", sa.BigInteger),
    sa.Column("at", TS, nullable=False),
    sa.Column("direction", sa.Text, nullable=False),
    sa.Column("sender_type", sa.Text, nullable=False),
    sa.Column("sender_name", sa.Text),
    sa.Column("text", sa.Text, nullable=False),
    sa.Column("language", sa.Text),
    sa.Column("attachments", JSONB, nullable=False, server_default="[]"),
    sa.Column("source", sa.Text, nullable=False),
    sa.Column("category", sa.Text),
    sa.Column("is_automation", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("reply_draft_id", sa.BigInteger),
    sa.Column("scheduled_for", TS),
    sa.Column("held", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("notification_id", sa.Text),
    sa.Column("delivery_status", sa.Text),
    sa.Column("idem_key", sa.Text, unique=True),
    sa.Column("pack_id", sa.Text),
    sa.Column("modality", sa.Text),
    sa.Column("event_id", sa.BigInteger, index=True),
)

call_sessions = sa.Table(
    "call_sessions",
    metadata,
    sa.Column("id", sa.Text, primary_key=True),
    _org(),
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("body", JSONB, nullable=False),
)

call_events = sa.Table(
    "call_events",
    metadata,
    _id(),
    _org(),
    sa.Column(
        "session_id", sa.Text, sa.ForeignKey("call_sessions.id", ondelete="CASCADE"), nullable=False
    ),
    sa.Column("seq", sa.Integer, nullable=False),
    sa.Column("body", JSONB, nullable=False),
    sa.UniqueConstraint("session_id", "seq", name="uq_call_events_seq"),
)

outbound_calls = sa.Table(
    "outbound_calls",
    metadata,
    _id(),
    _org(),
    sa.Column("idem_key", sa.Text, nullable=False, unique=True),
    sa.Column("port", sa.Text, nullable=False),
    sa.Column("operation", sa.Text, nullable=False),
    sa.Column("body", JSONB, nullable=False),
    sa.Column("status", sa.Text, nullable=False, server_default="pending"),
    sa.Column("deliver_after", TS),
    sa.Column("decision_id", sa.BigInteger),
    sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
    sa.Column("response", JSONB),
    sa.Column("message_id", sa.BigInteger),
    _created(),
    sa.Column("sent_at", TS),
)

# --------------------------------------------------------------------------- agent sessions

agent_sessions = sa.Table(
    "agent_sessions",
    metadata,
    _id(),
    _org(),
    sa.Column("subject_type", sa.Text, nullable=False),
    sa.Column("subject_id", sa.BigInteger, nullable=False),
    sa.Column("status", sa.Text, nullable=False, server_default="active"),
    sa.Column("summary", sa.Text),
    sa.Column("summary_upto_seq", sa.Integer, nullable=False, server_default="0"),
    sa.Column("tokens_total", sa.Integer, nullable=False, server_default="0"),
    sa.Column("stuck_count", sa.Integer, nullable=False, server_default="0"),
    sa.Column("last_seq", sa.Integer, nullable=False, server_default="0"),
    sa.Column("lease_owner", sa.Text),
    sa.Column("lease_until", TS),
    _created(),
    sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
    sa.UniqueConstraint(
        "organisation_id", "subject_type", "subject_id", name="uq_agent_sessions_subject"
    ),
)

session_messages = sa.Table(
    "session_messages",
    metadata,
    _id(),
    _org(),
    sa.Column("session_id", sa.BigInteger, nullable=False),
    sa.Column("seq", sa.Integer, nullable=False),
    sa.Column("at", TS, nullable=False),
    sa.Column("role", sa.Text, nullable=False),
    sa.Column("raw", JSONB, nullable=False, server_default="{}"),
    sa.Column("text", sa.Text),
    sa.Column("tool", sa.Text),
    sa.Column("idem_key", sa.Text, index=True),
    sa.Column("verdict", sa.Text),
    sa.Column("model", sa.Text),
    sa.Column("tier", sa.Integer),
    sa.Column("tokens_in", sa.Integer),
    sa.Column("tokens_out", sa.Integer),
    sa.Column("event_id", sa.BigInteger),
    sa.Column("decision_id", sa.BigInteger),
    sa.UniqueConstraint("session_id", "seq", name="uq_session_messages_seq"),
)

# --------------------------------------------------------------------------- retrieval and replies

knowledge_chunks = sa.Table(
    "knowledge_chunks",
    metadata,
    _id(),
    _org(),
    sa.Column("source_type", sa.Text, nullable=False),
    sa.Column("source_ref", sa.Text, nullable=False),
    sa.Column("scope_type", sa.Text, nullable=False),
    sa.Column("scope_id", sa.Text),
    sa.Column("title", sa.Text),
    sa.Column("text", sa.Text, nullable=False),
    sa.Column(
        "tsv",
        TSVECTOR,
        sa.Computed("to_tsvector('simple', coalesce(title, '') || ' ' || text)", persisted=True),
    ),
    sa.Column("source_at", TS),
    sa.Column("stale", sa.Boolean, nullable=False, server_default=sa.false()),
)
sa.Index("ix_knowledge_chunks_tsv", knowledge_chunks.c.tsv, postgresql_using="gin")

precedents = sa.Table(
    "precedents",
    metadata,
    _id(),
    _org(),
    sa.Column("need_id", sa.BigInteger),
    sa.Column("situation_type", sa.Text, nullable=False),
    sa.Column("unit_id", sa.Text),
    sa.Column("fault_family", sa.Text),
    sa.Column("what_was_done", sa.Text, nullable=False),
    sa.Column("compensation", sa.Text),
    sa.Column("outcome", sa.Text),
    sa.Column("decided_by_team", sa.Text),
    sa.Column("source_ref", sa.Text),
    sa.Column("at", TS),
)

reply_drafts = sa.Table(
    "reply_drafts",
    metadata,
    _id(),
    _org(),
    sa.Column("case_id", sa.BigInteger, index=True),
    sa.Column("fault_id", sa.BigInteger),
    sa.Column("audience", sa.Text, nullable=False),
    sa.Column("recipient_ref", sa.Text),
    sa.Column("language", sa.Text),
    sa.Column("brief", JSONB, nullable=False),
    sa.Column("draft", sa.Text, nullable=False),
    sa.Column("translation_en", sa.Text),
    sa.Column("checks", JSONB, nullable=False, server_default="[]"),
    sa.Column("critic", JSONB),
    sa.Column("final", sa.Text),
    sa.Column("sent_by", sa.Text),
    sa.Column("edited", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("message_id", sa.BigInteger),
    sa.Column("idem_key", sa.Text, unique=True),
    sa.Column("at", TS, nullable=False),
    sa.Column("sent_at", TS),
)

style_examples = sa.Table(
    "style_examples",
    metadata,
    _id(),
    _org(),
    sa.Column("language", sa.Text, nullable=False),
    sa.Column("situation_type", sa.Text),
    sa.Column("text", sa.Text, nullable=False),
    sa.Column("source", sa.Text, nullable=False),
    _created(),
)

knowledge_fixes = sa.Table(
    "knowledge_fixes",
    metadata,
    _id(),
    _org(),
    sa.Column("source_ref", sa.Text, nullable=False),
    sa.Column("fact_id", sa.BigInteger),
    sa.Column("owner_person", sa.Text),
    sa.Column("current_text", sa.Text, nullable=False),
    sa.Column("proposed_text", sa.Text, nullable=False),
    sa.Column("evidence", JSONB, nullable=False, server_default="[]"),
    sa.Column("affected_stays", JSONB, nullable=False, server_default="[]"),
    sa.Column("status", sa.Text, nullable=False, server_default="pending"),
    sa.Column("decided_by", sa.Text),
    sa.Column("note", sa.Text),
    _created(),
)

# --------------------------------------------------------------------------- playbooks

playbooks = sa.Table(
    "playbooks",
    metadata,
    sa.Column("organisation_id", sa.Uuid, primary_key=True),
    sa.Column("id", sa.Text, primary_key=True),
    sa.Column("title", sa.Text, nullable=False),
    sa.Column("scope", sa.Text, nullable=False),
    sa.Column("owner_team", sa.Text, nullable=False),
    sa.Column("situation_types", ARRAY(sa.Text), nullable=False, server_default="{}"),
    sa.Column("active_version_id", sa.BigInteger),
)

playbook_versions = sa.Table(
    "playbook_versions",
    metadata,
    _id(),
    _org(),
    sa.Column("playbook_id", sa.Text, nullable=False),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("body", JSONB, nullable=False),
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("created_by", sa.Text, nullable=False),
    sa.Column("based_on", sa.BigInteger),
    sa.Column("change_reason", sa.Text),
    sa.Column("evidence", JSONB, nullable=False, server_default="[]"),
    sa.Column("approved_by", sa.Text),
    sa.Column("uses", sa.Integer, nullable=False, server_default="0"),
    sa.Column("met", sa.Integer, nullable=False, server_default="0"),
    sa.Column("corrections", sa.Integer, nullable=False, server_default="0"),
    _created(),
    sa.UniqueConstraint("organisation_id", "playbook_id", "version", name="uq_playbook_version"),
)

playbook_rules = sa.Table(
    "playbook_rules",
    metadata,
    _id(),
    _org(),
    sa.Column("playbook_id", sa.Text, index=True),
    sa.Column("step", sa.Text),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("priority", sa.Integer, nullable=False, server_default="50"),
    sa.Column("when", JSONB, nullable=False, server_default="{}"),
    sa.Column("then", JSONB, nullable=False, server_default="{}"),
    sa.Column("why", sa.Text, nullable=False, server_default=""),
    sa.Column("status", sa.Text, nullable=False, server_default="draft"),
    sa.Column("created_by", sa.Text, nullable=False, server_default="seed"),
    sa.Column("evidence", JSONB, nullable=False, server_default="[]"),
    sa.Column("backtest", JSONB),
    sa.Column("approved_by", sa.Text),
    sa.Column("active_from_seq", sa.Integer),
    sa.Column("retired_at_seq", sa.Integer),
    sa.Column("fired", sa.Integer, nullable=False, server_default="0"),
    sa.Column("met_after", sa.Integer, nullable=False, server_default="0"),
    sa.Column("overridden", sa.Integer, nullable=False, server_default="0"),
    sa.Column("shadow_agree", sa.Integer, nullable=False, server_default="0"),
    sa.Column("shadow_disagree", sa.Integer, nullable=False, server_default="0"),
    sa.Column("ontology_predicate_id", sa.BigInteger, index=True),
    _created(),
)

ruleset_meta = sa.Table(
    "ruleset_meta",
    metadata,
    sa.Column("organisation_id", sa.Uuid, primary_key=True),
    sa.Column("seq", sa.Integer, nullable=False, server_default="0"),
)

# --------------------------------------------------------------------------- ontology

ONTOLOGY_STATUSES = ("draft", "certified", "disputed", "retired")
ONTOLOGY_VALUE_TYPES = ("bool", "enum", "number", "duration", "text", "fact_status")
ONTOLOGY_RESOLVER_KINDS = ("core_code", "fact_store", "unit_field", "observation_enum")
ONTOLOGY_SCOPE_LEVELS = ("unit", "building", "property", "city", "reservation", "case", "org")
ONTOLOGY_SYSTEM_SCOPE_TYPES = ("city", "property", "building", "unit")
ONTOLOGY_SYSTEM_KINDS = (
    "heating",
    "hot_water",
    "boiler",
    "smart_lock",
    "building_door",
    "wifi",
    "appliance",
    "lift",
)
ONTOLOGY_OWNER_PARTIES = ("arbio", "building_management", "owner", "vendor", "provider")
ONTOLOGY_EDGE_RELATIONS = (
    "owned_by",
    "requires_trade",
    "forbids_party",
    "requires_consent",
    "requires_proof",
    "blocks_ticket",
    "mutates_ticket",
    "spawns_ticket",
    "holds_message",
    "impacts_scope",
    "re_ranks_scope",
    "guest_action",
    "never_guest_action",
)

ontology_predicates = sa.Table(
    "ontology_predicates",
    metadata,
    _id(),
    _org(),
    sa.Column("slug", sa.Text, nullable=False),
    sa.Column("value_type", sa.Text, nullable=False),
    sa.Column("allowed_values", JSONB),
    sa.Column("resolver_kind", sa.Text, nullable=False, server_default="fact_store"),
    sa.Column("resolver_spec", JSONB, nullable=False, server_default="{}"),
    sa.Column("scope_level", sa.Text, nullable=False, server_default="unit"),
    sa.Column("visibility", sa.Text, nullable=False, server_default="admin"),
    sa.Column("status", sa.Text, nullable=False, server_default="draft"),
    sa.Column("evidence", JSONB, nullable=False, server_default="[]"),
    sa.Column("certified_by", sa.Text),
    sa.Column("certified_at", TS),
    _created(),
    sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
    sa.UniqueConstraint("organisation_id", "slug", name="uq_ontology_predicates_org_slug"),
)

ontology_systems = sa.Table(
    "ontology_systems",
    metadata,
    _id(),
    _org(),
    sa.Column("scope_type", sa.Text, nullable=False),
    sa.Column("scope_id", sa.Text, nullable=False),
    sa.Column("system_kind", sa.Text, nullable=False),
    sa.Column("owner_party", sa.Text, nullable=False),
    sa.Column("owner_ref", sa.Text),
    sa.Column("hard_no_touch", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("preferred_trade", sa.Text),
    sa.Column("preferred_vendor_id", sa.BigInteger),
    sa.Column("attributes", JSONB, nullable=False, server_default="{}"),
    sa.Column("status", sa.Text, nullable=False, server_default="draft"),
    sa.Column("evidence", JSONB, nullable=False, server_default="[]"),
    sa.Column("certified_by", sa.Text),
    sa.Column("certified_at", TS),
    _created(),
    sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
    sa.UniqueConstraint(
        "organisation_id",
        "scope_type",
        "scope_id",
        "system_kind",
        name="uq_ontology_systems_scope_kind",
    ),
)
sa.Index(
    "ix_ontology_systems_scope",
    ontology_systems.c.organisation_id,
    ontology_systems.c.scope_type,
    ontology_systems.c.scope_id,
)

ontology_edges = sa.Table(
    "ontology_edges",
    metadata,
    _id(),
    _org(),
    sa.Column("from_type", sa.Text, nullable=False),
    sa.Column("from_key", sa.Text, nullable=False),
    sa.Column("relation", sa.Text, nullable=False),
    sa.Column("to_type", sa.Text, nullable=False),
    sa.Column("to_key", sa.Text, nullable=False),
    sa.Column("scope_type", sa.Text),
    sa.Column("scope_id", sa.Text),
    sa.Column("conditions", JSONB, nullable=False, server_default="{}"),
    sa.Column("params", JSONB, nullable=False, server_default="{}"),
    sa.Column("status", sa.Text, nullable=False, server_default="draft"),
    sa.Column("evidence", JSONB, nullable=False, server_default="[]"),
    sa.Column("certified_by", sa.Text),
    sa.Column("certified_at", TS),
    _created(),
    sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
)
sa.Index(
    "ix_ontology_edges_from",
    ontology_edges.c.organisation_id,
    ontology_edges.c.from_key,
    ontology_edges.c.relation,
)

# --------------------------------------------------------------------------- scheduler

scheduled_tasks = sa.Table(
    "scheduled_tasks",
    metadata,
    _id(),
    _org(),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("handler", sa.Text, nullable=False),
    sa.Column("params", JSONB, nullable=False, server_default="{}"),
    sa.Column("schedule_kind", sa.Text, nullable=False),
    sa.Column("schedule_value", sa.Text, nullable=False),
    sa.Column("schedule_tz", sa.Text, nullable=False, server_default="Europe/Berlin"),
    sa.Column("next_run_at", TS),
    sa.Column("override_next_run_at", TS),
    sa.Column("override_reason", sa.Text),
    sa.Column("case_id", sa.BigInteger),
    sa.Column("fault_id", sa.BigInteger),
    sa.Column("created_by", sa.Text, nullable=False),
    sa.Column("protected", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.true()),
    sa.Column("expires_at", TS),
    sa.Column("max_runs", sa.Integer),
    sa.Column("run_count", sa.Integer, nullable=False, server_default="0"),
    sa.Column("reason", sa.Text),
    _created(),
)

task_runs = sa.Table(
    "task_runs",
    metadata,
    _id(),
    _org(),
    sa.Column("task_id", sa.BigInteger, nullable=False, index=True),
    sa.Column("planned_at", TS),
    sa.Column("ran_at", TS, nullable=False),
    sa.Column("outcome", sa.Text, nullable=False),
    sa.Column("events_emitted", sa.Integer, nullable=False, server_default="0"),
    sa.Column("detail", JSONB, nullable=False, server_default="{}"),
)

# Tables cleared by POST /sim/reset; the pack mirror and seeds are reloaded by /sim/load.
planning_work = sa.Table(
    "planning_work",
    metadata,
    sa.Column("ticket_id", sa.BigInteger, primary_key=True),
    _org(),
    sa.Column("unit_id", sa.Text, nullable=False),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("arrival_reservation_id", sa.Text),
    sa.Column("departure_reservation_id", sa.Text),
    sa.Column("window_start", TS, nullable=False),
    sa.Column("window_end", TS, nullable=False),
    sa.Column("duration_minutes", sa.Integer, nullable=False),
    sa.Column("started_at", TS),
    sa.Column("person_key", sa.Text),
    sa.Column("reserved_period", TSTZRANGE),
    sa.Column("reason_code", sa.Text),
    sa.Column("reason", sa.Text),
    sa.Column("model", sa.Text),
    sa.Column("declined_worker_ids", ARRAY(sa.BigInteger), nullable=False, server_default="{}"),
    sa.Column("updated_at", TS, nullable=False),
    ExcludeConstraint(
        ("organisation_id", "="),
        ("person_key", "="),
        ("reserved_period", "&&"),
        name="planning_person_no_overlap",
    ),
    ExcludeConstraint(
        ("organisation_id", "="),
        ("unit_id", "="),
        ("reserved_period", "&&"),
        name="planning_unit_no_overlap",
    ),
)

planning_checkouts = sa.Table(
    "planning_checkouts",
    metadata,
    sa.Column("organisation_id", sa.Uuid, primary_key=True),
    sa.Column("reservation_id", sa.Text, primary_key=True),
    sa.Column("unit_id", sa.Text, nullable=False),
    sa.Column("event_id", sa.BigInteger, nullable=False),
    sa.Column("confirmed_at", TS, nullable=False),
)

planning_runs = sa.Table(
    "planning_runs",
    metadata,
    _id(),
    _org(),
    sa.Column("request_key", sa.Text),
    sa.Column("trigger", sa.Text, nullable=False),
    sa.Column("unit_ids", ARRAY(sa.Text), nullable=False),
    sa.Column("model", sa.Text),
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("summary", sa.Text, nullable=False),
    _created(),
    sa.UniqueConstraint("organisation_id", "request_key", name="uq_planning_run_request"),
)

copilot_chats = sa.Table(
    "copilot_chats",
    metadata,
    _id(),
    _org(),
    sa.Column("operator_sub", sa.Text, nullable=False),
    sa.Column("case_id", sa.BigInteger),
    sa.Column("reservation_id", sa.Text),
    sa.Column("title", sa.Text, nullable=False),
    _created(),
    sa.Column("updated_at", TS, nullable=False),
)
sa.Index("ix_copilot_chat_owner", copilot_chats.c.organisation_id, copilot_chats.c.operator_sub)

copilot_turns = sa.Table(
    "copilot_turns",
    metadata,
    _id(),
    _org(),
    sa.Column("chat_id", sa.BigInteger, sa.ForeignKey("copilot_chats.id"), nullable=False),
    sa.Column("request_id", sa.Text, nullable=False),
    sa.Column("request_hash", sa.Text, nullable=False),
    sa.Column("question", sa.Text, nullable=False),
    sa.Column("ticket_ids", ARRAY(sa.BigInteger), nullable=False),
    sa.Column("apply_requested", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("answer", sa.Text),
    sa.Column("progress", JSONB, nullable=False, server_default="[]"),
    sa.Column("sources", JSONB, nullable=False, server_default="[]"),
    sa.Column("started_at", TS, nullable=False),
    sa.Column("answered_at", TS),
    _created(),
    sa.UniqueConstraint("chat_id", "request_id"),
)

copilot_proposals = sa.Table(
    "copilot_proposals",
    metadata,
    _id(),
    _org(),
    sa.Column(
        "turn_id", sa.BigInteger, sa.ForeignKey("copilot_turns.id"), nullable=False, index=True
    ),
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("tickets", JSONB, nullable=False),
    sa.Column("evidence", JSONB, nullable=False),
    sa.Column("applied_at", TS),
    _created(),
)

assignment_corrections = sa.Table(
    "assignment_corrections",
    metadata,
    _id(),
    _org(),
    sa.Column("ticket_id", sa.BigInteger, sa.ForeignKey("tickets.id"), nullable=False),
    sa.Column("case_id", sa.BigInteger),
    sa.Column("property_id", sa.Text, nullable=False),
    sa.Column("work_type", sa.Text, nullable=False),
    sa.Column("scope", sa.Text, nullable=False),
    sa.Column("owner_ref", sa.Text, nullable=False),
    sa.Column("reason", sa.Text, nullable=False),
    sa.Column("actor_sub", sa.Text, nullable=False),
    sa.Column("actor_name", sa.Text, nullable=False),
    sa.Column("before", JSONB, nullable=False),
    sa.Column("assigned_at", TS, nullable=False),
    sa.CheckConstraint("scope IN ('once', 'property')", name="ck_assignment_correction_scope"),
)
sa.Index(
    "ix_assignment_correction_ticket",
    assignment_corrections.c.organisation_id,
    assignment_corrections.c.ticket_id,
    assignment_corrections.c.id,
)
sa.Index(
    "ix_assignment_correction_scope",
    assignment_corrections.c.organisation_id,
    assignment_corrections.c.property_id,
    assignment_corrections.c.work_type,
    assignment_corrections.c.id,
)

operating_lesson_runs = sa.Table(
    "operating_lesson_runs",
    metadata,
    _id(),
    _org(),
    sa.Column("trigger", sa.Text, nullable=False),
    sa.Column("actor_sub", sa.Text, nullable=False),
    sa.Column("created_at", TS, nullable=False),
    sa.Column("candidates", sa.Integer, nullable=False, server_default="0"),
)

operating_lessons = sa.Table(
    "operating_lessons",
    metadata,
    _id(),
    _org(),
    sa.Column(
        "correction_id", sa.BigInteger, sa.ForeignKey("assignment_corrections.id"), nullable=False
    ),
    sa.Column("source_ticket_id", sa.BigInteger, sa.ForeignKey("tickets.id"), nullable=False),
    sa.Column("source_case_id", sa.BigInteger),
    sa.Column("source_event_id", sa.BigInteger),
    sa.Column(
        "review_run_id", sa.BigInteger, sa.ForeignKey("operating_lesson_runs.id"), nullable=False
    ),
    sa.Column("property_id", sa.Text, nullable=False),
    sa.Column("work_type", sa.Text, nullable=False),
    sa.Column("owner_ref", sa.Text, nullable=False),
    sa.Column("reason", sa.Text, nullable=False),
    sa.Column("evidence", JSONB, nullable=False),
    sa.Column("replay", JSONB, nullable=False, server_default="{}"),
    sa.Column("status", sa.Text, nullable=False, server_default="pending"),
    sa.Column("created_at", TS, nullable=False),
    sa.Column("approved_at", TS),
    sa.Column("approved_by", sa.Text),
    sa.Column("rejected_at", TS),
    sa.Column("rejected_by", sa.Text),
    sa.Column("rejection_reason", sa.Text),
    sa.CheckConstraint(
        "status IN ('pending', 'approved', 'superseded', 'rejected')",
        name="ck_operating_lesson_status",
    ),
    sa.UniqueConstraint("correction_id", name="uq_operating_lesson_correction"),
)
sa.Index(
    "uq_operating_lesson_active_scope",
    operating_lessons.c.organisation_id,
    operating_lessons.c.property_id,
    operating_lessons.c.work_type,
    unique=True,
    postgresql_where=operating_lessons.c.status == "approved",
)


ENGINE_TABLES = (
    events,
    cases,
    needs,
    faults,
    impacts,
    promises,
    facts,
    fact_sources,
    holds,
    inventory_items,
    inventory_allocations,
    reservation_changes,
    payouts,
    assist_items,
    decisions,
    feedback,
    findings,
    reports,
    tickets,
    planning_work,
    planning_checkouts,
    planning_runs,
    ticket_updates,
    ticket_links,
    pending_calls,
    conversations,
    messages,
    call_sessions,
    call_events,
    outbound_calls,
    agent_sessions,
    session_messages,
    precedents,
    reply_drafts,
    style_examples,
    knowledge_fixes,
    playbooks,
    playbook_versions,
    playbook_rules,
    ruleset_meta,
    ontology_predicates,
    ontology_systems,
    ontology_edges,
    scheduled_tasks,
    task_runs,
    knowledge_chunks,
    credentials,
    copilot_chats,
    copilot_turns,
    copilot_proposals,
    assignment_corrections,
    operating_lesson_runs,
    operating_lessons,
)
PACK_TABLES = (
    properties,
    units,
    reservations,
    locks,
    access_codes,
    climate_devices,
    unit_sensors,
    people,
    knowledge,
    emails,
    trades,
    vendors,
    vendor_services,
    vendor_areas,
    vendor_workers,
    vendor_hours,
    vendor_time_off,
    vendor_preferences,
)
