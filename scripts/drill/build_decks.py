#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_decks.py - 把题库 / 开场话术 / 缺口话术 / 项目故事解析成刷题卡组。

卡组来源（有就收，没有就跳过，不报错）：
  data        通用题库（随技能自带：references/question-bank/数据与后端_面试题库.md，110 题）
  <项目名>    工作区 05_题库/ 里的项目答辩题库，每份一个卡组
  custom-xxx  工作区里自建的通用格式题库（和通用题库同样写法的），每份一个卡组
  scripts     10_W1投递名单.md 第 0 节的开场话术（T1~T4，写法：**T1 · 场景** 加一行 > 引用）
  edu         03_方向结论*.md 里的缺口话术（学历 / 空窗期怎么答）
  stories     简历A_*.md（或 简历*.md）「项目经历」下的项目段落

输出：<工作区>/drill/decks.json。工作区由 --workspace 指定，默认是技能目录下的 workspace/。
零依赖，只用标准库。禁止编题：所有卡片都来自已有文件，解析不到的卡组直接不出现。
题库的解析规则和 coach 共用 importers.py，两边看到的题目永远一致。
"""
import argparse
import glob
import json
import os
import re
import struct
import sys
import zlib
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(BASE))                              # scripts/
sys.path.insert(0, os.path.join(os.path.dirname(BASE), "coach"))
from jobprep_common import ensure_workspace, find_workspace, slugify  # noqa: E402
import importers  # noqa: E402

SKILL_ROOT = os.path.dirname(os.path.dirname(BASE))
SHARED_BANK = os.path.join(SKILL_ROOT, "references", "question-bank", "数据与后端_面试题库.md")
SHARED_LABEL = "references/question-bank/数据与后端_面试题库.md"

# 能力标签 = 技能图谱的能力块编号（importers 解析出的 block）+ 一个短名字
BLOCK_TAGS = {
    "A1": "A1·Python工程化", "A2": "A2·Java核心", "A3": "A3·Git/Linux",
    "B1": "B1·SQL", "B2": "B2·数仓建模", "B3": "B3·数据管道", "B4": "B4·大数据组件",
    "C1": "C1·Web框架", "C2": "C2·数据库", "C3": "C3·接口设计", "C4": "C4·部署",
    "D1": "D1·分布式基础", "D2": "D2·AI工程化", "D3": "D3·领域数据",
    "E1": "E1·手撕代码", "E2": "E2·项目答辩", "E3": "E3·行为面",
}
LEVEL_LABEL = {1: "初级", 2: "中级", 3: "高级"}
FREQ_LABEL = {1: "低频", 2: "中频", 3: "高频"}


def read(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return f.read()


def rel(path, root):
    return os.path.relpath(path, root).replace(os.sep, "/")


def _with_follow_ups(answer, follow_ups):
    """importers 把「追问」单独拆成了一列；刷题卡上把它接回答案末尾，读起来和原题库一致。"""
    fols = json.loads(follow_ups) if follow_ups else []
    if not fols:
        return answer
    lines = ["- " + f["q"] + ("（%s）" % f["a"] if f.get("a") else "") for f in fols]
    return answer.rstrip() + "\n\n**追问**：\n" + "\n".join(lines)


# ---------------------------------------------------------------------------
# 题库类卡组
# ---------------------------------------------------------------------------

def deck_shared_bank():
    """通用题库 -> data 卡组（110 张）。"""
    if not os.path.exists(SHARED_BANK):
        return None, 0
    items = importers.parse_databank(read(SHARED_BANK), source_file=SHARED_LABEL)
    cards = []
    for it in items:
        code = it["external_id"].split(":", 1)[1]
        cards.append({
            "id": "db-" + code,
            "prompt": it["q"],
            "answer": _with_follow_ups(it["answer"], it["follow_ups"]),
            "tag": BLOCK_TAGS.get(it["block"], "通用"),
            "level": LEVEL_LABEL.get(it["difficulty"], ""),
            "freq": FREQ_LABEL.get(it["frequency"], ""),
            "source": it["source"],
            "group": code.split("-")[0],
        })
    return {"id": "data", "name": "数据与后端", "source": SHARED_LABEL, "cards": cards}, len(cards)


def load_profile(ws):
    path = os.path.join(ws, "profile.json")
    if not os.path.exists(path):
        return {}
    try:
        prof = json.loads(read(path))
    except ValueError:
        return {}
    return prof if isinstance(prof, dict) else {}


def personal_bank_files(ws):
    """工作区 05_题库/ 里的 .md，外加 profile.json 的 sources.bank_dir 指定的目录（可写相对工作区的路径）。"""
    files = []
    own = os.path.join(ws, "05_题库")
    if os.path.isdir(own):
        files += sorted(glob.glob(os.path.join(own, "*.md")))
    extra = (load_profile(ws).get("sources") or {}).get("bank_dir")
    if extra:
        d = extra if os.path.isabs(extra) else os.path.join(ws, extra)
        if os.path.isdir(d):
            files += sorted(glob.glob(os.path.join(d, "*.md")))
    out, seen = [], set()
    for p in files:
        if os.path.normcase(p) not in seen:
            seen.add(os.path.normcase(p))
            out.append(p)
    return out


def deck_project_bank(path, label, block_keywords=None):
    """一份项目答辩题库 -> 一个卡组。卡组 id 和卡片 id 都用项目名的 slug，不同项目的题号不会撞。"""
    text = read(path)
    project = importers.bank_project_name(text) or os.path.splitext(os.path.basename(path))[0]
    project = re.sub(r"_?答辩题库$", "", project) or "project"
    slug = slugify(project)
    items = importers.parse_project_bank(text, project=project, source_file=label,
                                         block_keywords=block_keywords)
    cards = []
    for it in items:
        num = it["external_id"].rsplit(":", 1)[1]
        answer = _with_follow_ups(it["answer"], it["follow_ups"])
        if it["red_line"]:
            answer = answer.rstrip() + "\n\n**红线**：\n" + it["red_line"]
        cards.append({
            "id": "%s-%s" % (slug, num),
            "prompt": it["q"],
            "answer": answer,
            "tag": BLOCK_TAGS.get(it["block"], "E2·项目答辩"),
            "level": LEVEL_LABEL.get(it["difficulty"], ""),
            "source": it["source"],
            "group": (it["topic"] or "").split("·", 1)[-1],
        })
    return {"id": slug, "name": project + " 答辩", "source": label, "cards": cards}, len(cards)


def deck_custom_bank(path, label):
    """自建的通用格式题库 -> 一个卡组。题号前缀和 coach 里的 custom:<文件名 slug> 一致，不撞通用题库。"""
    text = read(path)
    fn = os.path.splitext(os.path.basename(path))[0]
    tag = slugify(fn)
    items = importers.parse_databank(text, source_file=label, origin="custom:" + tag,
                                     id_prefix="custom:" + tag, source_label=fn)
    cards = []
    for it in items:
        code = it["external_id"].rsplit(":", 1)[1]        # custom:<slug>:OPS-01 -> OPS-01
        cards.append({
            "id": "c-%s-%s" % (tag, code),
            "prompt": it["q"],
            "answer": _with_follow_ups(it["answer"], it["follow_ups"]),
            "tag": BLOCK_TAGS.get(it["block"], "通用"),
            "level": LEVEL_LABEL.get(it["difficulty"], ""),
            "freq": FREQ_LABEL.get(it["frequency"], ""),
            "source": it["source"],
            "group": code.split("-")[0],
        })
    name = re.sub(r"_?面试题库$", "", fn) or fn
    return {"id": "custom-" + tag, "name": name, "source": label, "cards": cards}, len(cards)


# ---------------------------------------------------------------------------
# 个人文档类卡组（都是可选的）
# ---------------------------------------------------------------------------

def deck_scripts(ws):
    """10_W1投递名单.md 第 0 节的 T1~T4 开场话术 -> scripts 卡组。"""
    path = os.path.join(ws, "10_W1投递名单.md")
    if not os.path.exists(path):
        return None, 0
    out, cur, started = [], None, False
    for line in read(path).splitlines():
        if line.startswith("## 0."):
            started = True
            continue
        if started and line.startswith("## "):
            break
        if not started:
            continue
        m = re.match(r"^\*\*(T\d+)\s*[·｜]\s*(.+?)\*\*$", line.strip())
        if m:
            cur = {"code": m.group(1), "scene": m.group(2).strip(), "text": ""}
            out.append(cur)
            continue
        if cur is not None and line.strip().startswith(">"):
            cur["text"] = (cur["text"] + " " + line.strip().lstrip(">").strip()).strip()
    name = os.path.basename(path)
    cards = [{
        "id": "sc-" + c["code"],
        "prompt": "投递场景：" + c["scene"] + "\n\n开场第一句怎么说？",
        "answer": c["text"],
        "tag": "E3·投递话术",
        "level": "初级",
        "source": name + "#0." + c["code"],
        "group": "投递话术",
    } for c in out if c["text"]]
    return ({"id": "scripts", "name": "投递话术", "source": name + " §0", "cards": cards}, len(cards)) if cards else (None, 0)


def deck_education(ws):
    """03_方向结论*.md 里「…标准答法」下面的引用块 -> edu 卡组（1 张）。版本号最大的文件最新。"""
    files = sorted(glob.glob(os.path.join(ws, "03_方向结论*.md")))
    for path in reversed(files):
        lines = read(path).splitlines()
        for i, line in enumerate(lines):
            if "标准答法" not in line:
                continue
            quote, j = [], i + 1
            while j < len(lines) and lines[j].strip().startswith(">"):
                quote.append(lines[j].strip().lstrip(">").strip())
                j += 1
            if not quote:
                continue
            answer = " ".join(quote).strip("\"“”")
            if j < len(lines) and lines[j].strip() and not lines[j].startswith("#"):
                answer += "\n\n原则：" + lines[j].strip()
            name = os.path.basename(path)
            return {"id": "edu", "name": "缺口话术", "source": name, "cards": [{
                "id": "edu-1",
                "prompt": "面试官问起学历或经历上的缺口（学历形式、空窗期、为什么还没拿证……），你怎么答？",
                "answer": answer,
                "tag": "E3·行为面",
                "level": "初级",
                "source": name,
                "group": "缺口话术",
            }]}, 1
    return None, 0


def _project_sections(text):
    """简历「## 项目经历」下的每个 ### 段落 -> [(标题, 正文)]。"""
    secs, cur, buf, inside = [], None, [], False
    for line in text.splitlines():
        if line.startswith("## "):
            if cur:
                secs.append((cur, "\n".join(buf).strip()))
                cur, buf = None, []
            inside = "项目经历" in line
            continue
        if not inside:
            continue
        m = re.match(r"^### (.+)$", line)
        if m:
            if cur:
                secs.append((cur, "\n".join(buf).strip()))
            cur, buf = m.group(1).strip(), []
        elif cur:
            buf.append(line)
    if cur:
        secs.append((cur, "\n".join(buf).strip()))
    return secs


