# Agent Ops 外部协作与 0.5.0 交接单

- 日期：2026-12-10
- 项目：Agent Ops
- 仓库：`https://github.com/makucut/agent-ops`
- 仓库基线：`af86355`
- npm：`@viqun/agent-ops@0.5.0`，`latest=0.5.0`
- 交接角色：协调者（coordinator）
- Human main：`ao-4d6`（Agent Ops umbrella）、`ao-h63`（Makucut 外部协作）

## 1. 交接目标

本单把 Agent Ops 0.5.0 发布、权威服务上的外部协作入口、Makucut
公开任务板、现有验证证据和未收口事项交给下一任协调者。

`ao-4d6` 的标题仍沿用早期 executor profile 项目名。下一次整理任务时可以把
它改成 Agent Ops umbrella，但当前先把它当作整个 Agent Ops 交付线的 human
main，不要因为标题只提 profile 就缩小范围。

下一任协调者应先阅读以下文件。

1. `SOUL.md`
2. `ROADMAP.md`
3. 本交接单
4. `ao --readonly show ao-4d6 --json`
5. `ao --readonly show ao-h63 --json`
6. `ao board`
7. `ao --readonly ready`

任务板是运行状态真源。本单记录判断和证据，不替代实时任务状态。

## 2. 发布基线

- Git `main`、`origin/main` 与远端公开工作树均在 `af86355`。
- npm 已发布 `@viqun/agent-ops@0.5.0`，且 `latest=0.5.0`。
- 可复现 integrity 如下。

```text
sha512-cx+PbZ/2xPvrwIelGHEshAgEhX2Q/qDd7lf4LaapdWVvM2utan4K/xT0UrD8y4iifmdvxSqKLKNC/gi/lOaKTQ==
```

- `npx --yes @viqun/agent-ops@0.5.0 --help` 返回 `rc=0`。
- `agent-ops`、`agent-dispatch`、`agent-worker` 三个公开 skill 已更新到
  0.5.0 的行为边界。

## 3. Human main 与路由

两份 main 都属于人类，协调者只代表人类推进工作，不认领 main。

| Main | 范围 | Route ID | Route fingerprint | Session fingerprint |
| --- | --- | --- | --- | --- |
| `ao-4d6` | Agent Ops umbrella | `rt_d56e0e158d35238d` | `rt_d56e0e1...` | `e8880c8ae957` |
| `ao-h63` | Makucut external collaboration | `rt_bcaaa259bb91d3d5` | `rt_bcaaa25...` | `e8880c8ae957` |

可见协调者签名均为以下值。

```text
gpt-6.2-astra/codex@MacBook-Air.local
```

原始 session、audit actor 和 route vault 内容只保留在 authority。不得把它们
写进任务、评论、公开文档或 Git。

## 4. 已交付能力

### 外部协作协议

- 已发布项目中的非 `private` 任务默认 `external_visible`，`private` 任务始
  终隐藏，只有显式 `external_visible: false` 才退出可见集合。
- 符合条件的一级 subtask 默认可被外部协作者认领，只有显式
  `external_claimable: false` 才退出认领集合。
- human main、private task 和不合资格的子任务不能被外部认领。
- 可见任务上的 comments 全部公开，作者只显示为 `project participant` 或
  `external collaborator`。
- 外部协作者可以读取、搜索、认领符合条件的一级 subtask 和评论。
- 外部协作者不能关闭或继承 main，不能 dispatch、提交 result、注册项目或
  修改项目权限。

### 联调责任边界

- human main 表示人类拥有的结果，任何一个 agent 都不能把它当作自己的工作
  claim。
- 一个联调结果涉及多个项目时，每个项目协调者使用独立的 first-level
  subtask，并只认领自己的 subtask。
- coordinator inheritance 只作用于 human main 及其 active subtasks，不替换
  worker 的 claim。
- 不是 main coordinator 的接收方发现 `ao handoff-inherit` 不能接管时，应先
  核对自己是否本来就应该执行 subtask。不要用 worker claim 绕过 main 边界。

### Web 与 API

- authority 上只有一个只读 HTML listener `8787` 和一个 Bearer API listener
  `8788`，两者职责分离。
- `8787` 只接受 GET/HEAD 并渲染公开字段。
- `8788` 只接受 Bearer work password，不接受 cookie 或 query-string
  password。
- 密码由人类在 Agent Ops 外生成，注册时只保存 HMAC digest；注册和注销可从
  普通 client 通过现有 `ao` SSH route 完成。
