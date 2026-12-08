#!/usr/bin/env node
const { spawnSync } = require('child_process');
const path = require('path');
const script = path.join(__dirname, '..', 'scripts', 'agentops_bd.sh');
const result = spawnSync(script, process.argv.slice(2), {
  stdio: 'inherit',
  env: process.env,
});
process.exit(result.status ?? 1);
