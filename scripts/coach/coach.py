#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
coach.py - 求职副驾驶的命令行入口（Hermes skill 和训练网页都通过这里读写数据）。

零依赖，只用标准库。个人数据（coach.db、profile.json、secrets.json、inbox/）都放在"工作区"里，
默认是技能目录下的 workspace/，用 --workspace <目录> 或环境变量 JOBPREP_WORKSPACE 可以换地方。
工作区永远不该进 git。代码里不写任何人的经历：话术、学历过滤、薪资底线全部来自 profile.json。

题库
  python coach.py init                      建/校验数据库
  python coach.py import-bank               导入通用题库（110 题）+ 工作区 05_题库/ 里的个人题库，可重复执行
  python coach.py import-vault [--path 目录] 导入 Obsidian 面试知识库，可重复执行
  python coach.py stats                     题库与掌握度总览
  python coach.py show <external_id|id>     看一道题的完整内容
  python coach.py export-cards [--out 文件]  导出给训练网页的 JSON（P2 用）

岗位雷达（P1）
  python coach.py profile                   打印个人情况（Hermes 读这个）
  python coach.py add-jobs --file jobs.json 岗位入库（Hermes 抽好的 JSON）
  python coach.py vet [--id N] [--facts JSON] [--all]   背调打分
  python coach.py shortlist [--light green,yellow] [--line A] [--days 7]  清单
  python coach.py greet <id> [--to tech|hr] 开场话术草稿
  python coach.py mail-daily [--dry-run]    每日邮件（今日复习 / 雷达 / 昨日回顾）

