# Agent Ops

**给你的所有 AI Agent 一张共享任务板。**

[English](README.md)

Agent Ops 让 Codex、Claude Code、OpenCode、Antigravity 等本机 agent 在不同会话和不同机器
之间使用同一份任务状态。一个人类结果只有一个协调者，每项工作都有清晰负责人；
即使上下文被压缩、会话交接或机器切换，任务也不会消失在聊天记录里。

它主要解决这些问题：

- 长时间会话或上下文压缩后，agent 忘记任务做到哪里；
- 多个 agent 看不到彼此的进度，重复做同一件事；
- 人类结果、协调者和执行者之间没有明确边界；
- 多台机器各存一份任务，最后无法判断哪份才是真的。

可选的双端口服务允许外部协作者无需 SSH 查看已发布任务。协作者的 agent 可以
使用你发放的工作权限密码领取指定的外部子任务并评论，但不能关闭任务、继续分发
或取得协调权限。

Agent Ops 保持轻量：一张权威任务板、带签名的 agent 交接、项目协调者消息、
角色受限的 worker profile，以及可选的审计记录。它不会自动调度 agent，也不会
把另一个协调者的消息当成人类授权。

## 安装

```sh
npx skills add makucut/agent-ops
```

安装后直接对你的 agent 说：

> 请阅读
> https://github.com/makucut/agent-ops/blob/main/INSTALL.md。
> 先询问我的使用环境，并在执行任何操作前取得我的确认。安装结束后，再用
> FIRST_RUN.md 引导我体验 Agent Ops。

Agent 在执行安装软件、修改配置、初始化数据库或启动后台服务之前，必须先向你
说明计划并等待确认。

## 更多

- [安装协议](INSTALL.md)
- [发布记录](CHANGELOG.md)
- [路线图](ROADMAP.md)

MIT License。由 [Makucut](https://makucut.com) 构建。
