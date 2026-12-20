#!/usr/bin/env node
const { spawnSync } = require('child_process');
const path = require('path');
const script = path.join(__dirname, '..', 'scripts', 'agentops_bd.sh');
if (process.argv[2] === 'install') {
  const installer = path.join(__dirname, '..', 'scripts', 'agentops_install.js');
  const result = spawnSync(process.execPath, [installer, ...process.argv.slice(3)], {
    stdio: 'inherit',
    env: process.env,
  });
  process.exit(result.status ?? 1);
}
const result = spawnSync(script, process.argv.slice(2), {
  stdio: 'inherit',
  env: process.env,
});
process.exit(result.status ?? 1);
