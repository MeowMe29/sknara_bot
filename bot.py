import csv
import io
import os
import re
import sqlite3
from datetime import datetime, timedelta
import telebot
from telebot import types

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TOKEN = os.environ.get("BOT_TOKEN", "")
DB_PATH = os.path.join(BASE_DIR, "expenses.db")

CATEGORIES = ["дорога", "маркет", "їжа", "паби", "аптеки", "інше"]
CAT_EMOJI = {
    "дорога": "🚗",
    "маркет": "🛒",
    "їжа": "🍔",
    "паби": "🍺",
    "аптеки": "💊",
    "інше": "📦",
}
CAT_ALIASES = {
    "транспорт": "дорога",
}
LVIV_TEMPLATE = {
    "дорога": 370.0,
    "їжа": 300.0,
    "маркет": 500.0,
    "паби": 330.0,
    "інше": 100.0,
    "аптеки": 0.0,
}
HOME_TEMPLATE = {
    "дорога": 0.0,
    "їжа": 0.0,
    "маркет": 400.0,
    "паби": 0.0,
    "інше": 0.0,
    "аптеки": 0.0,
}
WEEKEND_TICKETS_TOTAL = 320.0
WEEKEND_SUNDAY_LIMIT = 100.0

MCC_MAP = {
    "дорога": {4111, 4112, 4121, 4131, 4784, 5541, 5542, 7523},
    "маркет": {5311, 5331, 5399, 5411, 5422, 5441, 5451, 5462, 5499, 5977},
    "їжа": {5811, 5812, 5814},
    "паби": {5813, 5921},
    "аптеки": {5912, 8011, 8021, 8043, 8062, 8071, 8099},
}

BTN_EXPENSES = "💸 Витрати"
BTN_HISTORY = "📜 Історія"
BTN_SETTINGS = "⚙️ Налаштування"

bot = telebot.TeleBot(TOKEN, threaded=False)
user_states = {}


def get_conn():
    return sqlite3.connect(DB_PATH)


def init_db():
    with get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_budget (
                user_id INTEGER PRIMARY KEY,
                total_budget REAL DEFAULT 0,
                total_spent REAL DEFAULT 0,
                cycle_start TEXT,
                cycle_days INTEGER DEFAULT 3,
                bank_balance REAL DEFAULT 0,
                piggy_bank REAL DEFAULT 0,
                cycle_mode TEXT DEFAULT 'custom',
                extra_budget REAL DEFAULT 0
            )
        """)
        cols = [r[1] for r in conn.execute("PRAGMA table_info(user_budget)").fetchall()]
        if "cycle_days" not in cols:
            conn.execute("ALTER TABLE user_budget ADD COLUMN cycle_days INTEGER DEFAULT 3")
        if "bank_balance" not in cols:
            conn.execute("ALTER TABLE user_budget ADD COLUMN bank_balance REAL DEFAULT 0")
        if "piggy_bank" not in cols:
            conn.execute("ALTER TABLE user_budget ADD COLUMN piggy_bank REAL DEFAULT 0")
        if "cycle_mode" not in cols:
            conn.execute("ALTER TABLE user_budget ADD COLUMN cycle_mode TEXT DEFAULT 'custom'")
        if "extra_budget" not in cols:
            conn.execute("ALTER TABLE user_budget ADD COLUMN extra_budget REAL DEFAULT 0")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS categories (
                user_id INTEGER,
                name TEXT,
                budget REAL DEFAULT 0,
                spent REAL DEFAULT 0,
                PRIMARY KEY (user_id, name)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                category TEXT,
                amount REAL,
                note TEXT DEFAULT '',
                created_at TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS mono_seen (
                mono_id TEXT PRIMARY KEY
            )
        """)


