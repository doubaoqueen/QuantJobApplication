#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
importers.py - 把分散的 Markdown 题库解析成统一的 question 字典。

零依赖，只用标准库。只做解析，不碰数据库；入库由 coach.py 负责。
纪律：有多少收多少，解析不到的字段留空（None），不编造、不改写原文。

统一的 question 字典字段（与 schema.sql 的 questions 表一一对应）：
  external_id, q, brief, answer, explain, follow_ups(JSON 字符串或 None),
  red_line, topic, block, line, difficulty, frequency, project,
  source, source_file, origin
"""
import json
import os
import re
import sys

# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------

def _clean(text):
    """压缩 3 个以上连续空行为 2 个，并去掉首尾空白。"""
    return re.sub(r"\n{3,}", "\n\n", text or "").strip()


def _unquote(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    return v


def _bullets(text):
    """取出开头第一段连续的列表项（- 或 1. 开头），作为"背诵版"。"""
    out, started = [], False
    for ln in (text or "").splitlines():
        if re.match(r"^\s*(- |\d+\. )", ln):
            out.append(ln.rstrip())
            started = True
        elif started:
            break
    return "\n".join(out).strip() or None


def _split_hint(text):
    """'窗口函数和 GROUP BY 的本质区别？（提示：...）' -> 题干 + 提示。"""
    m = re.match(r"^(.*?)\s*[（(]提示[：:](.*?)[）)]\s*$", text.strip())
    if m:
        return {"q": m.group(1).strip(), "a": "提示：" + m.group(2).strip()}
    return {"q": text.strip(), "a": None}


# ---------------------------------------------------------------------------
# 题库格式识别与命名
# ---------------------------------------------------------------------------

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jobprep_common import slugify  # noqa: E402

_PROJECT_Q = re.compile(r"^### Q\d+\s*[·｜]\s*【", re.M)
_GENERIC_Q = re.compile(r"^### [A-Z]+-\d+\s*[｜|]\s*(?:【.+?】)+", re.M)


def detect_bank_format(text):
    """'project' = 项目答辩题库（### Q1 ·【中级】题目）；
    'generic' = 通用格式（### SQL-01｜【高频】【中】题目）；都不是返回 None。"""
    if _PROJECT_Q.search(text):
        return "project"
    if _GENERIC_Q.search(text):
        return "generic"
    return None


def bank_project_name(text):
    """从项目答辩题库的第一个一级标题「# 项目名 答辩题库…」里取项目名；取不到返回空串。"""
    m = re.search(r"^#\s*(.+?)\s*答辩题库", text, re.M)
    if not m:
        return ""
    return re.sub(r"[（(【].*$", "", m.group(1)).strip()


# ---------------------------------------------------------------------------
# 通用题库（references/question-bank/数据与后端_面试题库.md，110 题）
# ---------------------------------------------------------------------------

TOPIC_BY_PREFIX = {"SQL": "SQL", "DW": "数仓建模", "PIPE": "数据管道",
                   "PY": "Python数据后端", "JAVA": "Java后端", "SC": "场景设计"}
BLOCK_BY_PREFIX = {"SQL": "B1", "DW": "B2", "PIPE": "B3", "PY": "A1", "SC": "C3"}
LINE_BY_PREFIX = {"SQL": "A", "DW": "A", "PIPE": "A", "PY": "A", "JAVA": "B", "SC": "both"}
FREQ = {"高频": 3, "中频": 2}
DIFF = {"易": 1, "中": 2, "难": 3}


def _java_block(num):
    """JAVA-01~16 集合/并发/JVM -> A2；17~22 Spring/MyBatis -> C1；23~25 Redis -> C2。"""
    if num <= 16:
        return "A2"
    if num <= 22:
        return "C1"
    return "C2"


