# 协调人路由与云端助理闭环开发计划

## 目标与背景

建立一条最小、可验证的协作闭环：任意一台受支持的机器上，当前 Codex
会话声明 `coordinator` 角色后，云端助理可以通过统一 AO 任务接口通知该
协调人。协调人再通知已登记的 QA、PM、Agy、Claude 等角色。角色完成工作后
回填任务评论和结果，云端助理读取摘要并判断是否需要再次唤醒协调人。

协调人仍是 Codex。云端助理负责读取、汇总和通知，不替代协调人做产品、发布、
合并或其他业务决定。

## 不做的事

- 不替换 Beads，不建立第二套任务数据库或消息 Inbox。
- 不改变 Codex 作为主协调人的职责，不把协调人降级为普通 worker。
- 不要求所有机器保持互相可达，不把公网 WebSocket 作为前置条件。
- 不实现自动调度、自动关闭、自动审批、自动发布或自动业务决策。
- 不把 raw session、Token、密码、私有日志写入任务评论、公开文档或响应。
- 不在本阶段强制引入新的真实凭据，不修改生产路由和生产 SMTP 配置。
- 不保证 Agy 或 Codex 的实时 UI 注入，除非对应客户端的本机 adapter 有独立实测证据。

## 技术栈与边界

- 任务真源：Beads，经 `ao` wrapper 访问。
- 命令入口：现有 Commander CLI 和 `scripts/agentops_bd.sh`。
- 路由目录：现有 authority route vault，记录角色当前 route 和历史。
- 投递：复用 `scripts/agentops_notify.py`，按 client adapter 返回真实状态。
- 云端助理：使用只读 + notify scope 的统一任务 API。创建任务需要单独授权，
  关闭、绑定协调人和生产操作不授予云端助理。
- Codex 连接：`client=codex` 只表示独立 CLI/managed daemon。Codex Desktop
  使用 `client=codex-desktop`，由 Codex app connector 发送到 Desktop 持有的
  stdio app-server。两者不能混用，也不把 managed daemon 的 queue 结果当成
  Desktop 界面送达。
- Agy/Claude：先复用现有 CLI adapter，只有测试证明能够进入目标会话时才标记
  `delivery_delivered`。

## 目标协议

### 角色声明

```sh
ao role declare coordinator \
  --session <session-id> \
  --client codex \
  --machine <machine>
```

声明直接覆盖 `coordinator` 的当前 route，同时保留历史。角色是路由标签，
不是权限认证。角色目录必须能列出职责说明、客户端、机器、当前 route 状态和
最后声明时间，但不显示 raw session。

### 任务与通知

```sh
ao task create "协调事项" \
  --project agent-ops \
  --owner-role coordinator \
  --worker-role qa \
  --description "..." \
  --acceptance "..."

ao task send <task-id> --to qa --text "请执行验证"
ao task send <task-id> --to coordinator --text "请检查回填"
ao task send <task-id> --text "默认通知当前 coordinator"
```

`--to` 指定接收角色。省略 `--to` 时目标固定为 `coordinator`，不从旧的
`ownerRole` 或 `workerRole` 猜测云端助理的目标。发送顺序保持为写 Beads
comment、解析最新 route、调用 adapter、按真实结果返回状态。

### 云端助理闭环

1. 读取任务 brief、最近评论和未决项。
2. 向登记的 worker role 发送通知，记录 `comment_written`、route 和 adapter 状态。
3. 读取 worker 回填，去重并更新摘要游标。
4. 仅在需要协调人判断、遇到阻塞或验收失败时发送给 `coordinator`。
5. 将“已写评论”“已解析 route”“adapter 已接受”“目标会话已收到”分别记录，
   不把其中任一中间状态伪装成最终送达。

## 分阶段 Task

### C1：协议与角色目录收敛

- 文件：`skills/agent-ops/SKILL.md`、`README.md`、`plans/` 相关说明、角色路由帮助文本。
- 内容：定义 `coordinator` 角色声明、`role list/show/history` 输出边界、
  `--to` 语义、默认 coordinator 目标和云端助理职责边界。
- 测试：CLI 分组帮助、角色目录脱敏检查、默认目标帮助快照。
- 预期：使用者能只靠帮助完成声明、通知、回填和升级。

