#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
jobintel - 招聘 JD 采集与分析工具（零依赖，仅标准库）

用法:
  python jobintel.py collect --keywords Java,Python --pages 3
  python jobintel.py collect --sources netease --keywords 数据开发 --pages 5
  python jobintel.py import --file raw.json
  python jobintel.py report --out reports/report.md
  python jobintel.py stats

数据来源:
  tencent  腾讯社会招聘公开接口
  netease  网易社会招聘公开接口
可扩展: 在 COLLECTORS 里加一个函数即可。
"""
import argparse
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
SKILLS_PATH = os.path.join(BASE, "skills.json")
sys.path.insert(0, os.path.dirname(BASE))
from jobprep_common import add_workspace_arg, ensure_workspace, find_workspace  # noqa: E402

# jobs.db 和报告属于个人数据，放在工作区（默认：技能目录下的 workspace/，已被 .gitignore 排除）。
# main() 解析 --workspace 之后调用 configure() 给这几个变量赋值。
WORKSPACE = DATA_DIR = DB_PATH = None


def configure(ws):
    global WORKSPACE, DATA_DIR, DB_PATH
    WORKSPACE = ensure_workspace(find_workspace(ws))
    DATA_DIR = os.path.join(WORKSPACE, "jobintel", "data")
    DB_PATH = os.path.join(DATA_DIR, "jobs.db")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")


def load_json(path, default=None):
    if not path or not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8-sig") as f:      # 记事本保存的 JSON 带 BOM，要容忍
        return json.load(f)


def my_skills():
    """报告里「你是否有」这一列的依据：工作区 profile.json 的 skills。
    旧版把这份清单放在 jobintel/config.json 的 my_skills，这里继续认它。"""
    skills = (load_json(os.path.join(WORKSPACE, "profile.json"), {}) or {}).get("skills")
    if skills is None:
        skills = (load_json(os.path.join(WORKSPACE, "jobintel", "config.json"), {}) or {}).get("my_skills") or []
    return list(skills)


def http_get(url, headers=None, timeout=25, retries=2):
    h = {"User-Agent": UA, "Accept-Encoding": "identity"}
    if headers:
        h.update(headers)
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                try:
                    return json.loads(raw.decode("utf-8"))
                except Exception:
                    return raw.decode("utf-8", "ignore")
        except Exception as e:
            last = e
            time.sleep(1.0 + i)
    raise RuntimeError("GET failed: %s (%s)" % (url, last))


def http_post(url, body, headers=None, timeout=25, retries=2):
    h = {"User-Agent": UA, "Content-Type": "application/json",
         "Accept-Encoding": "identity"}
    if headers:
        h.update(headers)
    data = body.encode("utf-8") if isinstance(body, str) else body
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, data=data, headers=h, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:
            last = e
            time.sleep(1.0 + i)
    raise RuntimeError("POST failed: %s (%s)" % (url, last))


# ---------------------------------------------------------------- collectors

def collect_tencent(keyword, pages, sleep):
    out = []
    for page in range(1, pages + 1):
        url = ("https://careers.tencent.com/tencentcareer/api/post/Query"
               "?timestamp=%d&countryId=&cityId=&bgIds=&productId=&categoryId="
               "&parentCategoryId=&attrId=&keyword=%s&pageIndex=%d&pageSize=10"
               "&language=zh-cn&area=cn" % (int(time.time() * 1000),
                                             urllib.parse.quote(keyword), page))
        data = http_get(url, headers={"Referer": "https://careers.tencent.com/"})
        posts = (((data or {}).get("Data") or {}).get("Posts")) or []
        if not posts:
            break
        for p in posts:
            out.append({
                "source": "tencent",
                "job_id": str(p.get("PostId") or p.get("RecruitPostId") or ""),
                "title": p.get("RecruitPostName") or "",
                "company": p.get("ComName") or "腾讯",
                "city": p.get("LocationName") or "",
                "category": p.get("CategoryName") or "",
                "education": "",
                "work_years": p.get("RequireWorkYearsName") or "",
                "text": (p.get("Responsibility") or ""),
                "url": p.get("PostURL") or "",
                "updated_at": p.get("LastUpdateTime") or "",
                "keyword": keyword,
            })
        time.sleep(sleep)
    return out


def collect_netease(keyword, pages, sleep):
    out = []
    for page in range(1, pages + 1):
        body = json.dumps({"keyword": keyword, "pageIndex": page, "pageSize": 10})
        data = http_post("https://hr.163.com/api/hr163/position/queryPage", body,
                         headers={"Referer": "https://hr.163.com/"})
        lst = (((data or {}).get("data") or {}).get("list")) or []
        if not lst:
            break
        for p in lst:
            out.append({
                "source": "netease",
                "job_id": str(p.get("id") or ""),
                "title": p.get("name") or "",
                "company": "网易",
                "city": ",".join(p.get("workPlaceNameList") or []),
                "category": p.get("firstPostTypeName") or "",
                "education": p.get("reqEducationName") or "",
                "work_years": p.get("reqWorkYearsName") or "",
                "text": ((p.get("requirement") or "") + "\n" + (p.get("description") or "")),
                "url": p.get("beeUrl") or "",
                "updated_at": str(p.get("updateTime") or ""),
                "keyword": keyword,
            })
        time.sleep(sleep)
    return out


COLLECTORS = {"tencent": collect_tencent, "netease": collect_netease}


# ---------------------------------------------------------------- database

def db():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""CREATE TABLE IF NOT EXISTS jobs (
        source TEXT, job_id TEXT, title TEXT, company TEXT, city TEXT,
        category TEXT, education TEXT, work_years TEXT, text TEXT,
        url TEXT, updated_at TEXT, keyword TEXT, fetched_at TEXT,
        PRIMARY KEY (source, job_id))""")
    return conn


