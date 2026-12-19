#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
server.py - Drill 间隔重复刷题服务器（零依赖：http.server + sqlite3）

启动:
    python server.py

默认监听 0.0.0.0:8765，启动后打印本机与局域网地址。
手机与电脑访问同一个地址即可，进度统一存在 drill.db。
"""
import argparse
import json
import os
import socket
import sqlite3
import sys
from datetime import datetime, timedelta, date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

BASE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(BASE, "static")
sys.path.insert(0, os.path.dirname(BASE))
from jobprep_common import ensure_workspace, find_workspace  # noqa: E402

# 卡组和进度属于个人数据，放在工作区（默认：技能目录下的 workspace/，已被 .gitignore 排除）。
# main() 解析 --workspace 之后给这几个变量赋值。
WORKSPACE = DB = DECKS_PATH = None
DEFAULT_PORT = 8765

BOX_DAYS = {1: 1, 2: 2, 3: 4, 4: 7, 5: 15}
CTYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def load_decks():
    with open(DECKS_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


DECK_DATA = {}
DECKS = []
CARDS = {}
CARD_ORDER = []


def load_all():
    """读 decks.json 并建索引。出现重复的卡片 id 时以先出现的为准，并打印警告。"""
    global DECK_DATA
    DECK_DATA = load_decks()
    for d in DECK_DATA["decks"]:
        DECKS.append({"id": d["id"], "name": d["name"], "source": d.get("source", ""),
                      "total": len(d["cards"])})
        for c in d["cards"]:
            if c["id"] in CARDS:
                print("  [警告] 卡片 id 重复，已忽略后者：%s（%s）" % (c["id"], d["name"]))
                continue
            cc = dict(c)
            cc["deck"] = d["id"]
            cc["deck_name"] = d["name"]
            CARDS[cc["id"]] = cc
            CARD_ORDER.append(cc["id"])


def conn():
    c = sqlite3.connect(DB, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def init_db():
    c = conn()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS progress (
        card_id TEXT PRIMARY KEY,
        deck_id TEXT,
        box INTEGER DEFAULT 0,
        due_at TEXT,
        reps INTEGER DEFAULT 0,
        lapses INTEGER DEFAULT 0,
        last_rating TEXT,
        last_reviewed TEXT,
        first_seen TEXT
    );
    CREATE TABLE IF NOT EXISTS reviews (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        card_id TEXT,
        deck_id TEXT,
        rating TEXT,
        ts TEXT
    );
    CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
    """)
    c.commit()
    c.close()


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def today_str():
    return date.today().isoformat()


def kv_get(k, default=None):
    c = conn()
    row = c.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
    c.close()
    return row["v"] if row else default


def kv_set(k, v):
    c = conn()
    c.execute("INSERT OR REPLACE INTO kv (k,v) VALUES (?,?)", (k, str(v)))
    c.commit()
    c.close()


def progress_map():
    c = conn()
    rows = c.execute("SELECT * FROM progress").fetchall()
    c.close()
    return {r["card_id"]: dict(r) for r in rows}


def decks_payload():
    pm = progress_map()
    now = now_iso()
    out = []
    total_due = 0
    for d in DECKS:
        due = 0
        learned = 0
        mastered = 0
        for cid in CARD_ORDER:
            c = CARDS[cid]
            if c["deck"] != d["id"]:
                continue
            p = pm.get(cid)
            if p is None or not p.get("due_at") or p["due_at"] <= now:
                due += 1
            if p:
                if p["box"] >= 3:
                    learned += 1
                if p["box"] >= 5:
                    mastered += 1
        total_due += due
        out.append({"id": d["id"], "name": d["name"], "source": d["source"],
                    "total": d["total"], "due": due,
                    "learned": learned, "mastered": mastered})
    return {"decks": out, "total_due": total_due,
            "total_cards": len(CARDS), "built_at": DECK_DATA.get("built_at")}