### C2：task send 显式目标与默认协调人

- 文件：`scripts/agentops_role_routes.py`、`scripts/agentops_bd.sh`、
  `bin/ao.js`、对应角色路由测试。
- 内容：增加 `--to <role>`，省略时使用 `coordinator`。保留 `--from` 仅用于
  已有任务的 sender 语义，禁止通过 sender 推断云端助理的接收角色。
- 测试：qa/pm/ceo/coordinator 路由、多次声明覆盖、未绑定角色、旧 route 不可读、
  private 任务、目标角色不存在时的 `undelivered`。
- 预期：任务评论写入和实际 adapter 状态始终分离，结果不伪造成功。

### C3：Codex coordinator adapter

- 文件：`scripts/agentops_notify.py`、Codex adapter 辅助模块、adapter 测试。
- 内容：支持 coordinator route 的本机 Codex adapter。优先复用 `codex app-server`
  或现有 CLI 能力，连接限定在本机或 SSH 隧道。记录 adapter 接受、排队、失败和
  目标会话回执，不公开监听地址。
- 测试：假 adapter 全状态矩阵，真实本机 smoke test，重复发送去重，超时后的
  pending 状态恢复。
- 预期：只有 adapter 接受任务或目标会话提供回执时才报告对应成功状态。

### C4：云端助理 read + notify scope

- 文件：现有 web/API 入口、token scope 定义、API 测试、云端接入文档。
- 内容：提供 brief、最近 N 条评论、状态、未决项和通知接口。云端助理不能
  claim、bind、close、release、修改角色目录或改变项目 metadata。
- 测试：read-only token、read+notify token、无 scope、任务不存在、评论脱敏、
  分页和 cursor 去重。
- 预期：云端助理可以汇总和唤醒，但不能替协调人做业务决策。

### C5：协调人通知团队角色

- 文件：通知编排入口和测试 fixtures。优先复用现有脚本，不新增常驻服务。
- 内容：协调人按角色目录向 QA、PM、Agy、Claude 发送任务号和最小上下文。每个
  角色单独记录投递状态，任何一个角色失败不能抹掉其他角色的证据。
- 测试：四角色顺序通知、并行通知的状态隔离、单角色失败、重复通知、角色重新声明。
- 预期：协调人能看到每个角色的真实状态和待回填项。

### C6：云端助理检查回填并升级

- 文件：brief/summary 读取脚本、云端 API 文档、闭环测试。
- 内容：以任务评论游标或最后发送时间去重，读取新增回填，生成脱敏摘要。仅在
  阻塞、验收失败、需要产品判断或超时规则命中时通知 coordinator。
- 测试：无新增消息、重复运行、成功回填、阻塞回填、adapter 失败、摘要不含
  Token/raw session/完整历史。
- 预期：普通成功回填不打扰协调人，确需判断时能可靠唤醒当前 coordinator route。

### C7：跨机器验收与文档

- 文件：`scripts/tests/`、部署/连接说明、发布检查清单。
- 内容：在 Mac mini authority、MacBook Air client 上验证稳定 SSH alias、
  本机 Codex route 和 Agy/Claude 适配器边界。只记录脱敏证据，不提交个人配置。
- 测试：离线假 adapter 全套测试、`bash scripts/tests/run_all.sh`、
  `python3 -m compileall -q scripts`、`sh -n scripts/agentops_bd.sh`、
  `git diff --check`，再做一次人工目标会话回执核对。
- 预期：报告明确区分已验证的 comment、route、adapter、session receipt 和
  尚未验证的客户端能力。

## 变更汇总预估

| 类别 | 预估 |
| --- | ---: |
| 新增实现文件 | 0–2，优先复用现有 adapter/API |
| 修改实现文件 | 5–9，C1/C2/C3/C4 确认后定数 |
| 新增测试文件 | 1–3 组，覆盖协议、权限、真实状态矩阵 |
| 删除文件 | 0 |
| Beads 数据库迁移 | 0 |
| 生产配置变更 | 0 |

每个 Task 独立验证和提交。若现有能力已满足验收，只补文档和测试，不再增加新
服务或新状态存储。开始 C2 前先由协调人确认本计划，C3/C7 的真实跨机会话测试
仍需人工确认目标客户端确实收到消息。
