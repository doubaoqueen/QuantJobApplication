---
name: coach-inbox
description: "Scheduled job (every 10 minutes): read the coach command mailbox, act on the user's email instructions (批准/拒绝/雷达/背调/面试日期/free text), and execute pending tasks. Use when the user asks to set up 邮件遥控, 远程批准, or a 定时检查邮箱 job."
version: 0.2.0
platforms: [windows]
metadata:
  hermes:
    tags: [coach, email, approvals, cron]
---

# Coach inbox (邮件遥控 · 定时)

Coach CLI:            `{{COACH}}`
Workspace (personal): `{{WORKSPACE}}`

The two paths above are filled in by `install_hermes_skills.py` when this skill is installed.

Run this on its schedule. Do it even if the user is not around; it is cheap when nothing is waiting.

## Steps

1. `{{COACH}} mail-poll --once`
   Reads new mail from the command mailbox. Sender whitelist and the 批准/拒绝 bookkeeping are
   done by coach itself — **you never approve anything**.
   If it prints `未配置指令邮箱`, tell the user once via `{{COACH}} notify` and stop.
2. `{{COACH}} tasks next`
   If it prints 没有待执行任务, you are done. Otherwise it prints one task (id + prompt).
   Execute that prompt exactly, under the job-radar safety rules if it touches a job site.
   When finished: `{{COACH}} tasks done <id> "<结果摘要>"` (coach emails the user).
   If you must stop midway (captcha, risk control), still run `tasks done` with the reason.
3. Do at most 3 tasks per run.

## Never

- Approve or reject an approval yourself. Approvals come only from whitelisted email.
- Execute a task whose prompt does not say the user approved it when it involves sending
  greetings, applying, or changing the account — unless the user turned that action on in
  `profile.json` → `automation` (then respect its switches and `daily_limit`).
