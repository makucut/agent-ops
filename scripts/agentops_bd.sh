#!/bin/sh
# shellcheck disable=SC2016
# Route task commands to the one beads database on the authority host.
set -eu

script_path=$0
case "$script_path" in
    /*|*/*) ;;
    *) script_path=$(command -v "$script_path") ;;
esac

# --role is a work-role/scope option and may appear before or after the command.
role_scan_value=
work_role=${AO_WORK_ROLE:-}
for arg do
    case "$arg" in
        --role=*) work_role=${arg#--role=} ;;
        --role) role_scan_value=next ;;
        *)
            if [ "$role_scan_value" = next ]; then
                work_role=$arg
                role_scan_value=
            fi
            ;;
    esac
done
while [ -L "$script_path" ]; do
    link_dir=$(CDPATH='' cd -- "$(dirname -- "$script_path")" && pwd)
    link_target=$(readlink "$script_path")
    case "$link_target" in
        /*) script_path=$link_target ;;
        *) script_path=$link_dir/$link_target ;;
    esac
done
script_dir=$(CDPATH='' cd -- "$(dirname -- "$script_path")" && pwd)
script_path="$script_dir/${script_path##*/}"
repo_root=$(CDPATH='' cd -- "$script_dir/.." && pwd)
conf=${AGENTOPS_CONFIG:-}
if [ -z "$conf" ]; then
    if [ -r "$HOME/.config/agent-ops/agentops.conf" ]; then
        conf="$HOME/.config/agent-ops/agentops.conf"
    elif [ -r "$repo_root/config/agentops.conf" ]; then
        conf="$repo_root/config/agentops.conf"
    fi
fi
role=
unset authority_root
ssh_host=
remote_repo=
python_cmd=${AGENTOPS_PYTHON_BIN:-python3}

case "${1:-}" in
    --role)
        if [ "$#" -lt 2 ]; then
            echo "ao: --role requires a work role" >&2
            exit 2
        fi
        work_role=$2
        shift 2
        ;;
    --role=*)
        work_role=${1#--role=}
        shift
        ;;
esac

if [ -r "$conf" ]; then
    while IFS= read -r line || [ -n "$line" ]; do
        case "$line" in ''|'#'*) continue ;; esac
        key=${line%%=*}
        value=${line#*=}
        key=$(printf '%s' "$key" | tr -d '[:space:]')
        value=$(printf '%s' "$value" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')
        case "$key" in
            role) role=$value ;;
            authority_root) authority_root=$value ;;
            ssh_host) ssh_host=$value ;;
            remote_repo) remote_repo=$value ;;
        esac
    done < "$conf"
fi

# Strip the global work-role option before handing arguments to subcommand
# parsers. The wrapper has already captured its value in work_role.
quote_arg() {
    escaped=$(printf '%s/' "$1" | sed "s/'/'\\''/g")
    printf "'%s'" "${escaped%/}"
}
role_command=${1:-}
if [ "$role_command" = --authority ]; then role_command=${2:-}; fi
case "$role_command" in
    config|route-vault|route|executor) ;; # Preserve subcommand arguments verbatim.
    *)
normalized_args=
role_argument_value=
for arg do
    case "$arg" in
        --role)
            role_argument_value=next
            ;;
        --role=*)
            ;;
        *)
            if [ "$role_argument_value" = next ]; then
                role_argument_value=
            else
                normalized_args="$normalized_args $(quote_arg "$arg")"
            fi
            ;;
    esac
done
eval "set --$normalized_args"
    ;;
esac

# Environment overrides are useful for diagnostics and isolated tests.
role=${AGENTOPS_ROLE:-$role}
ssh_host=${AGENTOPS_SSH_HOST:-$ssh_host}
remote_repo=${AGENTOPS_SSH_REPO:-$remote_repo}

# A checkout with a database but no config is treated as an authority for
# backwards-compatible local use. Installers always write an explicit role.
if [ -z "$role" ]; then
    if [ -d "$repo_root/.beads" ]; then
        role=authority
    else
        role=client
    fi
fi

if [ "${1:-}" = --authority ]; then
    if [ "$role" != authority ]; then
        echo "Agent Ops: the command requires role=authority in $conf" >&2
        exit 69
    fi
    shift
    # The digest probes this entry even for state-only operations.
    if [ "$#" -eq 1 ] && [ "$1" = role ]; then
        authority_root=${authority_root-$repo_root}
    fi
fi

# Keep package code separate from the existing authority workspace.
unset AGENTOPS_DATA_ROOT
if [ "${AGENTOPS_AUTHORITY_ROOT+set}" = set ]; then
    authority_root=$AGENTOPS_AUTHORITY_ROOT