def deck_stories(ws):
    """第一份简历里的项目段落 -> stories 卡组。主打项目（第一个）给 3 分钟版和 10 分钟版，其余给 3 分钟版。"""
    resumes = sorted(glob.glob(os.path.join(ws, "简历A_*.md"))) or sorted(glob.glob(os.path.join(ws, "简历*.md")))
    if not resumes:
        return None, 0
    src = os.path.basename(resumes[0])
    cards = []
    for n, (title, body) in enumerate(_project_sections(read(resumes[0]))):
        name = (re.split(r"[·（(]", title, maxsplit=1)[0] or title).strip()
        slug = slugify(name)
        bullets = [ln for ln in body.splitlines() if ln.strip().startswith("- ")]
        if not bullets:
            continue
        if n == 0:
            cards.append({
                "id": "story-%s-10" % slug,
                "prompt": "用 10 分钟深讲 %s（按简历里的分层逐层展开：做了什么 / 稳定性 / 性能 / 工程化）。" % name,
                "answer": body,
                "tag": "E2·项目答辩", "level": "高级", "source": src, "group": "项目故事",
            })
            cards.append({
                "id": "story-%s-3" % slug,
                "prompt": "用 3 分钟介绍 %s（面试开场版：这是什么、你做了什么、有什么数字）。" % name,
                "answer": "\n".join(bullets[:3]),
                "tag": "E2·项目答辩", "level": "中级", "source": src, "group": "项目故事",
            })
        else:
            cards.append({
                "id": "story-%s-3" % slug,
                "prompt": "用 3 分钟讲 %s（你负责哪部分、解决了什么难点）。" % title,
                "answer": body,
                "tag": "E2·项目答辩", "level": "中级", "source": src, "group": "项目故事",
            })
    return ({"id": "stories", "name": "项目故事", "source": src, "cards": cards}, len(cards)) if cards else (None, 0)


