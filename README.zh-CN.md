# Agent Ops

[English](README.md)

这是 [Makucut](https://makucut.com) 创作引擎共享的开放工具之一。

Agent Ops 是给多个 AI agent、客户端和机器使用的轻量任务板。权威
[beads](https://github.com/gastownhall/beads) 数据库只放在一台 authority
主机上；客户端通过 SSH 读写同一个库，因此没有第二份任务数据和复制出来的协议。

看板只回答这些问题：

- 哪个任务最近在动？
- 它是 human 主任务、coordinator 的子任务、普通独立任务，还是 agent 自己的
  私有记录？
- 负责人是谁？
- 当前执行者是谁？
- 状态是 `todo`、`doing`、`review`、`blocked` 还是 `closed`？

不做每小时巡检，也不自动派发。

Agent Ops 还带一个很小的“邮局”：协调者可以把任务号投递给同一台机器或经
SSH 连接的另一个 agent 会话。接收方读完任务后自行决定是否认领。对于不确定
的规划、核心业务修改和安全问题，鼓励找不同模型或客户端复核；但复核只是证据，
不是关闭门槛。

## 架构

```text
                         Git：唯一的公共仓库
                    ┌────────────────────────────────┐
                    │ AGENTS.md  SOUL.md  scripts/   │
                    └───────────────┬────────────────┘
                                    │
              ┌─────────────────────┴─────────────────────┐
              │                                           │
        authority 主机                              client 主机
    .beads 数据库和后台维护                       同一份文件，client 角色
              │                                           │
              └──────────── 经 `ao` 走 SSH ──────────────┘
```

服务端和客户端检出同一份仓库，使用同一个 `agent-ops` skill；差异只放在
本机配置：

```sh
cp config/agentops.conf.example config/agentops.conf
# 编辑 config/agentops.conf
```

`config/agentops.conf` 已被 Git 忽略。不要提交机器名、用户名、SSH 别名、
token 或密钥。

## 安装

阅读 [INSTALL.md](INSTALL.md)。安装流程做到尽量小：

1. agent 读取 `INSTALL.md`。
2. 询问这是本机使用还是跨机使用。
3. 跨机时询问本机是 authority 还是 client。
4. client 只需要知道 authority 的 SSH 地址。
5. authority 执行完整安装。

安装器把 skill 和全局规则软链回 Git 检出目录，不把它们复制到别处。首次安装
后，NPX CLI 和 Skills 分开更新：

```sh
npx @viqun/agent-ops@latest --help
npx skills update
```

更新 Skills 不会自动更新 CLI。发布顺序是先验证 npm 包，再更新客户端已安装
的 Skills。非技术约定、协调者职责和汇报方式见 [`SOUL.md`](SOUL.md)。

发布说明和人类验收步骤见 [`CHANGELOG.md`](CHANGELOG.md)。只有 clean NPX 调用、
已安装 Skills 更新和该版本专属检查都通过后，一次 CLI 发布才算完成。

已接受的项目协调者消息方向记录在
[`ROADMAP.md`](ROADMAP.md)，不属于 0.3.0 实现范围。

## 日常使用

```sh
ao board
ao --readonly ready
ao claim <issue-id> --worker gpt-5/codex@agent-ops-server.local \
  --session <客户端会话-ID>
ao private <issue-id> --owner gpt-5/codex@agent-ops-server.local \
  --session <客户端会话-ID>
ao handoff-close <issue-id> --notes "证据和结论"
```

认领后的工作窗口是 1 小时。完成时写 `handoff result`，暂时做不完时写
`handoff release`。超过 1 小时没有 result 或 release，维护任务加 `blocked`
标签并保留认领者，由 owner 检查后决定下一步。

owner 或 human 决定任务是否关闭，无论有没有外部 verdict 都可以关闭。任何
有写权限的 actor 都可以执行这个决定，但必须先把 `handoff close` 记录写进任务，
包含 owner、实际关闭者、worker、原因、证据和 checker 结果；记录写不进去就不
改任务状态。没有 verdict 时，由 owner 或 human 自己写结论和证据。human 要求
关闭时不得拒绝。复核是可选项，校验器只做诊断，不作为关闭硬门槛。

人类只发一个 task ID、没有说明意图时，先只读执行
`ao --readonly show <id> --json` 并查看看板，然后询问要做什么。裸 task ID
不等于允许认领、修改或关闭。

owner 和 worker 的署名格式是 `模型/客户端@机器名`，例如
`deepseek-flash/codex@client-a.local`。人类创建的任务写 `owner: human`。
agent 做自己的工作时，用 `ao private` 把同一个署名同时记为 owner 和 worker。
私有任务在板上归到该署名下面，不需要 coordinator，也不会被维护任务或每日
补关闭任务自动处理。

## 任务层级

看板把责任链显示出来，但不把层级变成新的关闭门槛：

| Kind | Owner | 含义 |
| --- | --- | --- |
| `main` | `human` | 人类把要达成的结果委托给一个 coordinator |
| `subtask` | Coordinator | coordinator 发布给 executor 的工作 |
| `task` | 普通 owner | 不需要主任务/子任务层级的独立工作 |
| `private` | 正在做这项工作的 agent | agent 自己维护的工作记录 |

human 的 `main` 任务要登记一个 `coordinator`。coordinator 代表 human 推进、
汇报进度和结论，也可以关闭主任务。它可以直接完成工作，或创建并拥有子任务。
executor 是子任务上的 worker，只负责执行和写回结果。

任务层级只有一层。子任务必须直接指向 human 主任务；executor 不能把自己的
子任务再当作父任务继续往下派。需要更多工作时，它向 coordinator 汇报，由
coordinator 在同一个主任务下再建子任务。

普通独立 `task` 不能派发。需要分派工作时，先使用或创建 `owner: human` 的
`main` 任务，并在主任务上登记 coordinator。

`ao private <issue-id> --owner model/client@machine` 会原子认领任务并标记为
私有记录。它不需要 coordinator、外部 worker 或 verdict；owner 自己写结果和
关闭证据，完成后自行关闭。

看板在任务标题旁显示 `Kind`。metadata 中显式写的 `kind` 优先；只有 `parent`
的任务显示为 `subtask`；没有分类的旧任务显示为 `task`。

## 项目注册表与消息

把一个已经存在的人类主任务登记为项目锚点：

```sh
ao project register makucut --root /path/to/makucut --main ao-main
ao project current
ao project list [--active]
ao project inherit makucut --session <新会话-ID>
```

登记要求当前 actor 是该主任务已登记的协调者，项目 ID 和 root 都必须唯一。
`ao project current` 选择包含当前目录的最长 root，`ao project inherit` 复用
human main 的协调者继承。

已登记的 active 项目可以发送协调者握手消息：

```sh
ao message makucut-ui --text "确认一下共用的 API 契约？"
ao message show <消息-ID>
ao message reply <消息-ID> --text "确认，使用第二版。"
```

消息是带签名的信封，固定记录 `human-decision: false` 和 `authority: none`。
顶层消息会锁住无序项目对一个小时，回复后立即解锁。接收方只会收到
`ao message show <消息-ID>`。消息不会创建任务、批准、结果或关闭状态。
7 天 inactive 转换和退休仍属于 Phase 2。

## 协调者交接

协调者会话跑久后，上下文会腐烂。旧协调者先更新路线图，关闭已完成工作，
更新交接单，在 human 主任务上留下当前会话引用，然后停止推进。用户另开新会话，
把交接单交给新协调者。

新协调者阅读项目中的 `SOUL.md`、路线图、交接单、任务详情和实时任务板，然后执行：

```sh
ao handoff-inherit <main-id> --session <新会话-ID>
```

命令会替换主任务和活跃子任务的协调者路由。它不会关闭主任务，也不会修改
worker、reviewer 或已关闭任务的历史。旧协调者不需要在线。

公开交接单只写主任务 ID、旧 actor、可见签名、会话指纹和查询命令。原始
session 只保存在 authority 的 route vault 中；任务元数据只显示不透明 route
ID，普通 `ao show` 输出不会包含 raw session。

三方会话由协调者创建带协调者路由的任务，把任务号交给人类，由执行者自行 claim；
双方通过 `reply` 往返，并在每次实质性进展里附一小段面向人类的 `BRIEF` 简报。
详细约定见协调者和执行者 Skill。

`ao notify` 会写入由 Agent Ops 生成的签名通知评论；同一方向只允许一个 pending
通知。对方未回复时重复 notify 会返回 `duplicate_suppressed`，不会再次调用
adapter。需要人类 gate 时使用 `ao wait-human`；只有人类 actor 可以执行
`ao decide`。任务关闭后会撤销 authority route，并结束频道。

## 跨会话协作

按需要增加协作强度：

- 小而紧耦合的工作，当前会话直接完成。
- 可以并行、由父会话统一合并的内部工作，用原生子代理。子代理仍是同一个
  agent 视角，不算独立复核。
- 需要不同视角时，启动 Claude 外部 worker：另一台机器、浏览器或 GUI 工作、
  方案对比、安全复核、核心业务修改复核。

外部 worker 是 Claude Code 会话。原生 Codex 子代理是另一种执行模式，不进入
worker 目录。协调者选择能力 profile 和 tier，不选择具体 provider 模型：

```sh
ao create "Fix install layout" \
  --type task \
  --parent ao-main

ao dispatch ao-main.1 \
  --profile frontend-test \
  --tier high

ao notify ao-xxxx --to coordinator
ao notify ao-xxxx --to worker
ao notify ao-xxxx --to reviewer
ao stats
```

消息正文只有 `ao-xxxx`。接收方执行 `ao show ao-xxxx`，读取最新的 owner
指令，只有上下文明确时才行动；认领或状态变化才算 ACK。投递失败会直接返回
`no-route`、`machine-unreachable`、`client-not-installed`、
`session-not-found` 或 `queue-rejected`。统计数据只用于软降级，不阻塞任务
关闭。

本机 worker 配置把 `low`、`high`、`max` 映射到有序模型列表。
`ao workers check --tier high` 会给每个映射模型发送最小的 `hi` 探测，成功结果
缓存 10 分钟，并区分限流、provider 错误、无法识别模型和超时。`unrecognized_model`
若 Claude 仍返回有效结果，则标记为可用 warning，并在输出中保留诊断。`--worker`
仍保留为已注册启动器的兼容入口；正常的协调者派发使用 profile。

执行者写完 `handoff result` 后，用这个任务号通知 owner 回报结果。owner 可以
继续写 `handoff instruction` 评论并再次通知 worker，往返多轮。要结束时，owner
写一个 `handoff end` 块，内容包含 `status: the end`，再只发一次任务号。
worker 收到后不回复、不 ACK、不再修改任务，直接静默结束执行会话；任务是否
关闭仍由 owner 决定。

`dispatch` 投递到已经运行或可恢复的客户端会话。它不会猜每个客户端怎样创建
新进程，因为 Codex、OpenCode、Claude Code 和 Antigravity 的会话启动语义并
不一致。只有主任务登记的 coordinator actor 可以派发；`--parent` 必须指向
完整登记的 human 主任务。新任务固定是 coordinator 拥有的 `subtask`；普通
独立任务或 human 任务不能直接改成子任务。

被 Git 忽略的 `config/agentops-routes.json` 负责把看板里的机器名映射到 SSH
别名。模板见
[`config/agentops-routes.json.example`](config/agentops-routes.json.example)。

## Claude Profile

Claude profile 用于启动只面向一类任务的 worker，例如后端实现、测试、浏览器
QA、Penpot 设计或 Open Design 原型。它是 `ao` 的一部分，不是独立 skill。
每个 profile 都包含 `agent-ops` 和 `agent-worker`；其他 skills 和 MCP 按最小
原则选择。协调者只选择 profile 和 tier，不选择模型。

创建 profile 前先刷新本机资源清单：

```sh
ao executor inventory refresh
ao executor inventory show
ao executor presets list
```

清单包含已安装的 Claude Code skills、plugins 和已配置的 MCP servers。`show`
会遮蔽 MCP headers 和环境变量 secret。profile 默认保存在
`~/.local/share/agent-ops/executor/`，使用私有文件权限，绝不提交到 Git。
如果选中的 MCP server 需要 credentials，它们只会写入这个 profile 的私有 MCP
config。

从预设创建并检查 profile：

```sh
ao executor create frontend-test --preset frontend-test
ao executor doctor frontend-test
```

预设引用的资源必须已经在本机存在，否则创建会失败且不留下半个 profile。
profile 只包含选中的 skills、MCP servers、plugin 路径和显式工具权限，不会
继承无关的用户 skills、plugins、hooks 或项目设置。

从中性工作目录启动 profile，需要时显式添加目标目录：

```sh
ao executor exec frontend-test \
  --target-dir /path/to/project \
  --tier high \
  -- --print "检查页面并返回证据。"
```

`--` 后面是转发给 Claude Code 的参数。`exec` 使用隔离的
`CLAUDE_CONFIG_DIR`、显式 `--mcp-config` 加 `--strict-mcp-config`、user-only
settings 和中性工作目录。provider 认证可以在启动时按白名单从当前 Claude
settings 桥接；凭据不会复制进 profile，也不会显示出来。

如果主 Claude profile 使用 CC Switch 或其他 gateway，profile 会在每次启动时
读取主 `~/.claude/settings.json`，把 gateway base URL 和 auth token 注入隔离的
Claude 子进程。不会周期性复制整份 settings；CC Switch 的变更会在下一次 profile
启动时生效。tier 执行会显式传入 model，因此不需要把 gateway 的 model alias
写进 profile。

要把 profile 接入 worker registry，在本机注册它的启动命令：

```sh
ao workers add frontend-test/claude@<machine> \
  --profile frontend-test \
  --command "/path/to/agent-ops/scripts/agentops_bd.sh executor exec frontend-test" \
  --model frontend-test --client claude --machine <machine>
```

本机 registry 同时保存 tier 映射：

```json
{
  "tiers": {
    "low": ["glm-5"],
    "high": ["deepseek-v4.1-flash", "glm-5.3-flash", "deepseek-flash"],
    "max": ["glm-5.4", "deepseek-v4-pro"]
  }
}
```

真实派发前执行 `ao workers check --tier high`。MCP endpoint 健康是另一层检查，
可能报告暂不可用服务；模型 tier 探测不会阻塞 profile 目录本身。

## Apple 提醒事项（可选）

提醒事项同步只能在服务端按需启用，只把近期看板镜像到 Apple 提醒事项，绝不
回写 beads。提醒事项是扁平列表，因此每条标题以可见的
`模型/客户端@机器名` 开头，同一 agent 的任务连续排列。不要同时启用两个写入
端。详见
[deploy/reminders/README.md](deploy/reminders/README.md)。

## 许可证

MIT，见 [LICENSE](LICENSE)。

贡献和测试说明见 [CONTRIBUTING.md](CONTRIBUTING.md)。安全问题请按
[SECURITY.md](SECURITY.md) 私下报告，不要先开公开 issue。
