#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
install_hermes_skills.py - 把 job-radar / coach-inbox 两个 Hermes 技能装到 Hermes 的技能目录。

模板里用 {{COACH}} 和 {{WORKSPACE}} 占位，安装时才替换成本机的真实路径，
所以仓库里的模板不含任何人的路径。已存在的旧文件先备份成 SKILL.md.bak-<时间戳>。

用法:
  python install_hermes_skills.py                          # 默认位置，默认工作区
  python install_hermes_skills.py --workspace <目录>         # 指定工作区
  python install_hermes_skills.py --dest <技能目录> --print    # 只看替换结果，不写文件
"""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from jobprep_common import find_workspace  # noqa: E402

SKILLS = ("job-radar", "coach-inbox")


def default_dest():
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return os.path.join(local, "hermes", "skills", "productivity")
    return os.path.expanduser("~/.hermes/skills/productivity")


def render(text, coach, workspace):
    return text.replace("{{COACH}}", coach).replace("{{WORKSPACE}}", workspace)


def main():
    ap = argparse.ArgumentParser(description="安装 job-radar / coach-inbox 到 Hermes 技能目录")
    ap.add_argument("--workspace", default=None,
                    help="个人工作区（默认：技能目录下的 workspace/，或环境变量 JOBPREP_WORKSPACE）")
    ap.add_argument("--dest", default=None, help="Hermes 技能目录，默认 %%LOCALAPPDATA%%\\hermes\\skills\\productivity")
    ap.add_argument("--print", action="store_true", help="只打印结果，不写文件")
    args = ap.parse_args()

    workspace = find_workspace(args.workspace)
    coach = 'python "%s"' % os.path.join(HERE, "coach.py")
    dest = args.dest or default_dest()

    for name in SKILLS:
        src = os.path.join(HERE, "hermes", name, "SKILL.md")
        if not os.path.exists(src):
            print("[缺少] " + src)
            return 1
        with open(src, "r", encoding="utf-8") as f:
            text = render(f.read(), coach, workspace)
        if args.print:
            print("=" * 20, name, "=" * 20)
            print(text)
            continue
        os.makedirs(os.path.join(dest, name), exist_ok=True)
        target = os.path.join(dest, name, "SKILL.md")
        if os.path.exists(target):
            with open(target, "r", encoding="utf-8") as f:
                if f.read() == text:
                    print("[未变] " + target)
                    continue
            backup = target + ".bak-" + time.strftime("%Y%m%d-%H%M%S")
            os.replace(target, backup)
            print("[备份] " + backup)
        with open(target, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print("[安装] " + target)
    if not args.print:
        print("Coach CLI: " + coach)
        print("工作区   : " + workspace)
    return 0


if __name__ == "__main__":
    sys.exit(main())