def parse_databank(text, source_file="", origin="bank05", id_prefix="bank05",
                   source_label="数据与后端_面试题库.md"):
    """### SQL-01｜【高频】【中】题目  ->  110 题。

    origin / id_prefix：随技能自带的通用题库用 bank05（和历史数据保持一致）；
    用户自建的通用格式题库用 custom:<文件名>，免得和通用题库的题号撞车。
    """
    items, cur = [], None

    def flush():
        nonlocal cur
        if cur is not None:
            items.append(cur)
            cur = None

    for line in text.splitlines():
        m = re.match(r"^### ([A-Z]+)-(\d+)\s*[｜|]\s*((?:【.+?】)+)(.*)$", line)
        if m:
            flush()
            cur = {"prefix": m.group(1), "num": int(m.group(2)),
                   "tags": re.findall(r"【(.+?)】", m.group(3)),
                   "title": m.group(4).strip(), "body": []}
            continue
        if cur is not None:
            if line.startswith("### ") or line.startswith("## "):
                flush()
            else:
                cur["body"].append(line)
    flush()

    out = []
    for c in items:
        body = _clean("\n".join(c["body"]))
        main, follow = body, None
        m = re.search(r"\n\*\*追问\*\*[：:]\s*(.+)", body)
        if m:
            main = body[:m.start()].strip()
            follow = [_split_hint(m.group(1))]
        code = f"{c['prefix']}-{c['num']:02d}"
        freq = next((FREQ[t] for t in c["tags"] if t in FREQ), None)
        diff = next((DIFF[t] for t in c["tags"] if t in DIFF), None)
        out.append({
            "external_id": id_prefix + ":" + code,
            "q": c["title"],
            "brief": _bullets(main),
            "answer": main,
            "explain": None,
            "follow_ups": json.dumps(follow, ensure_ascii=False) if follow else None,
            "red_line": None,
            "topic": TOPIC_BY_PREFIX.get(c["prefix"], c["prefix"]),
            "block": _java_block(c["num"]) if c["prefix"] == "JAVA" else BLOCK_BY_PREFIX.get(c["prefix"]),
            "line": LINE_BY_PREFIX.get(c["prefix"], "both"),
            "difficulty": diff,
            "frequency": freq,
            "project": None,
            "source": f"{source_label}#{code}",
            "source_file": source_file,
            "origin": origin,
        })
    return out


# ---------------------------------------------------------------------------
# 项目答辩题库（工作区 05_题库/<项目名>_答辩题库.md）
# ---------------------------------------------------------------------------

# 能力块按分组标题里的关键词判断（对齐技能图谱 A1~E3）；都对不上算 E2 项目答辩。
# 这里只放各行业通用的工程词。个人项目特有的叫法（某个业务领域的名词）不写在代码里，
# 放在使用者自己的 profile.json：sources.project_block_keywords，排在通用词前面匹配。
PROJECT_BLOCK_BY_KEYWORD = [("架构", "E2"), ("数据仓库", "B2"), ("数仓", "B2"), ("数据模型", "B2"),
                            ("口径", "D3"), ("指标", "D3"), ("数据源", "D3"),
                            ("幂等", "D1"), ("一致性", "D1"), ("分布式", "D1"),
                            ("工程", "C4"), ("运维", "C4")]
PROJECT_DIFF = {"初级": 1, "中级": 2, "高级": 3}


def project_block_keywords(profile):
    """使用者 profile 里的 sources.project_block_keywords（[["关键词", "能力块"], ...]）+ 通用关键词表。"""
    extra = []
    if isinstance(profile, dict):
        for pair in (profile.get("sources") or {}).get("project_block_keywords") or []:
            if isinstance(pair, (list, tuple)) and len(pair) == 2 and pair[0] and pair[1]:
                extra.append((str(pair[0]), str(pair[1])))
    return extra + PROJECT_BLOCK_BY_KEYWORD


def _project_block(group_title, block_keywords=None):
    for key, block in (PROJECT_BLOCK_BY_KEYWORD if block_keywords is None else block_keywords):
        if key in (group_title or ""):
            return block
    return "E2"


