---
name: job-prep
description: "为任何背景的求职者生成一套个性化的求职准备包：画像访谈 → 方向决策矩阵 → 能力诊断 → 方向结论 → 技能图谱 → 题库 → 周计划（快线 / 慢线）→ 双版本简历与打招呼话术 → JD 技能洞察 → 投递名单 → 面试策略 → 仓库账号清理，并用本地脚本做岗位打分和间隔重复刷题。Use whenever the user asks for help with 找工作、求职、投递、简历、面试准备、转行、跳槽、职业方向、刷题、offer 取舍、job search, job hunting, interview prep, resume, career switch — even if they only say「帮我看看该投什么岗」or「我下周有个面试」."
---

# job-prep · 求职准备

把一个人的处境（学历、城市、现金流、能投入的时间、做过的东西）变成一套能照着执行的准备包：
方向、计划、简历、话术、题库、投递名单，全部落在**他自己的工作区**里，换个背景的人来，重新生成一套。

## 三条底线

1. **个人资料只进工作区，不进 git。** 简历、画像、题库、数据库都写在下面说的「工作区」里。
   手机号、身份证号、密码一律不写进任何文件；健康、家庭类信息只在用户主动提及时记录。
2. **不编造。** 经历、数字、技能只写用户说过的、或有证据（仓库、文档、截图）支撑的。
   用户的短板照实写，不哄人——这份准备包的价值就在于诚实。
3. **账号操作由用户授权，默认只出步骤和草稿。** 是否让 agent 代你投递、发招呼、改在线资料，
   由用户在 `profile.json` 的 `automation` 里打开（默认全部关闭）；打开后按每日上限执行（默认 8 个、最高 10 个，
   打招呼 + 投递合计）。改资料只改措辞和格式、不改事实；遇到验证码或风控立刻停下告诉用户。

## 工作区

所有个人文件都写进一个目录，叫工作区：

- 默认：本技能目录下的 `workspace/`（本仓库的 `.gitignore` 已经排除它）
- 或者环境变量 `JOBPREP_WORKSPACE` 指向的目录
- 脚本用 `--workspace <目录>` 指定

第一次使用时确认这个目录存在。如果工作区落在**别的** git 仓库里，先确认它被那个仓库忽略了
（`git check-ignore -q <工作区>`），没忽略就提醒用户加进 `.gitignore`，再开始写东西。

## 默认草稿；自动化由用户授权

`profile.json` 的 `automation` 决定 agent 能不能直接操作招聘账号：

| 键 | 默认 | 作用 |
|---|---|---|
| `enabled` | `false` | 总开关。关闭时只出草稿和步骤，发送、投递、粘贴都由用户自己来 |
| `auto_greet` | `false` | 允许能操作浏览器的 agent 自动向绿灯岗位发开场招呼 |
| `auto_apply` | `false` | 允许自动投递（投简历 / 立即沟通并发送） |
| `edit_profile` | `false` | 允许代改招聘平台的在线简历和资料（只改措辞、排序、格式，不改事实） |
| `daily_limit` | `8` | 每天自动打招呼 + 自动投递的合计上限，最高 10 |

- 开启后仍要守的规则：人类节奏（操作间隔 3–8 秒）；不自动碰红灯岗位；遇到验证码 / 风控立即停并通知用户；
  每一笔自动操作记进 `coach/automation-log.md`（日期、公司、岗位、动作、发送内容）。
- 没开自动化、但用户在对话里明确要求代做时：对单次动作走邮件审批（`coach.py approve-request`），批准后再做。
- 自动化需要宿主 AI 助手能操作已登录的浏览器，做法见 `scripts/coach/README.md`。
- 用户随时可以把开关改回 `false`；任何阶段都不得替用户开启。

## 流程

每个阶段动手前，先读对应的参考文档——里面有步骤、判断规则、输出模板和质检清单。
用户只要其中一步，就直接做那一步；情况变了（离职、入职、拿到面试、换城市），重跑对应阶段并更新 `profile.json`。

| # | 阶段 | 产出（都在工作区里） | 先读 |
|---|---|---|---|
| 0 | 画像访谈 | `profile.json` | `references/intake.md` |
| 1 | 方向决策 | `01_方向决策矩阵.md`、`招聘市场调研_<年-月>.md` | `references/direction-matrix.md`、`references/market-reference.md` |
| 2 | 能力诊断 | `02_能力诊断.md` | `references/capability-diagnosis.md` |
| 3 | 方向结论 | `03_方向结论.md` | `references/direction-conclusion.md` |
| 4 | 技能图谱 | `04_技能图谱.md`（先出初稿；跑完下一步再定稿） | `references/skill-map.md` |
| 5 | JD 洞察 | `09_JD数据洞察_<年-月>.md` | `references/jd-intelligence.md` |
| 6 | 题库 | `05_题库/<项目名>_答辩题库.md` 等 | `references/question-bank.md` |
| 7 | 计划 | `06_12周计划.md`（慢线）或 `07_现金流优先_4周入场.md`（快线） | `references/plan-steady.md`、`references/plan-fast.md` |
| 8 | 简历与在线资料 | `简历A_<方向>.md`、`简历B_<方向>.md`、`<平台>在线简历修饰稿.md` | `references/resume.md` |
| 9 | 投递名单与话术 | `10_W1投递名单.md`、`greetings.md` | `references/application-list.md` |
| 10 | 面试策略 | `08_面试与沟通策略.md` | `references/interview-strategy.md` |
| 11 | 仓库与账号清理 | `11_仓库与账号清理清单.md` | `references/repo-hygiene.md` |
| 12 | 更新索引 | `00_README.md` | 见下文 |