def ensure_user(user_id: int):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT user_id FROM user_budget WHERE user_id = ?", (user_id,)
        ).fetchone()
        if not row:
            conn.execute(
                """INSERT INTO user_budget
                   (user_id, total_budget, total_spent, cycle_start, cycle_days, bank_balance, piggy_bank, cycle_mode, extra_budget)
                   VALUES (?, 0, 0, ?, 3, 0, 0, 'custom', 0)""",
                (user_id, datetime.now().isoformat()),
            )
        for cat in CATEGORIES:
            conn.execute(
                "INSERT OR IGNORE INTO categories (user_id, name, budget, spent) VALUES (?, ?, 0, 0)",
                (user_id, cat),
            )


def sync_total_budget(conn, user_id: int) -> float:
    cats_sum = conn.execute(
        "SELECT COALESCE(SUM(budget), 0) FROM categories WHERE user_id = ?",
        (user_id,),
    ).fetchone()[0]
    extra = conn.execute(
        "SELECT COALESCE(extra_budget, 0) FROM user_budget WHERE user_id = ?",
        (user_id,),
    ).fetchone()[0]
    total = cats_sum + extra
    conn.execute(
        "UPDATE user_budget SET total_budget = ? WHERE user_id = ?",
        (total, user_id),
    )
    return total


def detect_category_by_mcc(mcc: int, desc: str) -> str:
    d = desc.lower()
    if "аптека" in d or "apteka" in d:
        return "аптеки"
    if any(w in d for w in ("glovo", "bolt food", "mc donald", "kfc", "пузата")):
        return "їжа"
    if any(w in d for w in ("uklon", "bolt", "uber", "укрзалізниця", "uz.gov")):
        return "дорога"
    for cat, codes in MCC_MAP.items():
        if mcc in codes:
            return cat
    return "інше"


def is_internal_mono_op(desc: str) -> bool:
    d = desc.lower()
    keywords = (
        "банку", "банки", "банці", "банкою",
        "округлен", "свою картку", "власну картку",
        "чорну картку", "чорної картки", "білу картку", "білої картки",
        "на картку", "з картки", "між своїми",
        "єпідтрим", "валютну картку", "валютної картки",
        "термінал", "поповнення картки", "поповнення готівкою",
        "ibox", "easypay", "city24", "cash-in", "банкомат",
    )
    return any(k in d for k in keywords)


def mono_fix_keyboard(tx_id: int, current_cat: str):
    ikb = types.InlineKeyboardMarkup(row_width=3)
    ikb.add(
        *[
            types.InlineKeyboardButton(f"{CAT_EMOJI[c]} {c}", callback_data=f"mfix:{tx_id}:{c}")
            for c in CATEGORIES if c != current_cat
        ]
    )
    ikb.add(types.InlineKeyboardButton("❌ Скасувати (не витрата)", callback_data=f"mdel:{tx_id}"))
    return ikb


