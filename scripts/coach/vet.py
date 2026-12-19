#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
vet.py - 岗位背调打分。纯规则，不调模型，同样的输入永远得到同样的分。

Hermes 负责"查事实"（读 JD、查公司），这里负责"按规则算分"：
  红灯 = 直接不投（学历硬过滤 / 风险词 / 薪资低于可接受底线）
  黄灯 = 可以投但要留意（派遣驻场、要经验、微型公司、分数不够）
  绿灯 = 放心投
分数从 40 起算，加分项合计最多 +60，扣分项见 vet_job()。
"""
import re
from datetime import datetime

# 默认的岗位线关键词（只看标题 + JD 前 300 字）。
# profile.json 的 lines.<线>.keywords 没写时才用它；内置的是「数据 / Python」和「Java / 测试」两条线的常见词。
LINE_KEYWORDS = {
    "A": ["数据开发", "数据工程", "ETL", "数仓", "数据仓库", "数据平台", "Python后端", "Python 后端",
          "Python开发", "大数据开发", "Flink", "Spark", "Hive", "数据运维"],
    "B": ["Java", "java", "后端开发", "测试开发", "自动化测试", "测试工程师", "功能测试", "Spring",
          "微服务"],
}

# 学历要求里这些词算"友好"。红灯词不在这里：红灯只认 profile.json 的 education.hard_filters，
# 代码里不内置任何学历假设（本科还是硕士、在不在读，因人而异）。
EDU_FRIENDLY = ["不限", "大专", "专科", "高中", "中专", "初中", "中职"]

RISK_RED = ["培训贷", "押金", "保证金", "扣证件", "扣押证件", "先交钱", "包就业", "认证费",
            "服装费", "入职费", "体检费", "学费"]
RISK_YELLOW = ["派遣", "驻场", "劳务"]

EXP_FRESH = ["不限", "应届", "在校生", "经验不限", "1年以内", "无需经验"]


def detect_line(title, jd_text="", lines=None):
    """判断岗位属于哪条线。lines 传 profile.json 的 lines（每条线可带 keywords 列表）；
    没传、或某条线没写 keywords 时，用内置的默认关键词。返回线名、'both' 或 None。"""
    text = (title or "") + " " + (jd_text or "")[:300]
    keys = [k for k, v in (lines or {}).items() if isinstance(v, dict)] or ["A", "B"]
    matched = []
    for k in keys:
        words = ((lines or {}).get(k) or {}).get("keywords") or LINE_KEYWORDS.get(k) or []
        if any(w in text for w in words):
            matched.append(k)
    if len(matched) == 1:
        return matched[0]
    if len(matched) > 1:
        return "both"
    return None


WORKDAYS_PER_MONTH = 21.75       # 日薪折算月薪用
HOURS_PER_DAY = 8


def parse_salary(s):
    """把薪资文本解析成统一口径，返回 dict 或 None。

    支持：5-8K / 5K-8K / 6000-9000元 / 4-6K·14薪 / 250-300元/天 / 100-150元/小时 / 25-35万/年。
    返回 {lo, hi, unit, months, raw}：lo/hi 是**折算后的月薪均值（K）**；
    unit = month/day/hour/year；months = 13/14 薪时的发薪月数。
    '面议' 或解析不出 -> None。
    """
    if not s:
        return None
    raw = s.replace(" ", "")
    if "面议" in raw:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*[kK千]?", raw)
    if not m:
        return None
    # 区间：4-6K / 250-300元/天
    mr = re.search(r"(\d+(?:\.\d+)?)\s*[kK千]?\s*[-~—–至到]\s*(\d+(?:\.\d+)?)", raw)
    if mr:
        lo, hi = float(mr.group(1)), float(mr.group(2))
    else:
        lo = hi = float(m.group(1))

    if re.search(r"/\s*(天|日)|每天|日薪", raw):
        unit = "day"
        lo, hi = lo * WORKDAYS_PER_MONTH / 1000, hi * WORKDAYS_PER_MONTH / 1000
    elif re.search(r"/\s*(小时|时)|每小时|时薪", raw):
        unit = "hour"
        lo, hi = lo * HOURS_PER_DAY * WORKDAYS_PER_MONTH / 1000, hi * HOURS_PER_DAY * WORKDAYS_PER_MONTH / 1000
    elif re.search(r"/\s*年|年薪|每年", raw):
        unit = "year"
        if "万" in raw:
            lo, hi = lo * 10 / 12, hi * 10 / 12
        elif re.search(r"[kK千]", raw):
            lo, hi = lo / 12, hi / 12
        else:
            lo, hi = lo / 12 / 1000, hi / 12 / 1000      # 元/年
    else:
        unit = "month"
        if "万" in raw:
            lo, hi = lo * 10, hi * 10
        elif re.search(r"[kK千]", raw):
            pass
        elif hi > 100:                                     # 纯元单位（6000-9000元）
            lo, hi = lo / 1000, hi / 1000

    months = 12
    mm = re.search(r"(\d{1,2})\s*薪", raw)
    if mm:
        months = int(mm.group(1))
        if months != 12:
            lo, hi = lo * months / 12, hi * months / 12
    return {"lo": lo, "hi": hi, "unit": unit, "months": months, "raw": s}


def parse_exp(s):
    """经验要求 -> (最低年限, 是否友好)。'经验不限' -> (0, True)；'3-5年' -> (3, False)。
    '1-3年' 的最低年限是 1，不算"友好"（由 vet_job 扣分）。"""
    if not s or any(k in s for k in EXP_FRESH):
        return 0, True
    m = re.search(r"(\d+)\s*-\s*(\d+)\s*年", s)
    if m:
        return int(m.group(1)), int(m.group(1)) == 0
    m = re.search(r"(\d+)\s*年", s)
    if m:
        return int(m.group(1)), int(m.group(1)) == 0
    return None, None


def vet_job(job, profile, facts=None):
    """job: dict(title, company, salary, city, education_req, experience_req, jd_text, company_type, line)
    返回 {"light", "score", "flags":[{level,text}], "line", "vetted_at"}"""
    facts = facts or {}
    flags, score = [], 40

    def add(level, text, delta=0):
        nonlocal score
        flags.append({"level": level, "text": text})
        score += delta

    # 1. 学历（最重要的硬过滤）
    edu = (job.get("education_req") or "").strip()
    hard = list((profile.get("education") or {}).get("hard_filters") or [])
    hit = [h for h in hard if h in edu]
    hit = [h for h in hit if not any(h != o and h in o for o in hit)]   # 去掉被更长命中词包含的短词
    if hit:
        add("red", f"学历要求「{edu}」命中硬过滤：{'、'.join(hit)}", -100)
    elif any(k in edu for k in EDU_FRIENDLY):
        add("ok", f"学历要求友好：「{edu}」", 15)
    elif edu:
        add("info", f"学历要求未识别：「{edu}」——投之前人工确认", 0)
    else:
        add("info", "JD 未写学历要求——投之前人工确认", 0)

    # 2. 风险词
    blob = " ".join([job.get("company") or "", job.get("jd_text") or ""])
    for k in RISK_RED:
        if k in blob:
            add("red", f"命中风险词「{k}」", -100)
    for k in RISK_YELLOW:
        if k in blob:
            add("yellow", f"含「{k}」字样——确认是项目外包还是人力派遣", -15)
    if "培训" in (job.get("company") or ""):
        add("yellow", "公司名含「培训」，疑似培训机构", -10)

    # 3. 岗位线
    line = job.get("line") or detect_line(job.get("title"), job.get("jd_text"), profile.get("lines"))
    weights = {k: v["weight"] for k, v in (profile.get("lines") or {}).items() if isinstance(v, dict)}
    if line in weights:
        add("ok", f"方向匹配 {line} 线（{profile['lines'][line].get('name', '')}）", 15 if weights[line] >= 0.5 else 10)
    elif line == "both":
        add("ok", "两条线都能投", 12)
    else:
        add("info", "方向未识别", 0)

    # 4. 薪资
    sal = parse_salary(job.get("salary"))
    # 薪资底线缺省或写成 null 都按 5000 处理，不让一行配置把整个打分弄崩
    floor = profile.get("salary_floor") or 5000
    acceptable = profile.get("salary_acceptable") or floor
    if sal:
        lo, hi = sal["lo"], sal["hi"]
        raw_salary = job.get("salary") or ""
        if hi * 1000 < acceptable:
            add("red", f"薪资上限 {hi:g}K 低于可接受底线 {acceptable} 元（{raw_salary}）", -100)
        elif lo * 1000 < floor:
            add("yellow", f"起薪 {lo:g}K 低于底线 {floor} 元（区间 {raw_salary}，按起薪判）", -15)
        else:
            add("ok", f"薪资 {raw_salary} 达标（折合月均 {lo:g}-{hi:g}K）", 10)
        # 非月薪 / 非 12 薪：把折算口径写清楚，避免被当成原值
        if sal["unit"] == "day":
            add("info", f"日薪折算月均：{lo:g}-{hi:g}K（按 {WORKDAYS_PER_MONTH:g} 天/月）", 0)
        elif sal["unit"] == "hour":
            add("info", f"时薪折算月均：{lo:g}-{hi:g}K（按 {HOURS_PER_DAY}h × {WORKDAYS_PER_MONTH:g} 天）", 0)
        elif sal["unit"] == "year":
            add("info", f"年薪折算月均：{lo:g}-{hi:g}K", 0)
        elif sal["months"] != 12:
            add("info", f"{sal['months']} 薪折算月均：{lo:g}-{hi:g}K", 0)
    else:
        add("info", f"薪资未识别：「{job.get('salary') or ''}」", 0)

    # 5. 城市
    city = job.get("city") or ""
    home = (profile.get("location") or {}).get("current_city") or ""
    if home and home in city:
        add("ok", f"本地（{home}）", 10)
    elif (profile.get("location") or {}).get("relocate"):
        add("info", f"外地：{city or '未知'}（你已接受异地）", 0)
    elif city:
        add("yellow", f"外地：{city}", -10)

    # 6. 公司类型
    ctype = job.get("company_type") or facts.get("company_type") or ""
    if any(k in ctype for k in ["自有产品", "自有", "产品"]):
        add("ok", "自有产品公司", 5)
    elif "项目外包" in ctype:
        add("ok", "项目外包（能积累经验）", 5)
    elif any(k in ctype for k in ["派遣", "驻场", "劳务"]):
        add("yellow", "人力派遣 / 驻场（简历不加分）", -15)

    # 7. 经验要求（实习/校招按经验友好处理）
    title = job.get("title") or ""
    is_intern = any(k in title for k in ["实习", "Intern", "intern", "INTERN", "校招", "应届"])
    years, fresh = parse_exp(job.get("experience_req"))
    mine = profile.get("experience_years") or 0          # 正式工作经验年数，来自 profile.json
    if fresh or is_intern:
        add("ok", "实习/校招岗（经验友好）" if is_intern else "经验要求友好（不限 / 应届 / 1 年以内）", 10)
    elif years is not None and mine >= years:
        add("ok", f"要求 {years} 年以上经验（你有 {mine:g} 年）", 5)
    elif years is not None:
        add("yellow", f"要求 {years} 年以上经验（你目前 {mine:g} 年）", -5 if years <= 2 else -15)

    # 8. 公司事实（Hermes 查来的）
    insured = facts.get("insured_count")
    if isinstance(insured, (int, float)):
        if insured < 5:
            add("yellow", f"参保人数仅 {insured} 人，微型公司", -10)
        else:
            add("ok", f"参保人数 {insured}", 5)
    lawsuits = facts.get("lawsuits")
    if isinstance(lawsuits, (int, float)) and lawsuits >= 5:
        add("yellow", f"司法诉讼 {lawsuits} 条", -10)
    founded = facts.get("founded_years")
    if isinstance(founded, (int, float)) and founded < 1:
        add("yellow", "成立不足 1 年", -5)
    if facts.get("reviews_negative"):
        add("yellow", f"员工评价偏负面：{facts['reviews_negative']}", -10)

    reds = [f for f in flags if f["level"] == "red"]
    yellows = [f for f in flags if f["level"] == "yellow"]
    if reds:
        light, score = "red", 0
    elif yellows or score < 60:
        light = "yellow"
    else:
        light = "green"
    return {
        "light": light,
        "score": int(max(0, min(100, score))),
        "line": line,
        "flags": flags,
        "vetted_at": datetime.now().isoformat(timespec="seconds"),
    }
