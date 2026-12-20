# coach · 求职副驾驶

零依赖：Python 标准库 + SQLite。Hermes skill 和训练网页都只通过 `coach.py` 读写数据，
数据库 `coach.db` 可以随时用任何 SQLite 工具打开检查。

## 定位

按你的个人情况（`profile.json`）：找到不卡硬性条件、值得去、方向对口的岗位，并把基础补到能过面试。

| 模块 | 做什么 | 状态 |
|---|---|---|
| P0 | 数据层：题库 + 掌握度 + 个人情况 | 可用 |
| P1a | 岗位雷达：agent 读招聘站 → `add-jobs` → `vet` 打分 → `shortlist` / `greet`；用户开启 automation 后可按每日上限自动打招呼 / 投递 | 可用（打分是纯规则，有离线测试） |
| P1b | 邮件推送：`mail-daily` 每日简报 | 可用（需自己配邮箱授权码） |
| P1c | 邮件遥控 + 审批闭环：`approve-request` → 你回邮件 → `mail-poll` → `tasks` → agent 执行 | 可用 |
| P2 | 摸底 + 训练网页（替代 drill，手机可用） | 待做 |
| P3 | 计划器：持续模式 / 冲刺模式 | 待做 |
| P4 | 题库工厂：模型抽题入库 + 项目追问生成 | 待做 |
| P5 | 模拟面试：模型当面试官，判卷写回掌握度 | 待做 |

## 工作区：个人数据放哪

`coach.db`、`profile.json`、`secrets.json`、`inbox/` 都是个人数据，不放在代码旁边，而是放在**工作区**：

- 默认：技能目录下的 `workspace/`（已被 `.gitignore` 排除，不会进 git）
- 换地方：`--workspace <目录>`（写在子命令前后都行），或环境变量 `JOBPREP_WORKSPACE`

```bash
python coach.py profile                        # 用默认工作区
python coach.py --workspace ../我的求职 stats  # 指定工作区
python coach.py stats --workspace ../我的求职  # 等价写法
```

第一次使用：把技能目录的 `assets/profile.example.json` 复制到工作区，改名为 `profile.json`，按自己的情况填写。

## 用法

```bash
cd scripts/coach

# 题库
python coach.py init                      # 建库（含老库自动补列）
python coach.py import-bank               # 通用题库 110 题 + 工作区 05_题库/ 里的个人题库
python coach.py import-vault [--path 目录]  # 导入 Obsidian 面试知识库
python coach.py stats                     # 总览
python coach.py show bank05:SQL-01        # 看一道题
python coach.py export-cards              # 导出给训练网页的 JSON

# 岗位雷达
python coach.py profile                   # 个人情况（agent 读这个）
python coach.py add-jobs --file 岗位.json --site boss
python coach.py vet                       # 全部背调打分；--id N 看理由；--facts JSON 补公司事实
python coach.py shortlist [--light green,yellow] [--line A] [--days 7]
python coach.py greet 12 [--to hr]        # 开场话术草稿
python coach.py set-status 12 applied     # 记录进展

# 邮件
python coach.py set-secret                # 第一次配置：终端里输入授权码（不回显）
python coach.py mail-test                 # 测试收发（需 secrets.json）
python coach.py mail-daily --dry-run      # 预览
python coach.py mail-daily                # 发送每日简报
python coach.py mail-send --subject 主题   # 给自己发任意一封邮件
```

岗位 JSON 的字段见 [`examples/jobs.example.json`](examples/jobs.example.json)。

导入是幂等的：同一 `external_id` 重复导入只更新内容；源文件里删掉的题会被删除（无复习记录）或退役（有记录）。

### 题库从哪来

