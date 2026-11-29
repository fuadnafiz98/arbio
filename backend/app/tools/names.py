"""The closed list of agent tools (plan section 10). The registry must match it."""

READ_TOOLS = (
    "get_stay",
    "get_unit",
    "find_availability",
    "get_lock_state",
    "get_jobs",
    "find_vendors",
    "get_vendor",
    "get_facts",
    "search_knowledge",
    "get_precedents",
    "get_guest_history",
    "read_session",
    "look_up_outside",
    "check_inventory",
    "get_weather",
    "get_climate",
    "get_unit_devices",
)
CHANGE_TOOLS = (
    # Guest
    "message_guest",
    "ask_clarifying_question",
    "ask_guest_consent",
    "send_credential",
    # Work
    "open_tickets",
    "assign_vendor",
    "move_job",
    "hold_job",
    "cancel_job",
    "contact_outside",
    "propose_vendor",
    # Resources
    "hold_unit",
    "release_hold",
    "set_access_window",
    "hold_automatic_message",
    "request_extra_inventory",
    "set_climate",
    # Stay
    "move_reservation",
    "cancel_reservation",
    "update_stay_times",
    # Money
    "request_money_decision",
    "pay_out",
    # Promises
    "make_promise",
    # Playbook and rules (model cannot start, advance or switch a playbook; code does — section 10)
    "propose_rule",
    "propose_playbook_change",
    "playbook_does_not_fit",
    "finish_turn",
    # Scheduling
    "schedule_task",
    "reschedule_next_run",
    "cancel_task",
    # Knowledge
    "propose_knowledge_fix",
    "mark_fact_disputed",
)
ALL_TOOLS = READ_TOOLS + CHANGE_TOOLS
