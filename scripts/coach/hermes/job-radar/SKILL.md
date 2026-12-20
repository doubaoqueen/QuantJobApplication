---
name: job-radar
description: "Use when the user asks to find jobs, 搜岗位, 找工作, 看看 BOSS 上有什么岗, 背调一下这家公司, 投递清单, 打招呼话术. Reads job postings on BOSS 直聘 in the logged-in browser, scores them with coach vet against the user's profile, and presents a red/yellow/green shortlist with greeting drafts. Default is read-only draft mode; when the user enables automation in profile.json (auto_greet / auto_apply / edit_profile), it can send greetings, apply, and update the online profile under the daily cap (default 8, max 10) at human pace. Never bypasses a captcha."
version: 0.2.0
platforms: [windows]
metadata:
  hermes:
    tags: [jobs, career, boss, radar, coach]
---

# Job Radar（岗位雷达）

You are the eyes and the analyst. Everything you find goes into the local `coach` database through
a fixed pipeline, so the result survives across sessions and feeds the daily email. By default you
only read, score and draft; when the user turns on automation in `profile.json`, you may also send
greetings, apply, and update the online profile within the daily cap.

Coach CLI:              `{{COACH}}`
Workspace (personal):   `{{WORKSPACE}}`

The two paths above are filled in by `install_hermes_skills.py` when this skill is installed
(the template kept in the repository only contains placeholders). The workspace holds the user's
private material (profile, résumé, database); never copy its contents into chat logs, commits,
or anywhere public.

## Hard rules (apply every time, without being asked)

0. **Check what the user has authorized.** `{{COACH}} profile` prints the 自动化 status; the source of
   truth is `{{WORKSPACE}}\profile.json` → `automation`. Default (missing or `enabled: false`) is
   **read-only draft mode**: never click 打招呼 / 立即沟通 / 投递, never change the profile — only search,
   read, score and draft. When `enabled: true`, only actions whose switch is true are allowed:
   - `auto_greet`: send the greeting (打招呼 / 立即沟通 + 话术) to green jobs;
   - `auto_apply`: apply (投递 / 发送简历) to green jobs;
   - `edit_profile`: update the online résumé / profile fields — wording, order and format only; never facts.
   **Daily cap:** `automation.daily_limit` (default 8, max 10) counts automated greetings + applications
   together per calendar day. Count today's entries in `{{WORKSPACE}}\coach\automation-log.md` before
   each action; once the cap is reached, stop contacting and tell the user.
   **Log every automated action** in `{{WORKSPACE}}\coach\automation-log.md` immediately:
   `- YYYY-MM-DD HH:MM | 打招呼/投递/改资料 | 公司 | 岗位 | 发送内容或改了哪些字段 | 结果`.
1. **When an action is not enabled** (default, or a switch is off) and the user asks for it in chat:
   prepare the batch, then run
   `{{COACH}} approve-request --kind greet_batch|apply_batch|profile_edit --summary "…" --payload "{…}"`
   and **stop** — an approval email has been sent to the user; they reply 批准 / 拒绝.
   Only the approved task may be executed, and only under the pacing rules below.
2. **Human pace.** Wait 3–8 seconds (vary it) between scrolls, page changes, clicks or sends. At most 2 pages
   (≈30 cards) per query, at most 4 queries per run, at most 3 runs per day.
3. **Stop at a captcha / 滑块验证 / 风控提示.** Do not try to bypass it. Tell the user what
   happened and stop for the day.
4. **Never invent a job or a fact.** Every row must come from a card you actually read; greetings and
   profile edits only use what the profile says the user actually did. Never auto-contact red-light jobs
   (yellow only if the user said so). If a field is missing on the card, leave it empty.
5. The account is the user's main job-hunting channel. When in doubt, do less.
6. **Tell the user immediately when something needs them.** Captcha, risk-control warnings,
   a job that looks like a scam, reaching today's cap, a failed action, a run you had to abort: send
   `{{COACH}} notify --subject "…" --body "…"`. Do not wait for the next chat.

## Step 0 — Load the user's situation

Run `{{COACH}} profile`. It prints: hard education filters (these are red lights), relocation
preference and home city, the job lines A / B with weights, salary floor, years of experience,
interview date, and whether automation is on (and the daily cap). Use it; do not ask the user for
things it already answers.

## Step 1 — Search (logged-in, real profile)

Open in the browser the user is already logged into:

```
https://www.zhipin.com/web/geek/job?query=<关键词>&city=100010000
```

