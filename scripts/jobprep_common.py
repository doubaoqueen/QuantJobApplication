#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
jobprep_common.py - 三个工具（coach / drill / jobintel）共用的小工具：定位"个人工作区"。

工作区（workspace）是放个人资料的地方：profile.json、个人题库、简历、coach.db、drill.db、
jobs.db、secrets.json。它永远不该进 git。定位顺序：
  1. 命令行 --workspace <目录>
  2. 环境变量 JOBPREP_WORKSPACE
  3. 技能目录下的 workspace/（scripts/ 的上一级），已被 .gitignore 排除
"""
import argparse
import hashlib
import json
import os
import re

TOOL_DIRS = ("coach", "drill", "jobintel")


def skill_root():
    """技能根目录（SKILL.md 所在处）。本文件在 <根>/scripts/ 下。"""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def find_workspace(explicit=None):
    ws = explicit or os.environ.get("JOBPREP_WORKSPACE") or os.path.join(skill_root(), "workspace")
    return os.path.abspath(os.path.expanduser(ws))


def ensure_workspace(ws):
    """保证工作区和三个工具的子目录都在，返回工作区路径。"""
    os.makedirs(ws, exist_ok=True)
    for sub in TOOL_DIRS:
        os.makedirs(os.path.join(ws, sub), exist_ok=True)
    return ws


def add_workspace_arg(parser):
    """--workspace 既能写在子命令前，也能写在子命令后。
    两处都没写时这个属性不存在（SUPPRESS），所以取值要用 getattr(args, "workspace", None)。"""
    parser.add_argument("--workspace", default=argparse.SUPPRESS, metavar="目录",
                        help="个人工作区（默认：技能目录下的 workspace/，或环境变量 JOBPREP_WORKSPACE）")


def slugify(text):
    """'MyApp' -> 'myapp'；纯中文这种没有拉丁字母的，用稳定的短哈希代替。"""
    parts = re.findall(r"[a-z0-9]+", (text or "").lower())
    if parts:
        return "-".join(parts)[:40]
    return "p" + hashlib.sha1((text or "").encode("utf-8")).hexdigest()[:6]


def load_json(path, default=None):
    if not path or not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8-sig") as f:     # 记事本保存的 JSON 带 BOM，要容忍
        return json.load(f)
