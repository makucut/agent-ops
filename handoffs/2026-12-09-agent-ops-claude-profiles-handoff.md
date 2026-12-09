# Agent Ops Claude Profiles and Project Channels Handoff

- 日期：2026-12-09
- 项目：Agent Ops
- 仓库：`https://github.com/makucut/agent-ops`
- 功能基线：`c76bb15`
- npm：`@viqun/agent-ops@0.3.0`，`latest=0.3.0`
- 交接角色：协调者（coordinator）
- Human main：`ao-4d6`

## 1. 交接目标

本单把当前 Agent Ops 的 task channel、Claude executor profile/tier、发布
状态、roadmap 和未收口事项交给下一任协调者。

下一任协调者应先阅读：

1. `SOUL.md`
2. `ROADMAP.md`
3. 本交接单
4. `ao --readonly show ao-4d6 --json`
5. `ao board` 和 `ao --readonly ready --label agent-ops`

任务板是运行状态真源；本单只解释上下文和下一步。

## 2. 当前协调者入口

- 可见签名：`gpt-6.2-astra/codex@MacBook-Air.local`
- 当前 audit actor：`coordinator-session-20261209-reply-delivery`
- main route ID：`rt_f507c77845c347ae`
- session fingerprint：`d5d6e408dff2`
- route vault 是 authority-only；不把原始 session 写入本文件或任务板

下一任协调者使用自己的真实 session 执行继承：

```sh
cd ~/agent-ops
git fetch origin
export AGENTOPS_ACTOR=<new-coordinator-session>
ao role
ao --readonly show ao-4d6 --json
ao --readonly ready --label agent-ops
ao board
ao handoff-inherit ao-4d6 --session <new-coordinator-session>
```

继承只替换 main 和 active subtasks 的 coordinator route；不会关闭 main，也不会
替换 worker/reviewer route。

## 3. 已完成能力

### Task channel

- task-only `notify` / `reply`，不通过 raw session 跨 agent 注入；
- authority route vault，普通 `show`/`list` 只显示 opaque route ID；
- 每个 task 方向最多一个 pending notification；
- duplicate notify 返回 `duplicate_suppressed`，不重复调用 adapter；
- signed notification envelope，明确 `human-decision: false`；
- `wait-human` / `decide` 人类 gate；
- `handoff-close` 撤销 route 并关闭频道。

### Claude executor profile 和 tier

- 每个 curated profile 都包含 `agent-ops` 和 `agent-worker`；
- 新增 `backend-dev`、`qa`、`frontend-dev`、`frontend-test`、
  `design-penpot`、`prototype-open-design`、`research`；
- `front-debug` 保留为兼容别名；
- coordinator 只选 profile + `low|high|max`，不选 provider model；
- 本机 tier 映射：

```text
low  -> glm-5
high -> deepseek-v4.1-flash, glm-5.3-flash, deepseek-flash
max  -> glm-5.4, deepseek-v4-pro
```

- `ao workers check` 使用 `hi` probe，成功缓存 10 分钟，失败短退避；
- `unrecognized_model` 在 Claude 仍返回有效结果时是 usable warning，
  但保留 `recognized=false` 诊断；
- profile 每次启动从主 `~/.claude/settings.json` 注入 CC Switch/gateway 的
  base URL 和 auth token；不复制整份主配置，因此修改在下次启动生效。

### Release

- npm package：`@viqun/agent-ops@0.3.0`
- npm `latest`：`0.3.0`
- `npx --yes @viqun/agent-ops@0.3.0 --help`：通过
- `npx skills update agent-ops agent-dispatch agent-worker -g -y`：通过
- `origin/main`：`c76bb15`
- authority `~/agent-ops-public`：`c76bb15`

## 4. 当前任务板

### `ao-4d6`

Human-owned main task：

```text
Build role-scoped Claude executor profiles
```

状态：`open`。子任务 `ao-4d6.1` 到 `ao-4d6.4` 已关闭。main 保持 open，
作为下一阶段项目级协调者频道的入口。

### `ao-zm1`

独立 task：

```text
Verify Agent Ops 0.2.0 task-channel isolation and pending flow
```

状态：`in_progress`。验证证据已经记录：

