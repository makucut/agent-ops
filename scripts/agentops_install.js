#!/usr/bin/env node

const fs = require('fs');
const os = require('os');
const path = require('path');

const packagePath = path.join(__dirname, '..', 'package.json');
const packageInfo = JSON.parse(fs.readFileSync(packagePath, 'utf8'));
const packageName = packageInfo.name;
const packageVersion = packageInfo.version;

function usage() {
  process.stdout.write(`Usage: ao install [--bin-dir <path>] [--force]\n\n` +
    `Install a stable user launcher for ${packageName}@${packageVersion}.\n` +
    `The launcher uses npx for this exact package version.\n`);
}

function fail(message) {
  process.stderr.write(`ao install: ${message}\n`);
  process.exit(2);
}

let binDir = process.env.AGENTOPS_BIN_DIR || path.join(os.homedir(), '.local', 'bin');
let force = false;
for (let index = 2; index < process.argv.length; index += 1) {
  const argument = process.argv[index];
  if (argument === '--help' || argument === '-h') {
    usage();
    process.exit(0);
  }
  if (argument === '--force') {
    force = true;
    continue;
  }
  if (argument === '--bin-dir') {
    binDir = process.argv[++index] || fail('--bin-dir requires a path');
    continue;
  }
  fail(`unknown option: ${argument}`);
}

const destination = path.join(path.resolve(binDir), 'ao');
const backupRoot = process.env.AGENTOPS_BACKUP_DIR ||
  path.join(os.homedir(), '.local', 'state', 'agent-ops', 'backups');
fs.mkdirSync(path.dirname(destination), { recursive: true });

if (fs.existsSync(destination) || fs.lstatSync(destination, { throwIfNoEntry: false })) {
  let sameLauncher = false;
  try {
    sameLauncher = fs.readFileSync(destination, 'utf8').includes(
      `npx --yes ${packageName}@${packageVersion}`,
    );
  } catch (_) {
    sameLauncher = false;
  }
  if (!sameLauncher && !force) {
    fs.mkdirSync(backupRoot, { recursive: true });
    const stamp = new Date().toISOString().replace(/[.:]/g, '-');
    const backup = path.join(backupRoot, `${stamp}-ao`);
    fs.renameSync(destination, backup);
    process.stderr.write(`Backed up existing ao to ${backup}\n`);
  }
}

const launcher = `#!/bin/sh\nset -eu\nprefix="\${AGENTOPS_NPX_PREFIX:-\$HOME/.local/state/agent-ops/npx}"\nmkdir -p "$prefix"\nexec npm exec --prefix "$prefix" --loglevel=warn --yes --package=${packageName}@${packageVersion} -- ao "$@"\n`;
const temporary = `${destination}.tmp.${process.pid}`;
fs.writeFileSync(temporary, launcher, { mode: 0o755 });
fs.renameSync(temporary, destination);
process.stdout.write(`Installed ${destination} -> ${packageName}@${packageVersion}\n`);