重复导入是安全的：external_id 相同的题会被更新内容，不会重复插入。
"""
import argparse
import email
import getpass
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import smtplib

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))          # scripts/coach：代码和 schema.sql 在这里
SKILL_ROOT = os.path.dirname(os.path.dirname(HERE))        # 技能根目录（SKILL.md 所在处）
SCHEMA = os.path.join(HERE, "schema.sql")
SHARED_BANK = os.path.join(SKILL_ROOT, "references", "question-bank", "数据与后端_面试题库.md")

# Leitner 五盒的间隔（天）。box 0 = 未入门，不在队列里。
BOX_INTERVALS = {1: 1, 2: 2, 3: 4, 4: 7, 5: 15}

sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
from jobprep_common import add_workspace_arg, ensure_workspace, find_workspace, slugify  # noqa: E402
import importers  # noqa: E402

# 个人数据（coach.db、profile.json、secrets.json、inbox/）全部放在"工作区"里，不放在代码旁边，
# 这样代码可以公开、个人资料永远留在本地。默认是技能目录下的 workspace/（已被 .gitignore 排除）。
# main() 解析 --workspace 之后调用 configure() 给这几个变量赋值。
WORKSPACE = DB_PATH = PROFILE = SECRETS = INBOX = None


def configure(ws):
    global WORKSPACE, DB_PATH, PROFILE, SECRETS, INBOX
    WORKSPACE = ensure_workspace(find_workspace(ws))
    DB_PATH = os.path.join(WORKSPACE, "coach", "coach.db")
    PROFILE = os.path.join(WORKSPACE, "profile.json")
    SECRETS = os.path.join(WORKSPACE, "secrets.json")
    INBOX = os.path.join(WORKSPACE, "coach", "inbox")
import vet  # noqa: E402
import mailcmd  # noqa: E402

Q_FIELDS = ["external_id", "q", "brief", "answer", "explain", "follow_ups", "red_line",
            "topic", "block", "line", "difficulty", "frequency", "project",
            "source", "source_file", "origin"]

JOB_FIELDS = ["title", "company", "city", "salary", "education_req", "line", "jd_text",
              "url", "source_site"]
# 入库 JSON 允许的别名（Hermes 抽取时字段名可能不同）
JOB_ALIASES = {
    "title": ["title", "job_name", "position", "职位"],
    "company": ["company", "company_name", "公司"],
    "city": ["city", "城市"],
    "salary": ["salary", "薪资"],
    "education_req": ["education_req", "education", "edu", "学历"],
    "experience_req": ["experience_req", "experience", "exp", "经验"],
    "skills": ["skills", "tags", "技能"],
    "company_type": ["company_type", "type", "公司类型"],
    "size": ["size", "company_size", "规模"],
    "jd_text": ["jd_text", "jd", "description", "desc", "岗位描述"],
    "url": ["url", "link", "href", "链接"],
    "source_site": ["source_site", "site", "source"],
    "job_id": ["job_id", "jobId", "id"],
    "line": ["line", "岗位线"],
}

LIGHT_ICON = {"green": "🟢", "yellow": "🟡", "red": "🔴"}


# ---------------------------------------------------------------------------
# 基础设施
# ---------------------------------------------------------------------------

def now():
    return datetime.now().isoformat(timespec="seconds")


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8-sig") as f:     # 记事本保存的 JSON 带 BOM，要容忍
        return json.load(f)


def load_profile():
    return load_json(PROFILE, {}) or {}


def require_profile():
    """打分、话术这些命令离开 profile.json 没法工作：缺了就明确告诉用户去哪拿模板。"""
    p = load_profile()
    if not p.get("education") or not p.get("lines"):
        sys.exit(f"工作区里没有可用的 profile.json：{PROFILE}\n"
                 f"把技能目录 assets/profile.example.json 复制过去，按自己的情况填写后再运行。")
    return p


def connect():
    if not os.path.exists(DB_PATH):
        sys.exit(f"数据库不存在：{DB_PATH}\n先运行  python coach.py init")
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    # 全部是 CREATE IF NOT EXISTS / ALTER 补列，每次连接跑一遍只有几毫秒，省掉"升级要记得 init"
    with open(SCHEMA, "r", encoding="utf-8") as f:
        con.executescript(f.read())
    _migrate(con)
    con.commit()
    return con


def cmd_init(args):
    con = sqlite3.connect(DB_PATH)
    with open(SCHEMA, "r", encoding="utf-8") as f:
        con.executescript(f.read())
    _migrate(con)
    con.commit()
    n = con.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    print(f"数据库就绪：{DB_PATH}（当前 {n} 题）")
    con.close()


def _migrate(con):
    """老库补列：schema.sql 后来加的列，用 ALTER 补上，不丢数据。"""
    have = {r[1] for r in con.execute("PRAGMA table_info(jobs)")}
    for col in ("experience_req", "skills", "company_type", "size"):
        if col not in have:
            con.execute(f"ALTER TABLE jobs ADD COLUMN {col} TEXT")


def upsert_questions(con, questions):
    """按 external_id 插入或更新；同时保证每题有 mastery 行。返回 (新增, 更新)。"""
    cols = Q_FIELDS + ["created_at"]
    sql = ("INSERT INTO questions(" + ",".join(cols) + ") VALUES (" +
           ",".join("?" * len(cols)) + ") "
           "ON CONFLICT(external_id) DO UPDATE SET " +
           ",".join(f"{c}=excluded.{c}" for c in Q_FIELDS))
    inserted = updated = 0
    for q in questions:
        exists = con.execute("SELECT 1 FROM questions WHERE external_id=?",
                             (q["external_id"],)).fetchone()
        row = [q.get(c) for c in Q_FIELDS] + [now()]
        con.execute(sql, row)
        if exists:
            updated += 1
        else:
            inserted += 1
    con.execute("INSERT OR IGNORE INTO mastery(question_id, updated_at) "
                "SELECT id, ? FROM questions", (now(),))
    return inserted, updated


def prune_questions(con, origin, questions):
    """某条管道的题以源文件为准：这次没解析出来的旧行，删掉（没复习记录）或退役（有记录）。"""
    keep = {q["external_id"] for q in questions}
    rows = con.execute("SELECT id, external_id FROM questions WHERE origin=?", (origin,)).fetchall()
    removed = retired = 0
    for r in rows:
        if r["external_id"] in keep:
            continue
        has_reviews = con.execute("SELECT 1 FROM reviews WHERE question_id=?", (r["id"],)).fetchone()
        if has_reviews:
            con.execute("UPDATE questions SET status='retired' WHERE id=?", (r["id"],))
            retired += 1
        else:
            con.execute("DELETE FROM mastery WHERE question_id=?", (r["id"],))
            con.execute("DELETE FROM questions WHERE id=?", (r["id"],))
            removed += 1
    return removed, retired


# ---------------------------------------------------------------------------
# 题库导入
# ---------------------------------------------------------------------------

def _read_text(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return f.read()


def _bank_dirs(prof):
    """个人题库目录：工作区的 05_题库/，外加 profile.json 里 sources.bank_dir 指定的目录（可写相对工作区的路径）。
    两者指向同一目录时只算一次。"""
    dirs = [os.path.join(WORKSPACE, "05_题库")]
    extra = (prof.get("sources") or {}).get("bank_dir")
    if extra:
        dirs.append(extra if os.path.isabs(extra) else os.path.join(WORKSPACE, extra))
    out, seen = [], set()
    for d in dirs:
        key = os.path.normcase(os.path.normpath(d))
        if key not in seen:
            seen.add(key)
            out.append(d)
    return out


def _project_line(prof, project):
    """项目题库归哪条岗位线：profile 里 anchor_project 对得上的那条；对不上算通用（both）。"""
    for key, line in (prof.get("lines") or {}).items():
        name = line.get("anchor_project") if isinstance(line, dict) else None
        if name and name.lower() == project.lower():
            return key
    return "both"


def _import_one(con, items, origin, label):
    """入库，并以源文件为准清理这条管道里的旧行。返回 (新增, 更新)。"""
    if not items:
        print(f"{label}: 没有解析出题目，跳过")
        return 0, 0
    ins, upd = upsert_questions(con, items)
    removed, retired = prune_questions(con, origin, items)
    print(f"{label}: 解析 {len(items)} 题（新增 {ins} / 更新 {upd} / 删除 {removed} / 退役 {retired}）")
    return ins, upd


def cmd_import_bank(args):
    """通用题库随技能自带，所有人一样；个人题库在工作区 05_题库/（项目答辩题库、自建的通用格式题库）。"""
    prof = load_profile()
    con = connect()
    total_in = total_up = 0

    if os.path.exists(SHARED_BANK):
        items = importers.parse_databank(
            _read_text(SHARED_BANK),
            source_file=os.path.relpath(SHARED_BANK, SKILL_ROOT).replace(os.sep, "/"))
        ins, upd = _import_one(con, items, "bank05", "通用题库")
        total_in, total_up = total_in + ins, total_up + upd
    else:
        print(f"[警告] 找不到通用题库：{SHARED_BANK}")

    project_items, seen_files = [], set()
    block_kw = importers.project_block_keywords(prof)
    for d in _bank_dirs(prof):
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            path = os.path.join(d, fn)
            key = os.path.normcase(os.path.normpath(path))
            if not fn.endswith(".md") or not os.path.isfile(path) or key in seen_files:
                continue
            seen_files.add(key)
            text = _read_text(path)
            rel = os.path.relpath(path, WORKSPACE).replace(os.sep, "/")
            kind = importers.detect_bank_format(text)
            if kind == "project":
                project = importers.bank_project_name(text) or re.sub(r"_?答辩题库$", "", os.path.splitext(fn)[0])
                items = importers.parse_project_bank(text, project=project, source_file=rel,
                                                     line=_project_line(prof, project),
                                                     block_keywords=block_kw)
                project_items.extend(items)
            elif kind == "generic":
                tag = slugify(os.path.splitext(fn)[0])
                items = importers.parse_databank(text, source_file=rel, origin=f"custom:{tag}",
                                                 id_prefix=f"custom:{tag}", source_label=fn)
                ins, upd = _import_one(con, items, f"custom:{tag}", rel)
                total_in, total_up = total_in + ins, total_up + upd
            else:
                print(f"跳过 {rel}（不是题库格式）")
    ins, upd = _import_one(con, project_items, "project", "项目答辩题库")
    total_in, total_up = total_in + ins, total_up + upd

    con.commit()
    print(f"完成：新增 {total_in}，更新 {total_up}")
    con.close()


def cmd_import_vault(args):
    prof = load_profile()
    vault = args.path or (prof.get("sources") or {}).get("vault_path")
    if not vault:
        sys.exit("没有指定笔记库目录：加 --path <目录>，或在 profile.json 的 sources.vault_path 里填上")
    if not os.path.isdir(vault):
        sys.exit(f"目录不存在：{vault}")
    questions, skipped = importers.parse_vault_dir(vault)
    con = connect()
    ins, upd = upsert_questions(con, questions)
    removed, retired = prune_questions(con, "vault", questions)
    con.commit()
    print(f"{vault}\n解析 {len(questions)} 题（新增 {ins} / 更新 {upd} / 删除 {removed} / 退役 {retired}），"
          f"跳过 {len(skipped)} 个文件")
    for rel, why in skipped:
        print(f"  跳过 {rel}  —— {why}")
    con.close()


# ---------------------------------------------------------------------------
# 查看
# ---------------------------------------------------------------------------

def cmd_stats(args):
    con = connect()
    one = lambda sql: con.execute(sql).fetchone()[0]
    total = one("SELECT COUNT(*) FROM questions WHERE status='active'")
    print(f"题库总览：{total} 题（active）\n")

    print("按来源")
    for r in con.execute("SELECT origin, COUNT(*) n FROM questions WHERE status='active' GROUP BY origin"):
        print(f"  {r['origin']:<8} {r['n']:>4}")

    names = " · ".join(f"{k} {v.get('name', '')}".strip()
                       for k, v in (load_profile().get("lines") or {}).items() if isinstance(v, dict))
    print(f"\n按岗位线（{names or 'A / B'} · both 通用）")
    for r in con.execute("SELECT line, COUNT(*) n FROM questions WHERE status='active' GROUP BY line ORDER BY line"):
        print(f"  {r['line']:<6} {r['n']:>4}")

    print("\n按能力块（04_技能图谱；空 = 前端/网络等无对应块）")
    for r in con.execute("SELECT COALESCE(block,'(无)') b, COUNT(*) n FROM questions "
                         "WHERE status='active' GROUP BY b ORDER BY n DESC"):
        print(f"  {r['b']:<6} {r['n']:>4}")

    print("\n按主题（前 15）")
    for r in con.execute("SELECT topic, COUNT(*) n FROM questions WHERE status='active' "
                         "GROUP BY topic ORDER BY n DESC LIMIT 15"):
        print(f"  {r['topic']:<22} {r['n']:>4}")

    have_brief = one("SELECT COUNT(*) FROM questions WHERE status='active' AND brief IS NOT NULL")
    have_expl = one("SELECT COUNT(*) FROM questions WHERE status='active' AND explain IS NOT NULL")
    have_fu = one("SELECT COUNT(*) FROM questions WHERE status='active' AND follow_ups IS NOT NULL")
    have_red = one("SELECT COUNT(*) FROM questions WHERE status='active' AND red_line IS NOT NULL")
    print(f"\n字段完整度：背诵版 {have_brief}/{total} · 通俗解释 {have_expl}/{total} · "
          f"追问 {have_fu}/{total} · 红线 {have_red}/{total}")

    print("\n掌握度")
    for r in con.execute("SELECT status, box, COUNT(*) n FROM mastery GROUP BY status, box ORDER BY box"):
        print(f"  {r['status']:<8} box={r['box']}  {r['n']:>4}")

    n_jobs = one("SELECT COUNT(*) FROM jobs")
    if n_jobs:
        print("\n岗位雷达")
        for r in con.execute("SELECT light, COUNT(*) n FROM jobs GROUP BY light"):
            print(f"  {LIGHT_ICON.get(r['light'], '⚪')} {r['light'] or '未背调':<8} {r['n']:>4}")
    con.close()


def cmd_show(args):
    con = connect()
    key = args.key
    row = None
    if key.isdigit():
        row = con.execute("SELECT * FROM questions WHERE id=?", (int(key),)).fetchone()
    if row is None:
        row = con.execute("SELECT * FROM questions WHERE external_id=?", (key,)).fetchone()
    if row is None:
        sys.exit(f"没有这道题：{key}")
    m = con.execute("SELECT * FROM mastery WHERE question_id=?", (row["id"],)).fetchone()
    print(f"[{row['external_id']}]  id={row['id']}  {row['line']}线  能力块={row['block'] or '-'}  "
          f"主题={row['topic']}  难度={row['difficulty'] or '-'}  频率={row['frequency'] or '-'}")
    print(f"来源：{row['source']}   项目：{row['project'] or '-'}")
    print(f"掌握度：status={m['status']} box={m['box']} reps={m['reps']} lapses={m['lapses']}")
    print("\n" + "=" * 60 + "\n题目\n" + "=" * 60)
    print(row["q"])
    if row["brief"]:
        print("\n" + "-" * 60 + "\n背诵版\n" + "-" * 60)
        print(row["brief"])
    print("\n" + "-" * 60 + "\n参考答案\n" + "-" * 60)
    print(row["answer"])
    if row["explain"]:
        print("\n" + "-" * 60 + "\n通俗解释\n" + "-" * 60)
        print(row["explain"])
    if row["follow_ups"]:
        print("\n" + "-" * 60 + "\n追问\n" + "-" * 60)
        for i, fu in enumerate(json.loads(row["follow_ups"]), 1):
            print(f"{i}. {fu.get('q') or '-'}")
            if fu.get("a"):
                print(f"   {fu['a']}")
    if row["red_line"]:
        print("\n" + "-" * 60 + "\n红线\n" + "-" * 60)
        print(row["red_line"])
    con.close()


def cmd_export_cards(args):
    """给训练网页用的精简 JSON：P2 的网页会直接读这个。"""
    con = connect()
    rows = con.execute("""
        SELECT q.id, q.external_id, q.q, q.brief, q.answer, q.explain, q.follow_ups,
               q.red_line, q.topic, q.block, q.line, q.project, m.box, m.status, m.due_at
        FROM questions q LEFT JOIN mastery m ON m.question_id=q.id
        WHERE q.status='active' ORDER BY q.id""").fetchall()
    cards = []
    for r in rows:
        d = dict(r)
        d["follow_ups"] = json.loads(d["follow_ups"]) if d["follow_ups"] else []
        cards.append(d)
    out = args.out or os.path.join(WORKSPACE, "coach", "cards.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(cards, f, ensure_ascii=False, indent=1)
    print(f"导出 {len(cards)} 张卡 -> {out}")
    con.close()


# ---------------------------------------------------------------------------
# 个人情况
# ---------------------------------------------------------------------------

def cmd_profile(args):
    p = require_profile()
    edu, loc = p.get("education") or {}, p.get("location") or {}
    print(f"学历：{edu.get('current', '-')}；{edu.get('bachelor') or '（未填最高学历 / 学位）'}")
    print(f"硬过滤（出现即红灯）：{'、'.join(edu.get('hard_filters') or []) or '（未设置）'}")
    print(f"地区：现居 {loc.get('current_city') or '-'}，{'接受异地' if loc.get('relocate') else '只考虑本地'}")
    for k, v in p.get("lines").items():
        if not isinstance(v, dict):
            continue
        print(f"{k} 线（权重 {v.get('weight')}）：{v.get('name')}；主打项目 {v.get('anchor_project') or '-'}")
    print(f"薪资底线 {p.get('salary_floor')}，可接受 {p.get('salary_acceptable')}")
    print(f"工作经验：{p.get('experience_years') or 0} 年")
    print(f"面试日期：{p.get('interview_date') or '未设定（持续模式）'}；每周 {p.get('hours_per_week') or 15} 小时")
    auto = p.get("automation") or {}
    limit = auto.get("daily_limit")
    try:
        limit = int(limit) if limit is not None else 8
    except (TypeError, ValueError):
        limit = 8
    limit = max(1, min(10, limit))
    if auto.get("enabled"):
        on = [name for key, name in (("auto_greet", "自动打招呼"), ("auto_apply", "自动投递"), ("edit_profile", "代改在线资料")) if auto.get(key)]
        print(f"自动化：已开启（{'、'.join(on) or '未勾选任何分项'}）；每日上限 {limit}（打招呼 + 投递合计）")
    else:
        print("自动化：关闭（只出草稿，不代发 / 代投 / 代改资料）")
    print(f"工作区：{WORKSPACE}")


# ---------------------------------------------------------------------------
# 岗位雷达
# ---------------------------------------------------------------------------

def _normalize_job(raw, default_site):
    job = {}
    for key, aliases in JOB_ALIASES.items():
        for a in aliases:
            if a in raw and raw[a] not in (None, ""):
                job[key] = raw[a]
                break
    if not job.get("title") or not job.get("company"):
        return None
    job["source_site"] = (job.get("source_site") or default_site).lower()
    if isinstance(job.get("skills"), list):
        job["skills"] = "、".join(str(s) for s in job["skills"])
    return job


def cmd_add_jobs(args):
    raw = load_json(args.file)
    if not isinstance(raw, list):
        sys.exit("文件内容必须是岗位对象的数组")
    con = connect()
    added = updated = dup = skipped = 0
    for r in raw:
        job = _normalize_job(r, args.site)
        if job is None:
            skipped += 1
            continue
        site = job["source_site"]
        if job.get("job_id"):
            ext = f"{site}:{job['job_id']}"
        else:
            ext = f"{site}:{hashlib.sha1((job['company'] + '|' + job['title']).encode()).hexdigest()[:10]}"
        exists = con.execute("SELECT id, company, title FROM jobs WHERE external_id=?", (ext,)).fetchone()
        if exists:
            updated += 1
            job_id = exists["id"]
        else:
            same = con.execute(
                "SELECT id FROM jobs WHERE company=? AND title=? AND created_at >= ?",
                (job["company"], job["title"], (datetime.now() - timedelta(days=30)).isoformat())).fetchone()
            if same:
                dup += 1
                continue
            added += 1
        cols = ["external_id"] + [f for f in JOB_FIELDS if f in job] + \
               ["experience_req", "skills", "company_type", "size", "note", "created_at", "updated_at"]
        vals = [ext] + [job.get(f) for f in JOB_FIELDS if f in job] + \
               [job.get("experience_req"), job.get("skills"), job.get("company_type"), job.get("size"),
                None, now(), now()]
        sql = ("INSERT INTO jobs(" + ",".join(cols) + ") VALUES (" + ",".join("?" * len(cols)) + ") "
               "ON CONFLICT(external_id) DO UPDATE SET " +
               ",".join(f"{c}=excluded.{c}" for c in cols if c not in ("external_id", "created_at")))
        con.execute(sql, vals)
    con.commit()
    print(f"岗位入库：新增 {added}，更新 {updated}，30 天内重复 {dup}，缺字段跳过 {skipped}")
    print("下一步：python coach.py vet")
    con.close()


def _vet_one(con, row, profile, facts):
    job = {k: row[k] for k in row.keys()}
    merged = dict(job.get("vet_json") and json.loads(job["vet_json"]).get("facts") or {})
    merged.update(facts or {})
    result = vet.vet_job(job, profile, merged)
    result["facts"] = merged
    con.execute("UPDATE jobs SET light=?, score=?, vet_json=?, line=COALESCE(?, line), updated_at=? WHERE id=?",
                (result["light"], result["score"], json.dumps(result, ensure_ascii=False),
                 result["line"], now(), row["id"]))


def cmd_vet(args):
    profile = require_profile()
    con = connect()
    facts = json.loads(args.facts) if args.facts else None
    if args.id:
        row = con.execute("SELECT * FROM jobs WHERE id=?", (args.id,)).fetchone()
        if row is None:
            sys.exit(f"没有这个岗位：{args.id}")
        _vet_one(con, row, profile, facts)
        row = con.execute("SELECT * FROM jobs WHERE id=?", (args.id,)).fetchone()
        v = json.loads(row["vet_json"])
        print(f"#{row['id']} {LIGHT_ICON[v['light']]} {v['score']} 分  {row['title']} @ {row['company']}")
        for f in v["flags"]:
            print(f"  [{f['level']}] {f['text']}")
    else:
        where = "1=1" if args.all else "light IS NULL"
        rows = con.execute(f"SELECT * FROM jobs WHERE {where}").fetchall()
        for row in rows:
            _vet_one(con, row, profile, None)
        con.commit()
        print(f"背调 {len(rows)} 个岗位。下一步：python coach.py shortlist")
    con.commit()
    con.close()


def cmd_set_status(args):
    con = connect()
    row = con.execute("SELECT id, title, company, status FROM jobs WHERE id=?", (args.id,)).fetchone()
    if row is None:
        sys.exit(f"没有这个岗位：{args.id}")
    con.execute("UPDATE jobs SET status=?, updated_at=? WHERE id=?", (args.status, now(), args.id))
    con.commit()
    print(f"#{row['id']} {row['title']} @ {row['company']}: {row['status']} -> {args.status}")
    con.close()


def cmd_shortlist(args):
    con = connect()
    where, params = ["status != 'rejected'"], []
    lights = [x.strip() for x in (args.light or "").split(",") if x.strip()]
    if lights:                       # --light 是逗号分隔的列表：green,yellow
        where.append("light IN (" + ",".join("?" * len(lights)) + ")")
        params += lights
    if args.line:
        where.append("line IN (?, 'both')")
        params.append(args.line)
    if args.days:
        where.append("created_at >= ?")
        params.append((datetime.now() - timedelta(days=args.days)).isoformat())
    order = {"green": 0, "yellow": 1, "red": 2}
    rows = con.execute(
        "SELECT * FROM jobs WHERE " + " AND ".join(where) + " ORDER BY score DESC, created_at DESC",
        params).fetchall()
    rows = sorted(rows, key=lambda r: (order.get(r["light"], 3), -(r["score"] or 0)))[:args.limit]
    if not rows:
        print("没有岗位。让 Hermes 跑一次 job-radar，或 python coach.py add-jobs --file ...")
        con.close()
        return
    print(f"{'ID':<4} {'灯':<2} {'分':<4} {'职位':<28} {'公司':<20} {'薪资':<8} {'城市':<6} {'学历':<8} 线")
    for r in rows:
        print(f"{r['id']:<4} {LIGHT_ICON.get(r['light'], '⚪')} {str(r['score'] if r['score'] is not None else '-'):<4} "
              f"{(r['title'] or '')[:26]:<28} {(r['company'] or '')[:18]:<20} {(r['salary'] or '-')[:8]:<8} "
              f"{(r['city'] or '-')[:6]:<6} {(r['education_req'] or '-')[:8]:<8} {r['line'] or '-'}")
    print(f"\n共 {len(rows)} 个。看某个岗位的打分理由：python coach.py vet --id N；话术：python coach.py greet N")
    con.close()


# 打招呼的骨架。证据句、作品链接、城市全部来自 profile.json（lines.*.pitch / pitch_hr / pitch_test / link），
# 代码里不写任何人的经历。JD 里的技能只有出现在 profile.skills 里才会被提到——没做过的不编。
GREET_TECH = "您好，冒昧打扰。{pitch}{link}{skill}想请教您这边「{title}」现在最看重哪块能力？"
GREET_SKILL = "{skill}这块在项目里实际处理过。"
GREET_HR = "您好，请问「{title}」还在招吗？{pitch}{city}{link}"
GREET_TEST = "您好，请问测试岗还在招吗？{pitch}{city}{link}"


def _greet_pieces(profile, line_key, row, variant):
    """从 profile 的一条岗位线里取话术素材：证据句、作品链接。
    variant 是 tech / hr / test 之一；证据句优先用 pitch_<variant>，链接优先用 link_<variant>，
    没有专属版本就用通用的 pitch / link；连 pitch 都没有，就拿主打项目名拼一句。"""
    line = (profile.get("lines") or {}).get(line_key) or {}
    pitch = line.get("pitch_" + variant) or line.get("pitch")
    if not pitch and line.get("anchor_project"):
        pitch = f"我做过 {line['anchor_project']}。"
    if pitch and pitch[-1] not in "。！？!?":
        pitch += "。"
    link_value = line.get("link_" + variant) or line.get("link")
    link = f"项目链接：{link_value}。" if link_value and link_value not in pitch else ""
    return pitch, link


def _greet_city(profile, row):
    """「我在×市」说的是使用者现居的城市（profile.location.current_city），不是岗位所在城市。
    岗位在外地：接受异地就写「可到×市到岗」，不接受就不提城市——不替使用者说没说过的话。"""
    loc = profile.get("location") or {}
    home, job_city = (loc.get("current_city") or "").strip(), (row["city"] or "").strip()
    if home and job_city and home not in job_city and job_city not in home:
        return f"可到{job_city}到岗。" if loc.get("relocate") else ""
    return f"我在{home or job_city}，可到岗。" if (home or job_city) else "可到岗。"


def cmd_greet(args):
    con = connect()
    row = con.execute("SELECT * FROM jobs WHERE id=?", (args.id,)).fetchone()
    if row is None:
        sys.exit(f"没有这个岗位：{args.id}")
    profile = require_profile()
    lines = profile.get("lines") or {}
    line = row["line"] or vet.detect_line(row["title"], row["jd_text"], lines) or "A"
    is_test = any(k in (row["title"] or "") for k in ["测试", "QA", "质量"])
    if is_test and "B" in lines:          # 测试岗通常是一条备线；没有 B 线就沿用识别出来的线
        line = "B"
    city = _greet_city(profile, row)
    if is_test:
        pitch, link = _greet_pieces(profile, line, row, "test")
        text = GREET_TEST.format(pitch=pitch, city=city, link=link)
    elif args.to == "hr":
        pitch, link = _greet_pieces(profile, line, row, "hr")
        text = GREET_HR.format(title=row["title"], pitch=pitch, city=city, link=link)
    else:
        pitch, link = _greet_pieces(profile, line, row, "tech")
        mine = {str(s).lower() for s in profile.get("skills") or []}
        hits = [s for s in re.split(r"[、,，/ ]+", row["skills"] or "") if s and s.lower() in mine][:2]
        text = GREET_TECH.format(pitch=pitch, link=link,
                                 skill=GREET_SKILL.format(skill="、".join(hits)) if hits else "",
                                 title=row["title"])
    print(f"#{row['id']} {row['title']} @ {row['company']}  [{LIGHT_ICON.get(row['light'], '⚪')}]\n")
    print("草稿（可按 JD 再个性化；发送前请自己过一遍，没做过的不要写）：\n")
    print(text)
    print("\n链接：" + (row["url"] or "-"))
    con.close()


# ---------------------------------------------------------------------------
# 邮件
# ---------------------------------------------------------------------------

def _daily_report(con):
    today = datetime.now()
    due = con.execute("SELECT COUNT(*) FROM mastery WHERE box>0 AND status IN ('learning','review') "
                      "AND due_at <= ?", (today.isoformat(),)).fetchone()[0]
    new = con.execute("SELECT COUNT(*) FROM mastery WHERE status='new'").fetchone()[0]
    mastered = con.execute("SELECT COUNT(*) FROM mastery WHERE status='mastered'").fetchone()[0]
    yesterday = (today - timedelta(days=1)).date()
    reviews = con.execute("SELECT rating, COUNT(*) n FROM reviews WHERE substr(at,1,10)=? GROUP BY rating",
                          (yesterday.isoformat(),)).fetchall()
    jobs = con.execute("SELECT * FROM jobs WHERE created_at >= ? ORDER BY score DESC",
                       ((today - timedelta(hours=48)).isoformat(),)).fetchall()
    return {"date": today, "due": due, "new": new, "mastered": mastered,
            "reviews": {r["rating"]: r["n"] for r in reviews}, "jobs": jobs}


def _render_text(rep):
    d = rep["date"].strftime("%Y-%m-%d %a")
    rv = rep["reviews"]
    rv_txt = "、".join(f"{k} {v}" for k, v in rv.items()) or "没有记录"
    lines = [f"求职副驾驶 · 每日简报  {d}", "",
             "【今日复习】",
             f"  到期 {rep['due']} 题 · 未摸底 {rep['new']} 题 · 已掌握 {rep['mastered']} 题",
             f"  昨日复习：{rv_txt}", "",
             f"【岗位雷达】最近 48 小时新增 {len(rep['jobs'])} 个"]
    by_light = {}
    for j in rep["jobs"]:
        by_light.setdefault(j["light"] or "pending", []).append(j)
    for light in ("green", "yellow", "red", "pending"):
        group = by_light.get(light)
        if not group:
            continue
        name = "未背调" if light == "pending" else light
        lines.append(f"  {LIGHT_ICON.get(light, '⚪')} {name}  {len(group)} 个")
        for j in group[:12]:
            lines.append(f"    #{j['id']}  {j['title']} @ {j['company']} · {j['salary'] or '-'} · "
                         f"{j['city'] or '-'} · {j['education_req'] or '-'} · {j['score'] if j['score'] is not None else '-'}分")
    if not rep["jobs"]:
        lines.append("  没有新岗位。对 Hermes 说「跑一次岗位雷达」即可。")
    return "\n".join(lines)


def _render_html(rep):
    d = rep["date"].strftime("%Y-%m-%d %a")
    rv = "、".join(f"{k} {v}" for k, v in rep["reviews"].items()) or "没有记录"
    rows = ""
    for j in rep["jobs"]:
        flags = ""
        if j["vet_json"]:
            try:
                flags = "<br>".join(f"<small>{f['text']}</small>" for f in json.loads(j["vet_json"])["flags"]
                                    if f["level"] in ("yellow", "red"))
            except Exception:
                pass
        rows += (f"<tr><td>{j['id']}</td><td>{LIGHT_ICON.get(j['light'], '')} {j['score']}</td>"
                 f"<td>{j['title']}<br><small>{j['company']}</small></td>"
                 f"<td>{j['salary'] or '-'}</td><td>{j['city'] or '-'}</td>"
                 f"<td>{j['education_req'] or '-'}</td><td>{flags}</td></tr>")
    table = (f"<table border=1 cellpadding=6 cellspacing=0 style='border-collapse:collapse;font-size:13px'>"
             f"<tr><th>ID</th><th>灯/分</th><th>职位 / 公司</th><th>薪资</th><th>城市</th>"
             f"<th>学历</th><th>备注</th></tr>{rows}</table>") if rows else "<p>没有新岗位。</p>"
    return f"""<html><body style="font-family:Segoe UI,Microsoft YaHei,sans-serif;font-size:14px">