两个停顿点，别跳过：

- **阶段 3 之后**：把主线 / 备线 / 放弃的结论给用户看，等他确认再往下——后面的技能图谱、简历、题库都挂在这条主线上。
- **阶段 7 之前**：确认走快线还是慢线（看 `profile.json` 的 `intake.runway_months`、`intake.must_start_by` 和在职状态；判断规则在 `references/intake.md`）。

### 按处境取舍

`references/intake.md` 里有一张完整的处境切换面板。最常见的三种：

| 用户的处境 | 侧重 | 可以简化或跳过 |
|---|---|---|
| 现金流紧张（`intake.runway_months` 不足 3 个月） | 快线计划、简历、投递名单、面试策略；先上车再换座 | 慢线（入职后再接上） |
| 在职想跳槽 | 方向结论、简历（量化成果）、JD 洞察、面试策略 | 快线；从零补基础的题库 |
| 没有正式经验、靠作品 | 能力诊断、方向结论、项目答辩题库、仓库清理 | 与作品无关的基础题可后置 |

目标不是技术岗时：方向决策、简历、投递名单、面试策略照常；题库改成业务场景题；仓库清理换成主页与账号整理。

## 每个阶段的通用做法

- 按参考文档里的「输出模板」组织文件，章节结构照搬，内容换成这个人的。
- 每份文档开头用引用块写明：**依据**（看了哪些材料）、**日期**、**状态**（草稿 / 待确认 / 已定稿）。
- 需要用户拍板的事单独列成「待确认」，不要替他决定。
- 写完对照参考文档末尾的「质检清单」自检，再给用户看。
- 文档之间的引用用相对链接，文件名就是上表「产出」那一列的名字。

### `00_README.md` 怎么写

它是用户的落地页，每次跑完阶段都更新：

1. **一句话策略**：这个人的求职策略浓缩成一句
2. **现在该做什么**：按顺序列 3–5 件最紧的事，每件链到对应文档
3. **文件索引**：分「立即执行 / 决策与依据 / 工具与题库 / 面试后」四组，每个文件一行：链接 + 内容 + 状态
4. **核心结论**：3–4 条，是这个人的，不是通用道理
5. **更新日志**：日期 + 版本 + 这次做了什么

## 工具

所有脚本都零依赖（只用 Python 标准库）。coach / drill / jobintel 三个工具都接受 `--workspace <目录>`；
每个工具的完整用法见各自目录下的 `README.md`。

| 想做什么 | 命令 |
|---|---|
| 装好后自检（用一套虚构资料把三个工具跑一遍，不联网、不发邮件） | `python scripts/selftest.py` |
| 看脚本读到的个人情况对不对 | `python scripts/coach/coach.py profile` |
| 把题库导进来（通用题库 110 题 + 工作区 `05_题库/` 里的个人题库） | `python scripts/coach/coach.py init` 然后 `import-bank` |
| 岗位入库并打分、出清单、起草打招呼话术 | `coach.py add-jobs --file 岗位.json` → `vet` → `shortlist` → `greet <ID>` |
| 生成刷题卡组并起一个手机也能用的刷题网页 | `python scripts/drill/build_decks.py` 然后 `python scripts/drill/server.py` |
| 采集 / 导入 JD 并出技能洞察报告 | `python scripts/jobintel/jobintel.py collect` 或 `import`，然后 `report` |
| 提交前检查有没有把个人信息或密钥带进 git | `python scripts/leak_check.py` |

用脚本的时机：访谈写完 `profile.json` 后跑一次 `coach.py profile` 回显给用户确认；
写完项目答辩题库后 `import-bank` + `build_decks.py`；岗位雷达要配合一个能操作浏览器的 agent，见 `scripts/coach/README.md`。
脚本的输出是草稿和规则计算的结果，给人看的结论仍由你结合上下文来写。

## 交付前自检

- 工作区里的文件都能在 `00_README.md` 的索引里找到，链接没有断
- `profile.json` 能被 JSON 解析器读出来，`coach.py profile` 的输出和用户确认过的一致
- 简历、话术里的每个数字和技能都经用户确认过
- 没有任何个人内容被写进本技能目录里 `workspace/` 以外的地方
- 自动化：默认状态下没有代发 / 代投 / 代改资料；用户开启后，每笔操作有日志、当日数量没有超过 `daily_limit`
