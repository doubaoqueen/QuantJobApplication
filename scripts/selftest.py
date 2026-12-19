#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
selftest.py - 用一套完全虚构的个人资料，把三个工具跑一遍，确认安装没问题。

会在系统临时目录里新建一个工作区（或用 --workspace 指定的空目录），写入虚构的
profile.json、项目答辩题库、投递名单、方向结论、简历和笔记库，然后依次运行：
  coach     建库 / 导入 / 打分 / 话术 / 邮件审批闭环
  drill     建卡组 / 起服务 / 调接口
  jobintel  导入 / 出报告
全程不联网、不发邮件（没有授权码时邮件只打印预览）。

用法:
  python scripts/selftest.py              # 跑完自动删除临时工作区
  python scripts/selftest.py --keep       # 保留临时工作区，方便看产物
退出码：0 = 全部通过；1 = 有步骤失败。
"""
import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))
COACH = os.path.join(HERE, "coach")
DRILL = os.path.join(HERE, "drill")
JOBINTEL = os.path.join(HERE, "jobintel")
PY = sys.executable

# ---- 虚构资料：地名、项目、数字都不代表任何真实的人 ----
PROFILE = {
    "education": {"current": "统招本科，已毕业", "hard_filters": ["硕士", "博士", "研究生"]},
    "location": {"current_city": "城市A", "relocate": False},
    "lines": {
        "A": {"name": "数据开发", "weight": 0.7, "anchor_project": "DemoApp",
              "pitch": "我独立做过一个订单管理系统", "link": "example.com/demo"},
        "B": {"name": "Java 后端", "weight": 0.3, "pitch": "我做过 Spring Boot 后端项目"},
    },
    "salary_floor": 8000,
    "salary_acceptable": 7000,
    "experience_years": 2,
    "skills": ["SQL", "Python", "Spring Boot"],
}

PROJECT_BANK = """# DemoApp 答辩题库（3 题 · 面试官视角）

## 一、系统架构与取舍

### Q1 ·【中级】为什么选 SQLite 而不是 MySQL？

**Q**：你这个数据量用 SQLite，后面怎么扩展？

**A 要点**：
- 单机、单用户、日增千行，SQLite 零运维。
- 出处：README「技术选型」一节。

**追问**：
- 数据量涨一百倍怎么办？

**红线**：没做过分库分表，不要说"做过水平拆分"。

### Q2 ·【初级】项目里最难的一个 bug 是什么？

**Q**：讲一个你印象最深的 bug。

**A 要点**：
- 时区处理错误导致日报日期偏移一天；修复后补了回归测试。

**追问**：
- 怎么发现的？

## 二、数据模型与存储

### Q3 ·【中级】表结构怎么设计的？

**Q**：核心表有哪几张？

**A 要点**：
- 三张表：订单、明细、客户；订单号做唯一键。

**追问**：
- 为什么不用复合主键？
"""

APPLICATION_LIST = """# 10 · W1 投递名单（示例）

> 用法：这是目标池，不是已确认在招的岗位。

## 0. 开场话术

**T1 · 找技术负责人**

> 您好，冒昧打扰。我做过一个订单管理系统，想请教您这边后端岗现在最看重哪块能力？

## 1. 名单

| # | 公司 | 岗位 |
|---|---|---|
| 1 | 某某公司 | 后端开发 |
"""

CONCLUSION = """# 03 · 方向结论（示例）

## 4. 缺口的处理

面试被问学历的标准答法：
> 我读的是成人本科，边工作边读完的。我知道学历不占优势，所以用项目补——我做的系统每天都在跑。

不解释、不卖惨、不撒谎，把话题拉回作品。
"""

RESUME = """# 简历 A · 示例

## 项目经历

### DemoApp · 订单管理系统（独立开发｜Python + SQLite）

- 从零做了一个订单管理系统，三张表、日增千行。
- 补了回归测试。

### 练习项目 · 个人主页（独立开发｜HTML）

- 一个静态个人主页。

## 教育经历

成人本科
"""

VAULT_NOTE = """---
qid: 1
title: 什么是索引
module: 01-基础
tags:
  - 数据库/索引
---
# 什么是索引

## 答案
B+ 树，加快查找。

## 通俗解释
像书的目录。

## 追问
Q：什么时候失效？
A：列上有函数。
"""

VAULT_CHECKLIST = """# 复习清单

