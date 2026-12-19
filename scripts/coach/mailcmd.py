#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mailcmd.py - 邮件指令通道：收信（IMAP）、解析、回信。

设计原则
  1. "批准 / 拒绝"这一步永远是确定性代码，不经过模型。
  2. 只认白名单发件人（secrets.json 的 command_senders），其他邮件只记日志、不回复、不执行。
  3. 指令语法固定；不认识的指令不猜，转成一条任务交给 Hermes（它决定怎么做，但做不了"批准"）。
  4. 每封邮件只处理一次（IMAP UID + UIDVALIDITY 记录在 mail_log）。
"""
import email
import imaplib
import re
from email.utils import parsedate_to_datetime
from email.header import decode_header, make_header
from email.utils import parseaddr


# ---------------------------------------------------------------------------
# 解析邮件
# ---------------------------------------------------------------------------

QUOTE_CUT = re.compile(r"^(>|-{3,}|在.*写道[:：]|On .*wrote:|发自我的.*手机)", re.M)


def _decode(s):
    if not s:
        return ""
    try:
        return str(make_header(decode_header(s)))
    except Exception:
        return s


def _body_text(msg):
    """取第一段 text/plain；没有就退回 text/html 去标签。"""
    plain, html = None, None
    for part in msg.walk():
        ctype = part.get_content_type()
        if ctype not in ("text/plain", "text/html"):
            continue
        payload = part.get_payload(decode=True)
        if payload is None:
            continue
        charset = part.get_content_charset() or "utf-8"
        try:
            text = payload.decode(charset, errors="replace")
        except LookupError:
            text = payload.decode("utf-8", errors="replace")
        if ctype == "text/plain" and plain is None:
            plain = text
        elif ctype == "text/html" and html is None:
            html = text
    if plain:
        return plain
    if html:
        return re.sub(r"<[^>]+>", " ", html)
    return ""


def parse_message(raw_bytes):
    """RFC822 原文 -> {"from", "subject", "command", "note", "message_id"}"""
    msg = email.message_from_bytes(raw_bytes)
    body = _body_text(msg)
    body = QUOTE_CUT.split(body)[0]           # 引用的历史邮件不要
    lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
    subject = _decode(msg.get("Subject", "")).replace("Re:", "").replace("回复:", "").strip()
    raw_subject = _decode(msg.get("Subject", ""))
    first = lines[0] if lines else subject
    note = " ".join(lines[1:]) if len(lines) > 1 else ""
    try:
        date = parsedate_to_datetime(msg.get("Date")).timestamp()
    except Exception:
        date = 0
    return {
        "from": parseaddr(msg.get("From", ""))[1].lower(),
        "subject": subject,
        "raw_subject": raw_subject,
        "is_reply": bool(re.match(r"^\s*(re|回复|答复)\s*[:：]", raw_subject, re.I)) or bool(msg.get("In-Reply-To")),
        "date": date,
        "command": first.strip(),
        "note": note.strip(),
        "message_id": msg.get("Message-ID", ""),
        "auth": msg.get("Authentication-Results", ""),   # 收件服务器写的 SPF/DKIM 结果
    }


def is_spoofed(m):
    """发件人域名 SPF 校验失败 = 伪造的 From。没有这个头（站内邮件）视为可信，交给白名单判断。"""
    return "spf=fail" in (m.get("auth") or "").lower()


# ---------------------------------------------------------------------------
# 指令语法（严格）
# ---------------------------------------------------------------------------

def parse_command(text):
    """ -> (kind, arg) ；kind in
        approve / reject / status / radar / vet / interview / interview_off / today / task / unknown
    """
    t = (text or "").strip()
    t = re.sub(r"^(回复|Re|re)[:：]\s*", "", t)
    low = t.lower()
    # 编号可以省略（直接回复审批邮件说"同意"即可），到时从邮件标题里取
    m = re.match(r"^(批准|同意|可以|好的|好|行|approve|ok|yes)[\s！!。.]*(?:#?(\d+))?(.*)$", t, re.I)
    if m:
        return "approve", {"id": int(m.group(2)) if m.group(2) else None, "note": m.group(3).strip()}
    m = re.match(r"^(拒绝|不同意|不行|驳回|reject|no|deny)[\s！!。.]*(?:#?(\d+))?(.*)$", t, re.I)
    if m:
        return "reject", {"id": int(m.group(2)) if m.group(2) else None, "note": m.group(3).strip()}
    if re.match(r"^(状态|进度|status|pending)$", low):
        return "status", None
    m = re.match(r"^(雷达|搜岗位|找工作|radar)\s*(.*)$", t)
    if m or low.startswith("radar"):
        return "radar", {"query": (m.group(2).strip() if m else "")}
    m = re.match(r"^(背调|查公司|vet)\s*(.+)$", t)
    if m or low.startswith("vet "):
        return "vet", {"company": m.group(2).strip() if m else ""}
    m = re.match(r"^(面试结束|面试完了|结束面试|interview off)$", low)
    if m:
        return "interview_off", None
    m = re.match(r"^面试\s*(\d{4}-\d{1,2}-\d{1,2})\s*(.*)$", t)
    if m:
        return "interview", {"date": m.group(1), "note": m.group(2).strip()}
    if re.match(r"^(今日|今天|计划|today|plan)$", low):
        return "today", None
    if t:
        return "task", {"text": t}
    return "unknown", None


# ---------------------------------------------------------------------------
# IMAP（QQ 邮箱需要先发 ID 命令，否则报 Unsafe Login）
# ---------------------------------------------------------------------------

def imap_connect(host, user, password, port=993):
    M = imaplib.IMAP4_SSL(host, port)
    M.login(user, password)
    try:
        typ, dat = M._simple_command("ID", '("name" "coach" "version" "1.0")')
        M._untagged_response(typ, dat, "ID")
    except Exception:
        pass                                # 不支持 ID 的服务器直接跳过
    return M


def fetch_unseen(M, mailbox="INBOX"):
    """返回 [(uidvalidity, uid, raw_bytes)]，并把它们标成已读。"""
    typ, _ = M.select(mailbox)
    if typ != "OK":
        return []
    uidvalidity = int(M.response("UIDVALIDITY")[1][0] or 0)
    typ, data = M.uid("search", None, "UNSEEN")
    if typ != "OK" or not data or not data[0]:
        return []
    out = []
    for uid in data[0].split():
        typ, msgdata = M.uid("fetch", uid, "(RFC822)")
        if typ != "OK" or not msgdata or not msgdata[0]:
            continue
        raw = msgdata[0][1]
        out.append((uidvalidity, int(uid), raw))
        M.uid("store", uid, "+FLAGS", "\\Seen")
    return out


def fetch_since(M, since_ts, mailbox="INBOX"):
    """按到达日期取邮件（IMAP SINCE 只精确到天，所以往前多取一天靠本地 mail_log 去重）。
    不依赖 UNSEEN：任何客户端读过邮件都不会漏指令。返回 [(uidvalidity, uid, raw_bytes)]。"""
    import time as _time
    day = _time.strftime("%d-%b-%Y", _time.localtime(since_ts - 86400))
    typ, _ = M.select(mailbox)
    if typ != "OK":
        return []
    uidvalidity = int(M.response("UIDVALIDITY")[1][0] or 0)
    typ, data = M.uid("search", None, "SINCE", day)
    if typ != "OK" or not data or not data[0]:
        return []
    out = []
    for uid in data[0].split():
        typ, msgdata = M.uid("fetch", uid, "(BODY.PEEK[])")
        if typ != "OK" or not msgdata or not msgdata[0]:
            continue
        out.append((uidvalidity, int(uid), msgdata[0][1]))
    return out
