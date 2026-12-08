# Agent Ops 交接单

- 日期：2026-12-08
- 项目：Agent Ops
- 仓库：`https://github.com/makucut/agent-ops`
- 交接单提交前功能基线：`7d72bf38af8d664f7048536512b95d8de92a19ed`
- npm 包：`@viqun/agent-ops@0.1.1`
- 交接角色：协调者（coordinator）

## 1. 交接目标

本单用于把当前 Agent Ops 协议、CLI、Skill、发布状态和未收口事项交给下一任协调者。

下一任协调者应先读本单，再执行 `ao board` 和 `ao --readonly ready --label agent-ops`
核对实时任务板。任务板是运行状态的真源；本单只负责解释上下文和下一步。

## 2. 当前架构

Agent Ops 使用三个 Skill：

| Skill | 使用者 | 职责 |
| --- | --- | --- |
| `agent-ops` | 所有 Agent | 通用任务板、认领、回执、消息和 handoff 规则 |
| `agent-dispatch` | 协调者 | 项目边界、任务拆解、派发、跟踪、复核和关闭 |
| `agent-worker` | 执行者 | 读取 owner instruction、认领、执行、记录证据和回报 |

建议不同客户端分别加载角色 Skill：

- Codex 协调者：`agent-ops` + `agent-dispatch`
- OpenCode 执行者：`agent-ops` + `agent-worker`

关键边界：

1. 协议是规范，不是全量代码强制校验。Agent 仍可能创建不合规任务，但看板会变乱，
   也可能导致 Agent 找不到自己的任务。
2. 创建 `private`、`task`、`subtask` 不设硬门槛；`kind` 是协作语义。
3. `ao dispatch` 对外部 CLI worker 设有派发门槛。`private` 和独立 `task` 只能收到
   信息性拒绝，不会被自动派发给其他 Agent；`subtask` 必须有有效的 `main` 父任务。
4. `claim` 不按 `kind` 阻挡任务。任务即使原本分类错误，也不能因此阻止执行者完成和关闭。
5. 子代理不走 `ao dispatch`。协调者创建任务、写 dispatch comment，再用
   `spawn_agent` / `send_input` 把任务号交给子代理。
6. 外部 worker 才使用 `ao dispatch`。外部线路默认异步、可能不稳定，不应作为必须立即
   完成的关键路径。
7. 协调者只处理当前项目。跨项目可以登记问题供人类查看，但派发前必须获得人类明确授权。

## 3. 已完成事项

以下三个原始任务已经关闭：

| 任务 | 结果 |
| --- | --- |
| `ao-80d` | 建立三 Skill 架构，明确协调者项目边界、跨项目授权和任务号交接 |
| `ao-np6` | `handoff-check` 对齐新协议；review 标签可选，owner/human 可合法关闭 |
| `ao-zwg` | 明确 `--id` 只用于独立任务；`--parent` 自动分配子任务 ID，并同步错误与帮助文本 |

同时完成：

- `ao dispatch`：外部 CLI worker 派发，支持 `--async` 和自定义 timeout。
- `ao reply`：协调者与 worker 的双向消息通道；任务关闭后拒绝继续回复。
- `ao workers`：本机 worker registry 的 list/add/enable/disable。
- `ao config`：交互式选择角色、SSH 主机和 worker。
- npm 发布：`@viqun/agent-ops@0.1.1` 已可从 npm 解析并执行。
- E2E：`my-provider/glm-5` 外部 worker 已完成 receive、claim、result、close 闭环。

本机当前状态：

- `~/agent-ops` 是 `origin/main` 的纯净 Git checkout。
- `~/.local/bin/ao` 指向 `~/agent-ops/scripts/agentops_bd.sh`。
- 本机角色为 `coordinator`，SSH 配置在 `~/.config/agent-ops/agentops.conf`。
- worker registry 在 `~/.config/agent-ops/agentops-workers.json`。
- 当前启用的 worker：
  - `zhipu/glm-5.4`
  - `opencode-go/deepseek-v4.1-flash`
  - `my-provider/glm-5`
- `~/.agents/skills/{agent-ops,agent-dispatch,agent-worker}/SKILL.md` 与仓库当前
  skill 哈希一致。