def parse_project_bank(text, project, source_file="", line="both", id_prefix=None, block_keywords=None):
    """## 一、分组标题  /  ### Q1 ·【中级】题目  ->  一份项目答辩题库。

    project 是项目名（coach.py 从文件的一级标题「# 项目名 答辩题库」里取）；
    id_prefix 默认是 project:<项目名的小写 slug>；line 是这份题库归哪条岗位线（A / B / both），
    coach.py 按 profile.json 的 anchor_project 判断；block_keywords 见 project_block_keywords()。
    """
    bank_line = line                 # 下面的循环会用同名变量遍历每一行，先把参数存下来
    items, cur, group = [], None, None

    def flush():
        nonlocal cur
        if cur is not None:
            items.append(cur)
            cur = None

    for line in text.splitlines():
        m = re.match(r"^## [一二三四五六七八九十]+、(.*)$", line)
        if m:
            flush()
            group = m.group(1).strip()
            continue
        m = re.match(r"^### Q(\d+)\s*[·｜]\s*【(.+?)】(.*)$", line)
        if m:
            flush()
            cur = {"num": int(m.group(1)), "level": m.group(2).strip(),
                   "title": m.group(3).strip(), "group": group, "body": []}
            continue
        if cur is not None:
            if line.startswith("## "):
                flush()
            else:
                cur["body"].append(line)
    flush()

    out = []
    for c in items:
        body = _clean("\n".join(c["body"]))
        # 切成 主答案 / 追问 / 红线 三段
        red = None
        m = re.search(r"\n\*\*红线\*\*[：:]\s*", body)
        if m:
            red = body[m.end():].strip()
            red = re.sub(r"\n-{3,}\s*$", "", red).strip()
            body = body[:m.start()].strip()
        follow = None
        m = re.search(r"\n\*\*追问\*\*[：:]\s*", body)
        if m:
            tail = body[m.end():].strip()
            body = body[:m.start()].strip()
            follow = [{"q": ln.strip()[2:].strip(), "a": None}
                      for ln in tail.splitlines() if ln.strip().startswith("- ")]
        # 面试官原话
        interviewer = None
        m = re.search(r"^\*\*Q\*\*[：:]\s*(.+)$", body, re.M)
        if m:
            interviewer = m.group(1).strip()
            body = re.sub(r"^\*\*Q\*\*[：:].*\n?", "", body, count=1, flags=re.M).strip()
        body = body.replace("**A 要点**：", "**要点**\n").replace("**A 要点**", "**要点**")
        q = c["title"] + ("\n\n面试官问：" + interviewer if interviewer else "")
        group_title = c["group"] or ""
        out.append({
            "external_id": f"{id_prefix or 'project:' + slugify(project)}:Q{c['num']}",
            "q": q,
            "brief": None,            # 要点本身就是长论证，没有更短版本；留给模型提炼
            "answer": body,
            "explain": None,
            "follow_ups": json.dumps(follow, ensure_ascii=False) if follow else None,
            "red_line": red,
            "topic": f"{project}·{group_title}" if group_title else project,
            "block": _project_block(group_title, block_keywords),
            "line": bank_line,
            "difficulty": PROJECT_DIFF.get(c["level"]),
            "frequency": 2,
            "project": project,
            "source": f"{source_file or project + '_答辩题库.md'}#Q{c['num']}",
            "source_file": source_file,
            "origin": "project",
        })
    return out


# ---------------------------------------------------------------------------
# Obsidian 面试知识库（编号题 + 专题）
# ---------------------------------------------------------------------------

VAULT_MODULE = {
    # module 目录名            (line,   block)
    "01-Java基础":      ("B",    "A2"),
    "02-集合框架":      ("B",    "A2"),
    "03-多线程与并发":  ("B",    "A2"),
    "04-JVM":           ("B",    "A2"),
    "05-Java进阶":      ("B",    "A2"),
    "06-前端":          ("B",    None),
    "07-计算机网络":    ("both", None),
    "08-MyBatis":       ("B",    "C1"),
    "09-Spring":        ("B",    "C1"),
    "10-微服务":        ("B",    "D1"),
    "11-Redis":         ("both", "C2"),
    "12-RocketMQ":      ("B",    "D1"),
}