- ⭐ [[01-示例题]]
"""

JD_SAMPLE = [
    {"source": "manual", "job_id": "s1", "title": "数据开发工程师", "company": "某公司", "city": "城市A",
     "text": "负责数仓建设，要求 SQL 和 Hive。", "keyword": "数据开发"},
    {"source": "manual", "job_id": "s2", "title": "Java 后端工程师", "company": "某公司", "city": "城市A",
     "text": "Spring Boot 微服务，MySQL，Redis。", "keyword": "Java"},
    {"source": "manual", "job_id": "s3", "title": "行政专员", "company": "某公司", "city": "城市B",
     "text": "负责办公用品采购。", "keyword": "行政"},
]

RESULTS = []

# 和通用题库同样写法的自建题库（非技术方向）：coach 和 drill 都要认
CUSTOM_BANK = """# 运营 面试题库

### OPS-01｜【高频】【中】复购率怎么看？

看口径：按下单用户算还是按下单次数算。

### OPS-02｜【中频】【易】内容更新频率怎么定？

看人手和平台节奏。
"""


def check(name, ok, detail=""):
    RESULTS.append(ok)
    print("  %s  %s%s" % ("PASS" if ok else "FAIL", name, ("  <- " + detail) if (detail and not ok) else ""))
    return ok


def run(args, cwd=None):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    p = subprocess.run([PY] + args, cwd=cwd, capture_output=True, env=env)
    return p.returncode, (p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace"))


def coach(ws, *a):
    return run([os.path.join(COACH, "coach.py"), "--workspace", ws] + list(a))


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def http(url, data=None):
    req = urllib.request.Request(
        url, data=json.dumps(data).encode("utf-8") if data is not None else None,
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))


def test_coach(ws):
    print("[coach]")
    rc, out = coach(ws, "profile")
    check("没有 profile.json 时给出明确提示", rc != 0 and "profile.example.json" in out, out[-300:])

    write(os.path.join(ws, "profile.json"), json.dumps(PROFILE, ensure_ascii=False, indent=2))
    write(os.path.join(ws, "05_题库", "DemoApp_答辩题库.md"), PROJECT_BANK)
    rc, out = coach(ws, "init")
    check("init", rc == 0, out[-300:])

    rc, out = coach(ws, "import-bank")
    check("import-bank：通用题库 110 题", rc == 0 and "解析 110 题" in out, out[-400:])
    check("import-bank：识别出项目答辩题库", "项目答辩题库: 解析 3 题" in out, out[-400:])
    rc, out = coach(ws, "show", "project:demoapp:Q1")
    check("项目题库归到主打项目所在的岗位线（A）", rc == 0 and "A线" in out, out[-300:])

    write(os.path.join(ws, "notes", "01-基础", "01-示例题.md"), VAULT_NOTE)
    write(os.path.join(ws, "notes", "复习清单.md"), VAULT_CHECKLIST)
    rc, out = coach(ws, "import-vault", "--path", os.path.join(ws, "notes"))
    check("import-vault：1 道编号题", rc == 0 and "解析 1 题" in out, out[-300:])

    rc, out = coach(ws, "stats")
    check("stats：114 题（110 + 3 + 1）", rc == 0 and "114 题" in out, out[-300:])

    rc, out = coach(ws, "show", "bank05:SQL-01")
    check("show bank05:SQL-01", rc == 0 and "ROW_NUMBER" in out, out[-300:])

    rc, out = coach(ws, "profile")
    check("profile：读出虚构画像", rc == 0 and "城市A" in out and "2 年" in out, out[-300:])

    rc, out = coach(ws, "add-jobs", "--file", os.path.join(COACH, "examples", "jobs.example.json"), "--site", "boss")
    check("add-jobs：3 个岗位入库", rc == 0 and "新增 3" in out, out[-300:])
    rc, out = coach(ws, "vet")
    check("vet：3 个岗位打分", rc == 0 and "背调 3 个岗位" in out, out[-300:])
    rc, out = coach(ws, "shortlist")
    check("shortlist", rc == 0 and "数据开发工程师" in out, out[-300:])
    rc, out = coach(ws, "vet", "--id", "2")
    check("vet --id：写明扣分理由", rc == 0 and "派遣" in out, out[-300:])

    rc, out = coach(ws, "greet", "1")
    check("greet：只提到 profile 里列过的技能", "SQL这块在项目里实际处理过" in out and "Hive" not in out, out[-400:])
    rc, out = coach(ws, "greet", "2", "--to", "hr")
    check("greet --to hr", rc == 0 and "还在招吗" in out and "我在城市A" in out, out[-400:])
    rc, out = coach(ws, "greet", "3")
    check("greet：测试岗走备线话术", rc == 0 and "测试岗还在招吗" in out and "Spring Boot 后端项目" in out, out[-400:])

    # 岗位在外地（岗位 3 在城市B，画像住在城市A）：不接受异地就不提城市，接受异地就写「可到×市到岗」。
    # 两种情况都不替使用者说「我在×市」。
    check("greet：外地岗 + 不接受异地，不写城市", "我在" not in out and "到岗" not in out, out[-400:])
    moved = dict(PROFILE, location=dict(PROFILE["location"], relocate=True))
    write(os.path.join(ws, "profile.json"), json.dumps(moved, ensure_ascii=False, indent=2))
    rc, out = coach(ws, "greet", "3")
    check("greet：外地岗 + 接受异地，写「可到城市B到岗」", "可到城市B到岗" in out and "我在" not in out, out[-400:])
    write(os.path.join(ws, "profile.json"), json.dumps(PROFILE, ensure_ascii=False, indent=2))

    rc, out = coach(ws, "shortlist", "--light", "green,yellow")
    check("shortlist --light green,yellow：只列这两种灯", rc == 0 and "数据开发工程师" in out and "🔴" not in out,
          out[-400:])

    rc, out = coach(ws, "set-status", "1", "applied")
    check("set-status", rc == 0 and "applied" in out, out[-300:])
    rc, out = coach(ws, "export-cards")
    cards_path = os.path.join(ws, "coach", "cards.json")
    check("export-cards：写到工作区", rc == 0 and os.path.exists(cards_path), out[-300:])

    # 邮件审批闭环：没有授权码 -> 只打印预览，不会真的发信
    write(os.path.join(ws, "secrets.json"), json.dumps({"command_senders": ["me@example.com"]}))
    rc, out = coach(ws, "approve-request", "--kind", "greet_batch", "--summary", "向 2 家公司发打招呼",
                    "--payload", '{"job_ids":[1,3]}')
    check("approve-request：登记并打印邮件预览", rc == 0 and "审批 #1 已登记" in out and "邮件预览" in out, out[-400:])
    rc, out = coach(ws, "mail-poll", "--mbox-file", os.path.join(COACH, "examples", "mail_stranger.eml"))
    check("mail-poll：白名单之外的发件人被拒绝", rc == 0 and "rejected_sender" in out, out[-400:])
    rc, out = coach(ws, "mail-poll", "--mbox-file", os.path.join(COACH, "examples", "mail_approve.eml"))
    check("mail-poll：白名单发件人的批准生效", rc == 0 and "approve:1" in out, out[-500:])
    rc, out = coach(ws, "tasks", "next")
    check("tasks next：领到已批准的任务", rc == 0 and "greet_batch" in out, out[-300:])
    rc, out = coach(ws, "tasks", "done", "1", "已完成")
    check("tasks done", rc == 0 and "已标记完成" in out, out[-300:])
    rc, out = coach(ws, "mail-poll", "--mbox-file", os.path.join(COACH, "examples", "mail_approve.eml"))
    check("同一封邮件不会处理两次", "approve:1" not in out, out[-300:])


def test_drill(ws):
    print("[drill]")
    write(os.path.join(ws, "10_W1投递名单.md"), APPLICATION_LIST)
    write(os.path.join(ws, "03_方向结论.md"), CONCLUSION)
    write(os.path.join(ws, "简历A_示例.md"), RESUME)
    write(os.path.join(ws, "05_题库", "运营_面试题库.md"), CUSTOM_BANK)

    rc, out = run([os.path.join(DRILL, "build_decks.py"), "--workspace", ws])
    decks_path = os.path.join(ws, "drill", "decks.json")
    ok = rc == 0 and os.path.exists(decks_path)
    decks_list = []
    if ok:
        with open(decks_path, "r", encoding="utf-8") as f:
            decks_list = json.load(f)["decks"]
    decks = {d["id"]: len(d["cards"]) for d in decks_list}
    named = ("data", "scripts", "edu", "stories")
    project_decks = [n for k, n in decks.items() if k not in named and not k.startswith("custom-")]
    custom = [d for d in decks_list if d["id"].startswith("custom-")]
    check("build_decks：通用题库 110 张", ok and decks.get("data") == 110, out[-400:])
    check("build_decks：项目答辩题库单独成一个卡组（3 张）", project_decks == [3],
          json.dumps(decks, ensure_ascii=False))
    check("build_decks：自建的通用格式题库也各成一个卡组（2 张，卡片 id 带题号）",
          len(custom) == 1 and [c["id"] for c in custom[0]["cards"]][0].endswith("-OPS-01")
          and len(custom[0]["cards"]) == 2, json.dumps(decks, ensure_ascii=False))
    check("build_decks：话术 / 缺口话术 / 项目故事都收齐",
          decks.get("scripts") == 1 and decks.get("edu") == 1 and decks.get("stories") == 3,
          json.dumps(decks, ensure_ascii=False))

    port = free_port()
    proc = subprocess.Popen([PY, os.path.join(DRILL, "server.py"), "--workspace", ws,
                             "--port", str(port), "--local"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        base = "http://127.0.0.1:%d" % port
        health = None
        for _ in range(50):
            try:
                health = http(base + "/api/health")
                break
            except Exception:
                time.sleep(0.2)
        check("server：启动并响应 /api/health", bool(health and health.get("ok")), str(health))
        if health:
            listing = http(base + "/api/decks")
            check("server：/api/decks 列出卡组", listing["total_cards"] == 120, json.dumps(listing, ensure_ascii=False)[:300])
            cards = http(base + "/api/cards?deck=data&limit=2")
            check("server：/api/cards 取卡", cards["count"] == 2 and cards["cards"][0]["id"] == "db-SQL-01",
                  json.dumps(cards, ensure_ascii=False)[:300])
            res = http(base + "/api/review", {"card_id": "db-SQL-01", "deck_id": "data", "rating": "known"})
            check("server：/api/review 记录复习", res.get("ok") and res.get("box") == 1, json.dumps(res))
            stats = http(base + "/api/stats")
            check("server：/api/stats 统计到今天的复习", stats["reviewed_today"] == 1, json.dumps(stats)[:300])
    finally:
        proc.terminate()
        try:
            proc.wait(5)
        except Exception:
            proc.kill()


def test_jobintel(ws):
    print("[jobintel]")
    sample = os.path.join(ws, "jobintel", "sample.json")
    write(sample, json.dumps(JD_SAMPLE, ensure_ascii=False))
    rc, out = run([os.path.join(JOBINTEL, "jobintel.py"), "import", "--file", sample, "--workspace", ws])
    check("import：3 条 JD", rc == 0 and "new=3" in out, out[-300:])
    rc, out = run([os.path.join(JOBINTEL, "jobintel.py"), "stats", "--workspace", ws])
    check("stats", rc == 0 and "jobs: 3" in out, out[-300:])
    rc, out = run([os.path.join(JOBINTEL, "jobintel.py"), "report", "--workspace", ws])
    report = os.path.join(ws, "jobintel", "reports", "report.md")
    text = ""
    if os.path.exists(report):
        with open(report, "r", encoding="utf-8") as f:
            text = f.read()
    check("report：写到工作区，非技术岗被过滤", rc == 0 and "tech filter: 3 -> 2" in out, out[-300:])
    check("report：「你是否有」读的是 profile.skills", "| SQL |" in text and "有 |" in text, text[:600])


def main():
    ap = argparse.ArgumentParser(description="job-prep 自检：用虚构资料把三个工具跑一遍")
    ap.add_argument("--workspace", default=None, help="用一个空目录当工作区（默认在临时目录里新建）")
    ap.add_argument("--keep", action="store_true", help="跑完保留工作区")
    args = ap.parse_args()

    if args.workspace:
        ws = os.path.abspath(args.workspace)
        os.makedirs(ws, exist_ok=True)
        cleanup = False
    else:
        ws = tempfile.mkdtemp(prefix="jobprep-selftest-")
        cleanup = not args.keep
    print("工作区:", ws)
    try:
        test_coach(ws)
        test_drill(ws)
        test_jobintel(ws)
    finally:
        if cleanup:
            shutil.rmtree(ws, ignore_errors=True)
    passed = sum(1 for r in RESULTS if r)
    print("-" * 60)
    print("%d / %d 项通过%s" % (passed, len(RESULTS), "" if cleanup else "；工作区保留在 " + ws))
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
