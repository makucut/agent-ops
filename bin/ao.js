#!/usr/bin/env node
const { spawnSync } = require('child_process');
const path = require('path');
const { Command } = require('commander');
const script = path.join(__dirname, '..', 'scripts', 'agentops_bd.sh');
if (process.argv[2] === 'install') {
  const installer = path.join(__dirname, '..', 'scripts', 'agentops_install.js');
  const result = spawnSync(process.execPath, [installer, ...process.argv.slice(3)], {
    stdio: 'inherit',
    env: process.env,
  });
  process.exit(result.status ?? 1);
}

function helpProgram() {
  const program = new Command()
    .name('ao')
    .description('Agent Ops task coordination CLI')
    .showHelpAfterError();
  const task = program.command('task').description('Beads-backed task operations');
  for (const [name, description] of [
    ['create <title>', 'create a task with optional project and role metadata'],
    ['list', 'terminal: ten unclosed tasks; --json or pipe: legacy list; --compact: compact JSON'],
    ['show <task-id>', '--compact [--last N | --evidence ID], batch IDs or --detail'],
    ['claim <task-id>', 'claim or take over the current worker assignment'],
    ['comment <task-id>', 'write Beads evidence'],
    ['reply <task-id>', 'reply between owner and worker routes'],
    ['send <task-id>', 'queue one role notification [--idempotency-key KEY] (returns from_role)'],
    ['delivery <task-id>', 'inspect notification states (includes from_role)'],
    ['ack <task-id>', 'confirm receipt --to ROLE [--notification ID], session on stdin'],
    ['resume-delivery <task-id>', 'reconcile one interrupted job --notification ID'],
    ['bind <task-id>', 'update project and role metadata'],
    ['close <task-id>', 'close a task with --reason'],
    ['heartbeat <task-id>', 'refresh a task heartbeat'],
  ]) task.command(name).description(description).allowUnknownOption(true).allowExcessArguments(true);
  const role = program.command('role').description('role route declarations');
  for (const [name, description] of [
    ['declare <role>', 'replace the current role route'],
    ['revoke <role>', 'remove a matching idle role contact (requires --route-id; supports --dry-run)'],
    ['list', 'list declared roles'],
    ['show <role>', 'show the current route'],
    ['history <role>', 'show role declaration history'],
  ]) role.command(name).description(description).allowUnknownOption(true).allowExcessArguments(true);
  program.command('handoff').description('legacy coordinator handoff tools');
  program.command('project').description('project registry and project messages');
  program.command('web').description('web service and access maintenance');
  program.command('executor').description('launch Claude or AGY CLI for a role');
  program.command('board').description('open work [--compact] [--text|--json] [--since MARKER] [--offset N --snapshot TOKEN]; --detail for Markdown history');
  program.command('stats').description('route statistics or --brief [--project NAME] [--json] for task counts');
  program.command('admin').description('authority and worker administration');
  return program;
}

const args = process.argv.slice(2);
const wantsHelp = args.length === 0 || args.includes('--help') || args.includes('-h');
if (args[0] === 'help') {
  helpProgram().outputHelp();
  process.exit(0);
}
if (wantsHelp && (
  args.length === 0 ||
  (args.length === 1 && (args[0] === '--help' || args[0] === '-h')) ||
  ['task', 'role', 'handoff', 'project', 'web', 'admin'].includes(args[0])
)) {
  try {
    helpProgram().parse(['node', 'ao', ...args]);
  } catch (error) {
    process.exit(error && typeof error.exitCode === 'number' ? error.exitCode : 1);
  }
  process.exit(0);
}
const result = spawnSync(script, process.argv.slice(2), {
  stdio: 'inherit',
  env: process.env,
});
process.exit(result.status ?? 1);