def process_monobank_event(payload: dict):
    if payload.get("type") != "StatementItem":
        return
    item = payload.get("data", {}).get("statementItem", {})
    mono_id = item.get("id")
    amount_kop = item.get("amount", 0)
    if not mono_id or amount_kop == 0:
        return

    with get_conn() as conn:
        if conn.execute("SELECT 1 FROM mono_seen WHERE mono_id = ?", (mono_id,)).fetchone():
            return
        row = conn.execute("SELECT user_id FROM user_budget LIMIT 1").fetchone()
        if not row:
            return
        uid = row[0]
        conn.execute("INSERT INTO mono_seen (mono_id) VALUES (?)", (mono_id,))

        desc = (item.get("description") or "Monobank").strip()
        if is_internal_mono_op(desc):
            return

        uah = round(abs(amount_kop) / 100.0, 2)
        mcc = int(item.get("mcc") or 0)

        if amount_kop > 0:
            conn.execute(
                "UPDATE user_budget SET bank_balance = bank_balance + ? WHERE user_id = ?",
                (uah, uid),
            )
            bank_balance = conn.execute(
                "SELECT bank_balance FROM user_budget WHERE user_id = ?", (uid,)
            ).fetchone()[0]
            ikb = types.InlineKeyboardMarkup()
            ikb.add(types.InlineKeyboardButton("❌ Не додавати в банк", callback_data=f"mbdel:{uah}"))
            bot.send_message(
                uid,
                f"💳 Monobank: +{uah:.2f} грн ({desc})\n"
                f"🏦 Зараховано в банк. Баланс банку: {bank_balance:.2f} грн",
                reply_markup=ikb,
            )
            return

        cat = detect_category_by_mcc(mcc, desc)
        conn.execute(
            "UPDATE categories SET spent = spent + ? WHERE user_id = ? AND name = ?",
            (uah, uid, cat),
        )
        conn.execute(
            "UPDATE user_budget SET total_spent = total_spent + ?, bank_balance = bank_balance - ? WHERE user_id = ?",
            (uah, uah, uid),
        )
        cur = conn.execute(
            "INSERT INTO transactions (user_id, category, amount, note, created_at) VALUES (?, ?, ?, ?, ?)",
            (uid, cat, uah, desc, datetime.now().isoformat()),
        )
        tx_id = cur.lastrowid

        cat_budget, cat_spent = conn.execute(
            "SELECT budget, spent FROM categories WHERE user_id = ? AND name = ?",
            (uid, cat),
        ).fetchone()
        total_budget, total_spent, bank_balance = conn.execute(
            "SELECT total_budget, total_spent, bank_balance FROM user_budget WHERE user_id = ?",
            (uid,),
        ).fetchone()

    cat_left = cat_budget - cat_spent
    total_left = total_budget - total_spent
    emoji = CAT_EMOJI.get(cat, "📂")
    msg = (
        f"💳 Monobank: -{uah:.2f} грн ({desc})\n"
        f"{emoji} Категорія: {cat} (залишок: {cat_left:.2f} грн)\n"
        f"💰 Активний бюджет: {total_left:.2f} грн | 🏦 Банк: {bank_balance:.2f} грн"
    )
    if cat_left < 0 or total_left < 0:
        msg += "\n⚠️ Увага: ліміт перевищено!"

    bot.send_message(uid, msg, reply_markup=mono_fix_keyboard(tx_id, cat))


def main_keyboard():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(BTN_EXPENSES)
    kb.row(BTN_HISTORY, BTN_SETTINGS)
    return kb


def parse_amount(text: str):
    try:
        val = float(text.strip().replace(",", "."))
        return val if val > 0 else None
    except ValueError:
        return None


def parse_days(text: str):
    try:
        val = int(text.strip())
        return val if 1 <= val <= 365 else None
    except ValueError:
        return None


def progress_bar(spent: float, budget: float, width: int = 8) -> str:
    if budget <= 0:
        return "░" * width
    pct = max(0, min(100, int((spent / budget) * 100)))
    filled = min(width, round((spent / budget) * width))
    return f"{'█' * filled}{'░' * (width - filled)} {pct}%"


def weekend_guidance(total_left: float, road_spent: float) -> list:
    tickets_left = max(0.0, WEEKEND_TICKETS_TOTAL - road_spent)
    free_left = max(0.0, total_left - tickets_left)
    sunday_target = WEEKEND_SUNDAY_LIMIT
    weekday = datetime.now().weekday()

    if weekday == 4:
        fri_sat = max(0.0, free_left - sunday_target)
        return [
            f"📆 Сьогодні (Пт): ~{fri_sat / 2:.0f} грн/день (Пт+Сб: {fri_sat:.0f} грн)",
            f"🌅 На неділю відкладено: {sunday_target:.0f} грн",
        ]
    elif weekday == 5:
        sat_left = max(0.0, free_left - sunday_target)
        return [f"📆 Сьогодні (Сб): {sat_left:.0f} грн (на неділю лишаємо {sunday_target:.0f} грн)"]
    elif weekday == 6:
        return [f"📆 Сьогодні (Нд): {free_left:.0f} грн (ліміт: {sunday_target:.0f} грн)"]
    else:
        fri_sat = max(0.0, free_left - sunday_target)
        return [f"📆 План Пт–Сб: ~{fri_sat / 2:.0f} грн/день | Нд: {sunday_target:.0f} грн"]