- **通用题库**：`references/question-bank/数据与后端_面试题库.md`（110 题），随技能自带，题号形如 `bank05:SQL-01`。
- **项目答辩题库**：工作区 `05_题库/<项目名>_答辩题库.md`，格式见技能的 `references/question-bank.md`。第一个一级标题写 `# <项目名> 答辩题库`，题号形如 `project:<项目名>:Q1`；归哪条岗位线，看 `profile.json` 里哪条线的 `anchor_project` 是它。
- **自建的通用格式题库**：和通用题库同样的写法（`### SQL-01｜【高频】【中】题目`），题号形如 `custom:<文件名 slug>:SQL-01`，不会和通用题库撞车。文件名是中文时 slug 会被转成一个短代号（如 `custom:p1abb87:OPS-01`）。
- `profile.json` 的 `sources.bank_dir` 可以再加一个题库目录。

## 个人情况：profile.json

所有"按自身情况"做判断的地方都读它，改了即生效：

| 字段 | 含义 |
|---|---|
| `education.hard_filters` | JD 出现这些词 = 红灯。只写自己达不到的要求 |
| `location.current_city` / `relocate` | 现居城市加分；`relocate=true` 时外地不扣分 |
| `lines.A` / `lines.B` | 岗位线：名称、权重、主打项目、一句话证据（`pitch`）、作品链接 |
| `salary_floor` / `salary_acceptable` | 起薪低于 floor 黄灯；上限低于 acceptable 红灯 |
| `experience_years` | 正式工作经验年数，决定"要求 N 年经验"扣不扣分 |
| `hours_per_week` | 每周投入小时数；null 时 `coach.py profile` 按 15 小时显示（排计划见技能 `references/plan-steady.md`） |
| `interview_date` | 填日期后，排计划按冲刺模式（见技能 `references/plan-steady.md`）；邮件指令「面试 2027-01-15」也会写这里 |
| `skills` | 自己掌握的技能；打招呼时只会提到这里列过的 JD 技能 |
| `sources.project_block_keywords` | 项目答辩题库分组标题的关键词 → 能力块编号，形如 `[["库存", "D3"]]`；排在代码内置的通用工程词前面匹配 |
| `automation` | 是否授权能操作浏览器的 agent 直接操作招聘账号（默认全关）；键见下面「自动化」一节 |

字段说明和示例见 `assets/profile.example.json`。

## 岗位雷达怎么打分（vet.py，纯规则）

底分 40，加减分后 0–100。任一红灯 → 分数归零。

| 维度 | 绿 / 加分 | 黄 / 扣分 | 红 |
|---|---|---|---|
| 学历要求 | 不限 / 大专及以上 等友好写法 +15 | 未写或未识别（人工确认） | 命中 `hard_filters` |
| 风险词 | — | 派遣 / 驻场 / 劳务 −15，公司名含"培训" −10 | 培训贷 / 押金 / 包就业 … |
| 岗位线 | 匹配某条线 +10~15，两条都匹配 +12 | 未识别 0 | — |
| 薪资 | 起薪 ≥ 底线 +10 | 起薪低于底线 −15 | 上限低于可接受底线 |
| 城市 | 现居地 +10 | 异地：接受异地 0，否则 −10 | — |
| 公司类型 | 自有产品 / 项目外包 +5 | 人力派遣 / 驻场 −15 | — |
| 经验 | 不限 / 应届 / 1 年以内 +10；年限达标 +5 | 年限不够 −5 或 −15 | — |
| 公司事实（agent 查） | 参保 ≥5 人 +5 | 参保 <5 −10，诉讼 ≥5 −10，成立 <1 年 −5，评价负面 −10 | — |

绿灯 = 无红灯、无黄旗且 ≥60 分；黄灯 = 有黄旗或 <60 分；红灯 = 命中任一硬过滤。

薪资统一折算成「月均 K」再比较：日薪 × 21.75 天、时薪 × 8h × 21.75 天、年薪 ÷ 12、13/14 薪 × 薪数 ÷ 12。区间按**起薪**对底线，上限只用于红灯判定——避免"最高能拿到就还算达标"。

## 话术怎么来（greet）

`greet` 不内置任何人的经历。它从 `profile.json` 取素材：岗位线的 `pitch`（一句话证据）、`link`（作品链接）、`skills`（掌握的技能），按固定骨架拼成草稿。JD 里的技能只有出现在 `skills` 里才会被提到——没做过的不编。发送前自己过一遍。