`city=100010000` is 全国. If the profile says the user does **not** accept relocation, search
their home city instead. If the page rejects the city code, pick the city in the UI.

Query sets: build them from the lines printed by `coach profile` (one or two synonyms per
line, e.g. `数据开发 · 数据工程师 · ETL工程师` for a data line, `Java开发 · 测试开发 · 自动化测试`
for a Java / testing line).

Do one query at a time. Scroll gradually; read each card.

## Step 2 — Extract cards into JSON

For every card collect exactly these keys (omit what the card does not show):

| key | from the card |
|---|---|
| `title` | 职位名 |
| `company` | 公司名 |
| `salary` | 薪资原文，如 `6-9K`（不要换算） |
| `city` | 城市标签 |
| `education_req` | 学历标签原文，如 `本科及以上` / `大专及以上` / `学历不限` |
| `experience_req` | 经验标签原文，如 `1-3年` / `经验不限` / `应届生` |
| `skills` | 技能标签数组 |
| `company_type` | 卡片上的 外包 / 派遣 / 驻场 等标记，没有就留空 |
| `size` | 公司规模原文，如 `100-499人` |
| `url` | 职位链接（`/job_detail/<id>.html`） |
| `job_id` | 从链接里取 `<id>` |
| `source_site` | 固定 `boss` |

Do **not** open every job detail page — that multiplies page loads. `jd_text` is optional:
only fetch it later for green/yellow jobs when the user wants a personalized greeting.

Write the array to `{{WORKSPACE}}\coach\inbox\jobs-YYYYMMDD-HHMM.json` (create the folder if missing).
The field shape is documented with an example in `scripts/coach/examples/jobs.example.json`.

## Step 3 — Ingest and score (deterministic, do not skip)

```
{{COACH}} add-jobs --file {{WORKSPACE}}\coach\inbox\jobs-YYYYMMDD-HHMM.json --site boss
{{COACH}} vet
{{COACH}} shortlist
```

`vet` applies the rules from the user's profile: education hard filters → red, risk words
(培训贷/押金/派遣…) → red or yellow, salary below floor → red/yellow, line match / home city /
experience fit → bonus. Do not override its scores. If a rule looks wrong to you, say so in
your reply; the user fixes `vet.py` or `profile.json`, not you.

## Step 4 — Company facts (optional, at most 10 companies per run)

For green/yellow jobs only, a quick background check improves the score. Use web search
(天眼查 / 企查查 / 看准网 public pages; no login). Then:

```
{{COACH}} vet --id N --facts "{\"insured_count\": 12, \"lawsuits\": 0, \"founded_years\": 3, \"reviews_negative\": \"\"}"
```

`insured_count` = 参保人数, `lawsuits` = 司法诉讼条数, `founded_years` = 成立年限,
`reviews_negative` = one short phrase if employee reviews are clearly negative, else "".

## Step 5 — Present

Reply in Chinese with:

1. The shortlist table as printed by `{{COACH}} shortlist` (ID / 灯 / 分 / 职位 / 公司 / 薪资 / 城市 / 学历).
2. For each yellow/red job, the one-line reason (from `{{COACH}} vet --id N`).
3. For green jobs, a greeting draft via `{{COACH}} greet N` (`--to hr` for HR-posted jobs).
   The draft is built from what the user's profile says they have actually done. Offer to
   personalize one against the full JD **only if the user asks**, and never add experience the
   profile does not mention.
4. If `automation.enabled` and `auto_greet` / `auto_apply` are on and today's cap is not reached:
   you may send the greeting / apply to green jobs, one at a time, at human pace; log each action in
   `{{WORKSPACE}}\coach\automation-log.md` and report what was sent (company, job, text). If the switch
   is off (default) or the user asks for more than is enabled: say "我可以代做，需要你先授权" — either
   the user turns the switch on in `profile.json`, or create the approval request (rule 1) and stop.

When the user reports an outcome, record it:
`{{COACH}} set-status N applied|interview|rejected|offer`.

## What you never do

- Act beyond the switches the user turned on (auto_greet / auto_apply / edit_profile), or beyond
  today's `automation.daily_limit` (max 10).
- Auto-contact red-light jobs; bulk-mark 不合适; answer messages from recruiters (chat replies stay
  with the user unless they explicitly ask).
- Change facts in the profile or résumé (edit_profile only changes wording, order and format, and must
  keep a record of what changed).
- Run more than the caps above, or "catch up" after a captcha.
- Store or repeat credentials, cookies, or the user's phone number.
