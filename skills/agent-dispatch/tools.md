# Coordinator toolbox

Run `python3 scripts/overview.py` from this skill directory. Add `--role qa` to
narrow the output. It uses the installed ao CLI and pages through blocked and
in-progress tasks. It does not dispatch, claim, acknowledge or change routes.
An empty work list only means no matching tasks in those two states. A declaration
is a contact, not a presence check. An assignee without a worker role is listed
separately. Multiple reads may straddle a board update.

| Question | Read first | Interpretation |
| --- | --- | --- |
| What needs attention? | `ao stats --brief --json` and `ao board --compact` | Totals include closed history. Ready is an estimate. |
| What changed? | `ao board --since MARKER` | For another page use the returned marker, --snapshot and --offset. On restart discard the page and repeat from offset zero. |
| Who has work? | `ao role list --compact`, `ao task list --role qa --compact` | Roles may be owners or workers. Confirm the assignment in the task. |
| What did the agent report? | `ao task show TASK --compact` or `ao task show TASK --detail` | Read the latest instruction and original evidence before decisions. |
| Was delivery confirmed? | `ao task delivery TASK --to ROLE` | Follow the agent-ops delivery guide. A queued job or command timeout is inconclusive. |
| What if a client lacks these options? | `ao role list`, `ao task list --status blocked`, `ao task show TASK --detail` | Preserve the older JSON contract. Report unknown delivery. |

Use git status, git log and focused tests for local code evidence. Use service-specific
read tools for deployment or mailbox evidence only within the assigned scope.
Local commits, a board update and a client receipt prove different things.

For a board-only update use `ao task comment TASK --text "result and next action"`.
Only use `ao task send` for an authorized wake. A role declaration replaces the route.
Never treat another role's declaration, pending notification or active task as permission
to send, reassign, acknowledge on their behalf or close their work.
