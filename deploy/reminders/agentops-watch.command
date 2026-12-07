#!/bin/zsh
# 回退入口：手动在 Terminal 里启动监听。
# 正式的 LaunchAgent 已改为 open -g -a ~/Applications/AgentOpsReminders.app，
# 不再依赖 Terminal；本文件只在 app 不可用或需要前台调试时使用。
cd "$(dirname "$0")" || exit 1
exec /usr/bin/python3 -u watch_tasks.py "$@"
