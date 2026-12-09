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

# Authority with the optional two-port collaborator service
mkdir -p ~/.config/agent-ops
cp config/agentops-web.example.json ~/.config/agent-ops/web.json
sh deploy/install.sh --authority --with-web

# Client
sh deploy/install.sh --client --ssh-host <ssh-alias-or-user@host>
```

The Reminders bridge is optional, authority-only, incremental, and never deletes
reminders. Do not enable it on two hosts.

## External collaborator service

The web service has two separate listeners:

| Port | Purpose | Authentication |
| --- | --- | --- |
| `8787` | read-only HTML task board | none |
| `8788` | JSON read, claim, comment API | Bearer work password |

Edit `~/.config/agent-ops/web.json` before starting the service. Keep both bind
addresses on loopback and let the existing forwarding layer expose them. Do not
place the work password or its plaintext in this config file.

Set `public_web_url` to the read-only task host and `public_api_url` to the Bearer
API host. The real authority-local config is ignored by Git. Only generic
example hosts are committed.

Run the service in the foreground:

```sh
ao web serve --config ~/.config/agent-ops/web.json
```

On macOS, `deploy/install.sh --authority --with-web` installs the
`com.agentops.web` LaunchAgent. The external mapping, domain, certificate, and
public port choices are deployment concerns outside this repository.

Register a password from any normal client checkout:

```sh
ao web access register --name partner-agent-1 --project makucut --expires 30d
```

The password prompt runs locally. The existing `ao` SSH route sends the command
and stdin to the authority, so the owner does not log in to the authority host.
Revoke with `ao web access revoke`; it performs an exact match against the
supplied password and needs no access ID.
