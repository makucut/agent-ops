# Numbered role delivery

For an authorized wake use `ao task send TASK --to ROLE --text "reason" --idempotency-key KEY`.
Keep KEY unique per instruction and reuse it for the same request from the same actor.
Without a key each invocation is a new instruction. Only TASK enters the target client.
The one business comment carries the explanation and notification reference.

Read `ao task delivery TASK --to ROLE` for the latest ten records, or add
`--notification ID` for one timeline. Both `ao task send` (including `--compact`)
and `ao task delivery` include `from_role`. A missing ID or queue record proves nothing.
Pending or unconfirmed notifications block `ao role revoke` until acknowledged by the
target via `ao task ack` or resolved.
A queued record means stored. Delivering includes client startup and waiting for confirmation.
Only received confirms receipt. Verify work and completion independently.

On actually receiving TASK, check the task and current instructions first.
When writes are allowed and exactly one matching notification is identifiable,
acknowledge from the target session. For Codex, using the real current thread variable:

```sh
printf '%s\n' "$CODEX_THREAD_ID" | ao task ack TASK --to ROLE --notification ID
```

For other clients supply the real current session on stdin. Never print or copy it into comments.
If the notification ID is omitted, only one matching outstanding attempt can be acknowledged.
Do not guess between multiple requests or acknowledge from forwarded text, a poll or an old session.
This writes only a receipt. It never wakes the sender or starts the task. Older clients can leave
delivery unconfirmed. Desktop connector fallback still follows the base skill separately.

The authority checks at 15, 30, 60, 120 and 300 seconds from the original submission.
At 120 seconds it keeps waiting for a receipt. At 300 seconds a missing receipt becomes
`unconfirmed`. This leaves delivery unknown. Recovery never restarts the clock or reopens
older unconfirmed notifications. Only a known temporary
pre-launch failure can retry at 30 or 60 seconds. A timeout, broken pipe or ambiguous exit
must never trigger another send. Unconfirmed attempts can receive a late acknowledgement.
For an interrupted submission or worker, run `ao task resume-delivery TASK --notification ID`.
This reconciles the original comment or continues eligible checks. It never writes another comment.
No resident service scans these jobs. After an authority restart, inspect pending records and resume
them explicitly. Never replace the target or create a new executor as part of recovery.
