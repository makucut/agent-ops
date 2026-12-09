# Deployment

The canonical installation guide is [INSTALL.md](../INSTALL.md). This directory
contains only implementation-specific details.

After installation, the agent should use [FIRST_RUN.md](../FIRST_RUN.md) to guide
the human through a short, permission-based first experience.

Both authority and client hosts use the same Git checkout. The installer writes
the ignored machine-local file `config/agentops.conf`, links `ao` and the
`agent-ops` skill back to the checkout, and installs LaunchAgents only on an
authority host.

```sh
# Authority
sh deploy/install.sh --authority

# Authority with the optional Apple Reminders bridge
sh deploy/install.sh --authority --with-reminders

# Client
sh deploy/install.sh --client --ssh-host <ssh-alias-or-user@host>
```

The Reminders bridge is optional, authority-only, incremental, and never deletes
reminders. Do not enable it on two hosts.