- human `approve merge` 已由人类记录；
- worker substantive reply 已记录；
- pending notification 已清空；
- 两次 reply 均记录 `reply_to_notification_id`；
- 第二次 reply `delivered: yes`，adapter 为 Codex。

尚未完成：人类关闭决定，以及关闭后 reply 拒绝验证。不要把“批准 merge”当成
“批准关闭”。下一任协调者应先向人类确认，再执行关闭验证。

### 其他 Agent Ops 相关项

| 任务 | 状态 | 说明 |
| --- | --- | --- |
| `ao-sql` / `ao-fd4` | blocked/open | public release audit 的 historical commit identity 问题 |
| `ao-e6v` | open | skills.sh 的既有 Socket/Snyk 告警处理 |
| `ao-42h` | open | blocked task 的 owner 接管/改派设计 |
| `ao-amx` / `ao-amx.1` | open/blocked | 旧版 0.1.5 发布验收链，先读详情再决定是否继续 |

不要从本单推断其它项目的任务状态；实际以 task board 为准。

## 5. Roadmap

下一阶段方向已写入 `ROADMAP.md`，本版本未实现：

- 每个项目以一个 human main task 为 project anchor；
- coordinator 通过 project anchor 继承；
- `ao project register/current/list/inherit`；
- `ao message` 只做项目间握手/询问；
- 项目对使用一个双向 lock，1 小时无回复才解锁；
- 消息不能作为人类授权；
- 7 天没有新 task 创建即 inactive，消息不刷新活跃度；
- 握手后实际工作仍通过 `create/dispatch/task/reply`。

下一阶段不要把 project message 直接塞进 task pending 状态。

## 6. 验证证据

发布前已验证：

```text
executor_cases       14 passed
worker_tiers_cases    4 passed
worker_check_cases    3 passed (including unrecognized warning)
worker_dispatch_cases 3 passed
dispatch/reply       89 passed
install_layout       23 passed
skill_protocol       PASS
```

`run_all.sh` 的功能套件通过；public audit 仍返回非零，唯一剩余是历史提交中的
已知个人身份问题：

```text
public release audit: PASS=50 FAIL=1
FAIL commit metadata contains a known personal identity
```

skills 更新期间仍出现既有 Socket/Snyk 告警，更新成功但没有在本版本修复。

## 7. 本机状态和边界

- `~/agent-ops` 是开发 checkout，当前功能基线 `c76bb15`；
- `~/agent-ops-public` 是 authority public 工作树，当前同为 `c76bb15`；
- `~/.local/bin/ao` 指向开发 checkout 的 wrapper；
- `~/.config/agent-ops/agentops.conf` 是本机角色和 authority 配置；
- `~/.config/agent-ops/agentops-workers.json` 保存 tier 和 Claude profile launcher；
  OpenCode 旧条目已禁用，原文件备份在
  `~/.config/agent-ops/backups/agentops-workers.json.20261209T123828.bak`；
- `~/.local/share/agent-ops/executor/profiles/` 下有已创建的 8 个 profile；
- `~/.local/state/agent-ops/` 下有 route vault、worker health 和 executor backup。

当前 Git 工作区仍有用户/运行时文件，不要 reset、stash 或覆盖：

```text
M .gitignore
?? .codex/
?? reports/2026-12-09-external-worker-routing-observations.md
```

## 8. 下一步顺序

1. 新协调者完成 `ao handoff-inherit ao-4d6`。
2. 读 `ROADMAP.md`，确认下一阶段是否进入 Phase 0。
3. 处理 `ao-zm1` 的人类关闭决定和 closed-channel 验证。
4. 决定是否处理 `ao-sql` / `ao-fd4` 的历史身份审计问题。
5. 处理 `ao-e6v` 的既有安全告警，或明确记录继续接受的边界。

## 9. 不要重复的工作

- 不要重新实现 0.3.0 的 task channel、route vault、Claude profile 或 tier。
- 不要把 `unrecognized_model` 简单判成硬失败；先看是否仍有有效结果。
- 不要把 profile 的主 Claude settings 整体复制进每个 executor profile。
- 不要把 project message 用于实际任务执行或人类授权。
- 不要在未确认人类关闭决定时关闭 `ao-zm1` 或 `ao-4d6`。
- 不要提交本机 `.codex/`、route vault、worker health 或用户未提交报告。