## 测试

```bash
cd scripts/coach
python -m unittest discover tests -v      # 离线用例：薪资解析 / 学历过滤 / 经验判断 / 岗位线识别
```

## Hermes 侧：job-radar 与 coach-inbox

两个 skill 的模板在 `hermes/` 下，里面的 `{{COACH}}` 和 `{{WORKSPACE}}` 是占位符。
用安装脚本把它们填成本机的真实路径并复制到 Hermes 的技能目录（旧文件会自动备份）：

```bash
python install_hermes_skills.py                      # 默认位置： %LOCALAPPDATA%\hermes\skills\productivity
python install_hermes_skills.py --dest <目录> --print  # 先看看会装成什么样
```

装好后在 Hermes 里说「跑一次岗位雷达」。默认只读、只出草稿；用户在 `profile.json` 的 `automation` 里打开后，可按每日上限自动打招呼 / 投递 / 改在线资料。节奏规则：翻页间隔 3–8 秒，每次最多 4 个查询、每个 2 页；遇到验证码就停并 notify。
`coach-inbox` 是定时任务用的：每 10 分钟收一次指令邮箱、领取并执行已批准的任务。不用 Hermes 的定时任务也可以，下面「邮件通道」一节有 Windows 计划任务的写法，两种二选一。

### 在已登录的浏览器里操作招聘站（默认只读）

招聘站对自动化很敏感，踩过的坑：

- 让 agent 自己另起浏览器拿不到登录态，还会立刻触发安全验证；
- 复制浏览器 profile 没用：新版 Chromium 的 cookie 和原 profile 绑定，复制出来解不开，等于未登录；
- 默认 profile 不能开远程调试端口（新版 Chromium 的限制）。

可行的做法：用一个**专用的持久 profile** 开有界面的浏览器并开调试端口，agent 只附着到这个已经开着的浏览器上，不导航、不刷新：

```powershell
& "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe" `
  --user-data-dir="<工作区>\coach\hermes-browser" `
  --remote-debugging-port=9222 https://www.zhipin.com/
```

- 第一次用这个 profile 打开时手动登录，之后登录态在 profile 里持久保存；
- 在 Hermes 的 `config.yaml` 的 `browser:` 下加 `cdp_url: "http://127.0.0.1:9222"`（不跑雷达时删掉即可）；
- 提示词里写死：只用附着已有浏览器的工具，禁止新开浏览器 / 新标签 / 地址栏导航 / 刷新；每步之间 `sleep 10-15`；最多 1 页、≤5 个岗位；遇验证码立即停并 `notify`；不允许编造字段；
- 已知限制：搜索和列表卡读取正常；用脚本点击卡片进入详情页可能被前端拦截，需要手动点一次。

### 自动化：让 agent 代你投递（默认关闭）

默认所有自动化关闭：agent 只读招聘站、出草稿，发送 / 投递 / 改资料由你自己来。要让它代做，在 `profile.json` 里加 `automation`（示例见 `assets/profile.example.json`）：

| 键 | 默认 | 作用 |
|---|---|---|
| `automation.enabled` | `false` | 总开关 |
| `automation.auto_greet` | `false` | 自动向绿灯岗位发开场招呼 |
| `automation.auto_apply` | `false` | 自动投递（投简历 / 立即沟通并发送） |
| `automation.edit_profile` | `false` | 代改在线简历 / 平台资料（只改措辞、排序、格式，不改事实） |
| `automation.daily_limit` | `8` | 每天自动打招呼 + 自动投递的合计上限，最高 10 |

- 每笔自动操作由 agent 记进 `workspace/coach/automation-log.md`（日期、公司、岗位、动作、发送内容）。
- `coach.py profile` 会显示当前自动化状态和上限。
- 没开自动化、又想让它代做时，仍走邮件审批：`approve-request` → 你回「批准」→ `tasks` 执行；审批的发送量也计入当日上限。

## 邮件通道（推送 + 遥控 + 审批）