fi
if [ "$role" = authority ] && [ "${authority_root+set}" = set ]; then
    case "$authority_root" in
        /*) ;;
        '~/'*) authority_root="$HOME/${authority_root#??}" ;;
        *) echo "Agent Ops: authority_root requires an absolute or ~/ path" >&2; exit 69 ;;
    esac
    if [ ! -d "$authority_root/.beads" ]; then
        echo "Agent Ops: authority_root has no .beads directory: $authority_root" >&2
        exit 69
    fi
    export AGENTOPS_DATA_ROOT="$authority_root"
    export PYTHONDONTWRITEBYTECODE=1
    case "$conf" in
        /*|'') ;;
        *) export AGENTOPS_CONFIG="$PWD/$conf" ;;
    esac
fi

if [ "$#" -eq 1 ] && [ "$1" = role ]; then
    printf '%s\n' "$role"
    exit 0
fi

print_usage() {
    cat <<'EOF'
Usage:
  agentops_bd.sh --help
  agentops_bd.sh install [--bin-dir <path>] [--force]
  agentops_bd.sh help [task|role|handoff|project|web|executor|admin]
  agentops_bd.sh task create|list|show|claim|comment|reply|send|bind|close|heartbeat [...]
  agentops_bd.sh role declare|revoke|show|history [...]
  agentops_bd.sh handoff inherit [...]
  agentops_bd.sh project register|current|list|message [...]
  agentops_bd.sh web [...]
  agentops_bd.sh executor rm|delete <role> [--machine <host>]
  agentops_bd.sh admin stats|config|workers|authority-route [...]
  Task show defaults to a brief summary; add --detail for full history.
  Task list defaults to open tasks; use --limit and --offset for pagination.
  agentops_bd.sh board [--compact] [--text|--json] [--since MARKER] [--offset N --snapshot TOKEN]
  agentops_bd.sh board --detail   full Markdown including closed history
  agentops_bd.sh --readonly <bd-command ...>
  agentops_bd.sh <bd-command ...>
  agentops_bd.sh create|new [--id <issue-id>] [...]
  agentops_bd.sh claim <issue-id> --worker <model/client@host>
  agentops_bd.sh private <issue-id> --owner <model/client@host> [--session <id>]
  agentops_bd.sh route <issue-id> --role <role> --signature <model/client@host> --session <id>
  agentops_bd.sh register-coordinator <main-id> --signature <model/client@host> --session <id>
  agentops_bd.sh dispatch <issue-id> --worker <model/client@host> --session <id> --parent <main-id>
  agentops_bd.sh dispatch <issue-id> [--worker <model/client@host>|--profile <name>] [--tier low|high|max] [--model <name>] [--session <id>] [--timeout <seconds>] [--async]
  agentops_bd.sh reply <issue-id> --message <text>|--stdin [--session <id>]
  agentops_bd.sh config [--role coordinator|worker] [...]
  agentops_bd.sh workers list|add|enable|disable [...]
  agentops_bd.sh executor exec <role> [--machine <host>] [--target-dir <path>] [--client claude|agy|opencode] [--model <name>] [-p|--print <prompt>] [--] [client args...]
  agentops_bd.sh notify <issue-id> --to coordinator|worker|reviewer
  agentops_bd.sh project register|current|list|inherit [...]
  agentops_bd.sh project message <project> --text <text> [--dry-run] [--json]
  agentops_bd.sh project message show <message-id> [--json]
  agentops_bd.sh project message reply <message-id> --text <text> [--dry-run] [--json]
  agentops_bd.sh message ... (migration alias)
  agentops_bd.sh web access register --name <name> --project <project> [...]
  agentops_bd.sh web access list [--json]
  agentops_bd.sh web access revoke [--reason <text>] [--stdin]
  agentops_bd.sh web serve|connect|status|board|claim|comment [...]
  agentops_bd.sh wait-human <issue-id> --gate <name>
  agentops_bd.sh decide <issue-id> --decision approve|reject|pause [--scope <name>]
  agentops_bd.sh stats [--brief [--project NAME] [--json]]
  agentops_bd.sh release <issue-id> --reason <reason>
  agentops_bd.sh heartbeat-safe <issue-id>
  agentops_bd.sh handoff-check <issue-id>
  agentops_bd.sh handoff-close <issue-id> --notes <summary>
  agentops_bd.sh handoff-inherit <main-id> --session <new-session> [--signature <model/client@host>] [--dry-run] [--json]

Create flags:
  --id       Use only for a standalone task (no --parent). Explicit stable ID.
  --parent   Use for a subtask under a main task. bd auto-assigns <parent>.<n>.
             Do not combine --id and --parent.

board, --help, stats and --readonly do not require AGENTOPS_ACTOR.
claim also accepts AO_WORKER when --worker is omitted.
claim also accepts --force to take over another worker's claim with an
audit comment.
All commands that can write require a valid AGENTOPS_ACTOR.
--role <role> sets the work role and may appear before or after a command.
EOF
}

if [ "${1:-}" = help ]; then
    case "${2:-}" in
        task) exec "$script_path" task --help ;;
        role)
            cat <<'EOF'
Usage: ao role <command>

Commands:
  declare     declaratively register the current contact; latest declaration wins
  revoke      remove a matching idle role contact (requires --route-id; supports --dry-run)
  list        list current role contacts
  show        show one current role contact
  history     show declaration history for a role
EOF
            exit 0 ;;
        executor|project|handoff) exec "$script_path" "$2" --help ;;
        admin)
            cat <<'EOF'
Usage: ao admin <command>

Commands:
  stats            show authority statistics
  config           show effective configuration
  workers          inspect worker registry data
  authority-route  inspect the authority route
EOF
            exit 0 ;;
        web)
            cat <<'EOF'
Usage: ao web <command>

Commands:
  access    manage read and notify access
  serve     start the local web bridge
  connect   save a local web access profile
  status    show web access status
  board     read the shared board
  claim     claim a visible task
  comment   write a visible task comment
EOF
            exit 0 ;;
        ''|*) print_usage; exit 0 ;;
    esac
fi

case "${1:-}" in
    -h|--help|help)
        print_usage
        exit 0 ;;
esac

if [ "${1:-}" = help ]; then
    print_usage
    exit 0
fi

# Carry display intent outside argv so older authorities can ignore it.
if [ "${1:-}" = board ] || { [ "${1:-}" = task ] && [ "${2:-}" = list ]; }; then
    if [ -t 1 ]; then export AO_VIEW_TTY=1; fi
fi

if [ "$#" -eq 0 ]; then
    print_usage >&2
    exit 2
fi

# bd rejects --id with --parent, but its terse error does not explain parent mode.
# Validate the common mistake here so the actionable message reaches the caller.
validate_create_flags() {
    command_name=$1
    shift
    CREATE_HAS_ID=0
    CREATE_HAS_PARENT=0
    CREATE_PARENT_VALUE=
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --id)
                CREATE_HAS_ID=1
                if [ "$#" -lt 2 ]; then
                    return 0
                fi
                shift 2 ;;
            --id=*)
                CREATE_HAS_ID=1
                shift ;;
            --parent)
                CREATE_HAS_PARENT=1
                if [ "$#" -lt 2 ]; then
                    return 0
                fi
                CREATE_PARENT_VALUE=$2
                shift 2 ;;
            --parent=*)
                CREATE_HAS_PARENT=1
                CREATE_PARENT_VALUE=${1#*=}
                shift ;;
            --)
                return 0 ;;
            *)
                shift ;;
        esac
    done
    if [ "$CREATE_HAS_ID" -eq 1 ] && [ "$CREATE_HAS_PARENT" -eq 1 ]; then
        printf '%s\n' \
          'Error: --parent mode auto-assigns the child ID (e.g. <parent-id>.1, <parent-id>.2).' \
          'Remove --id to let bd assign it, or create without --parent to use a custom --id.' >&2
        exit 2
    fi
}

case "$1" in
    create|new)
        validate_create_flags "$@" ;;
esac

needs_actor=true
case "$1" in
    --readonly|board|brief|stats|workers|config|executor|route-vault|authority-route) needs_actor=false ;;
    role)
        case "${2:-}" in
            list|show|history|-h|--help|help) needs_actor=false ;;
        esac
        ;;
    project)
        case "${2:-}" in
            current|list|-h|--help|help) needs_actor=false ;;
        esac
        ;;
    message)
        case "${2:-}" in
            show|-h|--help|help) needs_actor=false ;;
        esac
        ;;
    role-route)
        case "${2:-}" in
            list|show|show-role|history|-h|--help|help) needs_actor=false ;;
            *) needs_actor=true ;;
        esac ;;
    web)
        case "${2:-}:${3:-}" in
            access:list|access:-h|access:--help|access:help) needs_actor=false ;;
            serve:*|connect:*|status:*|board:*|claim:*|comment:*|*) ;;
        esac
        case "${2:-}" in
            serve|connect|status|board|claim|comment) needs_actor=false ;;
        esac
        ;;
esac

actor=${AGENTOPS_ACTOR:-}
if [ -z "$actor" ]; then
    configured_role=${work_role:-${AGENTOPS_ROLE:-$role}}
    case "$configured_role" in
        authority|client|'') configured_role= ;;
    esac
    actor=$configured_role
fi
if [ -z "$actor" ]; then
    actor="agent@$(hostname -s)"
fi
if [ "$needs_actor" = true ]; then
    case "$actor" in
        ''|*[!a-zA-Z0-9._@-]*)
            echo "Agent Ops: actor contains unsupported characters" >&2
            exit 2 ;;
    esac
    export AGENTOPS_ACTOR="$actor"
fi
if [ -n "$work_role" ]; then
    export AO_WORK_ROLE="$work_role"
fi

web_local_password=0
web_has_stdin=0
if [ "$1" = web ]; then
    case "${2:-}:${3:-}" in
        access:register|access:revoke) web_local_password=1 ;;
    esac
    for web_arg do
        [ "$web_arg" = --stdin ] && web_has_stdin=1
    done
fi

restore_web_tty() {
    if [ -n "${WEB_TTY_STATE:-}" ]; then
        stty "$WEB_TTY_STATE" 2>/dev/null || true
        WEB_TTY_STATE=
    fi
}

read_web_password() {
    web_password=
    if [ -t 0 ]; then
        WEB_TTY_STATE=$(stty -g)
        trap 'restore_web_tty; exit 2' HUP INT TERM
        stty -echo
        printf '%s' 'Work permission password: ' >&2
        if ! IFS= read -r web_password; then
            restore_web_tty
            trap - HUP INT TERM
            printf '\n' >&2
            echo "Agent Ops: work password input was interrupted" >&2
            exit 2
        fi
        restore_web_tty
        trap - HUP INT TERM
        printf '\n' >&2
    elif ! IFS= read -r web_password; then
        echo "Agent Ops: work password input was interrupted" >&2
        exit 2
    fi
    if [ -z "$web_password" ]; then
        echo "Agent Ops: work password must not be empty" >&2
        exit 2
    fi
    printf '%s' "$web_password"
}

if [ "$1" = web ]; then
    case "${2:-}" in
        connect|status|board|claim|comment)
            shift
            exec "$python_cmd" "$repo_root/scripts/agentops_web_client.py" "$@"
            ;;
    esac
fi

dispatch_has_parent() {
    for arg do
        case "$arg" in
            --parent|--parent=*) return 0 ;;
        esac
    done
    return 1
}

# Worker registry and direct reply commands are machine-local. Registry dispatch
# reuses the dispatch name, while the legacy --parent form remains a route command.
case "$1" in
    brief)
        shift
        if [ "$role" = authority ]; then
            export AGENTOPS_AO_BIN="${AGENTOPS_AO_BIN:-$repo_root/scripts/agentops_bd.sh}"
        fi
        exec "$python_cmd" "$repo_root/scripts/agentops_brief.py" "$@"
        ;;
    authority-route)
        shift
        exec "$python_cmd" "$repo_root/scripts/agentops_workers.py" authority-route "$@" --config "$conf"
        ;;
    executor)
        shift
        exec "$python_cmd" "$repo_root/scripts/agentops_executor.py" "$@"
        ;;
    workers)
        shift
        exec "$python_cmd" "$repo_root/scripts/agentops_workers.py" workers "$@"
        ;;
    config)
        shift
        exec "$python_cmd" "$repo_root/scripts/agentops_workers.py" config \
            --ao "$script_path" "$@"
        ;;
    reply)
        shift
        exec "$python_cmd" "$repo_root/scripts/agentops_workers.py" reply \
            --ao "$script_path" "$@"
        ;;
    notify)
        shift
        exec "$python_cmd" "$repo_root/scripts/agentops_notify.py" notify \
            --ao "$script_path" "$@"
        ;;
    dispatch)
        if ! dispatch_has_parent "$@"; then
            shift
            exec "$python_cmd" "$repo_root/scripts/agentops_workers.py" dispatch \
                --ao "$script_path" "$@"
        fi
        ;;
esac

case "$1" in
    wait-human|decide|stats)
        case "$* " in
            stats*" --brief "*) ;; # Aggregate on the authority.
            *)
                command=$1
                shift
                exec "$python_cmd" "$repo_root/scripts/agentops_notify.py" "$command" \
                    --ao "$script_path" "$@" ;;
        esac
        ;;
esac

extract_child_id() {
    candidate=$(printf '%s\n' "$1" | awk '
        !found && match($0, /"id"[ \t]*:[ \t]*"[A-Za-z0-9._-]+"/) {
            value = substr($0, RSTART, RLENGTH)
            sub(/^.*"/, "", value)
            sub(/"$/, "", value)
            print value
            exit
        }
    ')
    if [ -z "$candidate" ]; then
        candidate=$(printf '%s\n' "$1" | awk '
            !found && match($0, /[A-Za-z][A-Za-z0-9]+-[A-Za-z0-9._-]+/) {
                print substr($0, RSTART, RLENGTH)
                exit
            }
        ')
    fi
    printf '%s\n' "$candidate"
}

if [ "$role" = authority ] || [ "$role" = worker ]; then
    cd "${AGENTOPS_DATA_ROOT:-$repo_root}" || exit 1
    if [ ! -d .beads ]; then
        echo "Agent Ops: no .beads directory in the authority checkout" >&2
        exit 69
    fi
    export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
    export BEADS_ACTOR="$actor"
    bd_cmd=${AGENTOPS_BD_BIN:-bd}
    export AGENTOPS_BD_BIN="$bd_cmd"
    case "$1" in
        stats) shift; exec "$python_cmd" "$repo_root/scripts/agentops_work.py" "$@" ;;
        task)
            shift
            case "${1:-}" in
                delivery|ack|resume-delivery)
                    exec "$python_cmd" "$repo_root/scripts/agentops_role_routes.py" "$@" ;;
                show|list)
                    command=$1
                    shift
                    if [ "$command" = list ] && [ -n "$work_role" ]; then
                        role_arg_present=0
                        for task_arg do
                            case "$task_arg" in
                                --role|--role=*) role_arg_present=1 ;;
                            esac
                        done
                        if [ "$role_arg_present" -eq 0 ]; then
                            set -- "$@" --role "$work_role"
                        fi
                    fi
                    AGENTOPS_BD_BIN="$bd_cmd" exec "$python_cmd" "$repo_root/scripts/agentops_task_view.py" "$command" "$@"
                    ;;
                create|claim|comment|reply|send|bind|close|heartbeat|notify)
                    command=$1
                    shift
                    case "$command" in
                        create) exec "$script_path" create "$@" ;;
                        claim) exec "$script_path" claim "$@" ;;
                        comment)
                            issue_id=${1:-}
                            if [ -z "$issue_id" ]; then
                                echo "Agent Ops: task comment requires a task ID" >&2
                                exit 2
                            fi
                            shift
                            if [ "${1:-}" = --text ]; then
                                if [ "$#" -lt 2 ]; then
                                    echo "Agent Ops: --text requires a value" >&2
                                    exit 2
                                fi
                                comment_text=$2
                                shift 2
                                if [ "$#" -eq 1 ] && [ "$1" = --force ]; then
                                    exec "$script_path" comment "$issue_id" "$comment_text" --force
                                fi
                                if [ "$#" -ne 0 ]; then
                                    echo "Agent Ops: task comment received unexpected arguments" >&2
                                    exit 2
                                fi
                                exec "$script_path" comment "$issue_id" "$comment_text"
                            fi
                            exec "$script_path" comment "$issue_id" "$@"
                            ;;
                        reply)
                            exec "$python_cmd" "$repo_root/scripts/agentops_workers.py" reply \
                                --ao "$script_path" "$@"
                            ;;
                        close)
                            if [ "${2:-}" = --notes ]; then
                                issue_id=${1:-}
                                notes=${3:-}
                                if [ -z "$issue_id" ] || [ -z "$notes" ]; then
                                    echo "Agent Ops: --notes requires a task ID and value" >&2
                                    exit 2
                                fi
                                shift 3
                                set -- "$issue_id" --reason "$notes" "$@"
                            fi
                            exec "$script_path" close "$@"
                            ;;
                        send) exec "$script_path" role-route send --background "$@" ;;
                        bind) exec "$script_path" role-route "$command" "$@" ;;
                        heartbeat) exec "$script_path" heartbeat-safe "$@" ;;
                        notify) exec "$script_path" notify "$@" ;;
                    esac
                    ;;
                -h|--help|help)
                    cat <<'EOF'
Usage: ao task <command> [options]

Commands:
  create       create a Beads task
  list         list open tasks with pagination
  show         show a brief task view, or --detail for full history
  claim        claim or take over a task
  comment      write a task comment
  reply        reply between the owner and worker routes
  send         record --text as board explanation and wake a role; target receives only the task ID
  delivery     read notification states [--notification ID] [--to ROLE]
  ack          acknowledge a received task --to ROLE [--notification ID] with the session on stdin
  resume-delivery  reconcile a notification --notification ID
  bind         update project and role metadata
  close        close a task with a reason
  heartbeat    refresh the current task lease

Examples:
  ao task send <task-id> --text "please review" [--idempotency-key KEY]
  ao task reply <task-id> --text "work is complete"
EOF
                    exit 0
                    ;;
                *) echo "Agent Ops: unknown task command: ${1:-}" >&2; exit 2 ;;
            esac
            ;;
        role)
            shift
            case "${1:-}" in
                declare|revoke) exec "$script_path" role-route "$@" ;;
                list) shift; exec "$script_path" role-route list "$@" ;;
                history) shift; exec "$script_path" role-route history "$@" ;;
                show) shift; exec "$script_path" role-route show-role "$@" ;;
                -h|--help|help)
                    cat <<'EOF'
Usage: ao role <command>

Commands:
  declare     declaratively register a role contact; latest declaration wins
  revoke      remove a matching idle role contact (requires --route-id; supports --dry-run)
  list        list current role contacts
  show        show one current role contact
  history     show declaration history for a role
EOF
                    exit 0 ;;
                *)
                    echo "Agent Ops: unknown role command: ${1:-}" >&2
                    echo "Did you mean: ao role declare <role>" >&2
                    exit 2 ;;
            esac
            ;;
        handoff)
            shift
            case "${1:-}" in
                inherit) shift; exec "$script_path" handoff-inherit "$@" ;;
                -h|--help|help) echo "Usage: ao handoff inherit <main-id> --session <session>" ; exit 0 ;;
                *) echo "Agent Ops: unknown handoff command: ${1:-}" >&2; exit 2 ;;
            esac
            ;;
        web)
            shift
            case "${1:-}" in
                access)
                    shift
                    exec "$python_cmd" "$repo_root/scripts/agentops_web_access.py" "$@"
                    ;;
                serve)
                    shift
                    exec "$python_cmd" "$repo_root/scripts/agentops_web_server.py" "$@"
                    ;;
                *)
                    echo "Agent Ops web: unsupported authority command: ${1:-}" >&2
                    exit 2
                    ;;
            esac
            ;;
        route-vault)
            shift
            exec "$python_cmd" "$repo_root/scripts/agentops_route_vault.py" "$@"
            ;;
        role-route)
            shift
            exec "$python_cmd" "$repo_root/scripts/agentops_role_routes.py" "$@"
            ;;
        project)
            shift
        if [ "${1:-}" = message ]; then
            shift
            exec "$python_cmd" "$repo_root/scripts/agentops_message.py" \
                --ao "$script_path" "$@"
        fi
        exec "$python_cmd" "$repo_root/scripts/agentops_project.py" "$@"
            ;;
        message)
            shift
            exec "$python_cmd" "$repo_root/scripts/agentops_message.py" \
                --ao "$script_path" "$@"
            ;;
        route|register-coordinator|dispatch|private|migrate-routes)
            command=$1
            shift
            exec "$python_cmd" "$repo_root/scripts/agentops_notify.py" "$command" \
                --ao "$script_path" "$@"
            ;;
        show|list|children)
            read_command=$1
            shift
            AGENTOPS_BD_BIN="$bd_cmd" exec "$python_cmd" "$repo_root/scripts/agentops_show.py" "$read_command" "$@"
            ;;
        --readonly)
            if [ "${2:-}" = show ] || [ "${2:-}" = list ] || [ "${2:-}" = children ]; then
                read_command=$2
                shift 2
                AGENTOPS_BD_BIN="$bd_cmd" exec "$python_cmd" "$repo_root/scripts/agentops_show.py" "$read_command" "$@"
            else
                exec "$bd_cmd" "$@"
            fi
            ;;
        board)
            shift
            if [ "${AO_BOARD_HISTORY:-}" = 1 ] || { [ "$#" -eq 1 ] && [ "$1" = --detail ]; }; then
                exec "$python_cmd" "$repo_root/scripts/tasks_view.py" --stdout
            fi
            exec "$python_cmd" "$repo_root/scripts/agentops_task_view.py" board "$@" ;;
        claim)
            shift
            issue_id=
            worker=${AO_WORKER:-}
            session=${AGENTOPS_SESSION:-}
            worker_client=
            worker_machine=
            claim_force=
            while [ "$#" -gt 0 ]; do
                case "$1" in
                    --force)
                        claim_force=1
                        shift ;;
                    --worker)
                        if [ "$#" -lt 2 ]; then
                            echo "Agent Ops claim: --worker requires a value" >&2
                            exit 2
                        fi
                        worker=$2
                        shift 2 ;;
                    --session)
                        if [ "$#" -lt 2 ]; then
                            echo "Agent Ops claim: --session requires a value" >&2
                            exit 2
                        fi
                        session=$2
                        shift 2 ;;
                    --client)
                        if [ "$#" -lt 2 ]; then
                            echo "Agent Ops claim: --client requires a value" >&2
                            exit 2
                        fi
                        worker_client=$2
                        shift 2 ;;
                    --machine)
                        if [ "$#" -lt 2 ]; then
                            echo "Agent Ops claim: --machine requires a value" >&2
                            exit 2
                        fi
                        worker_machine=$2
                        shift 2 ;;
                    -h|--help)
                        print_usage
                        exit 0 ;;
                    -*)
                        echo "Agent Ops claim: unknown option $1" >&2
                        exit 2 ;;
                    *)
                        if [ -n "$issue_id" ]; then
                            echo "Agent Ops claim: expected one issue ID" >&2
                            exit 2
                        fi
                        issue_id=$1
                        shift ;;
                esac
            done
            case "$issue_id" in
                ''|*[!a-zA-Z0-9._-]*)
                    echo "Agent Ops claim: invalid issue ID: $issue_id" >&2
                    exit 2 ;;
            esac
            if [ -z "$worker" ]; then
                echo "Agent Ops claim: provide --worker or AO_WORKER" >&2
                exit 2
            fi
            case "$worker" in
                */*@*)
                    worker_identity=${worker%@*}
                    worker_client=${worker_client:-${worker_identity##*/}}
                    worker_machine=${worker_machine:-${worker##*@}}
                    ;;
            esac
            claim_state=$("$bd_cmd" show "$issue_id" --json 2>/dev/null | "$python_cmd" -c '
import datetime
import json
import os
import sys
try:
    data = json.load(sys.stdin)
except ValueError:
    raise SystemExit
if isinstance(data, list):
    data = data[0] if data else {}
assignee = (data.get("assignee") or "").strip()
if not assignee:
    raise SystemExit
now_raw = os.environ.get("AGENTOPS_NOW")
now = datetime.datetime.now(datetime.timezone.utc)
if now_raw:
    try:
        now = datetime.datetime.strptime(now_raw.replace("Z", "+0000"),
                                         "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        pass
hb = (data.get("metadata") or {}).get("last_heartbeat_at") or ""
state = "租约状态未知"
if hb:
    try:
        t = datetime.datetime.strptime(hb.replace("Z", "+0000"),
                                       "%Y-%m-%dT%H:%M:%S%z")
        age = (now - t).total_seconds()
        state = "租约已过期" if age > 300 else "租约未过期"
    except ValueError:
        pass
print("%s\t%s" % (assignee, state))
') || claim_state=""
            if [ -n "$claim_state" ]; then
                claim_assignee=${claim_state%%	*}
                claim_lease=${claim_state#*	}
                if [ "$claim_force" != "1" ] && [ "$claim_assignee" != "$actor" ]; then
                    printf 'Agent Ops claim: 当前任务已被 %s 认领（%s），如需强制接管请加 --force\n' \
                        "$claim_assignee" "$claim_lease" >&2
                    exit 1
                fi
            fi
            claimed_at=${AGENTOPS_NOW:-$(date -u '+%Y-%m-%dT%H:%M:%SZ')}
            route_id=
            if [ -n "$session" ]; then
                if [ -z "$worker_client" ] || [ -z "$worker_machine" ]; then
                    echo "Agent Ops claim: --session requires client and machine" >&2
                    exit 2
                fi
                route_json=$("$python_cmd" "$repo_root/scripts/agentops_route_vault.py" store \
                    --task "$issue_id" \
                    --role worker \
                    --client "$worker_client" \
                    --machine "$worker_machine" \
                    --session "$session" \
                    --actor "$actor" \
                    --json)
                route_id=$(printf '%s\n' "$route_json" | "$python_cmd" -c '
import json
import sys
print(json.load(sys.stdin).get("route_id", ""))
')
                if [ -z "$route_id" ]; then
                    echo "Agent Ops claim: route vault returned no route_id" >&2
                    exit 1
                fi
                if ! "$bd_cmd" --actor "$actor" update "$issue_id" --claim \
                    ${claim_force:+--force} \
                    --set-metadata "worker=$worker" \
                    --set-metadata "worker_client=$worker_client" \
                    --set-metadata "worker_machine=$worker_machine" \
                    --set-metadata "worker_route_id=$route_id" \
                    --set-metadata "worker_route_fingerprint=${route_id%??????}..." \
                    --set-metadata "worker_actor=$actor" \
                    --set-metadata "work_started_at=$claimed_at" \
                    --set-metadata "last_heartbeat_at=$claimed_at" \
                    --unset-metadata worker_session; then
                    echo "Agent Ops claim: issue claimed but worker metadata update failed" >&2
                    exit 1
                fi
            else
                if ! "$bd_cmd" --actor "$actor" update "$issue_id" --claim \
                    ${claim_force:+--force} \
                    --set-metadata "worker=$worker" \
                    --set-metadata "worker_client=$worker_client" \
                    --set-metadata "worker_machine=$worker_machine" \
                    --set-metadata "worker_actor=$actor" \
                    --set-metadata "work_started_at=$claimed_at" \
                    --set-metadata "last_heartbeat_at=$claimed_at" \
                    --unset-metadata worker_session; then
                    echo "Agent Ops claim: issue claimed but worker metadata update failed" >&2
                    exit 1
                fi
                if [ "$claim_force" = "1" ] && [ -n "${claim_assignee:-}" ] \
                    && [ "${claim_assignee:-}" != "$actor" ]; then
                    takeover_note=$(printf '%s\n' \
                        '```handoff takeover' \
                        "task: $issue_id" \
                        "from_assignee: $claim_assignee" \
                        "to_worker: $worker" \
                        "actor: $actor" \
                        "lease: ${claim_lease:-}" \
                        'mode: ao task claim --force' \
                        '```')
                    if ! printf '%s\n' "$takeover_note" |
                        "$bd_cmd" --actor "$actor" comment "$issue_id" --stdin; then
                        echo "Agent Ops claim: takeover completed but comment failed" >&2
                        exit 1
                    fi
                fi
            fi
            exit 0 ;;
        release)
            shift
            issue_id=
            reason=
            while [ "$#" -gt 0 ]; do
                case "$1" in
                    --reason)
                        if [ "$#" -lt 2 ]; then
                            echo "Agent Ops release: --reason requires a value" >&2
                            exit 2
                        fi
                        reason=$2
                        shift 2 ;;
                    -h|--help)
                        print_usage
                        exit 0 ;;
                    -*)
                        echo "Agent Ops release: unknown option $1" >&2
                        exit 2 ;;
                    *)
                        if [ -n "$issue_id" ]; then
                            echo "Agent Ops release: expected one issue ID" >&2
                            exit 2
                        fi
                        issue_id=$1
                        shift ;;
                esac
            done
            case "$issue_id" in
                ''|*[!a-zA-Z0-9._-]*)
                    echo "Agent Ops release: invalid issue ID: $issue_id" >&2
                    exit 2 ;;
            esac
            if [ -z "$reason" ]; then
                echo "Agent Ops release: provide --reason" >&2
                exit 2
            fi
            if ! issue_json=$("$bd_cmd" show "$issue_id" --json); then
                echo "Agent Ops release: could not read $issue_id" >&2
                exit 1
            fi
            if ! state=$(
                printf '%s\n' "$issue_json" |
                    "$python_cmd" -c '
import json
import sys

data = json.load(sys.stdin)
if isinstance(data, list):
    data = data[0] if data else {}
assignee = data.get("assignee") or ""
status = data.get("status") or ""
print("%s\t%s" % (assignee, status))
'
            ); then
                echo "Agent Ops release: malformed issue data for $issue_id" >&2
                exit 69
            fi
            assignee=${state%%	*}
            status=${state#*	}
            if [ -z "$assignee" ]; then
                echo "Agent Ops release: $issue_id has no assignee" >&2
                exit 75
            fi
            if [ "$assignee" != "$actor" ]; then
                echo "Agent Ops release: $issue_id belongs to $assignee, not $actor" >&2
                exit 75
            fi
            reason_line=$(printf '%s' "$reason" | tr '\n\r' '  ')
            released_at=${AGENTOPS_NOW:-$(date -u '+%Y-%m-%dT%H:%M:%SZ')}
            release_comment=$(printf '%s\n' \
                '```handoff release' \
                "task: $issue_id" \
                "actor: $actor" \
                'status: open' \
                "reason: $reason_line" \
                "released_at: $released_at" \
                '```')
            if "$bd_cmd" --actor "$actor" unclaim "$issue_id" \
                --if-assignee "$actor" --reason "$reason_line"; then
                :
            else
                rc=$?
                echo "Agent Ops release: unclaim failed" >&2
                exit "$rc"
            fi
            if ! printf '%s\n' "$release_comment" |
                "$bd_cmd" --actor "$actor" comment "$issue_id" --stdin; then
                rc=$?
                echo "Agent Ops release: released, but release comment failed" >&2
                exit "$rc"
            fi
            if ! issue_json=$("$bd_cmd" show "$issue_id" --json); then
                echo "Agent Ops release: unclaimed but could not verify final state" >&2
                exit 1
            fi
            if ! status=$(
                printf '%s\n' "$issue_json" |
                    "$python_cmd" -c '
import json
import sys

data = json.load(sys.stdin)
if isinstance(data, list):
    data = data[0] if data else {}
print(data.get("status") or "")
'
            ); then
                echo "Agent Ops release: unclaimed but final state is unreadable" >&2
                exit 69
            fi
            if [ "$status" != open ]; then
                echo "Agent Ops release: unclaim returned rc=0 but status is $status" >&2
                exit 1
            fi
            exit 0 ;;
        heartbeat-safe)
            shift
            exec /bin/sh "$repo_root/scripts/agentops_heartbeat.sh" "$@" ;;
        handoff-check|handoff-close|handoff-inherit)
            gate=$1
            shift
            case "$gate" in
                handoff-check) exec "$python_cmd" "$repo_root/scripts/handoff_check.py" "$@" ;;
                handoff-close) exec "$python_cmd" "$repo_root/scripts/handoff_close.py" "$@" ;;
                handoff-inherit)
                    exec "$python_cmd" "$repo_root/scripts/agentops_inherit.py" "$@" ;;
            esac ;;
        comment)
            issue_id=${2:-}
            comment_force=0
            comment_stdin=0
            for comment_arg do
                case "$comment_arg" in
                    --stdin) comment_stdin=1 ;;
                    --force) comment_force=1 ;;
                esac
            done
            if [ "$#" -eq 3 ] && [ "$3" != --stdin ] && [ "$3" != --force ]; then
                printf '%s' "$3" | "$python_cmd" "$repo_root/scripts/handoff_submit_check.py" >&2 || true
            elif [ "$#" -eq 4 ] && [ "$4" = --force ] && [ "$3" != --stdin ]; then
                exec "$bd_cmd" --actor "$actor" comment "$issue_id" "$3"
            fi
            if [ "$comment_stdin" -eq 1 ] && [ -n "$issue_id" ]; then
                comment_file=$(mktemp "${TMPDIR:-/tmp}/agentops-comment.XXXXXX")
                trap 'rm -f "$comment_file"' EXIT HUP INT TERM
                cat >"$comment_file"
                if [ "$comment_force" -eq 1 ]; then
                    echo "Agent Ops handoff validation bypassed (--force)." >&2
                else
                    "$python_cmd" "$repo_root/scripts/handoff_submit_check.py" <"$comment_file" >&2 || true
                fi
                "$bd_cmd" --actor "$actor" comment "$issue_id" --stdin <"$comment_file"
                exit $?
            fi
            exec "$bd_cmd" --actor "$actor" "$@" ;;
        close)
            shift
            exec "$bd_cmd" --actor "$actor" close "$@" --force ;;
        create|new)
            if [ "$CREATE_HAS_PARENT" -eq 1 ] && [ "$CREATE_HAS_ID" -ne 1 ]; then
                set +e
                create_output=$("$bd_cmd" --actor "$actor" "$@" 2>&1)
                create_rc=$?
                set -e
                if [ "$create_rc" -ne 0 ]; then
                    printf '%s\n' "$create_output" >&2
                    exit "$create_rc"
                fi
                printf '%s\n' "$create_output"
                child_id=$(extract_child_id "$create_output")
                if [ -n "$child_id" ]; then
                    printf '%s\n' "✓ Child task created: $child_id"
                fi
                exit 0
            fi
            case " $* " in
                *' --owner-role '*|*' --worker-role '*)
                    AGENTOPS_BD_BIN="$bd_cmd" exec "$python_cmd" "$repo_root/scripts/agentops_create.py" "$@" ;;
                *)
                    exec "$bd_cmd" --actor "$actor" "$@" ;;
            esac ;;
        *)
            if [ "$needs_actor" = true ]; then
                exec "$bd_cmd" --actor "$actor" "$@"
            fi
            exec "$bd_cmd" "$@" ;;
    esac