def apply_expense(user_id: int, category: str, amount: float, note: str = ""):
    with get_conn() as conn:
        conn.execute(
            "UPDATE categories SET spent = spent + ? WHERE user_id = ? AND name = ?",
            (amount, user_id, category),
        )
        conn.execute(
            "UPDATE user_budget SET total_spent = total_spent + ?, bank_balance = bank_balance - ? WHERE user_id = ?",
            (amount, amount, user_id),
        )
        conn.execute(
            "INSERT INTO transactions (user_id, category, amount, note, created_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, category, amount, note, datetime.now().isoformat()),
        )
        cat_budget, cat_spent = conn.execute(
            "SELECT budget, spent FROM categories WHERE user_id = ? AND name = ?",
            (user_id, category),
        ).fetchone()
        total_budget, total_spent, bank_balance = conn.execute(
            "SELECT total_budget, total_spent, bank_balance FROM user_budget WHERE user_id = ?",
            (user_id,),
        ).fetchone()

    cat_left = cat_budget - cat_spent
    total_left = total_budget - total_spent
    emoji = CAT_EMOJI.get(category, "📂")
    note_str = f" — {note}" if note else ""

    reply = (
        f"✅ Списано {amount:.2f} грн ({emoji} {category}{note_str})\n"
        f"{emoji} Залишок «{category}»: {cat_left:.2f} грн\n"
        f"💰 Активний бюджет: {total_left:.2f} грн\n"
        f"🏦 Банк: {bank_balance:.2f} грн"
    )
    if cat_left < 0 or total_left < 0:
        reply += "\n⚠️ Увага: ліміт перевищено!"
    return reply


def apply_transfer(user_id: int, from_cat: str, to_cat: str, amount: float) -> str:
    if from_cat == to_cat:
        return "⚠️ Не можна перевести кошти в ту саму категорію."

    with get_conn() as conn:
        from_budget, _ = conn.execute(
            "SELECT budget, spent FROM categories WHERE user_id = ? AND name = ?",
            (user_id, from_cat),
        ).fetchone()
        if from_budget < amount:
            return f"⚠️ У «{CAT_EMOJI.get(from_cat, '')} {from_cat}» ліміт лише {from_budget:.2f} грн — не вистачає для переказу."

        conn.execute(
            "UPDATE categories SET budget = budget - ? WHERE user_id = ? AND name = ?",
            (amount, user_id, from_cat),
        )
        conn.execute(
            "UPDATE categories SET budget = budget + ? WHERE user_id = ? AND name = ?",
            (amount, user_id, to_cat),
        )
        sync_total_budget(conn, user_id)

        new_from_b, new_from_s = conn.execute(
            "SELECT budget, spent FROM categories WHERE user_id = ? AND name = ?",
            (user_id, from_cat),
        ).fetchone()
        new_to_b, new_to_s = conn.execute(
            "SELECT budget, spent FROM categories WHERE user_id = ? AND name = ?",
            (user_id, to_cat),
        ).fetchone()

    return (
        f"🔀 Переведено {amount:.2f} грн: {CAT_EMOJI[from_cat]} {from_cat} → {CAT_EMOJI[to_cat]} {to_cat}\n"
        f"{CAT_EMOJI[from_cat]} {from_cat}: залишок {new_from_b - new_from_s:.2f} / {new_from_b:.2f} грн\n"
        f"{CAT_EMOJI[to_cat]} {to_cat}: залишок {new_to_b - new_to_s:.2f} / {new_to_b:.2f} грн"
    )


@bot.message_handler(commands=["start", "help"])
def cmd_start(message):
    ensure_user(message.from_user.id)
    user_states.pop(message.from_user.id, None)
    bot.send_message(
        message.chat.id,
        "Привіт! Панель управління оновлено.\n\n"
        "Швидкі команди текстом:\n"
        "• `180 їжа шаурма` — витрата\n"
        "• `+200 їжа` або `+5000 банк` — надходження\n"
        "• `100 маркет-паби` — переказ між категоріями",
        parse_mode="Markdown",
        reply_markup=main_keyboard(),
    )


