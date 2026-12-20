# AO 当前命令面与 QA 验收说明

版本基线：`d0f105e`

## 当前可用的核心命令

```text
ao help
ao task create|list|show|claim|comment|send|bind|close|heartbeat
ao role declare|show|history
ao handoff inherit
ao project ...
ao web ...
ao executor ...
ao admin ...
```

当前 wrapper 已支持分组入口。旧顶层命令仍保留，后续再切换为迁移错误并删除。

## 任务命令

### 创建任务

```sh
ao task create "QA 回归" \
  --project makucut-workspace \
  --owner-role qa \
  --worker-role pm \
  --description "验证登录和任务摘要" \
  --acceptance "离线合成测试通过"
```

默认 Beads 类型是 `task`。`ownerRole`、`workerRole`、`project` 和 `private` 写入 metadata。

### 列出任务

```sh
ao task list
```

默认只显示 `open` 任务，默认每页 50 条。

```sh
ao task list --status in_progress
 ao task list --project makucut-workspace
 ao task list --role qa
 ao task list --limit 20 --offset 20
```

输出包括 `items`、`offset`、`limit`、`total` 和 `next_offset`。

### 查看任务

```sh
ao task show <task-id>
```

默认返回摘要，包括任务号、标题、状态、项目、角色、更新时间和描述摘要。

```sh
ao task show <task-id> --detail
```

`--detail` 返回完整 Beads 任务记录和评论事件。读取时会隐藏 raw session 和 route token 字段。

### 认领、评论和发送

```sh
ao task claim <task-id> --worker <model/client@machine> [--reason "接管原因"]
ao task comment <task-id> --text "测试证据"
ao task comment <task-id> --stdin
ao task send <task-id> --from owner --text "请开始验证"
ao task send <task-id> --from worker --text "验证完成"
ao task send <task-id> --from owner --ping
ao task bind <task-id> --project makucut-workspace --owner-role qa --worker-role pm
ao task close <task-id> --reason "关闭说明"
ao task heartbeat <task-id>
```

`claim` 可以直接接管当前 worker。任务不使用锁。

`comment` 只写 Beads comment。

`send` 先写 comment，再解析目标角色 route 并调用 adapter。状态包括：

- `comment_written`
- `route_resolved`
- `delivery_queued`
- `delivery_delivered`
- `adapter_not_available`
- `undelivered`
- `delivery_failed`

## 角色命令

```sh
ao role declare qa --session <session> --client codex --machine <machine>
ao role show qa
ao role history qa
```

角色声明直接覆盖当前 route，并保留历史。角色是消息路由标记，不是权限认证。

## 交接命令

```sh
ao handoff inherit <main-id> --session <session>
```

该命令仍保留旧协调人接班语义。日常 worker 回报使用 `ao task send --from worker`。

## QA 测试准备

当前开发版必须直接调用 checkout 中的 wrapper。当前本机 `~/.local/bin/ao` 仍可能指向旧的 0.5.4 release，旧 release 不包含最新分组命令。

在 Agent Ops checkout 中运行：

```sh
cd /Users/jacobcy/agent-ops
export AGENTOPS_ACTOR=qa-command-test
export AO_DEV=/Users/jacobcy/agent-ops/scripts/agentops_bd.sh
```

开发版命令写成：

```sh
"$AO_DEV" --help
"$AO_DEV" task --help
"$AO_DEV" task list
"$AO_DEV" task show <task-id>
"$AO_DEV" role --help
```

为了让 QA 输入更接近正式命令，可以在当前 shell 定义临时函数：

```sh
ao-dev() {
  AGENTOPS_ACTOR=qa-command-test \
    /Users/jacobcy/agent-ops/scripts/agentops_bd.sh "$@"
}

ao-dev task list
ao-dev task show <task-id> --detail
```

`ao-dev` 只属于当前开发版测试，不会覆盖系统里的 `ao`。

如果直接使用本机 authority：

```sh
export AGENTOPS_ROLE=authority
```

客户端环境需要已有 `agentops.conf` 和 SSH authority 路由。测试任务使用临时或合成任务，避免修改真实产品任务。

## QA 验收步骤

### 1. 帮助

```sh
ao --help
ao task --help
ao task list --help
ao task show --help
ao role --help
ao handoff --help
```

预期是分组帮助可用，参数说明清楚，命令退出码为 0。

### 2. 创建和 metadata

```sh
ao task create "QA command smoke" \
  --project qa-synthetic \
  --owner-role qa \
  --worker-role pm \
  --description "synthetic task" \
  --acceptance "command smoke passes"
```

记录返回的任务号，然后检查：

```sh
ao --readonly show <task-id> --json
```

预期 metadata 包含 `project=qa-synthetic`、`ownerRole=qa`、`workerRole=pm` 和 `private=false`。

### 3. 默认 open 列表和翻页

```sh
ao task list --limit 1 --offset 0
ao task list --limit 1 --offset 1
ao task list --status closed --limit 10
```

预期默认列表不包含 closed，返回 `next_offset` 时可以继续下一页。

### 4. 摘要和详情

```sh
ao task show <task-id>
ao task show <task-id> --detail
```

预期默认输出较短，详情输出包含评论。两种输出都不应出现 raw session、route token 或凭据。

### 5. 角色声明和 route 历史

```sh
ao role declare qa --session synthetic-qa-1 --client codex --machine synthetic-machine
ao role declare qa --session synthetic-qa-2 --client codex --machine synthetic-machine
ao role show qa
ao role history qa
```

预期当前 route 是 `synthetic-qa-2`，历史中保留两次声明。

### 6. comment、send 和无 route

```sh
ao task comment <task-id> --text "comment smoke"
ao task send <task-id> --from owner --text "send smoke"
```

无 route 测试必须使用唯一的合成角色，避免复用前序测试留下的 route：

```sh
NO_ROUTE_ROLE="qa-no-adapter-$(date +%s)"
ao role declare "$NO_ROUTE_ROLE" --session synthetic-no-route --client unknown --machine synthetic-machine
```

将该角色写入测试任务后再发送。预期 comment 已写入，最终状态为 `undelivered` 或 `adapter_not_available`，不能伪造 `delivery_delivered`。

### 7. 角色绑定

```sh
ao task bind <task-id> \
  --project qa-synthetic \
  --owner-role ceo \
  --worker-role qa
```

预期只更新角色和项目 metadata，旧 worker、评论、parent、dependency 和任务状态不变。

## 自动化验证

```sh
python3 scripts/tests/task_view_cases.py
python3 scripts/tests/role_route_cases.py
python3 scripts/tests/inherit_cases.py
python3 scripts/tests/notify_cases.py
python3 -m compileall -q scripts
sh -n scripts/agentops_bd.sh
git diff --check
```

## 当前未收口项

- npm 0.5.4 尚未包含分组命令，需要从当前 checkout 安装或发布新版本。
- 旧顶层命令仍可用，尚未统一改成迁移错误。
- 真实 Codex/Claude session、真实跨机器 adapter 和生产部署不在本轮 QA 范围。