fi

# Keep these values literal until they are expanded by the remote shell.
if [ -z "$remote_repo" ]; then
    remote_repo='$HOME/agent-ops'
fi
case "$remote_repo" in
    \~/*) remote_repo='"$HOME/'"${remote_repo#\~/}"'"' ;;
    '$HOME/'*) remote_repo='"$HOME/'"${remote_repo#\$HOME/}"'"' ;;
    *) remote_repo=$(quote_arg "$remote_repo") ;;
esac
remote="cd $remote_repo &&"
if [ "$needs_actor" = true ]; then
    remote="$remote AGENTOPS_ACTOR=$(quote_arg "$actor")"
fi
if [ -n "$work_role" ]; then
    remote="$remote AO_WORK_ROLE=$(quote_arg "$work_role")"
fi
case "$1" in
    project)
        remote="$remote AO_PROJECT_CWD=$(quote_arg "$PWD")"
        ;;
    message)
        remote="$remote AO_PROJECT_CWD=$(quote_arg "$PWD")"
        ;;
    claim)
        if [ -n "${AO_WORKER:-}" ]; then
            remote="$remote AO_WORKER=$(quote_arg "$AO_WORKER")"
        fi
        if [ -n "${AGENTOPS_SESSION:-}" ]; then
            remote="$remote AGENTOPS_SESSION=$(quote_arg "$AGENTOPS_SESSION")"
        fi
        ;;
    private)
        if [ -n "${AO_OWNER:-}" ]; then
            remote="$remote AO_OWNER=$(quote_arg "$AO_OWNER")"
        fi
        if [ -n "${AGENTOPS_SESSION:-}" ]; then
            remote="$remote AGENTOPS_SESSION=$(quote_arg "$AGENTOPS_SESSION")"
        fi
        ;;
esac
# The .21 wrapper accepts compact reads, but not .22 display options.
view=
case "$1:${2:-}" in
    board:*) view=board ;;
    task:list) view=list ;;
esac
if [ -n "$view" ]; then
    if [ "${AO_VIEW_TTY:-}" = 1 ]; then remote="$remote AO_VIEW_TTY=1"; fi
    if [ "$view" = board ]; then
        # Older wrappers recognize board options only after --compact or --since.
        case "${2:-}" in
            --detail)
                if [ "$#" -eq 2 ]; then
                    remote="$remote AO_BOARD_HISTORY=1"
                    set -- board
                fi ;;
            --snapshot|--offset|--limit)
                shift
                set -- board --compact "$@" ;;
        esac
    fi
fi
remote_args=
for arg do
    case "$view:$arg" in
        list:--json) remote="$remote AO_VIEW_JSON=1" ;;
        board:--json) remote="$remote AO_VIEW_JSON=1"; remote_args="$remote_args '--compact'" ;;
        board:--text) remote="$remote AO_VIEW_TEXT=1" ;;
        *) remote_args="$remote_args $(quote_arg "$arg")" ;;
    esac
done
remote="$remote exec /bin/sh ./scripts/agentops_bd.sh --authority$remote_args"
if [ "$1" = task ] && [ "${2:-}" = list ] && [ -n "$work_role" ]; then
    # Older authority wrappers do not derive task-list filtering from
    # AO_WORK_ROLE. Preserve the explicit option across the SSH boundary.
    remote="$remote --role $(quote_arg "$work_role")"
fi
if [ "$web_local_password" -eq 1 ] && [ "$web_has_stdin" -eq 0 ]; then
    remote="$remote '--stdin'"
fi
if [ -z "$ssh_host" ]; then
    echo "Agent Ops: set ssh_host in $conf or AGENTOPS_SSH_HOST" >&2
    exit 2
fi
if [ "$web_local_password" -eq 1 ] && [ "$web_has_stdin" -eq 0 ]; then
    read_web_password | ssh -T -o StdinNull=no -o BatchMode=yes -o StrictHostKeyChecking=yes \
        -o ConnectTimeout=8 -o ServerAliveInterval=15 -o ServerAliveCountMax=2 \
        -- "$ssh_host" "$remote"
    exit $?
fi
exec ssh -T -o StdinNull=no -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=8 \
    -o ServerAliveInterval=15 -o ServerAliveCountMax=2 -- "$ssh_host" "$remote"
