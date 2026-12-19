-- coach.db 结构。只在这里定义表，代码里不散落 DDL。
-- 原则：题库 / 掌握度 / 复习流水 / 岗位 四张表，全部可被 SQLite 命令行直接查看和修改。

PRAGMA journal_mode = WAL;

-- ============ 题库 ============
CREATE TABLE IF NOT EXISTS questions (
  id           INTEGER PRIMARY KEY,
  external_id  TEXT NOT NULL UNIQUE,          -- 稳定去重键：bank05:SQL-01 / project:<项目名>:Q1 / vault:13 / custom:<题库>:SQL-01
  q            TEXT NOT NULL,                 -- 面试官会问的原话（刷题时只显示这一列）
  brief        TEXT,                          -- 精简背诵版：必须说出口的核心几句；空则退回 answer
  answer       TEXT NOT NULL,                 -- 完整参考答案
  explain      TEXT,                          -- 通俗解释（基础弱时看），可空
  follow_ups   TEXT,                          -- JSON 数组 [{"q":..., "a":...}]，a 可空
  red_line     TEXT,                          -- 红线：这样答就露馅
  topic        TEXT NOT NULL,                 -- 细分主题：SQL / 数仓建模 / 集合框架 / 并发 / Redis / <项目名>·架构 ...
  block        TEXT,                          -- 技能图谱的能力块编号 A1~E3，可空（前端/网络等无对应块）
  line         TEXT NOT NULL,                 -- 岗位线：A / B（名称见 profile.json 的 lines）· both 通用
  difficulty   INTEGER,                       -- 1 易 2 中 3 难；空 = 未知（待摸底）
  frequency    INTEGER,                       -- 1 低 2 中 3 高
  project      TEXT,                          -- 关联的项目名，可空
  source       TEXT NOT NULL,                 -- 人可读来源："references/question-bank/数据与后端_面试题库.md#SQL-01"
  source_file  TEXT,                          -- 机器路径，便于回溯
  origin       TEXT NOT NULL,                 -- bank05 通用题库 / project 项目答辩题库 / vault / custom:<题库> / llm / manual
  status       TEXT NOT NULL DEFAULT 'active',-- active / duplicate / retired
  dup_of       INTEGER,                       -- status=duplicate 时指向保留的那题
  created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_q_block ON questions(block);
CREATE INDEX IF NOT EXISTS idx_q_line  ON questions(line);
CREATE INDEX IF NOT EXISTS idx_q_topic ON questions(topic);

-- ============ 掌握度（每题一行） ============
CREATE TABLE IF NOT EXISTS mastery (
  question_id  INTEGER PRIMARY KEY REFERENCES questions(id),
  box          INTEGER NOT NULL DEFAULT 0,    -- 0 = 未摸底/未学；1~5 = Leitner 五盒
  status       TEXT NOT NULL DEFAULT 'new',   -- new / learning / review / mastered
  due_at       TEXT,                          -- ISO 时间；空 = 不在队列里
  reps         INTEGER NOT NULL DEFAULT 0,    -- 累计复习次数
  lapses       INTEGER NOT NULL DEFAULT 0,    -- 累计"忘记"次数
  last_rating  TEXT,                          -- forgot / vague / known
  last_score   REAL,                          -- 模型判卷 0~1（drill 自评时为空）
  updated_at   TEXT
);

-- ============ 复习流水（只增不改） ============
CREATE TABLE IF NOT EXISTS reviews (
  id           INTEGER PRIMARY KEY,
  question_id  INTEGER NOT NULL REFERENCES questions(id),
  mode         TEXT NOT NULL,                 -- diagnose 摸底 / drill 刷题 / mock 模拟面试
  rating       TEXT,                          -- forgot / vague / known（模拟面试可空）
  score        REAL,                          -- 模型判卷 0~1，可空
  feedback     TEXT,                          -- 模型评语：漏了什么 / 编了什么
  at           TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reviews_q ON reviews(question_id);

-- ============ 岗位雷达（P1 使用，先占位） ============
CREATE TABLE IF NOT EXISTS jobs (
  id            INTEGER PRIMARY KEY,
  external_id   TEXT UNIQUE,                  -- site:job_id，同一岗位重复抓取时去重
  title         TEXT NOT NULL,
  company       TEXT NOT NULL,
  city          TEXT,
  salary        TEXT,
  education_req TEXT,                         -- JD 原文写法：不限 / 大专 / 本科 / 硕士
  experience_req TEXT,                        -- JD 原文写法：经验不限 / 1-3年 / 应届
  skills       TEXT,                          -- 技能标签，顿号分隔
  company_type TEXT,                          -- 自有产品 / 项目外包 / 人力派遣 / 驻场
  size         TEXT,                          -- 公司规模原文：20-99人 / 1000人以上
  line          TEXT,                         -- A / B / both
  jd_text       TEXT,
  url           TEXT,
  source_site   TEXT,                         -- boss / lagou / 猎聘 / tencent / manual ...
  light         TEXT,                         -- 背调结论：green / yellow / red
  score         INTEGER,                      -- 0~100，规则算出
  vet_json      TEXT,                         -- 背调清单明细
  status        TEXT NOT NULL DEFAULT 'inbox',-- inbox / shortlisted / applied / interview / rejected / offer
  note          TEXT,
  created_at    TEXT NOT NULL,
  updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);

-- ============ 审批（Hermes 遇到需要用户拍板的事） ============
CREATE TABLE IF NOT EXISTS approvals (
  id            INTEGER PRIMARY KEY,
  kind          TEXT NOT NULL,               -- greet_batch / apply / radar / other
  summary       TEXT NOT NULL,               -- 给用户看的一句话
  payload       TEXT,                        -- JSON，执行时用
  status        TEXT NOT NULL DEFAULT 'pending',  -- pending / approved / rejected / executed / failed / cancelled
  decision_note TEXT,                        -- 用户回复里的备注，如"只发 3,5,7"
  created_at    TEXT NOT NULL,
  decided_at    TEXT,
  executed_at   TEXT,
  result        TEXT
);

-- ============ 收信日志（每封邮件只处理一次） ============
CREATE TABLE IF NOT EXISTS mail_log (
  id           INTEGER PRIMARY KEY,
  uidvalidity  INTEGER NOT NULL,
  uid          INTEGER NOT NULL,
  from_addr    TEXT,
  subject      TEXT,
  action       TEXT,                         -- approve:12 / rejected_sender / unknown / ...
  at           TEXT NOT NULL,
  UNIQUE(uidvalidity, uid)
);

-- ============ 交给 Hermes 执行的任务 ============
CREATE TABLE IF NOT EXISTS tasks (
  id           INTEGER PRIMARY KEY,
  approval_id  INTEGER,
  kind         TEXT NOT NULL,
  prompt       TEXT NOT NULL,                -- 交给 hermes -z 的完整提示词
  status       TEXT NOT NULL DEFAULT 'pending',   -- pending / claimed / done / failed
  created_at   TEXT NOT NULL,
  claimed_at   TEXT,
  finished_at  TEXT,
  result       TEXT
);

-- ============ 杂项键值 ============
CREATE TABLE IF NOT EXISTS kv (
  key   TEXT PRIMARY KEY,
  value TEXT
);
