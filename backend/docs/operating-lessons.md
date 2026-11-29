# Learning from team assignments

Intake uses the guest report and booking to identify the work and property. A guest report can propose a new type of coordination work. The proposal must identify the subject, the requested action and supporting words in the guest’s message. Interior and exterior door locks retain their existing access checks. With no approved route, Central Ops holds the team handover for a lead. The handover assigns responsibility for coordinating a response. A technician’s estimate, repair authorization and visit are separate decisions.

For a toilet overflow, the plumbing estimate and the lock handover track separate needs. The planner reuses the departure clean for that stay and records the plumbing ticket as a dependency. The estimate can be requested remotely. Only authorized plumbing work with completion proof can satisfy the dependency.

## Correct and review an assignment

If a new report needs classification while other work is open, it appears under **Guest reports waiting for classification** in Day Planner → Work. A Central Ops lead can dismiss a report with a recorded reason if no work is needed, open the report to classify it, or use **Classify a missed guest issue** to search for the case. Select the case and issue, quote the guest’s words for the subject and problem, and choose the requested work. The lead can then assign the team. If the issue already has an untouched handover, classification can keep that ticket and its owner.

1. In Day Planner → Work, open the handover and check its current assignment and property. The eligible team list shows current on-shift staff and the next known shift when coverage is empty.
2. An operations lead drags the card to an eligible team or selects the team in the form, enters a reason, chooses one-ticket or property scope, and confirms the assignment. The correction records the previous owner and route, the lead, the scope, the new team and the time.
3. A member of the receiving team accepts the handover. The team records a completion note. Review requires the accepted ticket and proof from after the correction.
4. Run a review on demand or allow the scheduled review at 02:00 Europe/Berlin to run. Both use the same procedure. Only a property-scoped correction can produce a lesson candidate.
5. Compare the recorded source route with the candidate route using the coverage recorded when the correction was made. A lead can reject a candidate, or approve it once enough independent stays support the team assignment. Rejection stays with the evidence.

## Evidence required to approve and reuse a lesson

The normal threshold is three independent stays for the same property, work type and team within 180 days. Each counted stay needs a human correction, team acceptance, completion proof and a matching review replay. Running the review again, repeating a report in the same stay or letting the system reuse its own assignment adds no evidence. A later proven correction to a different team stops earlier outcomes from counting toward the current route. If a lead redirects an automatic assignment and marks it as a property correction, the old route is suspended immediately. Reuse checks the evidence again and excludes the target stay. Approval records the evidence count, source tickets and threshold. A demo approval requires fresh approval under the normal policy before it can run there.

Operators can raise the minimum with `ASSIGNMENT_LESSON_MIN_STAYS` and set the evidence window with `ASSIGNMENT_LESSON_EVIDENCE_DAYS`. An isolated simulator with both `SIM_MODE=true` and `ASSIGNMENT_LESSON_DEMO=true` can demonstrate the same workflow with one proven stay. The review panel labels this setting. The count measures independent observed assignments. It does not estimate a probability of success.

## Reuse a lesson

A later case can use an approved lesson when both the property and supported work type match and the receiving team has eligible staff on shift. The ticket records the lesson ID, source ticket and coverage used in the decision. Exterior and common entry locks, other properties and uncertain scopes stay on the prior route. The prior route also holds when coverage is missing, source proof is reopened, or newer completed property-scoped work points to a different team.

Approval and rejection apply to pending candidates. To replace an approved route, approve a new candidate for the same property and work type.

The replay action compares these decisions without assigning the ticket. Replay against a later case checks coverage at the time of replay. The review list keeps the original comparison and shows when the current source evidence is blocked.

## Browser verification

A rehearsal at Lindenhof produced three proven human assignments for a bedroom window fault. Repeating the first guest’s report kept the count at one. Approval stayed unavailable at one and two independent stays. A lead classified a paraphrased report that intake had missed, assigned it, and recorded proof. After a lead approved the lesson, a later guest’s matching report went directly to Property Management DE. The stored route cited all three source tickets and checked current staff coverage. The same wording at Kanalblick held for Central Ops.

A separate dishwasher rehearsal used the one-stay simulator setting. A second booking used the approved handover lesson while the original vendor estimate remained a separate ticket. These checks measured team routing in the rehearsals.

## API

| Method and path under `/api/v1` | Operation |
| --- | --- |
| `GET /operations/unclassified-reports` | List guest reports that need a lead to classify them. |
| `POST /cases/{id}/assignment-classification` | Classify an eligible guest need using the original report and open it for team review. |
| `GET /tickets/{id}/assignment-correction` | Read the assignment, available team coverage, latest correction and cited route. |
| `POST /tickets/{id}/reassign` | Move a handover with `owner_type=team`, `owner_ref`, `reason` and `scope` set to `once` or `property`. |
| `POST /tickets/{id}/assignment-correction` | Record the same correction through the dedicated endpoint. |
| `POST /tickets/{id}/accept` | Accept a handover as a member of the receiving team. |
| `POST /tickets/{id}/done` | Record completion with a staff note. |
| `GET /operations/lessons` | Read candidates, decisions and the most recent review run. |
| `POST /operations/lessons/review` | Run the same review as the nightly scheduler. |
| `POST /operations/lessons/{id}/approve` | Approve the covered route. |
| `POST /operations/lessons/{id}/reject` | Reject a pending lesson with an optional reason. |
| `POST /operations/lessons/{id}/replay` | Compare routes with current coverage using an optional `ticket_id`. The source ticket is the default. |
