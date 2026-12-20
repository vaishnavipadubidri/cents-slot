#!/usr/bin/env python3
"""
CISIA TOLC (CENT) slot watcher — CENT@HOME seats only.

Checks the CISIA calendar and alerts (Telegram + email) when ANY
university opens a seat for the CENT@HOME (CENT@CASA) format. It alerts
only about a session that NEWLY became available since the last check,
so you aren't spammed while a seat stays open.

Modes:
    python slot_watcher.py once    # one check
    python slot_watcher.py loop    # keep checking (CHECK_EVERY_SEC, MAX_MINUTES)
    python slot_watcher.py test    # send a test alert right now
"""

import os
import re
import sys
import time
import json
import smtplib
import urllib.parse
import urllib.request
from email.message import EmailMessage

# ============================================================
# CONFIG (sensitive values come from environment / GitHub secrets)
# ============================================================

URL = os.environ.get("WATCH_URL") or \
    "https://testcisia.it/calendario.php?tolc=cents&l=gb&lingua=inglese"

WATCH_FORMATS = ["CENT@HOME", "CENT@CASA"]
AVAILABLE_LABELS = ["AVAILABLE SEATS", "POSTI DISPONIBILI"]

# --- Telegram ---
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

# --- Email via Gmail SMTP ---
# Recipients come from the EMAIL_TO secret (comma-separated).
EMAIL_TO = [e.strip() for e in (os.environ.get("EMAIL_TO") or "").split(",") if e.strip()]
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587
SMTP_USER = os.environ.get("SMTP_USER")
SMTP_PASS = os.environ.get("SMTP_PASS")

# --- Loop timing ---
CHECK_EVERY_SEC = int(os.environ.get("CHECK_EVERY_SEC") or "60")
MAX_MINUTES = int(os.environ.get("MAX_MINUTES") or "0")   # 0 = run forever

STATE_FILE = "state.json"

# ============================================================


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (SlotWatcher)"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode("utf-8", "ignore")


def _clean(fragment):
    text = re.sub(r"<[^>]+>", " ", fragment)
    text = re.sub(r"&nbsp;", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _norm(s):
    return s.upper().replace(" ", "")


def available_home_sessions(html):
    """Return {stable_key: human_label} for CENT@HOME/CASA rows with open seats."""
    found = {}
    for row in re.split(r"<tr\b", html, flags=re.I):
        cells = [_clean(c) for c in re.findall(r"<td\b[^>]*>(.*?)</td>", row, flags=re.I | re.S)]
        cells = [c for c in cells if c]
        if not cells:
            continue
        row_norm = _norm(" | ".join(cells))
        if not any(fmt in row_norm for fmt in (_norm(f) for f in WATCH_FORMATS)):
            continue
        if not any(_norm(lbl) in row_norm for lbl in AVAILABLE_LABELS):
            continue
        state_norms = [_norm(l) for l in AVAILABLE_LABELS] + ["NOTLONGERAVAILABLE"]
        key_cells = [c for c in cells
                     if _norm(c) not in state_norms and not re.fullmatch(r"[-\d]+", c)]
        found[" | ".join(key_cells)] = " · ".join(cells)
    return found


def _send_telegram(title, message):
    if not (TELEGRAM_TOKEN and TELEGRAM_CHAT_ID):
        print("telegram skipped (token/chat id not set)")
        return
    data = urllib.parse.urlencode({
        "chat_id": TELEGRAM_CHAT_ID,
        "text": f"{title}\n\n{message}",
        "disable_web_page_preview": "true",
    }).encode()
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=30).read()
    print("telegram sent")


def _send_email(title, message):
    if not (SMTP_USER and SMTP_PASS and EMAIL_TO):
        print("email skipped (SMTP creds / EMAIL_TO not set)")
        return
    msg = EmailMessage()
    msg["Subject"] = title
    msg["From"] = SMTP_USER
    msg["To"] = ", ".join(EMAIL_TO)
    msg.set_content(message)
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as s:
        s.starttls()
        s.login(SMTP_USER, SMTP_PASS)
        s.send_message(msg)
    print(f"email sent to {len(EMAIL_TO)} recipient(s)")


def notify(title, message):
    try:
        _send_telegram(title, message)
    except Exception as e:
        print("telegram failed:", e)
    try:
        _send_email(title, message)
    except Exception as e:
        print("email failed:", e)


def load_state():
    try:
        with open(STATE_FILE) as f:
            return set(json.load(f).get("open_keys", []))
    except Exception:
        return set()


def save_state(open_keys):
    with open(STATE_FILE, "w") as f:
        json.dump({"open_keys": sorted(open_keys)}, f)


def check_once():
    stamp = time.strftime("%H:%M:%S")
    current = available_home_sessions(fetch(URL))
    previously_open = load_state()
    newly_open = [current[k] for k in current if k not in previously_open]

    if newly_open:
        body = "CENT@HOME seats just opened:\n\n" + "\n\n".join(f"• {s}" for s in newly_open)
        body += f"\n\nBook here:\n{URL}"
        notify("🎟️ CENT@HOME seat available", body)
        print(f"[{stamp}] NEW ({len(newly_open)}) -> alerts sent")
    elif current:
        print(f"[{stamp}] {len(current)} @HOME seat(s) open, already alerted")
    else:
        print(f"[{stamp}] no CENT@HOME seats open")

    save_state(set(current.keys()))
    return newly_open


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "once"

    if mode == "test":
        notify("🔔 Watcher test",
               f"Test alert — Telegram + email are working ✅\n\n{URL}")
        print("test alert sent")

    elif mode == "loop":
        print(f"Watching CENT@HOME every {CHECK_EVERY_SEC}s"
              + (f" for up to {MAX_MINUTES} min" if MAX_MINUTES else " (forever)"))
        start = time.time()
        while True:
            try:
                check_once()
            except Exception as e:
                print("error:", e)
            if MAX_MINUTES and (time.time() - start) >= MAX_MINUTES * 60:
                print("max runtime reached — exiting so the next run can take over")
                break
            time.sleep(CHECK_EVERY_SEC)

    else:
        check_once()