def save(rows):
    conn = db()
    now = datetime.now().isoformat(timespec="seconds")
    new = 0
    for r in rows:
        cur = conn.execute("SELECT 1 FROM jobs WHERE source=? AND job_id=?",
                           (r["source"], r["job_id"]))
        if cur.fetchone() is None:
            new += 1
        conn.execute("""INSERT OR REPLACE INTO jobs
            (source,job_id,title,company,city,category,education,work_years,text,url,updated_at,keyword,fetched_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (r["source"], r["job_id"], r["title"], r["company"], r["city"],
                      r["category"], r["education"], r["work_years"], r["text"],
                      r["url"], r["updated_at"], r["keyword"], now))
    conn.commit()
    total = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    conn.close()
    return new, total


def load_jobs():
    conn = db()
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute("SELECT * FROM jobs")]
    conn.close()
    return rows


# ---------------------------------------------------------------- skills

def load_skills():
    cfg = load_json(SKILLS_PATH, {"skills": []})
    matchers = []
    for s in cfg.get("skills", []):
        names = [s["name"]] + list(s.get("aliases") or [])
        pats = []
        for n in names:
            esc = re.escape(n)
            if re.match(r"^[A-Za-z0-9 +#./-]+$", n):
                pats.append(r"(?<![A-Za-z0-9])" + esc + r"(?![A-Za-z0-9])")
            else:
                pats.append(esc)
        matchers.append({
            "name": s["name"],
            "category": s.get("category") or "其他",
            "regex": re.compile("|".join(pats), re.IGNORECASE),
        })
    return matchers


def extract_skills(text, matchers):
    if not text:
        return []
    return [m["name"] for m in matchers if m["regex"].search(text)]


# ---------------------------------------------------------------- report

def pct(a, b):
    return 0 if not b else round(100.0 * a / b, 1)


def build_report(jobs, matchers, my_skills):
    total = len(jobs)
    lines = []
    A = lines.append
    A("# 招聘 JD 技能分析报告")
    A("")
    A("> 生成时间：%s　样本量：%d 条 JD" % (datetime.now().strftime("%Y-%m-%d %H:%M"), total))
    A("")

    by_source = {}
    for j in jobs:
        by_source[j["source"]] = by_source.get(j["source"], 0) + 1
    A("## 1. 数据概览")
    A("")
    A("| 来源 | 条数 |")
    A("|---|---|")
    for k, v in sorted(by_source.items(), key=lambda x: -x[1]):
        A("| %s | %d |" % (k, v))
    A("")

    by_kw = {}
    for j in jobs:
        by_kw.setdefault(j.get("keyword") or "未标注", []).append(j)
    A("| 关键词 | 条数 |")
    A("|---|---|")
    for k, v in sorted(by_kw.items(), key=lambda x: -len(x[1])):
        A("| %s | %d |" % (k, len(v)))
    A("")

    counts = {}
    for j in jobs:
        for s in set(extract_skills(j["text"], matchers)):
            counts[s] = counts.get(s, 0) + 1
    cat_of = {m["name"]: m["category"] for m in matchers}
    ranked = sorted(counts.items(), key=lambda x: -x[1])

    A("## 2. 技能出现频率（Top 40）")
    A("")
    A("> 覆盖率 = 提到该技能的 JD 数 / 总 JD 数。样本只含腾讯、网易社招，偏向大厂，绝对值不可外推。")
    A("")
    A("| # | 技能 | 类别 | 提及数 | 覆盖率 | 你是否有 |")
    A("|---|---|---|---|---|---|")
    my = set(x.lower() for x in my_skills)
    for i, (name, c) in enumerate(ranked[:40], 1):
        A("| %d | %s | %s | %d | %.1f%% | %s |" % (
            i, name, cat_of.get(name, ""), c, pct(c, total),
            "有" if name.lower() in my else "缺"))
    A("")

    A("## 3. 技能缺口（高频但你没有）")
    A("")
    gaps = [(n, c) for n, c in ranked if n.lower() not in my and c >= max(2, total // 20)]
    A("| 技能 | 类别 | 提及数 | 覆盖率 |")
    A("|---|---|---|---|")
    for n, c in gaps[:25]:
        A("| %s | %s | %d | %.1f%% |" % (n, cat_of.get(n, ""), c, pct(c, total)))
    if not gaps:
        A("| （无） | | | |")
    A("")

    cats = {}
    for n, c in counts.items():
        k = cat_of.get(n, "其他")
        cats[k] = cats.get(k, 0) + c
    A("## 4. 按类别汇总")
    A("")
    A("| 类别 | 提及总次数 |")
    A("|---|---|")
    for k, v in sorted(cats.items(), key=lambda x: -x[1]):
        A("| %s | %d |" % (k, v))
    A("")

    edu = {}
    yrs = {}
    cities = {}
    for j in jobs:
        if j.get("education"):
            edu[j["education"]] = edu.get(j["education"], 0) + 1
        if j.get("work_years"):
            yrs[j["work_years"]] = yrs.get(j["work_years"], 0) + 1
        for c in re.split(r"[,，/]", j.get("city") or ""):
            c = c.strip()
            if c:
                cities[c] = cities.get(c, 0) + 1
    A("## 5. 学历 / 经验 / 城市分布")
    A("")
    A("**学历**（仅网易提供该字段）")
    A("")
    A("| 学历要求 | 条数 |")
    A("|---|---|")
    for k, v in sorted(edu.items(), key=lambda x: -x[1])[:12]:
        A("| %s | %d |" % (k, v))
    A("")
    A("**经验**")
    A("")
    A("| 经验要求 | 条数 |")
    A("|---|---|")
    for k, v in sorted(yrs.items(), key=lambda x: -x[1])[:12]:
        A("| %s | %d |" % (k, v))
    A("")
    A("**城市 Top 15**")
    A("")
    A("| 城市 | 条数 |")
    A("|---|---|")
    for k, v in sorted(cities.items(), key=lambda x: -x[1])[:15]:
        A("| %s | %d |" % (k, v))
    A("")

    A("## 6. 按关键词看技能（每个关键词 Top 8）")
    A("")
    for kw, js in sorted(by_kw.items(), key=lambda x: -len(x[1])):
        c2 = {}
        for j in js:
            for s in set(extract_skills(j["text"], matchers)):
                c2[s] = c2.get(s, 0) + 1
        top = sorted(c2.items(), key=lambda x: -x[1])[:8]
        A("**%s**（%d 条）：%s" % (kw, len(js), "、".join("%s(%d)" % t for t in top)))
        A("")

    return "\n".join(lines)


# ---------------------------------------------------------------- cli

def cmd_collect(args):
    keywords = [k.strip() for k in args.keywords.split(",") if k.strip()]
    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    all_rows = []
    for src in sources:
        fn = COLLECTORS.get(src)
        if not fn:
            print("[skip] unknown source:", src)
            continue
        for kw in keywords:
            try:
                rows = fn(kw, args.pages, args.sleep)
            except Exception as e:
                print("[fail] %s / %s : %s" % (src, kw, e))
                continue
            all_rows.extend(rows)
            print("[ok] %s / %s : %d" % (src, kw, len(rows)))
    new, total = save(all_rows)
    print("saved: new=%d, fetched=%d, db_total=%d" % (new, len(all_rows), total))


def cmd_import(args):
    data = load_json(args.file)
    if isinstance(data, dict):
        data = data.get("jobs") or []
    rows = []
    for r in data:
        rows.append({
            "source": r.get("source") or "manual",
            "job_id": str(r.get("job_id") or r.get("id") or abs(hash(json.dumps(r, sort_keys=True)))),
            "title": r.get("title") or r.get("name") or "",
            "company": r.get("company") or "",
            "city": r.get("city") or "",
            "category": r.get("category") or "",
            "education": r.get("education") or "",
            "work_years": r.get("work_years") or "",
            "text": r.get("text") or r.get("requirement") or r.get("description") or "",
            "url": r.get("url") or "",
            "updated_at": r.get("updated_at") or "",
            "keyword": r.get("keyword") or "",
        })
    new, total = save(rows)
    print("imported: new=%d, db_total=%d" % (new, total))


TECH_OK = re.compile(r"(开发|后端|服务端|工程师|研发|架构|数据|测试|运维|SRE|算法工程)", re.IGNORECASE)
TECH_NO = re.compile(r"(美术|动画|原画|运营|产品经理|设计|市场|销售|HR|人力|财务|法务|行政|客服)", re.IGNORECASE)


def tech_filter(job):
    t = job.get("title") or ""
    if TECH_NO.search(t):
        return False
    return bool(TECH_OK.search(t))


def cmd_report(args):
    matchers = load_skills()
    jobs = load_jobs()
    raw_n = len(jobs)
    jobs = [j for j in jobs if tech_filter(j)]
    print("tech filter: %d -> %d" % (raw_n, len(jobs)))
    if not jobs:
        print("no data, run collect first")
        return
    md = build_report(jobs, matchers, my_skills())
    out = args.out or os.path.join(WORKSPACE, "jobintel", "reports", "report.md")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(md)
    print("report written:", out, "jobs=", len(jobs))


def cmd_stats(args):
    jobs = load_jobs()
    print("jobs:", len(jobs))
    src = {}
    for j in jobs:
        src[j["source"]] = src.get(j["source"], 0) + 1
    print("by source:", src)


def main():
    p = argparse.ArgumentParser(description="jobintel - 招聘 JD 采集与分析")
    add_workspace_arg(p)
    sub = p.add_subparsers(dest="cmd")

    c = sub.add_parser("collect")
    add_workspace_arg(c)
    c.add_argument("--keywords", default="Java,Python,数据开发")
    c.add_argument("--sources", default="tencent,netease")
    c.add_argument("--pages", type=int, default=3)
    c.add_argument("--sleep", type=float, default=0.5)
    c.set_defaults(func=cmd_collect)

    i = sub.add_parser("import")
    add_workspace_arg(i)
    i.add_argument("--file", required=True)
    i.set_defaults(func=cmd_import)

    r = sub.add_parser("report")
    add_workspace_arg(r)
    r.add_argument("--out", default=None)
    r.set_defaults(func=cmd_report)

    s = sub.add_parser("stats")
    add_workspace_arg(s)
    s.set_defaults(func=cmd_stats)

    args = p.parse_args()
    if not getattr(args, "func", None):
        p.print_help()
        return
    configure(getattr(args, "workspace", None))
    args.func(args)


if __name__ == "__main__":
    main()
