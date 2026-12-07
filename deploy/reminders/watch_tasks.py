#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Watch the recent board and incrementally refresh Apple Reminders.

The watcher is started by ``AgentOpsReminders.app`` so macOS attributes the
Apple Events automation permission to a stable app identity. It refreshes
TASKS.md after a visible board change and delegates Reminders writes to
``sync_tasks_to_reminders.py``.
"""
import argparse
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
VIEW = os.path.join(ROOT, "scripts", "tasks_view.py")
SYNC = os.path.join(HERE, "sync_tasks_to_reminders.py")
LOG_PATH = os.path.expanduser("~/Library/Logs/agentops-tasks-sync.log")
LOG_MAX = 512 * 1024


def log(msg):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > LOG_MAX:
            os.replace(LOG_PATH, LOG_PATH + ".1")
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def fingerprint():
    """以提醒事项实际显示的近期字段为准，忽略 heartbeat 等内部变化。"""
    p = subprocess.run(
        ["/usr/bin/python3", SYNC, "--fingerprint"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if p.returncode != 0:
        raise RuntimeError("fingerprint rc=%d %s" % (p.returncode, (p.stderr or "")[:200]))
    return p.stdout.strip()


def render_view():
    p = subprocess.run(
        ["/usr/bin/python3", VIEW],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if p.returncode == 0:
        log("视图已重渲染: %s" % ((p.stdout or "").strip() or "ok"))
    else:
        log("视图渲染失败 rc=%d: %s" % (p.returncode, (p.stderr or p.stdout)[:300]))


def run_sync(dry_run=False):
    cmd = ["/usr/bin/python3", "-u", SYNC]
    if dry_run:
        cmd.append("--dry-run")
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    out = (p.stdout or "").strip()
    err = (p.stderr or "").strip()
    if p.returncode == 0:
        log("同步成功: %s" % (out.splitlines()[-1] if out else "ok"))
        return 0, ""
    log("同步失败 (exit %d): %s" % (p.returncode, (err or out)[:500]))
    return p.returncode, (err or out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", type=int, default=15, help="轮询间隔秒")
    ap.add_argument("--once", action="store_true", help="只检查一次就退出")
    ap.add_argument("--dry-run", action="store_true", help="只打印，不写提醒事项")
    args = ap.parse_args()

    if not os.path.isdir(os.path.join(ROOT, ".beads")):
        log("No .beads directory in %s; exiting" % ROOT)
        return 2

    log("监听启动 pid=%d source=recent-board interval=%ds" % (os.getpid(), args.interval))
    last = None
    while True:
        try:
            fp = fingerprint()
            if fp != last:
                log("检测到 bd 数据变化，开始同步")
                render_view()
                code, err = run_sync(args.dry_run)
                if code == 0:
                    last = fp
                    wait = args.interval
                elif "-1743" in err or "not authorized" in err.lower() or "not allowed" in err.lower():
                    log("权限被拒：确认 AgentOpsReminders 已在 系统设置→隐私与安全性→自动化 里允许控制“提醒事项”")
                    wait = 300
                else:
                    wait = 60
            else:
                wait = args.interval
        except FileNotFoundError:
            log("bd 暂时不可用（可能正在写入），稍后重试")
            wait = args.interval
        except Exception as e:  # noqa: BLE001
            log("异常: %r" % (e,))
            wait = 60

        if args.once:
            return 0
        time.sleep(wait)


if __name__ == "__main__":
    sys.exit(main())