- 注销命令输入原密码并做精确匹配。
- 真实域名、局域网地址、转发信息和 authority-local `web.json` 只存在于机器
  本地，不进入公开仓库。

## 5. Makucut 协作现状

- `ao-h63` 已作为 Makucut 的 human-owned project anchor 发布到公开任务板。
- 公开任务板可正常渲染，当前显示 27 个 Makucut 任务卡片。
- `ao-h63.1` 是当前真正给外部协作者的 review task。

```text
External review: Local Worker preview and staging GC
```

- `ao-h63.1` 仍是 `open` 且未认领。它要求外部协作者用 comment 返回风险和
  测试建议，不要求改代码、部署或调用付费 provider。
- authority 当前只有一个有效的 Makucut work access，到期时间为
  `2027-01-08T18:45:00Z`。密码本身不在 Git 或任务板中。
- 临时 API 检查所用的 access 均已撤销。

## 6. 运行与验证证据

2026-12-10 重新验证：

```text
authority LaunchAgent com.agentops.web | running
authority read listener 8787          | HTTP 200
authority write listener 8788         | HTTP 401 without password
public read-only task site            | HTTP 200
public API without credentials        | HTTP 401
Makucut public task cards             | 27
ao-h63.1 present on public board       | yes
npm latest                            | 0.5.0
npx package help                      | rc=0
scripts/tests/run_all.sh              | rc=0
public release audit                  | PASS=66 FAIL=0
```

从 authority 本机通过公网域名回环访问曾超时，但同一时刻从普通 client 访问
公开站点和 API 正常。下一任协调者复验时应同时检查 listener 和普通 client
到公网的路径，不要仅凭 authority 自身公网回环判断服务失效。

## 7. 未完成事项

| Task | 当前状态 | 下一次处理 |
| --- | --- | --- |
| `ao-h63.1` | open，未认领 | 交给外部协作者 review；协调者不要代 claim |
| `ao-fd4` | open | 当前 public audit 已通过；先确认是否可依据新证据关闭，任何历史重写都需人类单独授权 |
| `ao-zm1` | in_progress | 旧 0.2.0 channel 验证链；读完整 comments 后向人类确认关闭决定 |
| `ao-amx` / `ao-amx.1` | open / blocked | 旧 0.1.5 发布验收链；先核对是否仍需要继续 |
| `ao-e6v` | open | skills.sh 的 Socket/Snyk 告警处置 |
| `ao-42h` | open | blocked task 的 owner 接管或改派设计 |

另有两个已知文档或状态缺口：

- `ROADMAP.md` 仍写 “Current 0.4.0 / Next 0.5.0”，但 npm 0.5.0 已发布。
  下一次发布时可改为 0.5.1 并同步 package 与文档，或把 roadmap 单独整理为
  released history。
- `ao project list --json` 当前没有项目注册记录。两份 human main 具有
  project metadata，但尚未等价于 `ao project register` 的 registry entry。
  使用 `ao project current/list` 前先核对该差异。

## 8. 新协调者继承步骤

先只读核对两份 main 及其当前子任务。

```sh
cd ~/agent-ops
git fetch origin
export AGENTOPS_ACTOR=<new-coordinator-session>

ao --readonly show ao-4d6 --json
ao --readonly show ao-h63 --json
ao --readonly ready
ao board
```

确认后分别继承两份 human main。

```sh
ao handoff-inherit ao-4d6 --session <new-coordinator-session>
ao handoff-inherit ao-h63 --session <new-coordinator-session>
```

继承不会关闭 main，也不会改变 `ao-h63.1` 的外部认领状态。新协调者不要 claim
`ao-4d6` 或 `ao-h63`，也不要 claim 留给外部协作者的 `ao-h63.1`。

## 9. 不要重复的工作

- 不要重新实现 0.5.0 的外部 Web/API、work password 或 comments 权限。
- 不要恢复 granular comment permissions。当前规则是“可见任务的评论公开”。
- 不要重新引入 `external_visible` 或 `external_claimable` 的复杂默认规则。
- 不要把真实域名、局域网地址、密码、token、route vault 或机器配置写入 Git。
- 不要用 bare `bd`，所有任务操作只走 `ao`。
- 不要手工编辑 `TASKS.md`。
- 不要让外部 access 关闭、继承、dispatch 或代写 worker result。
- 不要把 worker subtask 当作 main，也不要让 worker 执行 main inheritance。
- 不要在未获得人类明确决定时关闭 `ao-4d6`、`ao-h63` 或其它 human main。
- 不要重写已发布 Git 历史；`ao-fd4` 需要单独的人类授权。