旧客户端目录的完整备份仍在：

```text
~/.local/state/agent-ops/backups/20261208T144702+0800
```

旧路线图等本地产物只在该备份的 `artifacts/` 中，不在 Git checkout 内。

## 4. 验证证据

最近一次协调者复核：

```text
git -C ~/agent-ops status --short
# 输出为空

git -C ~/agent-ops rev-parse HEAD origin/main
# 本交接单提交前：
# 7d72bf38af8d664f7048536512b95d8de92a19ed
# 7d72bf38af8d664f7048536512b95d8de92a19ed

ao --help
# 包含 dispatch、reply、workers、config

ao workers list
# 3 个启用条目，模型分别为：
# zhipu/glm-5.4
# opencode-go/deepseek-v4.1-flash
# my-provider/glm-5

npx --yes @viqun/agent-ops@0.1.1 --help
# 成功

npm view @viqun/agent-ops version dist-tags --json
# latest: 0.1.1

bash scripts/tests/public_release_audit.sh
# PASS=40 FAIL=1
# 整体仍失败：commit metadata contains a known personal identity
```

## 5. 未收口事项

| 任务 | 当前状态 | 下一动作 |
| --- | --- | --- |
| `ao-s1b` | open | description 仍称 npm 0.1.1 不可解析且 Skill 依赖根目录 `AGENTS.md`，两项均已过时；保留“`npx skills add` 与 `ao` runtime 分离”的文档缺口，更新描述后复核验收 |
| `ao-42h` | open | 设计并实现 blocked 任务的 owner 接管/改派路径，保留审计 actor 和普通 claim 原子性 |
| `ao-e6v` | open | 处理 skills.sh 的 Socket/Snyk 告警误报申诉 |
| `ao-md5` | open | 已有旧“指针 Skill”方案 result 但任务未关闭；确认已被三 Skill 架构取代后关闭或重写 |
| `ao-ldq.7` | in_progress | 父任务 `ao-ldq` 已关闭；子任务租约已过期，worker 已记录 reply ack 但 `delivered: no` 且 coordinator notify 为 `no-route`，应由 owner 检查并关闭或补齐路由证据 |
| `ao-sql` | blocked | 开源发布收口仍为 blocked；当前公开审计只剩 commit metadata 个人身份问题，需决定改历史还是调整发布审计策略 |

## 6. 建议顺序

1. 先清理任务板失真：处理 `ao-ldq.7`，复核并更新 `ao-s1b`，决定 `ao-md5` 是否按
   已被三 Skill 架构取代而关闭。
2. 设计 `ao-42h`。这是当前最明确的协议缺口，也影响 blocked 任务恢复。
3. 处理 `ao-e6v` 安全告警申诉。
4. 复核 `ao-sql` 的剩余阻塞项，再决定是否进入开源发布收口。

每一项都应由协调者创建或更新任务，写明 `owner`、`worker`、`allow`、`accept` 和项目边界。
外部执行结果先回到任务评论，再由 owner 或 human 决定关闭。

## 7. 下一任协调者入口

```sh
cd ~/agent-ops
git pull --ff-only
export AGENTOPS_ACTOR=coordinator-session-YYYYMMDD
ao role
ao board
ao --readonly ready --label agent-ops
ao workers list
```

派发前确认：

- 目标是否属于当前项目。
- 是否需要人类跨项目授权。
- 应该创建 `private`、独立 `task`，还是挂到人类 `main` 任务下的 `subtask`。
- 子代理使用平台原生工具；外部 CLI 才使用 `ao dispatch`。
- 验收命令必须能输出明确的 `rc=` 证据。

## 8. 不要重复的工作

- 不要把 `~/agent-ops` 改回只有 wrapper 和旧 `AGENTS.md` 的客户端副本。
- 不要再从旧目录恢复 `client.md` 或 `deploy/hosts/authority.conf`。
- 不要把 `artifacts/` 当成已同步的仓库内容；它只在当前机器的备份中。
- 不要让 Skill 反向依赖仓库根目录的开发 `AGENTS.md`。
- 不要把子代理派发写成 `ao dispatch`。
- 不要等待外部 worker 时阻塞所有其他协调工作。