# ---------------------------------------------------------------------------
# 图标（只在缺失时生成，避免每次构建都改写已提交的文件）
# ---------------------------------------------------------------------------

def make_png(path, size):
    """纯标准库生成一个极简 PNG 图标（深底 + 圆角卡片 + 三条横杠）。"""
    bg = (15, 23, 42)
    fg = (16, 185, 129)
    bar = (255, 255, 255)
    px = [[bg for _ in range(size)] for _ in range(size)]
    margin = size // 6
    radius = size // 8
    for y in range(margin, size - margin):
        for x in range(margin, size - margin):
            # 圆角
            dx = min(x - margin, (size - margin - 1) - x)
            dy = min(y - margin, (size - margin - 1) - y)
            if dx < radius and dy < radius:
                if (radius - dx) ** 2 + (radius - dy) ** 2 > radius ** 2:
                    continue
            px[y][x] = fg
    bar_h = max(2, size // 14)
    x0, x1 = size // 4, size * 3 // 4
    for k in range(3):
        y0 = size // 3 + k * (size // 6)
        for y in range(y0, min(size, y0 + bar_h)):
            for x in range(x0, x1):
                px[y][x] = bar
    raw = bytearray()
    for row in px:
        raw.append(0)
        for p in row:
            raw.extend(p)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


def main():
    ap = argparse.ArgumentParser(description="build_decks - 生成刷题卡组 decks.json")
    ap.add_argument("--workspace", default=None,
                    help="个人工作区（默认：技能目录下的 workspace/，或环境变量 JOBPREP_WORKSPACE）")
    args = ap.parse_args()
    ws = ensure_workspace(find_workspace(args.workspace))

    decks, ok = [], True

    deck, _ = deck_shared_bank()
    if deck:
        decks.append(deck)
    else:
        ok = False
        print("[错误] 找不到通用题库：" + SHARED_BANK)

    block_kw = importers.project_block_keywords(load_profile(ws))
    for path in personal_bank_files(ws):
        kind = importers.detect_bank_format(read(path))
        if kind == "project":
            decks.append(deck_project_bank(path, rel(path, ws), block_kw)[0])
        elif kind == "generic":
            decks.append(deck_custom_bank(path, rel(path, ws))[0])

    for builder in (deck_scripts, deck_education, deck_stories):
        deck, _ = builder(ws)
        if deck:
            decks.append(deck)

    out = os.path.join(ws, "drill", "decks.json")
    data = {"built_at": datetime.now().isoformat(timespec="seconds"), "decks": decks}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)

    static = os.path.join(BASE, "static")
    os.makedirs(static, exist_ok=True)
    for name, size in (("icon-192.png", 192), ("icon-512.png", 512)):
        if not os.path.exists(os.path.join(static, name)):
            make_png(os.path.join(static, name), size)

    print("=" * 56)
    print("build_decks.py 解析结果")
    print("=" * 56)
    for d in decks:
        print("   %-18s %3d 张   来源: %s" % (d["name"], len(d["cards"]), d["source"]))
    print("-" * 56)
    print("卡组:", len(decks), " 卡片总数:", sum(len(d["cards"]) for d in decks))
    print("输出:", out)
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