NAV_RE = re.compile(r"^\*\*\s*🔗\s*导航")
EXPLAIN_RE = re.compile(r"通俗|大白话|没看懂|基础弱|TOT|给零基础|从零讲")
BRIEF_RE = re.compile(r"精简背诵|背诵版|一句话总结|口述版|速记|面试背诵")
FOLLOW_RE = re.compile(r"追问|疑问|可能的问题|高频问|Q&A|问答")
Q_LINE = re.compile(r"^\s*(?:>\s*)?(?:\*\*)?(?:Q|问)\s*[：:]\s*(?:\*\*)?(.*)$")
A_LINE = re.compile(r"^\s*(?:>\s*)?(?:\*\*)?(?:A|答)\s*[：:]\s*(?:\*\*)?(.*)$")
INTENT_RE = re.compile(r"\s*[（(]\s*面试官考察.*?[）)]\s*$")


def parse_frontmatter(text):
    """最简 YAML frontmatter：标量 + '- ' 列表。返回 (dict, body)。"""
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    fm_text, body = text[3:end].strip("\n"), text[end + 4:]
    fm, last = {}, None
    for ln in fm_text.splitlines():
        if re.match(r"^\s*-\s+", ln) and last:
            if not isinstance(fm.get(last), list):
                fm[last] = []
            fm[last].append(ln.strip()[2:].strip())
            continue
        m = re.match(r"^([A-Za-z_][\w-]*)\s*:\s*(.*)$", ln)
        if m:
            last = m.group(1)
            fm[last] = _unquote(m.group(2))
    return fm, body


def _split_sections(body):
    """按 ## / ### 切段。返回 [(level, header, lines)]，第一段 header=None 为前言。导航行之后的内容丢弃。"""
    sections, cur = [], (None, None, [])
    for ln in body.splitlines():
        if NAV_RE.match(ln):
            break
        m = re.match(r"^(#{2,3})\s+(.*?)\s*#*\s*$", ln)
        if m:
            sections.append(cur)
            cur = (len(m.group(1)), m.group(2).strip(), [])
        else:
            cur[2].append(ln)
    sections.append(cur)
    return sections


def _merged_sections(body):
    """切段并合并：解释段 / 追问段内部的 ### 小标题不另起一段（它们是同一段的子结构）。
    正文段里的 ### 一句话总结 仍然独立成段，以便识别成背诵版。"""
    out = []
    for level, header, lines in _split_sections(body):
        if level == 3 and out and _classify(out[-1][0]) in ("explain", "follow"):
            out[-1][1].append("#" * level + " " + header)
            out[-1][1].extend(lines)
        else:
            out.append((header, list(lines)))
    return out


def _parse_qa(lines):
    """'Q：... / A：...' 成对解析；A 后续的非空行并入答案。"""
    out, cur = [], None
    for ln in lines:
        mq, ma = Q_LINE.match(ln), A_LINE.match(ln)
        if mq:
            cur = {"q": mq.group(1).strip(), "a": ""}
            out.append(cur)
        elif ma:
            if cur is None:
                cur = {"q": None, "a": ""}
                out.append(cur)
            cur["a"] = (cur["a"] + " " + ma.group(1).strip()).strip()
        elif cur is not None and cur["a"] and ln.strip():
            cur["a"] = (cur["a"] + " " + ln.strip()).strip()
    return [x for x in out if x["q"] or x["a"]]


def _classify(header):
    h = header or ""
    if EXPLAIN_RE.search(h):
        return "explain"
    if BRIEF_RE.search(h):
        return "brief"
    if FOLLOW_RE.search(h):
        return "follow"
    return "answer"