邮箱是 coach 的手、你是远程签字的人。所有链路都走工作区的 `secrets.json`：

| 链路 | 命令 | 谁触发 | 说明 |
|---|---|---|---|
| 推送 | `mail-daily` | 计划任务每天 8:00 | 今日复习 / 新岗位 / 昨日回顾 |
| 自己发信 | `mail-send --subject [--body \| --body-file] [--to]` | 你 | 任意一封邮件，默认发给 `secrets.json` 里的收件人 |
| 即时通知 | `notify --subject --body` | agent 遇到验证码、风控、可疑岗位 | 不需要你做决定，只是让你知道 |
| **审批** | `approve-request --kind … --summary … --payload …` | agent 在做敏感动作前 | 登记并立即发邮件「【待批准 #N】…」，然后**停下等你** |
| 遥控 | `mail-poll --once [--spawn]` | 计划任务每 5 分钟 | 读指令邮箱，解析你的回复，派发任务 |
| 执行 | `tasks next / done` | agent 定时 skill `coach-inbox` | 做完 `tasks done` 会回邮件 |

**你在手机上能发的指令**（正文第一行）：

```
批准 12              批准 12 只发 3,5,7        拒绝 12
状态                 今日                      雷达 [关键词]
背调 某某公司         面试 2027-01-15           面试结束
（其他任何一句话 → 转交 agent 处理，结果邮件回复）
```

**安全边界**：只处理 `command_senders` 白名单发件人的邮件，其他人发来的"批准"直接忽略、不回复；"批准/拒绝"是确定性代码，不经过模型；每封邮件只处理一次；已批准的不能靠再发"拒绝"撤回。

配置：复制 `secrets.example.json` 为工作区里的 `secrets.json`，填邮箱的 SMTP 授权码（**不是登录密码**）。示例用的是 QQ 邮箱（SMTP `smtp.qq.com:465`，IMAP `imap.qq.com:993`，同一个授权码）；换别的邮箱改 host 和端口即可。不想手改 JSON 就用 `python coach.py set-secret`：先复制好 `secrets.json`，再在终端里输入授权码（不回显，也不经过命令行参数和历史记录），它会同时写进 SMTP 和指令邮箱两处。填好后先测：`python coach.py mail-test`（应列出收件箱最近 3 封），再给自己发 `mail-daily`。

离线测试邮件指令（不连邮箱）：`python coach.py mail-poll --mbox-file examples/mail_approve.eml`，`examples/` 里有每种指令的样例邮件。

计划任务（PowerShell，路径换成你自己的）：

```powershell
$c = "python <技能目录>\scripts\coach\coach.py"
schtasks /create /tn "coach-daily" /sc daily /st 08:00 /tr "$c mail-daily"
schtasks /create /tn "coach-poll" /sc minute /mo 5 /tr "$c mail-poll --once --spawn"
```

`--spawn` 表示批准后立即用 `hermes chat --query-file <文件> --oneshot` 拉起 Hermes 执行（需要本地模型服务在跑）；不想要就去掉 `--spawn`，改用 `coach-inbox` 定时任务来领活。

## 数据结构（schema.sql）

```
questions  题库。external_id 是稳定主键：bank05:SQL-01 / project:<项目>:Q1 / vault:13 / llm:...
           q 题目 · brief 背诵版 · answer 完整答案 · explain 通俗解释
           follow_ups 追问(JSON) · red_line 红线
           topic 主题 · block 能力块(A1~E3) · line 岗位线(A/B/both) · difficulty · frequency · project
mastery    每题一行：box(0 未摸底, 1~5 Leitner) · status · due_at · reps · lapses · last_score
reviews    复习流水，只增不改：mode(diagnose/drill/mock) · rating · score · feedback
jobs       岗位：JD 字段 · experience_req · skills · company_type · size
           light 红黄绿灯 · score · vet_json(打分明细+公司事实) · status(inbox/shortlisted/applied/interview/rejected/offer)
```

五盒间隔（天）：1 → 2 → 4 → 7 → 15。`coach.py` 顶部 `BOX_INTERVALS`。