@bot.message_handler(func=lambda m: m.text == BTN_EXPENSES)
def btn_expenses(message):
    uid = message.from_user.id
    ensure_user(uid)
    user_states.pop(uid, None)

    with get_conn() as conn:
        total_budget, total_spent, cycle_start, cycle_days, bank_balance, piggy_bank, cycle_mode = conn.execute(
            """SELECT total_budget, total_spent, cycle_start, cycle_days, bank_balance, piggy_bank, cycle_mode
               FROM user_budget WHERE user_id = ?""",
            (uid,),
        ).fetchone()
        cats = conn.execute(
            "SELECT name, budget, spent FROM categories WHERE user_id = ?",
            (uid,),
        ).fetchall()

    cycle_days = cycle_days or 3
    cycle_mode = cycle_mode or "custom"
    bank_balance = bank_balance or 0
    piggy_bank = piggy_bank or 0
    cat_map = {name: (budget, spent) for name, budget, spent in cats}

    end_dt = datetime.fromisoformat(cycle_start) + timedelta(days=cycle_days)
    rem = end_dt - datetime.now()
    total_left = total_budget - total_spent

    if cycle_mode in ("lviv", "weekend"):
        header_time = "🦁 Режим: Львів (Пт–Нд)"
        road_spent = cat_map.get("дорога", (0, 0))[1]
        guidance_lines = weekend_guidance(total_left, road_spent)
    else:
        if cycle_mode == "home":
            header_time = "🏠 Режим: Дім (Пн–Чт)"
        elif rem.total_seconds() > 0:
            header_time = f"⏳ До кінця циклу: {rem.days} дн. {rem.seconds // 3600} год. (з {cycle_days} дн.)"
        else:
            header_time = f"⏳ Період ({cycle_days} дн.) завершився — онови в «{BTN_SETTINGS}»"

        if rem.total_seconds() > 0:
            days_for_avg = max(1.0, rem.total_seconds() / 86400)
            guidance_lines = [f"📆 Орієнтир: ~{max(0.0, total_left) / days_for_avg:.0f} грн/день"]
        else:
            guidance_lines = ["📆 Період завершено"]

    lines = [
        header_time,
        f"💰 Активний бюджет: {total_left:.2f} / {total_budget:.2f} грн",
        *guidance_lines,
        f"🏦 Банк (загальний): {bank_balance:.2f} грн",
        f"🪙 Скарбничка: {piggy_bank:.2f} грн\n",
        "📂 Категорії:",
    ]
    for cat in CATEGORIES:
        b, s = cat_map.get(cat, (0, 0))
        bar = progress_bar(s, b)
        lines.append(f"{CAT_EMOJI[cat]} {cat}: {b - s:.2f} / {b:.2f} грн  [{bar}]")

    lines.append("\nОбери категорію для запису або напиши «сума категорія [нотатка]»:")

    ikb = types.InlineKeyboardMarkup(row_width=3)
    ikb.add(
        *[
            types.InlineKeyboardButton(f"{CAT_EMOJI[c]} {c}", callback_data=f"exp:{c}")
            for c in CATEGORIES
        ]
    )

    bot.send_message(message.chat.id, "\n".join(lines), reply_markup=ikb)


@bot.message_handler(func=lambda m: m.text == BTN_HISTORY)
def btn_history(message):
    uid = message.from_user.id
    ensure_user(uid)
    user_states.pop(uid, None)

    with get_conn() as conn:
        rows = conn.execute(
            "SELECT category, amount, note, created_at FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 12",
            (uid,),
        ).fetchall()

    if not rows:
        bot.send_message(message.chat.id, "📜 Історія витрат поки порожня.")
        return

    lines = ["📜 Останні витрати:"]
    for cat, amount, note, created_