def cards_payload(deck, mode, limit):
    pm = progress_map()
    now = now_iso()
    ids = [cid for cid in CARD_ORDER
           if deck in (None, "all", "") or CARDS[cid]["deck"] == deck]
    selected = []
    for cid in ids:
        p = pm.get(cid)
        due = p is None or not p.get("due_at") or p["due_at"] <= now
        if mode == "due" and not due:
            continue
        selected.append((cid, p))
    # 到期早的优先；未学过的排在已到期之后
    def sort_key(item):
        cid, p = item
        if p is None:
            return (1, "")
        return (0, p.get("due_at") or "")
    selected.sort(key=sort_key)
    if limit:
        selected = selected[:limit]
    cards = []
    for cid, p in selected:
        c = CARDS[cid]
        cards.append({
            "id": c["id"], "deck": c["deck"], "deck_name": c["deck_name"],
            "prompt": c["prompt"], "answer": c["answer"],
            "tag": c.get("tag", ""), "level": c.get("level", ""),
            "source": c.get("source", ""),
            "box": (p or {}).get("box", 0),
        })
    return {"cards": cards, "count": len(cards)}


def stats_payload():
    c = conn()
    today = today_str()
    reviewed_today = c.execute(
        "SELECT COUNT(DISTINCT card_id) FROM reviews WHERE ts LIKE ?",
        (today + "%",)).fetchone()[0]
    total_reviews = c.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
    box_rows = c.execute("SELECT box, COUNT(*) n FROM progress GROUP BY box").fetchall()
    c.close()
    boxes = {str(i): 0 for i in range(0, 6)}
    for r in box_rows:
        boxes[str(r["box"])] = r["n"]
    done = sum(boxes[str(i)] for i in range(1, 6))
    boxes["0"] = len(CARDS) - done
    goal = int(kv_get("daily_goal", "20"))
    streak = int(kv_get("streak", "0"))
    last = kv_get("last_review_date")
    if last != today:
        # 今天没复习，展示历史连续天数；若昨天也没复习则视为中断
        y = (date.today() - timedelta(days=1)).isoformat()
        if last and last != y:
            streak = 0
    dp = decks_payload()
    return {
        "today_due": dp["total_due"],
        "reviewed_today": reviewed_today,
        "daily_goal": goal,
        "streak": streak,
        "total_cards": dp["total_cards"],
        "total_reviews": total_reviews,
        "boxes": boxes,
        "decks": dp["decks"],
        "today": today,
    }


def apply_review(card_id, deck_id, rating):
    if card_id not in CARDS:
        return None
    now = datetime.now()
    c = conn()
    row = c.execute("SELECT * FROM progress WHERE card_id=?", (card_id,)).fetchone()
    box = row["box"] if row else 0
    reps = (row["reps"] if row else 0) + 1
    lapses = (row["lapses"] if row else 0) + (1 if rating == "forgot" else 0)
    if rating == "forgot":
        nbox, due = 1, now + timedelta(minutes=10)
    elif rating == "vague":
        nbox, due = max(1, box), now + timedelta(days=1)
    else:
        nbox = min(5, box + 1)
        due = now + timedelta(days=BOX_DAYS[nbox])
    c.execute("""INSERT OR REPLACE INTO progress
        (card_id, deck_id, box, due_at, reps, lapses, last_rating, last_reviewed, first_seen)
        VALUES (?,?,?,?,?,?,?,?, COALESCE((SELECT first_seen FROM progress WHERE card_id=?), ?))""",
              (card_id, CARDS[card_id]["deck"], nbox, due.isoformat(timespec="seconds"),
               reps, lapses, rating, now.isoformat(timespec="seconds"), card_id, now_iso()))
    c.execute("INSERT INTO reviews (card_id, deck_id, rating, ts) VALUES (?,?,?,?)",
              (card_id, CARDS[card_id]["deck"], rating, now.isoformat(timespec="seconds")))
    c.commit()
    c.close()

    # 连续打卡
    today = now.date().isoformat()
    last = kv_get("last_review_date")
    streak = int(kv_get("streak", "0"))
    if last != today:
        y = (now.date() - timedelta(days=1)).isoformat()
        streak = streak + 1 if last == y else 1
        kv_set("last_review_date", today)
        kv_set("streak", streak)
    return {"ok": True, "box": nbox, "due_at": due.isoformat(timespec="seconds"),
            "next_in_days": round((due - now).total_seconds() / 86400.0, 2)}