def parse_vault_note(text, rel_path, starred):
    """一道 Obsidian 题目笔记 -> question 字典；不是题目文件返回 None。"""
    fm, body = parse_frontmatter(text)
    qid, stem = fm.get("qid"), os.path.splitext(os.path.basename(rel_path))[0]
    is_topic = fm.get("type") == "专题" or stem.startswith("专题")
    if not qid and not is_topic:
        return None
    # external_id 用文件名的编号部分（13 / 57b / 95a），它比 frontmatter 的 qid 更可靠
    # （frontmatter 里的 qid 可能笔误或重复，会撞车）。去掉前导零：01 -> 1。
    m = re.match(r"^(\d+)([A-Za-z]*)", stem)
    external_id = f"vault:专题:{stem}" if is_topic else f"vault:{int(m.group(1))}{m.group(2)}"

    # 去掉一级标题行（与 title 重复）
    body = re.sub(r"^#\s+.*\n?", "", body.lstrip("\n"), count=1)
    parts = {"answer": [], "brief": [], "explain": [], "follow": []}
    for header, lines in _merged_sections(body):
        kind = _classify(header)
        if kind == "follow":
            parts["follow"].extend(_parse_qa(lines))
        else:
            txt = _clean("\n".join(lines))
            if txt:
                parts[kind].append(txt)

    title = _unquote(fm.get("title") or stem)
    intent = None
    m = INTENT_RE.search(title)
    if m:
        intent, title = m.group(0).strip(), title[:m.start()].strip()

    answer = "\n\n".join(parts["answer"]) or "(正文为空)"
    brief = "\n\n".join(parts["brief"]) or None
    if not brief:
        # 正文里的行内 "一句话总结：xxx"
        m = re.search(r"\*\*一句话总结[：:]\s*(.+?)\*\*", answer) or \
            re.search(r"一句话总结[：:]\s*(?!\*\*)(.+)", answer)
        if m:
            brief = m.group(1).strip()
    explain = "\n\n".join(parts["explain"]) or None
    if intent:
        explain = ("考察意图：" + intent + "\n\n" + explain) if explain else ("考察意图：" + intent)

    module = fm.get("module") or rel_path.split(os.sep)[0]
    line, block = VAULT_MODULE.get(module, ("B", None))
    tags = fm.get("tags") or []
    topic = next((t.split("/", 1)[1] for t in tags if "/" in t), None) or re.sub(r"^\d+-", "", module)

    return {
        "external_id": external_id,
        "q": title,
        "brief": brief,
        "answer": answer,
        "explain": explain,
        "follow_ups": json.dumps(parts["follow"], ensure_ascii=False) if parts["follow"] else None,
        "red_line": None,
        "topic": topic,
        "block": block,
        "line": line,
        "difficulty": None,                 # 笔记没标难度，留给摸底
        "frequency": 3 if starred else 2,
        "project": None,
        "source": "vault:" + rel_path.replace(os.sep, "/"),
        "source_file": rel_path,
        "origin": "vault",
    }


def parse_vault_stars(checklist_text):
    """复习清单.md 里带 ⭐ 的条目 -> {笔记文件名(不含扩展名): True}。"""
    stars = set()
    for ln in checklist_text.splitlines():
        if "⭐" in ln:
            for m in re.finditer(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]", ln):
                stars.add(os.path.basename(m.group(1).strip()))
    return stars


def parse_vault_dir(vault_dir):
    """遍历整个库。返回 (questions, skipped_files)。只读，不写任何东西。"""
    checklist = os.path.join(vault_dir, "复习清单.md")
    stars = set()
    if os.path.isfile(checklist):
        with open(checklist, "r", encoding="utf-8") as f:
            stars = parse_vault_stars(f.read())

    questions, skipped = [], []
    for root, dirs, files in os.walk(vault_dir):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for fn in sorted(files):
            if not fn.endswith(".md"):
                continue
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, vault_dir)
            with open(full, "r", encoding="utf-8") as f:
                text = f.read()
            stem = os.path.splitext(fn)[0]
            try:
                q = parse_vault_note(text, rel, stem in stars)
            except Exception as e:          # 解析失败不该拖垮整次导入
                skipped.append((rel, f"解析异常: {e}"))
                continue
            if q is None:
                skipped.append((rel, "非题目文件（无 qid / 非专题）"))
            else:
                questions.append(q)
    return questions, skipped
