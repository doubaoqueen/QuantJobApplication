#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
leak_check.py - 提交前检查：要进 git 的内容里有没有个人信息或密钥。

默认检查 git 索引里的文件（也就是将要提交的内容）；用 --dir 可以改为检查某个目录。
两类规则：
  1. 通用模式（对任何项目都适用）
     error：邮箱、手机号、身份证号、私钥、常见 API key / token、被赋值的密钥变量
     warn ：本机用户目录路径、本机绝对路径、github / gitee / gitlab 的账号或仓库链接
  2. 私人清单（--markers 文件）：一行一个词，命中即算 error。适合放你自己的账号名、
     学校、项目名、城市这些别人看不出来、但对你是身份信息的词。清单放在仓库外面
     （例如 .git/leak-markers.txt——.git/ 目录不会被提交），只留在本机。
放行清单（--allow 文件，可选）：一行一个子串，包含它的行不报。只放你确认过无害的内容。

用法:
  python scripts/leak_check.py                                   # 检查暂存区
  python scripts/leak_check.py --markers .git/leak-markers.txt   # 加上私人清单
  python scripts/leak_check.py --dir references                  # 检查某个目录
  python scripts/leak_check.py --strict                          # warn 也算失败
退出码：0 = 干净；1 = 有命中；2 = 用法或环境错误。
"""
import argparse
import os
import re
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

PLACEHOLDER_DOMAINS = ("example.com", "example.org", "example.net", "example.invalid",
                       "noreply.github.com")


def _looks_secret(value):
    """赋值形式（password = xxx）的值要同时含字母和数字才算像密钥，免得占位符误报。"""
    return bool(re.search(r"\d", value)) and bool(re.search(r"[A-Za-z]", value))


RULES = [
    ("error", "email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "邮箱地址",
     lambda m: m.group(0).split("@", 1)[1].lower() not in PLACEHOLDER_DOMAINS),
    ("error", "cn-mobile", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "大陆手机号", None),
    ("error", "cn-id", re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"), "18 位身份证号", None),
    ("error", "private-key",
     re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY(?: BLOCK)?-----"), "私钥", None),
    ("error", "token",
     re.compile(r"\b(?:AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|"
                r"sk-[A-Za-z0-9]{32,}|xox[baprs]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{35})\b"),
     "常见 API key / token", None),
    ("error", "assigned-secret",
     re.compile(r"(?i)\b(?:api[_-]?key|app[_-]?secret|secret|access[_-]?token|password|passwd)\b"
                r"\s*[:=]\s*[\"']?[A-Za-z0-9+/_\-]{12,}"),
     "被赋值的密钥变量", lambda m: _looks_secret(m.group(0).split("=", 1)[-1].split(":", 1)[-1])),
    ("warn", "profile-path",
     re.compile(r"(?i)[A-Za-z]:[\\/]+Users[\\/]+([^\\/\s\"'<>:]+)|/(?:home|Users)/([A-Za-z0-9._-]+)"),
     "本机用户目录路径", None),
    ("warn", "abs-path", re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/][^\s\"'<>|*]{4,}"), "本机绝对路径", None),
    ("warn", "account-url",
     re.compile(r"(?:github\.com|gitee\.com|gitlab\.com)/([A-Za-z0-9_-]+)/([A-Za-z0-9._-]+)"),
     "代码托管账号 / 仓库链接", None),
]

SKIP_DIRS = {".git", "__pycache__", "node_modules", "workspace"}


def load_lines(path):
    if not path or not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8-sig") as f:
        return [ln.strip() for ln in f if ln.strip() and not ln.strip().startswith("#")]


def staged_files():
    out = subprocess.run(["git", "ls-files", "-z"], capture_output=True, check=True).stdout
    return [p.decode("utf-8") for p in out.split(b"\0") if p]


def read_staged(paths):
    """按索引内容读：暂存了什么就检查什么，不受工作区里未暂存改动的影响。"""
    if not paths:
        return []
    req = "".join(":%s\n" % p for p in paths).encode("utf-8")
    data = subprocess.run(["git", "cat-file", "--batch"], input=req, capture_output=True,
                          check=True).stdout
    bodies, i = [], 0
    for _ in paths:
        j = data.index(b"\n", i)
        header = data[i:j].decode("utf-8", "replace").split()
        if len(header) < 3:
            bodies.append(b"")
            continue
        size = int(header[2])
        bodies.append(data[j + 1:j + 1 + size])
        i = j + 1 + size + 1
    return bodies


def is_binary(body):
    return b"\0" in body[:8000]


def check_text(name, body, markers, allows):
    hits = []
    if is_binary(body):
        return hits
    for n, line in enumerate(body.decode("utf-8", "replace").splitlines(), 1):
        if any(a in line for a in allows):
            continue
        low = line.lower()
        for marker in markers:
            if marker.lower() in low:
                hits.append((name, n, "error", "marker", "私人清单：" + marker, line))
        for level, rule, regex, title, ok in RULES:
            for m in regex.finditer(line):
                if ok and not ok(m):
                    continue
                hits.append((name, n, level, rule, title, line))
                break
    return hits


def main():
    ap = argparse.ArgumentParser(description="提交前检查个人信息和密钥")
    ap.add_argument("--markers", help="私人清单文件：一行一个词，命中即报错")
    ap.add_argument("--allow", help="放行清单文件：一行一个子串，包含它的行不报")
    ap.add_argument("--dir", help="改为检查这个目录（默认检查 git 暂存区）")
    ap.add_argument("--strict", action="store_true", help="warn 级别的命中也算失败")
    args = ap.parse_args()

    markers = load_lines(args.markers)
    allows = load_lines(args.allow)

    if args.dir:
        pairs = []
        for root, dirs, files in os.walk(args.dir):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for fn in sorted(files):
                path = os.path.join(root, fn)
                with open(path, "rb") as f:
                    pairs.append((os.path.relpath(path, args.dir).replace(os.sep, "/"), f.read()))
    else:
        paths = staged_files()
        pairs = list(zip(paths, read_staged(paths)))

    hits = []
    for name, body in pairs:
        hits.extend(check_text(name, body, markers, allows))

    errors = [h for h in hits if h[2] == "error"]
    warns = [h for h in hits if h[2] == "warn"]
    for name, n, level, rule, title, line in sorted(hits, key=lambda h: (h[0], h[1])):
        print("%s:%d: [%s/%s] %s\n    %s" % (name, n, level, rule, title, line.strip()[:140]))
    print("-" * 60)
    print("检查了 %d 个文件：%d 个确定命中，%d 个需要人工看一眼%s"
          % (len(pairs), len(errors), len(warns), "（私人清单 %d 条）" % len(markers) if markers else ""))
    if errors or (args.strict and warns):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
