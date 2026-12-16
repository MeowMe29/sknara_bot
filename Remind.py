import os
import re
import sqlite3
import time
from datetime import datetime
from zoneinfo import ZoneInfo
import telebot
from telebot import types

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "expenses.db")
WSGI_PATH = "/var/www/meowme29_eu_pythonanywhere_com_wsgi.py"
KYIV_TZ = ZoneInfo("Europe/Kyiv")


def load_env_from_wsgi():
    if os.environ.get("BOT_TOKEN") and os.environ.get("MONO_USER_ID"):
        return
    if not os.path.exists(WSGI_PATH):
        return
    with open(WSGI_PATH, "r", encoding="utf-8") as f:
        text = f.read()
    for key in ("BOT_TOKEN", "MONO_USER_ID"):
        if not os.environ.get(key):
            m = re.search(rf'os\.environ\[["\']{key}["\']\]\s*=\s*["\']([^"\']+)["\']', text)
            if m:
                os.environ[key] = m.group(1)


def now_kyiv() -> datetime:
    return datetime.now(KYIV_TZ).replace(tzinfo=None)


def is_done(uid: int, ym: str) -> bool:
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            "SELECT done FROM indicator_checks WHERE user_id = ? AND ym = ?",
            (uid, ym),
        ).fetchone()
        return bool(row and row[0] == 1)


def get_target_uid() -> int:
    env_uid = int(os.environ.get("MONO_USER_ID", "0") or 0)
    if env_uid:
        return env_uid
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute("SELECT user_id FROM user_budget ORDER BY rowid ASC LIMIT 1").fetchone()
        return row[0] if row else 0


def send_reminder(bot: telebot.TeleBot, uid: int, ym: str, text: str):
    ikb = types.InlineKeyboardMarkup()
    ikb.add(types.InlineKeyboardButton("✅ Здано", callback_data=f"ind:done:{ym}"))
    bot.send_message(uid, text, reply_markup=ikb)


def main():
    load_env_from_wsgi()
    token = os.environ.get("BOT_TOKEN", "")
    if not token or not os.path.exists(DB_PATH):
        return

    now = now_kyiv()
    if now.day not in (1, 2):
        return

    uid = get_target_uid()
    if not uid:
        return

    ym = now.strftime("%Y-%m")
    if is_done(uid, ym):
        return

    bot = telebot.TeleBot(token, threaded=False)

    # Якщо задача стартувала трохи раніше 21:00 (наприклад, через перехід на літній час)
    while now_kyiv().hour < 21:
        time.sleep(30)
        if is_done(uid, ym):
            return

    if now_kyiv().hour == 21:
        send_reminder(bot, uid, ym, "📊 Показники!")
        while now_kyiv().hour < 22:
            time.sleep(60)
            if is_done(uid, ym):
                return

    if not is_done(uid, ym):
        send_reminder(bot, uid, ym, "📊 Показники! (нагадування о 22:00)")


if __name__ == "__main__":
    main()