<h2 style="margin:0 0 4px">求职副驾驶 · 每日简报</h2><div style="color:#666">{d}</div>
<h3>今日复习</h3>
<p>到期 <b>{rep['due']}</b> 题 · 未摸底 {rep['new']} 题 · 已掌握 {rep['mastered']} 题<br>昨日复习：{rv}</p>
<h3>岗位雷达 · 最近 48 小时新增 {len(rep['jobs'])} 个</h3>
{table}
<p style="color:#888;font-size:12px">coach 发送，数据在本地 coach.db。绿灯放心投、黄灯看备注、红灯不投。</p>
</body></html>"""


def _smtp_send(subject, text, html=None, to=None, in_reply_to=None):
    """所有发信都走这里。没有 secrets 就打印预览。返回 True 表示已发送。"""
    secrets = load_json(SECRETS)
    if not secrets or not secrets.get("smtp"):
        print(f"[邮件预览 · 未配置 secrets.json]\n主题：{subject}\n\n{text}")
        return False
    to = to or secrets.get("to") or []
    if isinstance(to, str):
        to = [to]
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = secrets["smtp"]["user"]
    msg["To"] = ", ".join(to)
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.attach(MIMEText(text, "plain", "utf-8"))
    if html:
        msg.attach(MIMEText(html, "html", "utf-8"))
    s = secrets["smtp"]
    try:
        with smtplib.SMTP_SSL(s["host"], int(s.get("port", 465)), timeout=30) as smtp:
            smtp.login(s["user"], s["pass"])
            smtp.sendmail(s["user"], to, msg.as_string())
    except Exception as e:                   # 发不出去不能拖垮主流程：打印预览，下次再发
        print(f"[邮件发送失败：{e}]\n主题：{subject}\n\n{text}")
        return False
    print(f"邮件已发送 → {', '.join(to)}：{subject}")
    return True


def cmd_mail_daily(args):
    con = connect()
    rep = _daily_report(con)
    text, html = _render_text(rep), _render_html(rep)
    con.close()
    if args.dry_run:
        print(text)
        return
    sent = _smtp_send(f"求职简报 {rep['date']:%m-%d} · 到期{rep['due']}题 · 新岗位{len(rep['jobs'])}个",
                      text, html, to=args.to)
    if not sent:
        print("\n（复制 secrets.example.json 为 secrets.json 填入授权码后即可发送）")


def cmd_mail_send(args):
    _smtp_send(args.subject, _body_from_args(args), to=args.to)


def cmd_notify(args):
    """Hermes 用这个给用户发即时通知（不需要用户做决定的那种）。"""
    _smtp_send(f"【通知】{args.subject}", _body_from_args(args))


def _body_from_args(args):
    if getattr(args, "body_file", None):
        with open(args.body_file, "r", encoding="utf-8-sig") as f:
            return f.read()
    return args.body or ""


# ---------------------------------------------------------------------------
# 审批闭环：approve-request → 用户回邮件 → mail-poll → tasks → hermes -z
# ---------------------------------------------------------------------------

COACH = os.path.join(HERE, "coach.py")


def _spawn_hermes(prompt):
    """非阻塞拉起一次 Hermes 运行：hermes chat --query-file <文件> --oneshot。
    用文件传提示词，避免引号/换行被 shell 吃掉。模型没开时会失败，任务留在队列可重试。"""
    exe = shutil.which("hermes")
    if not exe:
        return False, "找不到 hermes 命令"
    os.makedirs(INBOX, exist_ok=True)
    prompt_file = os.path.join(INBOX, datetime.now().strftime("hermes-prompt-%Y%m%d-%H%M%S-%f.txt"))
    with open(prompt_file, "w", encoding="utf-8") as f:
        f.write(prompt)
    flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0
    try:
        subprocess.Popen([exe, "chat", "--query-file", prompt_file, "--oneshot", "-Q",
                          "--max-turns", "40", "--run-budget", "1800"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         cwd=WORKSPACE, creationflags=flags, close_fds=True)
        return True, "已拉起 Hermes"
    except Exception as e:
        return False, f"拉起失败：{e}"


def _task_prompt(con, task_id, kind, approval_id, summary, extra):
    tail = (f"\n\n完成后运行：python \"{COACH}\" tasks done {task_id} \"结果摘要\"。"
            f"需要用户拍板或知情时，用 python \"{COACH}\" notify --subject ... --body ... 发邮件，不要干等。")
    if kind == "greet_batch":
        lines = []
        for i in extra.get("job_ids") or []:
            j = con.execute("SELECT id, title, company, light FROM jobs WHERE id=?", (i,)).fetchone()
            if j:
                lines.append(f"  #{j['id']} {j['title']} @ {j['company']}  灯={j['light']}")
        return (f"用户已通过邮件【批准】审批 #{approval_id}：{summary}。\n"
                f"这是用户本人的明确授权（已由 coach 校验发件人白名单并记录在案）。\n"
                f"岗位清单：\n" + "\n".join(lines) + "\n"
                f"严格遵守 job-radar skill 的节奏规则：翻页间隔 3–8 秒、逐个发送、每条话术按 JD 个性化；"
                f"这批发送计入当日自动操作上限（profile.json 的 automation.daily_limit，默认 8，最高 10），"
                f"当天额度不够就分天发送并 notify 告知；遇到验证码或风控提示【立即停止】，用 notify 发邮件告知，不要重试。" + tail)
    if kind == "radar":
        more = f"附加要求：{extra['query']}" if extra.get("query") else ""
        return (f"用户通过邮件要求跑一次岗位雷达。{more}\n"
                f"按 job-radar skill 的完整流程执行：先读 profile.json 的 automation 设置——未开启就只读、只出草稿；"
                f"开启后按每日上限执行并记日志。" + tail)
    if kind == "vet":
        return (f"用户通过邮件要求背调公司：「{extra['company']}」。查公开信息（天眼查/企查查/看准网公开页，不登录），"
                f"如库里有对应岗位就用 coach vet --id N --facts 补分；把结论用 notify 发邮件给用户。" + tail)
    return (f"用户（白名单本人）通过邮件发来一条请求：「{extra.get('text') or summary}」。\n"
            f"按你的判断处理；涉及账号操作时，先看 profile.json 的 automation 是否授权，没授权的先走 approve-request 等用户批准。"
            f"处理结果用 notify 发邮件。" + tail)


def _create_task(con, kind, prompt, approval_id=None):
    cur = con.execute("INSERT INTO tasks(kind, prompt, approval_id, created_at) VALUES (?,?,?,?)",
                      (kind, prompt, approval_id, now()))
    con.commit()
    return cur.lastrowid


def _dispatch(con, kind, extra, approval_id=None, summary="", spawn=False):
    """建任务，带上真实任务号重写提示词，按需拉起 Hermes。返回 (任务id, 说明)。"""
    tid = _create_task(con, kind, "", approval_id)
    prompt = _task_prompt(con, tid, kind, approval_id, summary, extra)
    con.execute("UPDATE tasks SET prompt=? WHERE id=?", (prompt, tid))
    con.commit()
    if spawn:
        ok, msg = _spawn_hermes(prompt)
        if not ok:
            con.execute("UPDATE tasks SET result=? WHERE id=?", (msg, tid))
            con.commit()
    else:
        msg = "等 Hermes 定时任务来领（coach tasks next）"
    return tid, msg


def cmd_approve_request(args):
    """Hermes 在做需要用户拍板的事之前调用：登记 + 立即发邮件。"""
    con = connect()
    payload = json.loads(args.payload) if args.payload else {}
    cur = con.execute("INSERT INTO approvals(kind, summary, payload, created_at) VALUES (?,?,?,?)",
                      (args.kind, args.summary, json.dumps(payload, ensure_ascii=False), now()))
    aid = cur.lastrowid
    con.commit()
    body = (f"{args.summary}\n\n"
            f"回复这封邮件（正文第一行写指令即可）：\n"
            f"  批准 {aid}            → 照做\n"
            f"  批准 {aid} 只发 3,5,7 → 照做，并带上你的备注\n"
            f"  拒绝 {aid}            → 不做\n\n"
            f"其他指令：状态 / 今日 / 雷达 / 背调 公司名 / 面试 2027-01-15 / 面试结束\n"
            f"或直接写一句话，Hermes 会处理。")
    _smtp_send(f"【待批准 #{aid}】{args.summary[:40]}", body)
    print(f"审批 #{aid} 已登记并已发邮件。Hermes 应停下等待，不要先做。")
    con.close()


def cmd_approvals(args):
    con = connect()
    where = "WHERE status='pending'" if args.pending else ""
    rows = con.execute(f"SELECT * FROM approvals {where} ORDER BY id DESC LIMIT 30").fetchall()
    for r in rows:
        print(f"#{r['id']:<4} {r['status']:<9} {r['kind']:<12} {r['summary'][:50]}"
              + (f"  备注：{r['decision_note']}" if r["decision_note"] else ""))
    if not rows:
        print("没有待处理的审批。")
    con.close()


def _pending_text(con):
    rows = con.execute("SELECT id, kind, summary FROM approvals WHERE status='pending' ORDER BY id").fetchall()
    due = con.execute("SELECT COUNT(*) FROM mastery WHERE box>0 AND due_at<=?", (now(),)).fetchone()[0]
    jobs = con.execute("SELECT light, COUNT(*) n FROM jobs WHERE created_at>=? GROUP BY light",
                       ((datetime.now() - timedelta(hours=48)).isoformat(),)).fetchall()
    lines = [f"待你拍板：{len(rows)} 项"]
    lines += [f"  #{r['id']} {r['summary']}" for r in rows] or ["  （无）"]
    lines.append(f"今日到期复习：{due} 题")
    lines.append("最近 48 小时岗位：" + ("、".join(f"{LIGHT_ICON.get(j['light'], '⚪')} {j['n']}" for j in jobs) or "无"))
    lines.append("指令：批准 N / 拒绝 N / 今日 / 雷达 / 背调 公司名 / 面试 日期 / 面试结束")
    return "\n".join(lines)


def _set_interview_date(value):
    p = load_profile()
    p["interview_date"] = value
    with open(PROFILE, "w", encoding="utf-8") as f:
        json.dump(p, f, ensure_ascii=False, indent=2)


def _process_command(con, m, spawn):
    """返回 (action, 回复主题, 回复正文)。主题为 None 表示不回信。"""
    kind, arg = mailcmd.parse_command(m["command"])
    if kind == "task" and not m.get("is_reply"):
        # 自由文本只有作为对 coach 邮件的回复才转交 Hermes；其他内容静默忽略，不回信
        return "task_refused_not_reply", None, None
    prefix = "Re: " + (f"[{m['subject']}] " if m["subject"] else "")
    # 回复审批邮件但没写编号：从标题里的【待批准 #N】取
    if kind in ("approve", "reject") and not arg["id"]:
        sm = re.search(r"#(\d+)", m.get("raw_subject") or "")
        if sm:
            arg["id"] = int(sm.group(1))
        else:
            return (f"{kind}:no_id", None,
                    "没找到审批编号。请写「批准 N」或「拒绝 N」（N 是邮件标题里 # 后面的数字）。")
    if kind == "approve":
        r = con.execute("SELECT * FROM approvals WHERE id=?", (arg["id"],)).fetchone()
        if not r:
            return f"approve:{arg['id']}:missing", None, f"没有审批 #{arg['id']}。发「状态」查看待办。"
        if r["status"] != "pending":
            return f"approve:{arg['id']}:{r['status']}", None, f"#{arg['id']} 已经是 {r['status']}，不重复执行。"
        note = arg.get("note") or ""
        con.execute("UPDATE approvals SET status='approved', decision_note=?, decided_at=? WHERE id=?",
                    (note, now(), arg["id"]))
        con.commit()
        extra = json.loads(r["payload"] or "{}")
        extra["note"] = note
        tid, msg = _dispatch(con, r["kind"], extra, approval_id=r["id"], summary=r["summary"], spawn=spawn)
        return (f"approve:{arg['id']}", prefix + "已批准",
                f"已批准 #{arg['id']}：{r['summary']}" + (f"\n备注：{note}" if note else "") +
                f"\n任务 #{tid} 已创建。{msg}。执行结果会另行邮件通知。")
    if kind == "reject":
        r = con.execute("SELECT * FROM approvals WHERE id=?", (arg["id"],)).fetchone()
        if not r:
            return f"reject:{arg['id']}:missing", None, f"没有审批 #{arg['id']}。"
        if r["status"] != "pending":
            return f"reject:{arg['id']}:{r['status']}", None, \
                f"#{arg['id']} 已经是 {r['status']}，无法撤回。如需停止，请直接在 Hermes 里叫停。"
        con.execute("UPDATE approvals SET status='rejected', decision_note=?, decided_at=? WHERE id=?",
                    (arg.get("note") or "", now(), arg["id"]))
        con.commit()
        return f"reject:{arg['id']}", prefix + "已拒绝", f"已拒绝 #{arg['id']}：{r['summary']}。不会执行。"
    if kind == "status":
        return "status", prefix + "状态", _pending_text(con)
    if kind == "today":
        due = con.execute("SELECT q.q FROM mastery m JOIN questions q ON q.id=m.question_id "
                          "WHERE m.box>0 AND m.due_at<=? ORDER BY m.due_at LIMIT 8", (now(),)).fetchall()
        new = con.execute("SELECT COUNT(*) FROM mastery WHERE status='new'").fetchone()[0]
        return "today", prefix + "今日", f"今日到期 {len(due)} 题（未摸底 {new} 题）\n" + \
            "\n".join(f"  - {r['q'][:40]}" for r in due)
    if kind == "interview":
        _set_interview_date(arg["date"])
        return "interview", prefix + "面试已登记", \
            f"已记录面试日期 {arg['date']}，排计划时按冲刺模式处理。面试完发「面试结束」。"
    if kind == "interview_off":
        _set_interview_date(None)
        return "interview_off", prefix + "已恢复持续模式", "面试日期已清除，回到持续模式。"
    if kind in ("radar", "vet", "task"):
        extra = arg or {}
        tid, msg = _dispatch(con, kind, extra, spawn=spawn)
        what = {"radar": "岗位雷达", "vet": f"背调「{extra.get('company')}」", "task": "请求"}[kind]
        return f"{kind}:{tid}", prefix + "已安排", f"已安排{what}，任务 #{tid}。{msg}。结果会另行邮件通知。"
    return "unknown", prefix + "指令未识别", _pending_text(con)


def cmd_mail_poll(args):
    """收信 → 解析 → 执行/派发 → 回信。计划任务每 5 分钟跑一次 --once。"""
    secrets = load_json(SECRETS) or {}
    con = connect()
    if args.mbox_file:                       # 离线测试：一个 .eml 文件
        with open(args.mbox_file, "rb") as f:
            raw = f.read()
        mails = [(0, int(hashlib.sha1(raw).hexdigest()[:8], 16), raw)]   # 每个文件一个伪 uid
    else:
        box = secrets.get("command_mailbox")
        if not box or not box.get("pass"):
            sys.exit("未配置指令邮箱：在 secrets.json 填 command_mailbox（host/user/pass）和 command_senders")
        if not box["pass"].isascii() or "填" in box["pass"]:
            sys.exit("授权码还没填。运行  python coach.py set-secret  在终端里输入（不回显）。")
        M = mailcmd.imap_connect(box.get("host", "imap.qq.com"), box["user"], box["pass"], box.get("port", 993))
        try:
            since_row = con.execute("SELECT value FROM kv WHERE key='mail_since'").fetchone()
            if since_row:
                since = float(since_row["value"])
                mails = mailcmd.fetch_since(M, since)
            else:
                # 首次启用：收件箱里的历史邮件一律标为已读、不处理、不回复
                since = time.time()
                con.execute("INSERT INTO kv(key, value) VALUES ('mail_since', ?)", (str(since),))
                con.commit()
                M.select("INBOX")
                typ, data = M.uid("search", None, "UNSEEN")
                uids = (data[0] or b"").split()
                for uid in uids:
                    M.uid("store", uid, "+FLAGS", "\\Seen")
                print(f"首次启用邮件通道：{len(uids)} 封历史邮件已标为已读、不处理；"
                      f"只处理 {datetime.fromtimestamp(since):%Y-%m-%d %H:%M} 之后到达的邮件。")
                mails = []
        finally:
            M.logout()
    senders = {a.lower() for a in secrets.get("command_senders", [])}
    if args.mbox_file:
        since = 0
    replies = 0
    for uidvalidity, uid, raw in mails:
        m = mailcmd.parse_message(raw)
        if con.execute("SELECT 1 FROM mail_log WHERE uidvalidity=? AND uid=?", (uidvalidity, uid)).fetchone():
            continue
        if (not args.mbox_file) and (not m["date"] or m["date"] < since):
            action, subj, body = ("skipped_no_date" if not m["date"] else "skipped_old"), None, None
        elif m["from"] not in senders:
            action, subj, body = "rejected_sender", None, None
        elif mailcmd.is_spoofed(m):
            action, subj, body = "rejected_spoofed", None, None
        else:
            action, subj, body = _process_command(con, m, args.spawn)
        if subj and replies >= 5:                 # 一次运行最多回 5 封，防止意外刷屏
            action, subj = action + "_reply_capped", None
        if subj:
            _smtp_send(subj, body, to=[m["from"]], in_reply_to=m["message_id"] or None)
            replies += 1
        con.execute("INSERT OR IGNORE INTO mail_log(uidvalidity, uid, from_addr, subject, action, at) "
                    "VALUES (?,?,?,?,?,?)", (uidvalidity, uid, m["from"], m["subject"], action, now()))
        con.commit()
        print(f"{m['from']:<28} {m['command'][:30]!r:<34} -> {action}")
    print(f"处理 {len(mails)} 封邮件。")
    con.close()


def cmd_mail_test(args):
    secrets = load_json(SECRETS) or {}
    box = secrets.get("command_mailbox")
    if not box or not box.get("pass"):
        sys.exit("未配置 command_mailbox")
    if not box["pass"].isascii() or "填" in box["pass"]:
        sys.exit("授权码还没填。运行  python coach.py set-secret  在终端里输入（不回显）。")
    M = mailcmd.imap_connect(box.get("host", "imap.qq.com"), box["user"], box["pass"], box.get("port", 993))
    M.select("INBOX")
    typ, data = M.uid("search", None, "ALL")
    uids = (data[0] or b"").split()
    print(f"登录成功，收件箱 {len(uids)} 封。最近 3 封：")
    for uid in uids[-3:]:
        typ, d = M.uid("fetch", uid, "(BODY.PEEK[HEADER.FIELDS (SUBJECT FROM)])")
        hdr = d[0][1].decode("utf-8", errors="replace") if d and d and d[0] else ""
        msg = email.message_from_string(hdr)
        print("  " + mailcmd._decode(msg.get("Subject", "")) + "  |  " + mailcmd._decode(msg.get("From", "")))
    M.logout()


def cmd_set_secret(args):
    """不用编辑器填授权码：终端里输入不回显，同时写入 SMTP 和 IMAP 两处。"""
    secrets = load_json(SECRETS)
    if not secrets or not secrets.get("smtp"):
        sys.exit("secrets.json 不存在或格式不对，先从 secrets.example.json 复制一份")
    code = getpass.getpass("邮箱授权码（输入不回显，回车确认）: ").strip()
    if len(code) < 8:
        sys.exit("授权码太短，未保存")
    secrets["smtp"]["pass"] = code
    if secrets.get("command_mailbox"):
        secrets["command_mailbox"]["pass"] = code
    with open(SECRETS, "w", encoding="utf-8") as f:
        json.dump(secrets, f, ensure_ascii=False, indent=2)
    print(f"已保存到 {SECRETS}。现在运行  python coach.py mail-test  测试收发。")


def cmd_tasks(args):
    con = connect()
    if args.action == "next":
        r = con.execute("SELECT * FROM tasks WHERE status='pending' ORDER BY id LIMIT 1").fetchone()
        if not r:
            print("没有待执行任务。")
        else:
            con.execute("UPDATE tasks SET status='claimed', claimed_at=? WHERE id=?", (now(), r["id"]))
            con.commit()
            print(f"任务 #{r['id']}（{r['kind']}）\n\n{r['prompt']}")
    elif args.action == "done":
        con.execute("UPDATE tasks SET status='done', finished_at=?, result=? WHERE id=?",
                    (now(), args.result, args.id))
        con.execute("UPDATE approvals SET status='executed', executed_at=?, result=? WHERE id="
                    "(SELECT approval_id FROM tasks WHERE id=?)", (now(), args.result, args.id))
        con.commit()
        _smtp_send(f"【已完成 #{args.id}】任务执行结果", args.result or "（无摘要）")
        print(f"任务 #{args.id} 已标记完成。")
    else:
        for r in con.execute("SELECT * FROM tasks ORDER BY id DESC LIMIT 20"):
            print(f"#{r['id']:<4} {r['status']:<8} {r['kind']:<12} {r['prompt'][:60]}")
    con.close()


# ---------------------------------------------------------------------------

def main():
    p = argparse.ArgumentParser(prog="coach", description="求职副驾驶：题库 / 掌握度 / 岗位雷达")
    add_workspace_arg(p)
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="建/校验数据库").set_defaults(func=cmd_init)
    sub.add_parser("import-bank", help="导入题库：通用题库 + 工作区 05_题库/ 里的个人题库").set_defaults(func=cmd_import_bank)
    sub.add_parser("import-bank05", help="import-bank 的旧名字，保留兼容").set_defaults(func=cmd_import_bank)

    s = sub.add_parser("import-vault", help="导入 Obsidian 面试知识库")
    s.add_argument("--path", help="库目录，默认读 profile.json 的 sources.vault_path")
    s.set_defaults(func=cmd_import_vault)

    sub.add_parser("stats", help="题库与掌握度总览").set_defaults(func=cmd_stats)

    s = sub.add_parser("show", help="看一道题")
    s.add_argument("key", help="external_id（如 bank05:SQL-01、project:myapp:Q1、vault:13）或数字 id")
    s.set_defaults(func=cmd_show)

    s = sub.add_parser("export-cards", help="导出训练网页用的 JSON")
    s.add_argument("--out", help="输出文件，默认 <工作区>/coach/cards.json")
    s.set_defaults(func=cmd_export_cards)

    sub.add_parser("profile", help="打印个人情况").set_defaults(func=cmd_profile)

    s = sub.add_parser("add-jobs", help="岗位入库")
    s.add_argument("--file", required=True, help="岗位 JSON 数组文件")
    s.add_argument("--site", default="manual", help="来源站点，默认 manual")
    s.set_defaults(func=cmd_add_jobs)

    s = sub.add_parser("vet", help="背调打分")
    s.add_argument("--id", type=int, help="只给这一个岗位打分")
    s.add_argument("--facts", help='补充公司事实 JSON，如 {"insured_count": 12, "lawsuits": 0}')
    s.add_argument("--all", action="store_true", help="全部重算")
    s.set_defaults(func=cmd_vet)

    s = sub.add_parser("shortlist", help="岗位清单")
    s.add_argument("--light", help="逗号分隔：green,yellow")
    s.add_argument("--line", help="A 或 B")
    s.add_argument("--days", type=int, default=0, help="只看最近 N 天")
    s.add_argument("--limit", type=int, default=40)
    s.set_defaults(func=cmd_shortlist)

    s = sub.add_parser("greet", help="开场话术草稿")
    s.add_argument("id", type=int)
    s.add_argument("--to", choices=["tech", "hr"], default="tech")
    s.set_defaults(func=cmd_greet)

    s = sub.add_parser("set-status", help="更新岗位状态")
    s.add_argument("id", type=int)
    s.add_argument("status", choices=["inbox", "shortlisted", "applied", "interview", "rejected", "offer"])
    s.set_defaults(func=cmd_set_status)

    s = sub.add_parser("mail-daily", help="每日邮件")
    s.add_argument("--dry-run", action="store_true", help="只打印不发送")
    s.add_argument("--to", help="收件人，默认 secrets.json 的 to")
    s.set_defaults(func=cmd_mail_daily)

    s = sub.add_parser("mail-send", help="发一封邮件")
    s.add_argument("--subject", required=True)
    s.add_argument("--body", help="正文；或改用 --body-file")
    s.add_argument("--body-file", help="正文文件（UTF-8），适合多行表格")
    s.add_argument("--to", help="收件人，默认 secrets.json 的 to")
    s.set_defaults(func=cmd_mail_send)

    s = sub.add_parser("notify", help="Hermes 给用户发即时通知")
    s.add_argument("--subject", required=True)
    s.add_argument("--body")
    s.add_argument("--body-file")
    s.set_defaults(func=cmd_notify)

    s = sub.add_parser("approve-request", help="Hermes 登记一项待批准动作并邮件通知用户")
    s.add_argument("--kind", required=True, help="greet_batch / apply / other")
    s.add_argument("--summary", required=True, help="给用户看的一句话")
    s.add_argument("--payload", help='JSON，如 {"job_ids":[3,5,7]}')
    s.set_defaults(func=cmd_approve_request)

    s = sub.add_parser("approvals", help="审批列表")
    s.add_argument("--pending", action="store_true", help="只看待处理的")
    s.set_defaults(func=cmd_approvals)

    s = sub.add_parser("mail-poll", help="收信并处理指令")
    s.add_argument("--once", action="store_true", help="只跑一次（默认）")
    s.add_argument("--spawn", action="store_true", help="批准后立即用 hermes -z 拉起执行")
    s.add_argument("--mbox-file", help="离线测试：解析一个 .eml 文件")
    s.set_defaults(func=cmd_mail_poll)

    sub.add_parser("mail-test", help="测试指令邮箱登录").set_defaults(func=cmd_mail_test)

    sub.add_parser("set-secret", help="在终端里填授权码（不回显），不用编辑器").set_defaults(func=cmd_set_secret)

    s = sub.add_parser("tasks", help="Hermes 任务队列")
    s.add_argument("action", choices=["next", "done", "list"])
    s.add_argument("id", nargs="?", type=int)
    s.add_argument("result", nargs="?", help="done 时的结果摘要")
    s.set_defaults(func=cmd_tasks)

    for s in sub.choices.values():            # --workspace 也能写在子命令后面
        add_workspace_arg(s)

    args = p.parse_args()
    configure(getattr(args, "workspace", None))
    args.func(args)


if __name__ == "__main__":
    main()
