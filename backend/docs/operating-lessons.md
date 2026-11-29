# Operating lessons for lock assignments

A guest report enters through the normal message or voice intake. Intake records a separate need for the lock. The agent opens a team handover through `open_tickets`, with the property from the booking and the type of lock from the report. Central Ops holds the handover until a lead decides who should receive it. The handover routes work for review without granting access to the flat or booking a visit.

For a toilet overflow, the plumbing estimate and the lock handover track separate needs. The planner reuses the departure clean for that stay and records the plumbing ticket as a dependency. The estimate can be requested remotely. Only authorized plumbing work with completion proof can satisfy the dependency.

## Correct and review an assignment

1. Open the lock ticket and read its current assignment and property. The eligible team list shows current on-shift staff and the next known shift when coverage is empty.
2. An authorized operations lead selects a team, enters a reason and chooses either **This ticket once** or **Interior lock work at this property**. The correction records the previous owner and route, the lead, the scope, the new team and the time.
3. A member of the receiving team accepts the handover. The team records a completion note. Review requires the accepted ticket and proof from after the correction.
4. Run a review on demand or allow the scheduled review at 02:00 Europe/Berlin to run. Both use the same procedure. Only a property-scoped correction can produce a lesson candidate.
5. Compare the recorded source route with the candidate route using the coverage recorded when the correction was made. An authorized lead can approve or reject the candidate. Rejection stays with the evidence.

## Reuse a lesson

A later case can use an approved lesson when the property and interior lock type match and the receiving team has eligible staff on shift. The ticket records the lesson ID, source ticket and coverage used in the decision. Exterior and common entry locks, other properties and uncertain scopes stay on the prior route. The prior route also holds when coverage is missing, source proof is reopened, or newer completed property-scoped work points to a different team.

Approval and rejection apply to pending candidates. To replace an approved route, approve a new candidate for the same property and work type.

The replay action compares these decisions without assigning the ticket. Replay against a later case checks coverage at the time of replay. The review list keeps the original comparison and shows when the current source evidence is blocked.

## API

| Method and path under `/api/v1` | Operation |
| --- | --- |
| `GET /tickets/{id}/assignment-correction` | Read the assignment, available team coverage, latest correction and cited route. |
| `POST /tickets/{id}/assignment-correction` | Correct a lock handover with `owner_ref`, `reason` and `scope` set to `once` or `property`. |
| `POST /tickets/{id}/accept` | Accept a handover as a member of the receiving team. |
| `POST /tickets/{id}/done` | Record completion with a staff note. |
| `GET /operations/lessons` | Read candidates, decisions and the most recent review run. |
| `POST /operations/lessons/review` | Run the same review as the nightly scheduler. |
| `POST /operations/lessons/{id}/approve` | Approve the covered route. |
| `POST /operations/lessons/{id}/reject` | Reject a pending lesson with an optional reason. |
| `POST /operations/lessons/{id}/replay` | Compare routes with current coverage using an optional `ticket_id`. The source ticket is the default. |