class Handler(BaseHTTPRequestHandler):
    server_version = "Drill/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (datetime.now().strftime("%H:%M:%S"), fmt % args))

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (ConnectionResetError, BrokenPipeError):
            self.close_connection = True

    def _json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _static(self, path):
        if path in ("/", ""):
            path = "/index.html"
        rel = path.lstrip("/")
        full = os.path.normpath(os.path.join(STATIC, rel))
        if not full.startswith(STATIC) or not os.path.isfile(full):
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        ext = os.path.splitext(full)[1].lower()
        with open(full, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", CTYPES.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path == "/api/decks":
                self._json(decks_payload())
            elif u.path == "/api/cards":
                deck = (q.get("deck") or [None])[0]
                mode = (q.get("mode") or ["due"])[0]
                limit = int((q.get("limit") or ["0"])[0])
                self._json(cards_payload(deck, mode, limit))
            elif u.path == "/api/stats":
                self._json(stats_payload())
            elif u.path == "/api/health":
                self._json({"ok": True, "cards": len(CARDS), "decks": len(DECKS)})
            else:
                self._static(u.path)
        except Exception as e:
            self._json({"error": str(e)}, 500)

    def do_POST(self):
        u = urlparse(self.path)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
        except Exception:
            body = {}
        try:
            if u.path == "/api/review":
                res = apply_review(body.get("card_id"), body.get("deck_id"),
                                   body.get("rating"))
                if res is None:
                    self._json({"error": "unknown card"}, 404)
                else:
                    self._json(res)
            elif u.path == "/api/settings":
                goal = int(body.get("daily_goal", 20))
                goal = max(1, min(200, goal))
                kv_set("daily_goal", goal)
                self._json({"ok": True, "daily_goal": goal})
            else:
                self._json({"error": "not found"}, 404)
        except Exception as e:
            self._json({"error": str(e)}, 500)


def main():
    global WORKSPACE, DB, DECKS_PATH
    ap = argparse.ArgumentParser(description="Drill · 间隔重复刷题服务器")
    ap.add_argument("--workspace", default=None,
                    help="个人工作区（默认：技能目录下的 workspace/，或环境变量 JOBPREP_WORKSPACE）")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT, help="端口，默认 %d" % DEFAULT_PORT)
    ap.add_argument("--local", action="store_true",
                    help="只监听本机 127.0.0.1（默认监听局域网，手机才连得上）")
    args = ap.parse_args()
    WORKSPACE = ensure_workspace(find_workspace(args.workspace))
    DB = os.path.join(WORKSPACE, "drill", "drill.db")
    DECKS_PATH = os.path.join(WORKSPACE, "drill", "decks.json")

    if not os.path.exists(DECKS_PATH):
        print("缺少 decks.json，先运行: python build_decks.py")
        return 1
    load_all()
    init_db()
    host = "127.0.0.1" if args.local else "0.0.0.0"
    print("=" * 58)
    print("  Drill · 间隔重复刷题")
    print("=" * 58)
    print("  本机:   http://127.0.0.1:%d" % args.port)
    if host == "0.0.0.0":
        print("  局域网: http://%s:%d   (手机连同一个 Wi-Fi 打开)" % (lan_ip(), args.port))
        print("  注意:   没有密码。同一个网络里的任何设备都能读到卡片（含个人话术），")
        print("           只在可信的 Wi-Fi 上这样用；在公共网络请加 --local。")
    print("  卡组:   %d 个 / 卡片: %d 张" % (len(DECKS), len(CARDS)))
    print("  数据:   %s" % DB)
    print("=" * 58)
    print("  按 Ctrl+C 停止")
    httpd = ThreadingHTTPServer((host, args.port), Handler)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    return 0


if __name__ == "__main__":
    sys.exit(main())
