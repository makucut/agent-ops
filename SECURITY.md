# Security Policy

## Reporting

Use the repository host's private security advisory feature when available.
If that is unavailable, contact the maintainers through the private channel
listed in the repository profile. Do not open a public issue for a vulnerability
or include credentials in any report.

Include:

- affected version or commit;
- the smallest reproduction you can safely provide;
- expected and observed behavior;
- whether task data, SSH configuration, closure authority, or Reminders may be
  affected.

## Scope

Security-sensitive areas include:

- command routing through `scripts/agentops_bd.sh`;
- parsing of `config/agentops.conf`;
- cross-session delivery through `scripts/agentops_notify.py`;
- SSH command construction on client hosts;
- handoff and closure audit records;
- the optional Apple Reminders synchronization path.

Never include real tokens, private keys, cookies, task databases, or personal
machine details in a report or regression test.
