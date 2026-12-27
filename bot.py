import csv
import io
import json
import os
import re
import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import telebot
from telebot import types

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TOKEN = os.environ.get("BOT_TOKEN", "")
MONO_USER_ID = int(os.environ.get("MONO_USER_ID", "0") or 0)
DB_PATH = os.path.join(BASE_DIR, "expenses.db")
KYIV_TZ = ZoneInfo("Europe/Kyiv")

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
WEEKEND_FRI_TICKET = 160.0
WEEKEND_SUNDAY_LIMIT = 260.0

MCC_MAP = {
    "дорога": {4111, 4112, 4121, 4131, 4784, 5541, 5542, 7523},
    "маркет": {5311, 5331, 5399, 5411, 5422, 5441, 5451, 5462, 5499, 5977},
    "їжа": {5811, 5812, 5814},
    "паби": {5813, 5921},
    "аптеки": {5912, 8011, 8021, 8043, 8062, 8071, 8099},
}

BTN_EXPENSES = "💸 Витрати"
BTN_MANDATORY = "📌 Обов'язкові"
BTN_SETTINGS = "⚙️ Налаштування"

MANDATORY_TOP = ["комуналка", "сервіси", "кредити", "бонька", "борг"]
MANDATORY_SUBS = {
    "сервіси": ["спотіфай", "кс", "інтернет", "гуггл", "інше_с"],
    "кредити": ["моно", "пб"],
    "бонька": ["корм", "наповнювач"],
}
MANDATORY_ITEMS = ["комуналка", "спотіфай", "кс", "інтернет", "гуггл", "інше_с", "моно", "пб", "корм", "наповнювач", "борг"]
MANDATORY_LABEL = {
    "комуналка": "Комуналка",
    "сервіси": "Сервіси",
    "кредити": "Кредити",
    "бонька": "Бонька",
    "борг": "Борг",
    "спотіфай": "Спотіфай",
    "кс": "КС",
    "інтернет": "Інтернет",
    "гуггл": "Гуггл",
    "інше_с": "Інше",
    "моно": "Моно",
    "пб": "ПБ",
    "корм": "Корм",
    "наповнювач": "Наповнювач",
}
MANDATORY_EMOJI = {
    "комуналка": "🏠",
    "сервіси": "📱",
    "кредити": "💳",
    "бонька": "🐾",
    "борг": "🤝",
    "спотіфай": "🎵",
    "кс": "📶",
    "інтернет": "🌐",
    "гуггл": "☁️",
    "інше_с": "📦",
    "моно": "🖤",
    "пб": "💚",
    "корм": "🥫",
    "наповнювач": "🪨",
}
MANDATORY_ALIASES = {
    "комуналка": "комуналка",
    "сервіси": "сервіси",
    "спотіфай": "спотіфай",
    "spotify": "спотіфай",
    "кс": "кс",
    "київстар": "кс",
    "kyivstar": "кс",
    "інтернет": "інтернет",
    "гуггл": "гуггл",
    "гугл": "гуггл",
    "google": "гуггл",
    "інше_с": "інше_с",
    "сервіси_інше": "інше_с",
    "моно": "моно",
    "monobank": "моно",
    "пб": "пб",
    "приват": "пб",
    "приватбанк": "пб",
    "бонька": "бонька",
    "корм": "корм",
    "наповнювач": "наповнювач",
    "борг": "борг",
}
MANDATORY_PARENT = {
    sub: grp for grp, subs in MANDATORY_SUBS.items() for sub in subs
}

bot = telebot.TeleBot(TOKEN, threaded=False)
user_states = {}


def now_kyiv() -> datetime:
    return datetime.now(KYIV_TZ).replace(tzinfo=None)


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
                extra_budget REAL DEFAULT 0,
                sunday_limit REAL DEFAULT 260,
                mandatory_ym TEXT DEFAULT '',
                last_exp_chat_id INTEGER DEFAULT 0,
                last_exp_msg_id INTEGER DEFAULT 0,
                debt_tetyanka REAL DEFAULT 0,
                piggy_covered REAL DEFAULT 0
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
        if "sunday_limit" not in cols:
            conn.execute("ALTER TABLE user_budget ADD COLUMN sunday_limit REAL DEFAULT 260")
        if "mandatory_ym" not in cols:
            conn.execute("ALTER TABLE user_budget ADD COLUMN mandatory_ym TEXT DEFAULT ''")
        if "last_exp_chat_id" not in cols:
            conn.execute("ALTER TABLE user_budget ADD COLUMN last_exp_chat_id INTEGER DEFAULT 0")
        if "last_exp_msg_id" not in cols:
            conn.execute("ALTER TABLE user_budget ADD COLUMN last_exp_msg_id INTEGER DEFAULT 0")
        if "debt_tetyanka" not in cols:
            conn.execute("ALTER TABLE user_budget ADD COLUMN debt_tetyanka REAL DEFAULT 0")
        if "piggy_covered" not in cols:
            conn.execute("ALTER TABLE user_budget ADD COLUMN piggy_covered REAL DEFAULT 0")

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
        conn.execute("""
            CREATE TABLE IF NOT EXISTS mandatory_expenses (
                user_id INTEGER,
                name TEXT,
                amount REAL DEFAULT 0,
                is_paid INTEGER DEFAULT 0,
                PRIMARY KEY (user_id, name)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS indicator_checks (
                user_id INTEGER,
                ym TEXT,
                done INTEGER DEFAULT 0,
                PRIMARY KEY (user_id, ym)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS cycle_snapshots (
                user_id INTEGER PRIMARY KEY,
                snapshot_json TEXT,
                created_at TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS expenses_archive (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                text TEXT,
                created_at TEXT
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
                   (user_id, total_budget, total_spent, cycle_start, cycle_days, bank_balance, piggy_bank, cycle_mode, extra_budget, sunday_limit, mandatory_ym)
                   VALUES (?, 0, 0, ?, 3, 0, 0, 'custom', 0, 260, ?)""",
                (user_id, now_kyiv().isoformat(), now_kyiv().strftime("%Y-%m")),
            )
        for cat in CATEGORIES:
            conn.execute(
                "INSERT OR IGNORE INTO categories (user_id, name, budget, spent) VALUES (?, ?, 0, 0)",
                (user_id, cat),
            )
        for item in MANDATORY_ITEMS:
            conn.execute(
                "INSERT OR IGNORE INTO mandatory_expenses (user_id, name, amount, is_paid) VALUES (?, ?, 0, 0)",
                (user_id, item),
            )


def sync_total_budget(conn, user_id: int) -> float:
    cats_sum = conn.execute(
        "SELECT COALESCE(SUM(budget), 0) FROM categories WHERE user_id = ?",
        (user_id,),
    ).fetchone()[0]
    conn.execute(
        "UPDATE user_budget SET total_budget = ? WHERE user_id = ?",
        (cats_sum, user_id),
    )
    return cats_sum


def sync_total_spent(conn, user_id: int) -> float:
    total = conn.execute(
        "SELECT COALESCE(SUM(spent), 0) FROM categories WHERE user_id = ?",
        (user_id,),
    ).fetchone()[0]
    conn.execute(
        "UPDATE user_budget SET total_spent = ? WHERE user_id = ?",
        (total, user_id),
    )
    return total


def cover_overspend_from_piggy(conn, user_id: int):
    """Синхронізує перевитрату поточного циклу зі Скарбничкою.
    Не чіпає total_budget/extra_budget; Скарбничка може йти в мінус.
    При зменшенні/скасуванні витрати автоматично повертає різницю в Скарбничку.
    """
    cats_budget = conn.execute(
        "SELECT COALESCE(SUM(budget), 0) FROM categories WHERE user_id = ?",
        (user_id,),
    ).fetchone()[0]
    cats_spent = conn.execute(
        "SELECT COALESCE(SUM(spent), 0) FROM categories WHERE user_id = ?",
        (user_id,),
    ).fetchone()[0]
    row = conn.execute(
        "SELECT COALESCE(piggy_bank, 0), COALESCE(piggy_covered, 0) FROM user_budget WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    if not row:
        return 0.0, 0.0
    piggy, covered = row
    needed = round(max(0.0, cats_spent - cats_budget), 2)
    delta = round(needed - covered, 2)
    if abs(delta) >= 0.01:
        new_piggy = round(piggy - delta, 2)
        conn.execute(
            "UPDATE user_budget SET piggy_bank = ?, piggy_covered = ?, total_budget = ? WHERE user_id = ?",
            (new_piggy, needed, cats_budget, user_id),
        )
        return delta, new_piggy
    return 0.0, piggy


def fmt_bank(bank_balance: float, debt_tetyanka: float = 0.0) -> str:
    d = round(debt_tetyanka or 0.0, 2)
    if abs(d) < 0.005:
        d = 0.0
    return f"{bank_balance:.2f} ({d:.2f}) грн"


def save_cycle_snapshot(conn, user_id: int):
    ub = conn.execute(
        """SELECT total_budget, total_spent, cycle_start, cycle_days,
                  bank_balance, piggy_bank, cycle_mode, extra_budget,
                  COALESCE(sunday_limit, 260), COALESCE(debt_tetyanka, 0), COALESCE(piggy_covered, 0)
           FROM user_budget WHERE user_id = ?""",
        (user_id,),
    ).fetchone()
    if not ub:
        return
    cats = conn.execute(
        "SELECT name, budget, spent FROM categories WHERE user_id = ?",
        (user_id,),
    ).fetchall()
    last_tx_id = conn.execute(
        "SELECT COALESCE(MAX(id), 0) FROM transactions WHERE user_id = ?",
        (user_id,),
    ).fetchone()[0]
    snap = {
        "total_budget": ub[0],
        "total_spent": ub[1],
        "cycle_start": ub[2],
        "cycle_days": ub[3],
        "bank_balance": ub[4],
        "piggy_bank": ub[5],
        "cycle_mode": ub[6],
        "extra_budget": ub[7],
        "sunday_limit": ub[8],
        "debt_tetyanka": ub[9],
        "piggy_covered": ub[10],
        "categories": {name: [b, s] for name, b, s in cats},
        "last_tx_id": last_tx_id,
    }
    conn.execute(
        "INSERT OR REPLACE INTO cycle_snapshots (user_id, snapshot_json, created_at) VALUES (?, ?, ?)",
        (user_id, json.dumps(snap, ensure_ascii=False), now_kyiv().isoformat()),
    )


def restore_cycle_snapshot(user_id: int) -> str:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT snapshot_json, created_at FROM cycle_snapshots WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if not row:
            return "⚠️ Знімок початку циклу ще не збережено. Він автоматично створиться при наступному запуску циклу."
        snap = json.loads(row[0])
        snap_dt = datetime.fromisoformat(row[1]).strftime("%d.%m %H:%M")

        conn.execute(
            """UPDATE user_budget
               SET total_budget = ?, total_spent = ?, cycle_start = ?, cycle_days = ?,
                   bank_balance = ?, piggy_bank = ?, cycle_mode = ?, extra_budget = ?,
                   sunday_limit = ?, debt_tetyanka = ?, piggy_covered = ?
               WHERE user_id = ?""",
            (
                snap["total_budget"],
                snap["total_spent"],
                snap["cycle_start"],
                snap["cycle_days"],
                snap["bank_balance"],
                snap["piggy_bank"],
                snap["cycle_mode"],
                snap["extra_budget"],
                snap.get("sunday_limit", WEEKEND_SUNDAY_LIMIT),
                snap.get("debt_tetyanka", 0.0),
                snap.get("piggy_covered", 0.0),
                user_id,
            ),
        )
        for cat_name, (b, s) in snap.get("categories", {}).items():
            conn.execute(
                "UPDATE categories SET budget = ?, spent = ? WHERE user_id = ? AND name = ?",
                (b, s, user_id, cat_name),
            )
        last_tx_id = snap.get("last_tx_id")
        if last_tx_id is not None:
            conn.execute(
                "DELETE FROM transactions WHERE user_id = ? AND id > ?",
                (user_id, last_tx_id),
            )
        sync_total_budget(conn, user_id)
        sync_total_spent(conn, user_id)

    refresh_live_expenses(user_id, archive_prev=True)
    return (
        f"⏪ Цикл повернуто до стану на старті ({snap_dt})!\n"
        f"💰 Бюджет: {snap['total_budget'] - snap['total_spent']:.2f} / {snap['total_budget']:.2f} грн\n"
        f"🏦 Банк: {snap['bank_balance']:.2f} грн | 🪙 Скарбничка: {snap['piggy_bank']:.2f} грн"
    )


def cleanup_expenses_archive(conn, user_id: int):
    cutoff = (now_kyiv() - timedelta(days=10)).isoformat()
    conn.execute(
        "DELETE FROM expenses_archive WHERE user_id = ? AND created_at < ?",
        (user_id, cutoff),
    )


def archive_expenses_snapshot(user_id: int, text: str):
    if not text:
        return
    with get_conn() as conn:
        cleanup_expenses_archive(conn, user_id)
        last = conn.execute(
            "SELECT text FROM expenses_archive WHERE user_id = ? ORDER BY id DESC LIMIT 1",
            (user_id,),
        ).fetchone()
        if last and last[0] == text:
            return
        conn.execute(
            "INSERT INTO expenses_archive (user_id, text, created_at) VALUES (?, ?, ?)",
            (user_id, text, now_kyiv().isoformat()),
        )


def build_expenses_view(uid: int):
    with get_conn() as conn:
        sync_total_spent(conn, uid)
        cover_overspend_from_piggy(conn, uid)
        total_budget, total_spent, cycle_start, cycle_days, bank_balance, piggy_bank, cycle_mode, sunday_limit, debt_tetyanka = conn.execute(
            """SELECT total_budget, total_spent, cycle_start, cycle_days, bank_balance, piggy_bank, cycle_mode, COALESCE(sunday_limit, 260), COALESCE(debt_tetyanka, 0)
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

    start_date = datetime.fromisoformat(cycle_start).date()
    today = now_kyiv().date()
    end_date = start_date + timedelta(days=cycle_days - 1)
    days_left = (end_date - today).days + 1
    total_left = total_budget - total_spent

    if cycle_mode in ("lviv", "weekend"):
        header_time = "🦁 Режим: Львів (Пт–Нд)"
        guidance_lines = weekend_guidance(total_budget, total_left, sunday_limit)
    else:
        if days_left > 0:
            if cycle_mode == "home":
                header_time = f"🏠 Режим: Дім (Пн–Чт) — залишилось {days_left} дн."
            else:
                header_time = f"⏳ Залишилось днів: {days_left} (з {cycle_days} дн.)"
            days_elapsed_incl = max(1, min(cycle_days, (today - start_date).days + 1))
            daily_base = total_budget / cycle_days
            today_allowance = (daily_base * days_elapsed_incl) - total_spent
            if today_allowance >= 0:
                guidance_lines = [f"📆 На сьогодні: {today_allowance:.0f} грн (база: {daily_base:.0f} грн/день)"]
            else:
                guidance_lines = [f"📆 На сьогодні: 0 грн (перевитрата {abs(today_allowance):.0f} грн; база: {daily_base:.0f} грн/день)"]
        else:
            header_time = f"⏳ Період ({cycle_days} дн.) завершився — онови в «{BTN_SETTINGS}»"
            guidance_lines = ["📆 Період завершено"]

    lines = [
        header_time,
        f"💰 Активний бюджет: {total_left:.2f} / {total_budget:.2f} грн",
        *guidance_lines,
        f"🏦 Банк (загальний): {fmt_bank(bank_balance, debt_tetyanka)}",
        f"🪙 Скарбничка: {piggy_bank:.2f} грн\n",
        "📂 Категорії:",
    ]
    for cat in CATEGORIES:
        b, s = cat_map.get(cat, (0, 0))
        bar = progress_bar(s, b)
        lines.append(f"{CAT_EMOJI[cat]} {cat}: {b - s:.2f} / {b:.2f} грн  [{bar}]")

    ikb = types.InlineKeyboardMarkup(row_width=3)
    ikb.add(
        *[
            types.InlineKeyboardButton(f"{CAT_EMOJI[c]} {c}", callback_data=f"exp:{c}")
            for c in CATEGORIES
        ]
    )
    return "\n".join(lines), ikb


def refresh_live_expenses(uid: int, archive_prev: bool = True):
    try:
        with get_conn() as conn:
            row = conn.execute(
                "SELECT COALESCE(last_exp_chat_id, 0), COALESCE(last_exp_msg_id, 0) FROM user_budget WHERE user_id = ?",
                (uid,),
            ).fetchone()
        if not row or not row[0] or not row[1]:
            return
        chat_id, msg_id = row
        text, ikb = build_expenses_view(uid)
        if archive_prev:
            archive_expenses_snapshot(uid, text)
        bot.edit_message_text(text, chat_id, msg_id, reply_markup=ikb)
    except Exception:
        pass


def detect_category_by_mcc(mcc: int, desc: str) -> str:
    d = desc.lower()
    if "аптека" in d or "apteka" in d:
        return "аптеки"
    if any(w in d for w in ("glovo", "bolt food", "mc donald", "kfc", "пузата")):
        return "їжа"
    if any(w in d for w in ("uklon", "bolt", "uber", "укрзалізниця", "uz.gov", "leocard", "леокарт", "львівавтодор")):
        return "дорога"
    for cat, codes in MCC_MAP.items():
        if mcc in codes:
            return cat
    return "інше"


def is_internal_mono_op(desc: str, amount_kop: int = 0) -> bool:
    d = desc.lower().strip()
    always_ignore = (
        "банку", "банки", "банці", "банкою",
        "дірява кишеня", "округлен", "свою картку", "власну картку",
        "чорну картку", "чорної картки", "білу картку", "білої картки",
        "на картку", "з картки", "між своїми",
        "єпідтрим", "валютну картку", "валютної картки",
        "поповнення картки", "поповнення готівкою",
        "cash-in", "банкомат",
    )
    if any(k in d for k in always_ignore):
        return True
    if amount_kop > 0:
        topup_terminals = ("термінал", "ibox", "easypay", "city24")
        if any(k in d for k in topup_terminals):
            return True
        if re.fullmatch(r"\d+(?:[.,]\d+)?%", d) or re.fullmatch(r"до\s+\d+\s*[₴]?", d):
            return True
    return False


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

    if MONO_USER_ID:
        ensure_user(MONO_USER_ID)

    with get_conn() as conn:
        if conn.execute("SELECT 1 FROM mono_seen WHERE mono_id = ?", (mono_id,)).fetchone():
            return
        if MONO_USER_ID:
            uid = MONO_USER_ID
        else:
            row = conn.execute("SELECT user_id FROM user_budget ORDER BY rowid ASC LIMIT 1").fetchone()
            if not row:
                return
            uid = row[0]
        conn.execute("INSERT INTO mono_seen (mono_id) VALUES (?)", (mono_id,))

        desc = (item.get("description") or "Monobank").strip()
        if is_internal_mono_op(desc, amount_kop):
            print(f"[MONO] ignored internal: {amount_kop} {desc}", flush=True)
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
            "UPDATE user_budget SET bank_balance = bank_balance - ? WHERE user_id = ?",
            (uah, uid),
        )
        sync_total_spent(conn, uid)
        piggy_pulled, new_piggy = cover_overspend_from_piggy(conn, uid)
        cur = conn.execute(
            "INSERT INTO transactions (user_id, category, amount, note, created_at) VALUES (?, ?, ?, ?, ?)",
            (uid, cat, uah, desc, now_kyiv().isoformat()),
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
    if piggy_pulled > 0:
        msg += f"\n🪙 Перевитрата: -{piggy_pulled:.2f} грн автосписано зі скарбнички (залишок: {new_piggy:.2f} грн)"
    if cat_left < 0 or total_left < 0:
        msg += "\n⚠️ Увага: ліміт перевищено!"

    bot.send_message(uid, msg, reply_markup=mono_fix_keyboard(tx_id, cat))
    refresh_live_expenses(uid, archive_prev=True)


def main_keyboard():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(BTN_EXPENSES)
    kb.row(BTN_MANDATORY, BTN_SETTINGS)
    return kb


def sync_mandatory_month(conn, user_id: int):
    cur_ym = now_kyiv().strftime("%Y-%m")
    saved_ym = conn.execute(
        "SELECT COALESCE(mandatory_ym, '') FROM user_budget WHERE user_id = ?",
        (user_id,),
    ).fetchone()[0]
    if not saved_ym:
        conn.execute(
            "UPDATE user_budget SET mandatory_ym = ? WHERE user_id = ?",
            (cur_ym, user_id),
        )
    elif saved_ym != cur_ym:
        conn.execute(
            "UPDATE mandatory_expenses SET is_paid = 0 WHERE user_id = ?",
            (user_id,),
        )
        conn.execute(
            "UPDATE user_budget SET mandatory_ym = ? WHERE user_id = ?",
            (cur_ym, user_id),
        )


def render_mandatory(user_id: int):
    with get_conn() as conn:
        sync_mandatory_month(conn, user_id)
        rows = conn.execute(
            "SELECT name, amount, is_paid FROM mandatory_expenses WHERE user_id = ?",
            (user_id,),
        ).fetchall()
        bank_balance = conn.execute(
            "SELECT COALESCE(bank_balance, 0) FROM user_budget WHERE user_id = ?",
            (user_id,),
        ).fetchone()[0]

    item_map = {name: (amount, is_paid) for name, amount, is_paid in rows}
    total = 0.0
    unpaid = 0.0
    lines = ["📌 *Обов'язкові витрати:*\n"]
    ikb = types.InlineKeyboardMarkup(row_width=2)
    top_buttons = []

    for top in MANDATORY_TOP:
        emoji = MANDATORY_EMOJI.get(top, "📌")
        label = MANDATORY_LABEL.get(top, top)
        if top in MANDATORY_SUBS:
            subs = MANDATORY_SUBS[top]
            g_total = sum(item_map.get(s, (0.0, 0))[0] for s in subs)
            g_paid_cnt = sum(1 for s in subs if item_map.get(s, (0.0, 0))[1])
            g_unpaid = sum(item_map.get(s, (0.0, 0))[0] for s in subs if not item_map.get(s, (0.0, 0))[1])
            total += g_total
            unpaid += g_unpaid
            g_mark = "✅" if g_paid_cnt == len(subs) and len(subs) > 0 else "⬜️"
            lines.append(f"{g_mark} {emoji} *{label}:* {g_total:.2f} грн ({g_paid_cnt}/{len(subs)})")
            for s in subs:
                s_amt, s_paid = item_map.get(s, (0.0, 0))
                s_mark = "✅" if s_paid else "⬜️"
                s_label = MANDATORY_LABEL.get(s, s)
                lines.append(f"  {s_mark} {s_label}: {s_amt:.2f} грн")
            top_buttons.append(
                types.InlineKeyboardButton(f"{emoji} {label} ({g_paid_cnt}/{len(subs)})", callback_data=f"mnd:grp:{top}")
            )
        else:
            amt, paid = item_map.get(top, (0.0, 0))
            total += amt
            if not paid:
                unpaid += amt
            mark = "✅" if paid else "⬜️"
            lines.append(f"{mark} {emoji} *{label}:* {amt:.2f} грн")
            top_buttons.append(
                types.InlineKeyboardButton(f"{mark} {label}", callback_data=f"mnd:tog:{top}:main")
            )

    lines.append(f"\n💵 Разом: {total:.2f} грн | ⏳ Залишилось: {unpaid:.2f} грн")
    lines.append(f"🏦 Банк: {bank_balance:.2f} грн")

    ikb.add(*top_buttons)
    ikb.add(
        types.InlineKeyboardButton("✏️ Змінити суму", callback_data="mnd:editmenu"),
        types.InlineKeyboardButton("🔄 Новий місяць", callback_data="mnd:reset"),
    )
    return "\n".join(lines), ikb


def render_mandatory_group(user_id: int, group: str):
    subs = MANDATORY_SUBS.get(group, [])
    with get_conn() as conn:
        sync_mandatory_month(conn, user_id)
        rows = conn.execute(
            "SELECT name, amount, is_paid FROM mandatory_expenses WHERE user_id = ?",
            (user_id,),
        ).fetchall()
        bank_balance = conn.execute(
            "SELECT COALESCE(bank_balance, 0) FROM user_budget WHERE user_id = ?",
            (user_id,),
        ).fetchone()[0]

    item_map = {name: (amount, is_paid) for name, amount, is_paid in rows}
    g_emoji = MANDATORY_EMOJI.get(group, "📌")
    g_label = MANDATORY_LABEL.get(group, group)
    g_total = 0.0
    g_unpaid = 0.0
    lines = [f"{g_emoji} *{g_label}:*\n"]
    ikb = types.InlineKeyboardMarkup(row_width=2)
    btns = []

    for s in subs:
        amt, paid = item_map.get(s, (0.0, 0))
        g_total += amt
        if not paid:
            g_unpaid += amt
        mark = "✅" if paid else "⬜️"
        s_emoji = MANDATORY_EMOJI.get(s, "•")
        s_label = MANDATORY_LABEL.get(s, s)
        lines.append(f"{mark} {s_emoji} {s_label}: {amt:.2f} грн")
        btns.append(
            types.InlineKeyboardButton(f"{mark} {s_label}", callback_data=f"mnd:tog:{s}:{group}")
        )

    lines.append(f"\n💵 Разом: {g_total:.2f} грн | ⏳ Залишилось: {g_unpaid:.2f} грн")
    lines.append(f"🏦 Банк: {bank_balance:.2f} грн")

    ikb.add(*btns)
    ikb.add(
        types.InlineKeyboardButton("✏️ Змінити суму", callback_data=f"mnd:editgrp:{group}"),
        types.InlineKeyboardButton("⬅️ Назад", callback_data="mnd:back"),
    )
    return "\n".join(lines), ikb


def apply_expense_to_mandatory(user_id: int, from_cat: str, mnd_key: str, amount: float) -> str:
    with get_conn() as conn:
        sync_mandatory_month(conn, user_id)
        from_spent = conn.execute(
            "SELECT spent FROM categories WHERE user_id = ? AND name = ?",
            (user_id, from_cat),
        ).fetchone()[0]
        if from_spent < amount:
            return f"⚠️ У «{CAT_EMOJI.get(from_cat, '')} {from_cat}» витрачено лише {from_spent:.2f} грн — не можна перенести {amount:.2f} грн."

        conn.execute(
            "UPDATE categories SET spent = spent - ? WHERE user_id = ? AND name = ?",
            (amount, user_id, from_cat),
        )
        sync_total_spent(conn, user_id)

        old_amt, _ = conn.execute(
            "SELECT amount, is_paid FROM mandatory_expenses WHERE user_id = ? AND name = ?",
            (user_id, mnd_key),
        ).fetchone()
        if old_amt <= 0:
            conn.execute(
                "UPDATE mandatory_expenses SET amount = ?, is_paid = 1 WHERE user_id = ? AND name = ?",
                (amount, user_id, mnd_key),
            )
        else:
            conn.execute(
                "UPDATE mandatory_expenses SET is_paid = 1 WHERE user_id = ? AND name = ?",
                (user_id, mnd_key),
            )

        new_from_b, new_from_s = conn.execute(
            "SELECT budget, spent FROM categories WHERE user_id = ? AND name = ?",
            (user_id, from_cat),
        ).fetchone()
        total_budget, total_spent, bank_balance = conn.execute(
            "SELECT total_budget, total_spent, bank_balance FROM user_budget WHERE user_id = ?",
            (user_id,),
        ).fetchone()

    m_label = MANDATORY_LABEL.get(mnd_key, mnd_key)
    m_emoji = MANDATORY_EMOJI.get(mnd_key, "📌")
    parent = MANDATORY_PARENT.get(mnd_key)
    m_full = f"{MANDATORY_LABEL[parent]} → {m_label}" if parent else m_label
    return (
        f"📌 Перенесено {amount:.2f} грн: {CAT_EMOJI[from_cat]} {from_cat} → {m_emoji} {m_full} (✅ оплачено)\n"
        f"{CAT_EMOJI[from_cat]} {from_cat}: витрачено {new_from_s:.2f}, залишок {new_from_b - new_from_s:.2f} / {new_from_b:.2f} грн\n"
        f"💰 Активний бюджет: {total_budget - total_spent:.2f} / {total_budget:.2f} грн\n"
        f"🏦 Банк: {bank_balance:.2f} грн (без повторного списання)"
    )


def apply_tetyanka_lend(user_id: int, amount: float) -> str:
    with get_conn() as conn:
        cur = conn.execute(
            "SELECT COALESCE(debt_tetyanka, 0) FROM user_budget WHERE user_id = ?",
            (user_id,),
        ).fetchone()[0]
        new_debt = round(cur + amount, 2)
        if abs(new_debt) < 0.005:
            new_debt = 0.0
        conn.execute(
            "UPDATE user_budget SET bank_balance = ROUND(bank_balance - ?, 2), debt_tetyanka = ? WHERE user_id = ?",
            (amount, new_debt, user_id),
        )
        bank_balance = conn.execute(
            "SELECT bank_balance FROM user_budget WHERE user_id = ?",
            (user_id,),
        ).fetchone()[0]
    refresh_live_expenses(user_id, archive_prev=True)
    return (
        f"💕 Тетянка (+{amount:.2f} грн до балансу боргу)\n"
        f"🏦 Банк: {fmt_bank(bank_balance, new_debt)}"
    )


def apply_tetyanka_repay(user_id: int, amount: float) -> str:
    with get_conn() as conn:
        cur = conn.execute(
            "SELECT COALESCE(debt_tetyanka, 0) FROM user_budget WHERE user_id = ?",
            (user_id,),
        ).fetchone()[0]
        new_debt = round(cur - amount, 2)
        if abs(new_debt) < 0.005:
            new_debt = 0.0
        conn.execute(
            "UPDATE user_budget SET bank_balance = ROUND(bank_balance + ?, 2), debt_tetyanka = ? WHERE user_id = ?",
            (amount, new_debt, user_id),
        )
        bank_balance = conn.execute(
            "SELECT bank_balance FROM user_budget WHERE user_id = ?",
            (user_id,),
        ).fetchone()[0]
    refresh_live_expenses(user_id, archive_prev=True)
    return (
        f"💕 Тетянка (−{amount:.2f} грн з балансу боргу)\n"
        f"🏦 Банк: {fmt_bank(bank_balance, new_debt)}"
    )


def apply_expense_to_tetyanka(user_id: int, from_cat: str, amount: float) -> str:
    with get_conn() as conn:
        from_spent = conn.execute(
            "SELECT spent FROM categories WHERE user_id = ? AND name = ?",
            (user_id, from_cat),
        ).fetchone()[0]
        if from_spent < amount:
            return f"⚠️ У «{CAT_EMOJI.get(from_cat, '')} {from_cat}» витрачено лише {from_spent:.2f} грн — не можна перенести {amount:.2f} грн."
        conn.execute(
            "UPDATE categories SET spent = spent - ? WHERE user_id = ? AND name = ?",
            (amount, user_id, from_cat),
        )
        sync_total_spent(conn, user_id)
        conn.execute(
            "UPDATE user_budget SET debt_tetyanka = COALESCE(debt_tetyanka, 0) + ? WHERE user_id = ?",
            (amount, user_id),
        )
        new_from_b, new_from_s = conn.execute(
            "SELECT budget, spent FROM categories WHERE user_id = ? AND name = ?",
            (user_id, from_cat),
        ).fetchone()
        total_budget, total_spent, bank_balance, debt = conn.execute(
            "SELECT total_budget, total_spent, bank_balance, COALESCE(debt_tetyanka, 0) FROM user_budget WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    refresh_live_expenses(user_id, archive_prev=True)
    return (
        f"💕 Перенесено {amount:.2f} грн: {CAT_EMOJI[from_cat]} {from_cat} → борг Тетянки\n"
        f"{CAT_EMOJI[from_cat]} {from_cat}: витрачено {new_from_s:.2f}, залишок {new_from_b - new_from_s:.2f} / {new_from_b:.2f} грн\n"
        f"💰 Активний бюджет: {total_budget - total_spent:.2f} / {total_budget:.2f} грн\n"
        f"🏦 Банк: {fmt_bank(bank_balance, debt)} (без повторного списання)"
    )


def faq_text() -> str:
    return (
        "❓ *Інструкція до бота «Скнара!»*\n\n"
        "*💸 Витрати:*\n"
        "• `180 їжа шаурма` або `їжа 180` — записати витрату\n"
        "• Кнопка `💸 Витрати` → категорія (у `🚗 дорога` є швидкі квитки)\n\n"
        "*💵 Надходження:*\n"
        "• `+200 їжа` — додати до ліміту категорії\n"
        "• `+5000 банк` — поповнити загальний баланс банку\n\n"
        "*🪙 Скарбничка:*\n"
        "• `100 скарбничка-маркет` — зняти зі скарбнички в категорію (збільшить і бюджет)\n"
        "• `+100 скарбничка` або `100 маркет-скарбничка` — покласти у скарбничку\n\n"
        "*🔀 Перерозподіл між категоріями:*\n"
        "• `100 маркет-паби` — перенести *ліміт* з маркету в паби\n"
        "• `10 маркет+їжа` — перенести *вже витрачену суму* з маркету в їжу (ліміти не змінюються)\n"
        "• `200 інше+кс` — перенести витрату в *Обов'язкові* та позначити ✅ оплаченою (банк повторно не списується)\n\n"
        "*🌅 Резерв на неділю (Львів Пт–Нд):*\n"
        "• `50 неділя` — зменшити резерв на неділю на 50 грн (піде на Пт–Сб)\n"
        "• `+50 неділя` — додати 50 грн у резерв на неділю\n"
        "• `неділя 210` — задати точний резерв на неділю\n\n"
        "*💕 Борг (Тетянка):*\n"
        "• `100 Тетянка` — позичив (спише з банку в дужки)\n"
        "• `100 інше+Тетянка` — перенести вже списану витрату в борг (ліміт повернеться)\n"
        "• `+100 Тетянка` — повернула борг (назад у банк)\n\n"
        "*⚙️ Керування:*\n"
        "• `⚙️ Налаштування` → ліміти, банк, режим (`Львів Пт–Нд` / `Дім Пн–Чт`), перезапуск, CSV"
    )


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


def weekend_guidance(total_budget: float, total_left: float, sunday_limit: float = WEEKEND_SUNDAY_LIMIT) -> list:
    sunday_target = sunday_limit
    fri_ticket = WEEKEND_FRI_TICKET
    fri_sat_start = max(0.0, total_budget - sunday_target)
    fri_sat_diff = total_left - sunday_target
    fri_sat_left = max(0.0, fri_sat_diff)
    weekday = now_kyiv().weekday()

    if fri_sat_diff >= 0:
        fri_sat_str = f"{fri_sat_left:.0f} / {fri_sat_start:.0f} грн"
    else:
        fri_sat_str = f"0 / {fri_sat_start:.0f} грн (залізли в Нд на {abs(fri_sat_diff):.0f} грн)"

    if weekday == 4:
        return [
            f"📆 На Пт–Сб: {fri_sat_str} (вкл. квиток {fri_ticket:.0f})",
            f"🌅 На неділю відкладено: {sunday_target:.0f} грн",
        ]
    elif weekday == 5:
        return [
            f"📆 На Пт–Сб: {fri_sat_str}",
            f"🌅 На неділю відкладено: {sunday_target:.0f} грн",
        ]
    elif weekday == 6:
        return [f"📆 На сьогодні (Нд): {total_left:.0f} грн (ліміт: {sunday_target:.0f} грн)"]
    else:
        return [
            f"📆 На Пт–Сб: {fri_sat_start:.0f} грн (вкл. квиток {fri_ticket:.0f})",
            f"🌅 На неділю відкладено: {sunday_target:.0f} грн",
        ]


def apply_expense(user_id: int, category: str, amount: float, note: str = ""):
    with get_conn() as conn:
        conn.execute(
            "UPDATE categories SET spent = spent + ? WHERE user_id = ? AND name = ?",
            (amount, user_id, category),
        )
        conn.execute(
            "UPDATE user_budget SET bank_balance = bank_balance - ? WHERE user_id = ?",
            (amount, user_id),
        )
        sync_total_spent(conn, user_id)
        piggy_pulled, new_piggy = cover_overspend_from_piggy(conn, user_id)
        conn.execute(
            "INSERT INTO transactions (user_id, category, amount, note, created_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, category, amount, note, now_kyiv().isoformat()),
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
    if piggy_pulled > 0:
        reply += f"\n🪙 Перевитрата: -{piggy_pulled:.2f} грн автосписано зі скарбнички (залишок: {new_piggy:.2f} грн)"
    if cat_left < 0 or total_left < 0:
        reply += "\n⚠️ Увага: ліміт перевищено!"
    refresh_live_expenses(user_id, archive_prev=True)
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


def apply_spent_transfer(user_id: int, from_cat: str, to_cat: str, amount: float) -> str:
    if from_cat == to_cat:
        return "⚠️ Не можна перенести витрату в ту саму категорію."

    with get_conn() as conn:
        from_spent = conn.execute(
            "SELECT spent FROM categories WHERE user_id = ? AND name = ?",
            (user_id, from_cat),
        ).fetchone()[0]
        if from_spent < amount:
            return f"⚠️ У «{CAT_EMOJI.get(from_cat, '')} {from_cat}» витрачено лише {from_spent:.2f} грн — не можна перенести {amount:.2f} грн."

        conn.execute(
            "UPDATE categories SET spent = spent - ? WHERE user_id = ? AND name = ?",
            (amount, user_id, from_cat),
        )
        conn.execute(
            "UPDATE categories SET spent = spent + ? WHERE user_id = ? AND name = ?",
            (amount, user_id, to_cat),
        )
        sync_total_spent(conn, user_id)

        new_from_b, new_from_s = conn.execute(
            "SELECT budget, spent FROM categories WHERE user_id = ? AND name = ?",
            (user_id, from_cat),
        ).fetchone()
        new_to_b, new_to_s = conn.execute(
            "SELECT budget, spent FROM categories WHERE user_id = ? AND name = ?",
            (user_id, to_cat),
        ).fetchone()

    return (
        f"🔄 Перенесено витрату {amount:.2f} грн: {CAT_EMOJI[from_cat]} {from_cat} → {CAT_EMOJI[to_cat]} {to_cat}\n"
        f"{CAT_EMOJI[from_cat]} {from_cat}: витрачено {new_from_s:.2f}, залишок {new_from_b - new_from_s:.2f} / {new_from_b:.2f} грн\n"
        f"{CAT_EMOJI[to_cat]} {to_cat}: витрачено {new_to_s:.2f}, залишок {new_to_b - new_to_s:.2f} / {new_to_b:.2f} грн"
    )


def apply_sunday_adjust(user_id: int, amount: float, mode: str) -> str:
    with get_conn() as conn:
        sunday_limit, total_budget, total_spent = conn.execute(
            "SELECT COALESCE(sunday_limit, ?), total_budget, total_spent FROM user_budget WHERE user_id = ?",
            (WEEKEND_SUNDAY_LIMIT, user_id),
        ).fetchone()

        if mode == "withdraw":
            if sunday_limit < amount:
                return f"⚠️ На неділю відкладено лише {sunday_limit:.2f} грн — не можна зняти {amount:.2f} грн."
            new_sunday = sunday_limit - amount
            header = f"🌅 Знято {amount:.2f} грн з неділі → доступно на Пт–Сб"
        elif mode == "deposit":
            new_sunday = sunday_limit + amount
            header = f"🌅 Додано +{amount:.2f} грн у резерв на неділю"
        else:
            new_sunday = amount
            header = f"🌅 Резерв на неділю встановлено: {new_sunday:.2f} грн"

        conn.execute(
            "UPDATE user_budget SET sunday_limit = ? WHERE user_id = ?",
            (new_sunday, user_id),
        )

    total_left = total_budget - total_spent
    fri_sat_start = max(0.0, total_budget - new_sunday)
    fri_sat_diff = total_left - new_sunday
    if fri_sat_diff >= 0:
        fri_sat_str = f"{fri_sat_diff:.0f} / {fri_sat_start:.0f} грн"
    else:
        fri_sat_str = f"0 / {fri_sat_start:.0f} грн (залізли в Нд на {abs(fri_sat_diff):.0f} грн)"

    return (
        f"{header}\n"
        f"📆 На Пт–Сб: {fri_sat_str}\n"
        f"🌅 На неділю відкладено: {new_sunday:.0f} грн"
    )


def apply_piggy_to_cat(user_id: int, cat: str, amount: float) -> str:
    with get_conn() as conn:
        piggy = conn.execute(
            "SELECT COALESCE(piggy_bank, 0) FROM user_budget WHERE user_id = ?",
            (user_id,),
        ).fetchone()[0]
        if piggy < amount:
            return f"⚠️ У скарбничці лише {piggy:.2f} грн — не вистачає для зняття {amount:.2f} грн."

        conn.execute(
            "UPDATE user_budget SET piggy_bank = piggy_bank - ? WHERE user_id = ?",
            (amount, user_id),
        )
        conn.execute(
            "UPDATE categories SET budget = budget + ? WHERE user_id = ? AND name = ?",
            (amount, user_id, cat),
        )
        total_budget = sync_total_budget(conn, user_id)
        total_spent, new_piggy = conn.execute(
            "SELECT total_spent, piggy_bank FROM user_budget WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        cat_b, cat_s = conn.execute(
            "SELECT budget, spent FROM categories WHERE user_id = ? AND name = ?",
            (user_id, cat),
        ).fetchone()

    total_left = total_budget - total_spent
    emoji = CAT_EMOJI.get(cat, "📂")
    return (
        f"🪙 Знято {amount:.2f} грн зі скарбнички → {emoji} {cat}\n"
        f"{emoji} {cat}: залишок {cat_b - cat_s:.2f} / {cat_b:.2f} грн\n"
        f"💰 Активний бюджет: {total_left:.2f} / {total_budget:.2f} грн\n"
        f"🪙 Скарбничка: {new_piggy:.2f} грн"
    )


def apply_cat_to_piggy(user_id: int, cat: str, amount: float) -> str:
    with get_conn() as conn:
        cat_b, cat_s = conn.execute(
            "SELECT budget, spent FROM categories WHERE user_id = ? AND name = ?",
            (user_id, cat),
        ).fetchone()
        cat_left = cat_b - cat_s
        if cat_left < amount:
            return f"⚠️ У «{CAT_EMOJI.get(cat, '')} {cat}» залишок лише {cat_left:.2f} грн — не можна відкласти {amount:.2f} грн."

        conn.execute(
            "UPDATE categories SET budget = budget - ? WHERE user_id = ? AND name = ?",
            (amount, user_id, cat),
        )
        conn.execute(
            "UPDATE user_budget SET piggy_bank = COALESCE(piggy_bank, 0) + ? WHERE user_id = ?",
            (amount, user_id),
        )
        total_budget = sync_total_budget(conn, user_id)
        total_spent, new_piggy = conn.execute(
            "SELECT total_spent, piggy_bank FROM user_budget WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        new_b, new_s = conn.execute(
            "SELECT budget, spent FROM categories WHERE user_id = ? AND name = ?",
            (user_id, cat),
        ).fetchone()

    total_left = total_budget - total_spent
    emoji = CAT_EMOJI.get(cat, "📂")
    return (
        f"🪙 Відкладено {amount:.2f} грн з «{emoji} {cat}» у скарбничку\n"
        f"{emoji} {cat}: залишок {new_b - new_s:.2f} / {new_b:.2f} грн\n"
        f"💰 Активний бюджет: {total_left:.2f} / {total_budget:.2f} грн\n"
        f"🪙 Скарбничка: {new_piggy:.2f} грн"
    )


def apply_piggy_deposit(user_id: int, amount: float) -> str:
    with get_conn() as conn:
        total_budget, total_spent = conn.execute(
            "SELECT total_budget, total_spent FROM user_budget WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        total_left = total_budget - total_spent
        if total_left < amount:
            return f"⚠️ У поточному бюджеті залишилось лише {total_left:.2f} грн — не вистачає, щоб відкласти {amount:.2f} грн."

        conn.execute(
            "UPDATE user_budget SET piggy_bank = COALESCE(piggy_bank, 0) + ?, extra_budget = COALESCE(extra_budget, 0) - ? WHERE user_id = ?",
            (amount, amount, user_id),
        )
        new_total = sync_total_budget(conn, user_id)
        new_piggy = conn.execute(
            "SELECT piggy_bank FROM user_budget WHERE user_id = ?",
            (user_id,),
        ).fetchone()[0]

    new_left = new_total - total_spent
    return (
        f"🪙 Відкладено +{amount:.2f} грн з бюджету у скарбничку\n"
        f"💰 Активний бюджет: {new_left:.2f} / {new_total:.2f} грн\n"
        f"🪙 Скарбничка: {new_piggy:.2f} грн"
    )


def build_cycle_confirm_markup(mode: str, days: int, left: float, special_budget: float = None):
    sfx = f":{special_budget}" if special_budget is not None else ""
    ikb = types.InlineKeyboardMarkup(row_width=1)
    if left > 0:
        ikb.add(
            types.InlineKeyboardButton(
                f"🪙 Відкласти {left:.2f} грн у скарбничку і почати",
                callback_data=f"cstart:piggy:{mode}:{days}{sfx}",
            ),
            types.InlineKeyboardButton(
                "🔄 Обнулити витрати і почати",
                callback_data=f"cstart:zero:{mode}:{days}{sfx}",
            ),
            types.InlineKeyboardButton(
                "➡️ Залишити поточні витрати як є",
                callback_data=f"cstart:keep:{mode}:{days}{sfx}",
            ),
        )
    else:
        ikb.add(
            types.InlineKeyboardButton(
                "🔄 Обнулити витрати і почати",
                callback_data=f"cstart:zero:{mode}:{days}{sfx}",
            ),
            types.InlineKeyboardButton(
                "➡️ Залишити поточні витрати як є",
                callback_data=f"cstart:keep:{mode}:{days}{sfx}",
            ),
        )
    return ikb


def apply_cycle_start(user_id: int, action_type: str, mode: str, days: int, special_budget: float = None) -> str:
    with get_conn() as conn:
        total_budget, total_spent = conn.execute(
            "SELECT total_budget, total_spent FROM user_budget WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        left = max(0.0, total_budget - total_spent)

        if mode == "lviv":
            conn.execute(
                "UPDATE user_budget SET cycle_days = 3, cycle_mode = 'lviv', cycle_start = ?, sunday_limit = ? WHERE user_id = ?",
                (now_kyiv().isoformat(), WEEKEND_SUNDAY_LIMIT, user_id),
            )
            for cat, limit_val in LVIV_TEMPLATE.items():
                conn.execute(
                    "UPDATE categories SET budget = ? WHERE user_id = ? AND name = ?",
                    (limit_val, user_id, cat),
                )
        elif mode == "home":
            conn.execute(
                "UPDATE user_budget SET cycle_days = 4, cycle_mode = 'home', cycle_start = ? WHERE user_id = ?",
                (now_kyiv().isoformat(), user_id),
            )
            for cat, limit_val in HOME_TEMPLATE.items():
                conn.execute(
                    "UPDATE categories SET budget = ? WHERE user_id = ? AND name = ?",
                    (limit_val, user_id, cat),
                )
        elif mode == "special" and special_budget is not None:
            conn.execute(
                "UPDATE user_budget SET cycle_days = ?, cycle_mode = 'custom', cycle_start = ?, extra_budget = 0, piggy_covered = 0 WHERE user_id = ?",
                (days, now_kyiv().isoformat(), user_id),
            )
            for cat in CATEGORIES:
                val = special_budget if cat == "інше" else 0.0
                conn.execute(
                    "UPDATE categories SET budget = ? WHERE user_id = ? AND name = ?",
                    (val, user_id, cat),
                )
        else:
            conn.execute(
                "UPDATE user_budget SET cycle_days = ?, cycle_mode = 'custom', cycle_start = ? WHERE user_id = ?",
                (days, now_kyiv().isoformat(), user_id),
            )

        piggy_msg = ""
        if action_type == "piggy":
            conn.execute(
                "UPDATE user_budget SET piggy_bank = ROUND(COALESCE(piggy_bank, 0) + ?, 2), total_spent = 0, extra_budget = 0, piggy_covered = 0 WHERE user_id = ?",
                (left, user_id),
            )
            conn.execute("UPDATE categories SET spent = 0 WHERE user_id = ?", (user_id,))
            piggy_msg = f"🪙 {left:.2f} грн відкладено у скарбничку!\n"
        elif action_type == "zero":
            conn.execute(
                "UPDATE user_budget SET total_spent = 0, extra_budget = 0, piggy_covered = 0 WHERE user_id = ?",
                (user_id,),
            )
            conn.execute("UPDATE categories SET spent = 0 WHERE user_id = ?", (user_id,))
            piggy_msg = "🔄 Витрати обнулено.\n"
        else:
            if mode in ("lviv", "home"):
                conn.execute("UPDATE user_budget SET extra_budget = 0, piggy_covered = 0 WHERE user_id = ?", (user_id,))

        total = sync_total_budget(conn, user_id)
        save_cycle_snapshot(conn, user_id)

    refresh_live_expenses(user_id, archive_prev=True)

    if mode == "lviv":
        fri_sat_start = max(0.0, total - WEEKEND_SUNDAY_LIMIT)
        return (
            f"{piggy_msg}"
            f"🦁 Режим «Львів (Пт–Нд)» увімкнено!\n"
            f"💰 Бюджет за шаблоном: {total:.0f} грн\n"
            "• 🚗 дорога: 370 грн\n"
            "• 🛒 маркет: 500 грн\n"
            "• 🍔 їжа: 300 грн\n"
            "• 🍺 паби: 330 грн\n"
            "• 📦 інше: 100 грн\n"
            f"• 📆 на Пт–Сб: {fri_sat_start:.0f} грн (вкл. квиток {WEEKEND_FRI_TICKET:.0f})\n"
            "• 🌅 на неділю відкладено 260 грн (100 + квиток 160)"
        )
    if mode == "home":
        return (
            f"{piggy_msg}"
            f"🏠 Режим «Дім (Пн–Чт)» увімкнено (4 дні)!\n"
            f"💰 Активний бюджет: {total:.0f} грн (🛒 маркет: 400 грн)."
        )
    if mode == "special" and special_budget is not None:
        return (
            f"{piggy_msg}"
            f"✨ Особливий цикл увімкнено ({days} дн.)!\n"
            f"💰 Бюджет: {total:.2f} грн (усе в 📦 інше — можеш перерозподілити командами)."
        )
    return f"{piggy_msg}📅 Період бюджету оновлено: {days} дн."


@bot.message_handler(commands=["id"])
def cmd_id(message):
    bot.reply_to(message, f"Твій Telegram ID: `{message.from_user.id}`", parse_mode="Markdown")


@bot.message_handler(commands=["faq"])
def cmd_faq(message):
    ensure_user(message.from_user.id)
    bot.send_message(message.chat.id, faq_text(), parse_mode="Markdown")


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
        "• `100 скарбничка-маркет` / `+100 скарбничка` — зняти в категорію або покласти у скарбничку\n"
        "• `100 маркет-паби` — переказ ліміту між категоріями\n"
        "• `10 маркет+їжа` — перенести витрачену суму між категоріями",
        parse_mode="Markdown",
        reply_markup=main_keyboard(),
    )


@bot.message_handler(func=lambda m: m.text == BTN_EXPENSES)
def btn_expenses(message):
    uid = message.from_user.id
    ensure_user(uid)
    user_states.pop(uid, None)

    text, ikb = build_expenses_view(uid)
    with get_conn() as conn:
        prev = conn.execute(
            "SELECT COALESCE(last_exp_chat_id, 0), COALESCE(last_exp_msg_id, 0) FROM user_budget WHERE user_id = ?",
            (uid,),
        ).fetchone()
    if prev and prev[0] and prev[1]:
        try:
            bot.delete_message(prev[0], prev[1])
        except Exception:
            pass
    archive_expenses_snapshot(uid, text)
    sent = bot.send_message(message.chat.id, text, reply_markup=ikb)
    with get_conn() as conn:
        conn.execute(
            "UPDATE user_budget SET last_exp_chat_id = ?, last_exp_msg_id = ? WHERE user_id = ?",
            (message.chat.id, sent.message_id, uid),
        )


@bot.message_handler(func=lambda m: m.text == BTN_MANDATORY)
def btn_mandatory(message):
    uid = message.from_user.id
    ensure_user(uid)
    user_states.pop(uid, None)
    text, ikb = render_mandatory(uid)
    bot.send_message(message.chat.id, text, parse_mode="Markdown", reply_markup=ikb)


def send_history(chat_id: int, uid: int):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT category, amount, note, created_at FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 12",
            (uid,),
        ).fetchall()

    if not rows:
        bot.send_message(chat_id, "📜 Історія витрат поки порожня.")
        return

    lines = ["📜 Останні витрати:"]
    for cat, amount, note, created_at in rows:
        dt = datetime.fromisoformat(created_at).strftime("%d.%m %H:%M")
        emoji = CAT_EMOJI.get(cat, "📂")
        note_str = f" ({note})" if note else ""
        lines.append(f"• {dt} — {emoji} {cat}: {amount:.2f} грн{note_str}")

    ikb = types.InlineKeyboardMarkup()
    ikb.add(types.InlineKeyboardButton("↩️ Скасувати останню витрату", callback_data="undo:last"))
    bot.send_message(chat_id, "\n".join(lines), reply_markup=ikb)


@bot.message_handler(func=lambda m: m.text == BTN_SETTINGS)
def btn_settings(message):
    uid = message.from_user.id
    ensure_user(uid)
    user_states.pop(uid, None)

    ikb = types.InlineKeyboardMarkup(row_width=2)
    ikb.add(
        types.InlineKeyboardButton("💰 Бюджет (ліміти)", callback_data="menu:budget"),
        types.InlineKeyboardButton("🏦 Банк (зарплата)", callback_data="menu:bank"),
        types.InlineKeyboardButton("🔀 Перерозподіл", callback_data="menu:transfer"),
        types.InlineKeyboardButton("📅 Цикл", callback_data="menu:days"),
        types.InlineKeyboardButton("🔄 Перезапустити бюджет", callback_data="menu:reset"),
        types.InlineKeyboardButton("📜 Історія", callback_data="menu:history"),
        types.InlineKeyboardButton("🗂 Архів (10 днів)", callback_data="menu:archive"),
        types.InlineKeyboardButton("📤 Експорт CSV", callback_data="menu:export"),
        types.InlineKeyboardButton("❓ FAQ", callback_data="menu:faq"),
    )
    bot.send_message(message.chat.id, "⚙️ Налаштування бота:", reply_markup=ikb)


@bot.callback_query_handler(func=lambda call: True)
def handle_callbacks(call):
    uid = call.from_user.id
    ensure_user(uid)
    data = call.data

    if data.startswith("mfix:"):
        _, tx_id_s, new_cat = data.split(":", 2)
        tx_id = int(tx_id_s)
        with get_conn() as conn:
            tx = conn.execute(
                "SELECT category, amount, note FROM transactions WHERE id = ? AND user_id = ?",
                (tx_id, uid),
            ).fetchone()
            if not tx:
                bot.answer_callback_query(call.id, "Запис не знайдено")
                return
            old_cat, amount, desc = tx
            if old_cat != new_cat:
                conn.execute(
                    "UPDATE categories SET spent = MAX(0, spent - ?) WHERE user_id = ? AND name = ?",
                    (amount, uid, old_cat),
                )
                conn.execute(
                    "UPDATE categories SET spent = spent + ? WHERE user_id = ? AND name = ?",
                    (amount, uid, new_cat),
                )
                conn.execute("UPDATE transactions SET category = ? WHERE id = ?", (new_cat, tx_id))
                sync_total_spent(conn, uid)

            cat_budget, cat_spent = conn.execute(
                "SELECT budget, spent FROM categories WHERE user_id = ? AND name = ?",
                (uid, new_cat),
            ).fetchone()
            total_budget, total_spent, bank_balance = conn.execute(
                "SELECT total_budget, total_spent, bank_balance FROM user_budget WHERE user_id = ?",
                (uid,),
            ).fetchone()

        cat_left = cat_budget - cat_spent
        total_left = total_budget - total_spent
        emoji = CAT_EMOJI.get(new_cat, "📂")
        bot.answer_callback_query(call.id, f"Змінено на «{new_cat}»")
        bot.edit_message_text(
            f"💳 Monobank: -{amount:.2f} грн ({desc})\n"
            f"{emoji} Категорія: {new_cat} (залишок: {cat_left:.2f} грн)\n"
            f"💰 Активний бюджет: {total_left:.2f} грн | 🏦 Банк: {bank_balance:.2f} грн",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=mono_fix_keyboard(tx_id, new_cat),
        )
        return

    elif data.startswith("mdel:"):
        tx_id = int(data.split(":", 1)[1])
        with get_conn() as conn:
            tx = conn.execute(
                "SELECT category, amount, note FROM transactions WHERE id = ? AND user_id = ?",
                (tx_id, uid),
            ).fetchone()
            if not tx:
                bot.answer_callback_query(call.id, "Уже скасовано")
                return
            cat, amount, desc = tx
            conn.execute("DELETE FROM transactions WHERE id = ?", (tx_id,))
            conn.execute(
                "UPDATE categories SET spent = MAX(0, spent - ?) WHERE user_id = ? AND name = ?",
                (amount, uid, cat),
            )
            conn.execute(
                "UPDATE user_budget SET bank_balance = bank_balance + ? WHERE user_id = ?",
                (amount, uid),
            )
            sync_total_spent(conn, uid)
        bot.answer_callback_query(call.id, "Скасовано")
        bot.edit_message_text(
            f"❌ Операцію Monobank (-{amount:.2f} грн, {desc}) скасовано — у бюджеті не враховано.",
            call.message.chat.id,
            call.message.message_id,
        )
        return

    elif data.startswith("mbdel:"):
        uah = float(data.split(":", 1)[1])
        with get_conn() as conn:
            conn.execute(
                "UPDATE user_budget SET bank_balance = bank_balance - ? WHERE user_id = ?",
                (uah, uid),
            )
        bot.answer_callback_query(call.id, "Скасовано")
        bot.edit_message_text(
            f"❌ Зарахування +{uah:.2f} грн прибрано з банку.",
            call.message.chat.id,
            call.message.message_id,
        )
        return

    elif data == "menu:budget":
        with get_conn() as conn:
            total_budget = conn.execute(
                "SELECT total_budget FROM user_budget WHERE user_id = ?", (uid,)
            ).fetchone()[0]
        ikb = types.InlineKeyboardMarkup(row_width=2)
        ikb.add(*[types.InlineKeyboardButton(f"{CAT_EMOJI[c]} {c}", callback_data=f"setb:{c}") for c in CATEGORIES])
        bot.answer_callback_query(call.id)
        bot.send_message(
            call.message.chat.id,
            f"💰 Загальний бюджет автоматично рахується з категорій (зараз: {total_budget:.2f} грн).\n"
            "Обери категорію, щоб змінити її ліміт:",
            reply_markup=ikb,
        )

    elif data == "menu:income":
        ikb = types.InlineKeyboardMarkup(row_width=2)
        ikb.add(types.InlineKeyboardButton("🏦 У банк (зарплата)", callback_data="bank:add"))
        ikb.add(*[types.InlineKeyboardButton(f"{CAT_EMOJI[c]} +{c}", callback_data=f"inc:{c}") for c in CATEGORIES])
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "💵 Куди додати надходження?", reply_markup=ikb)

    elif data == "menu:transfer":
        ikb = types.InlineKeyboardMarkup(row_width=2)
        ikb.add(*[types.InlineKeyboardButton(f"{CAT_EMOJI[c]} {c}", callback_data=f"tfrom:{c}") for c in CATEGORIES])
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "🔀 З якої категорії перевести кошти?", reply_markup=ikb)

    elif data.startswith("tfrom:"):
        from_cat = data.split(":", 1)[1]
        ikb = types.InlineKeyboardMarkup(row_width=2)
        ikb.add(
            *[
                types.InlineKeyboardButton(f"{CAT_EMOJI[c]} {c}", callback_data=f"tto:{from_cat}:{c}")
                for c in CATEGORIES if c != from_cat
            ]
        )
        bot.answer_callback_query(call.id)
        bot.send_message(
            call.message.chat.id,
            f"🔀 Куди перевести кошти з «{CAT_EMOJI[from_cat]} {from_cat}»?",
            reply_markup=ikb,
        )

    elif data.startswith("tto:"):
        _, from_cat, to_cat = data.split(":", 2)
        with get_conn() as conn:
            b, s = conn.execute(
                "SELECT budget, spent FROM categories WHERE user_id = ? AND name = ?",
                (uid, from_cat),
            ).fetchone()
        user_states[uid] = {"action": "wait_transfer_amount", "from_cat": from_cat, "to_cat": to_cat}
        bot.answer_callback_query(call.id)
        bot.send_message(
            call.message.chat.id,
            f"🔀 Переказ: {CAT_EMOJI[from_cat]} {from_cat} → {CAT_EMOJI[to_cat]} {to_cat}\n"
            f"Ліміт «{from_cat}»: {b:.2f} грн (залишок: {b - s:.2f} грн)\n"
            "Введи суму переказу (грн):",
        )

    elif data == "menu:bank":
        with get_conn() as conn:
            bank_balance, debt_tetyanka = conn.execute(
                "SELECT COALESCE(bank_balance, 0), COALESCE(debt_tetyanka, 0) FROM user_budget WHERE user_id = ?", (uid,)
            ).fetchone()
        ikb = types.InlineKeyboardMarkup(row_width=1)
        ikb.add(
            types.InlineKeyboardButton("➕ Додати зарплату / надходження", callback_data="bank:add"),
            types.InlineKeyboardButton("✏️ Задати точний залишок у банку", callback_data="bank:set"),
            types.InlineKeyboardButton("💕 Тетянка (позичити в борг)", callback_data="bank:tetyanka"),
        )
        bot.answer_callback_query(call.id)
        bot.send_message(
            call.message.chat.id,
            f"🏦 Поточний баланс банку: {fmt_bank(bank_balance, debt_tetyanka)}\nОбери дію:",
            reply_markup=ikb,
        )

    elif data == "bank:tetyanka":
        user_states[uid] = {"action": "wait_tetyanka_lend"}
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "💕 Скільки позичив Тетянці? (грн):")

    elif data == "bank:add":
        user_states[uid] = {"action": "wait_bank_add"}
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "🏦 Введи суму зарплати/надходження в банк (грн):")

    elif data == "bank:set":
        user_states[uid] = {"action": "wait_bank_set"}
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "🏦 Введи точний поточний баланс банку (грн):")

    elif data.startswith("inc:"):
        cat = data.split(":", 1)[1]
        user_states[uid] = {"action": "wait_cat_income", "category": cat}
        bot.answer_callback_query(call.id)
        bot.send_message(
            call.message.chat.id,
            f"💵 Скільки додати до ліміту «{CAT_EMOJI.get(cat, '')} {cat}»? (грн)",
        )

    elif data == "menu:days":
        user_states[uid] = {"action": "wait_days"}
        with get_conn() as conn:
            cycle_days, cycle_mode = conn.execute(
                "SELECT cycle_days, cycle_mode FROM user_budget WHERE user_id = ?", (uid,)
            ).fetchone()
        if cycle_mode in ("lviv", "weekend"):
            mode_str = "🦁 Львів (Пт–Нд)"
        elif cycle_mode == "home":
            mode_str = "🏠 Дім (Пн–Чт)"
        else:
            mode_str = f"{cycle_days or 3} дн."

        ikb = types.InlineKeyboardMarkup(row_width=2)
        ikb.add(
            types.InlineKeyboardButton("🦁 Львів (Пт–Нд)", callback_data="days:lviv"),
            types.InlineKeyboardButton("🏠 Дім (Пн–Чт)", callback_data="days:home"),
            types.InlineKeyboardButton("✨ Особливий", callback_data="days:special"),
        )
        bot.answer_callback_query(call.id)
        bot.send_message(
            call.message.chat.id,
            f"📅 Поточний цикл: {mode_str}\nОбери режим або напиши число днів вручну (1–365):",
            reply_markup=ikb,
        )

    elif data == "days:special":
        user_states[uid] = {"action": "wait_special_days"}
        bot.answer_callback_query(call.id)
        bot.send_message(
            call.message.chat.id,
            "✨ Особливий цикл\n📅 На скільки днів? (введи число від 1 до 365):",
        )

    elif data in ("days:lviv", "days:home"):
        user_states.pop(uid, None)
        mode = "lviv" if data == "days:lviv" else "home"
        days = 3 if mode == "lviv" else 4
        with get_conn() as conn:
            total_budget, total_spent = conn.execute(
                "SELECT total_budget, total_spent FROM user_budget WHERE user_id = ?",
                (uid,),
            ).fetchone()
        left = total_budget - total_spent
        title = "🦁 Львів (Пт–Нд)" if mode == "lviv" else "🏠 Дім (Пн–Чт)"
        bot.answer_callback_query(call.id)
        bot.edit_message_text(
            f"📅 Запуск циклу «{title}»\n"
            f"Залишок попереднього бюджету: {left:.2f} грн\n\n"
            "Що зробити із залишком та витратами?",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=build_cycle_confirm_markup(mode, days, left),
        )

    elif data.startswith("cstart:"):
        parts = data.split(":")
        action_type, mode, days_s = parts[1], parts[2], parts[3]
        spec_budget = float(parts[4]) if len(parts) > 4 else None
        msg = apply_cycle_start(uid, action_type, mode, int(days_s), spec_budget)
        bot.answer_callback_query(call.id, "Готово!")
        bot.edit_message_text(msg, call.message.chat.id, call.message.message_id)

    elif data == "menu:reset":
        with get_conn() as conn:
            snap_row = conn.execute(
                "SELECT snapshot_json, created_at FROM cycle_snapshots WHERE user_id = ?",
                (uid,),
            ).fetchone()

        ikb = types.InlineKeyboardMarkup(row_width=1)
        if snap_row:
            snap = json.loads(snap_row[0])
            snap_dt = datetime.fromisoformat(snap_row[1]).strftime("%d.%m %H:%M")
            ikb.add(
                types.InlineKeyboardButton("⏪ Повернути до початку циклу", callback_data="reset:rollback"),
                types.InlineKeyboardButton("💾 Зберегти поточний стан як початок", callback_data="reset:savesnap"),
                types.InlineKeyboardButton("❌ Скасувати", callback_data="reset:no"),
            )
            msg_text = (
                f"🔄 Перезапуск у межах циклу\n"
                f"Збережений початок ({snap_dt}):\n"
                f"• 💰 Бюджет: {snap['total_budget'] - snap['total_spent']:.2f} / {snap['total_budget']:.2f} грн\n"
                f"• 🏦 Банк: {snap['bank_balance']:.2f} грн\n"
                f"• 🪙 Скарбничка: {snap['piggy_bank']:.2f} грн\n\n"
                "Повернути всі цифри та категорії до цього моменту?"
            )
        else:
            ikb.add(
                types.InlineKeyboardButton("💾 Зберегти поточний стан як початок", callback_data="reset:savesnap"),
                types.InlineKeyboardButton("❌ Скасувати", callback_data="reset:no"),
            )
            msg_text = (
                "🔄 Знімка початку циклу ще немає.\n"
                "Він автоматично зберігається при старті кожного нового циклу (через «📅 Кількість днів»).\n\n"
                "Можеш зберегти поточний стан прямо зараз як точку відкату:"
            )
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, msg_text, reply_markup=ikb)

    elif data == "reset:rollback":
        msg = restore_cycle_snapshot(uid)
        bot.answer_callback_query(call.id, "Відкочено!")
        bot.edit_message_text(msg, call.message.chat.id, call.message.message_id)

    elif data == "reset:savesnap":
        with get_conn() as conn:
            save_cycle_snapshot(conn, uid)
        bot.answer_callback_query(call.id, "Збережено!")
        bot.edit_message_text(
            "💾 Поточний стан збережено як точку початку циклу.",
            call.message.chat.id,
            call.message.message_id,
        )

    elif data == "reset:no":
        bot.answer_callback_query(call.id, "Скасовано")
        bot.edit_message_text("❌ Перезапуск скасовано.", call.message.chat.id, call.message.message_id)

    elif data == "menu:archive":
        with get_conn() as conn:
            cleanup_expenses_archive(conn, uid)
            rows = conn.execute(
                "SELECT id, text, created_at FROM expenses_archive WHERE user_id = ? ORDER BY id DESC LIMIT 10",
                (uid,),
            ).fetchall()
        bot.answer_callback_query(call.id)
        if not rows:
            bot.send_message(call.message.chat.id, "🗂 Архів порожній (зберігаються знімки за останні 10 днів).")
            return
        ikb = types.InlineKeyboardMarkup(row_width=2)
        btns = []
        for aid, atext, created_at in rows:
            dt = datetime.fromisoformat(created_at).strftime("%d.%m %H:%M")
            btns.append(types.InlineKeyboardButton(f"📄 {dt}", callback_data=f"arch:view:{aid}"))
        ikb.add(*btns)
        bot.send_message(
            call.message.chat.id,
            f"🗂 Архів станів «Витрати» (останні 10 днів, записів: {len(rows)}):\nОбери дату для перегляду:",
            reply_markup=ikb,
        )

    elif data.startswith("arch:view:"):
        aid = int(data.split(":", 2)[2])
        with get_conn() as conn:
            cleanup_expenses_archive(conn, uid)
            row = conn.execute(
                "SELECT text, created_at FROM expenses_archive WHERE id = ? AND user_id = ?",
                (aid, uid),
            ).fetchone()
        if not row:
            bot.answer_callback_query(call.id, "Запис уже видалено (старший за 10 днів)")
            return
        dt = datetime.fromisoformat(row[1]).strftime("%d.%m.%Y %H:%M")
        ikb = types.InlineKeyboardMarkup()
        ikb.add(types.InlineKeyboardButton("⬅️ До архіву", callback_data="menu:archive"))
        bot.answer_callback_query(call.id)
        bot.edit_message_text(
            f"🗂 Знімок від {dt}:\n\n{row[0]}",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=ikb,
        )

    elif data == "menu:history":
        bot.answer_callback_query(call.id)
        send_history(call.message.chat.id, uid)

    elif data.startswith("mnd:grp:"):
        group = data.split(":", 2)[2]
        text, ikb = render_mandatory_group(uid, group)
        bot.answer_callback_query(call.id)
        bot.edit_message_text(
            text,
            call.message.chat.id,
            call.message.message_id,
            parse_mode="Markdown",
            reply_markup=ikb,
        )

    elif data.startswith("mnd:tog:"):
        parts = data.split(":")
        item = parts[2]
        view = parts[3] if len(parts) > 3 else "main"
        with get_conn() as conn:
            sync_mandatory_month(conn, uid)
            row = conn.execute(
                "SELECT amount, is_paid FROM mandatory_expenses WHERE user_id = ? AND name = ?",
                (uid, item),
            ).fetchone()
            if not row:
                bot.answer_callback_query(call.id, "Пункт не знайдено")
                return
            amt, paid = row
            new_paid = 0 if paid else 1
            conn.execute(
                "UPDATE mandatory_expenses SET is_paid = ? WHERE user_id = ? AND name = ?",
                (new_paid, uid, item),
            )
            if amt > 0:
                delta = -amt if new_paid else amt
                conn.execute(
                    "UPDATE user_budget SET bank_balance = bank_balance + ? WHERE user_id = ?",
                    (delta, uid),
                )
        if view in MANDATORY_SUBS:
            text, ikb = render_mandatory_group(uid, view)
        else:
            text, ikb = render_mandatory(uid)
        bot.answer_callback_query(call.id, "Оплачено ✅" if new_paid else "Знято відмітку ⬜️")
        bot.edit_message_text(
            text,
            call.message.chat.id,
            call.message.message_id,
            parse_mode="Markdown",
            reply_markup=ikb,
        )

    elif data == "mnd:editmenu":
        ikb = types.InlineKeyboardMarkup(row_width=2)
        btns = []
        for top in MANDATORY_TOP:
            cb = f"mnd:editgrp:{top}" if top in MANDATORY_SUBS else f"mnd:edit:{top}:main"
            btns.append(types.InlineKeyboardButton(f"{MANDATORY_EMOJI.get(top, '📌')} {MANDATORY_LABEL.get(top, top)}", callback_data=cb))
        ikb.add(*btns)
        ikb.add(types.InlineKeyboardButton("⬅️ Назад", callback_data="mnd:back"))
        bot.answer_callback_query(call.id)
        bot.edit_message_text(
            "✏️ Обери категорію, щоб змінити суму:",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=ikb,
        )

    elif data.startswith("mnd:editgrp:"):
        group = data.split(":", 2)[2]
        ikb = types.InlineKeyboardMarkup(row_width=2)
        ikb.add(
            *[
                types.InlineKeyboardButton(
                    f"{MANDATORY_EMOJI.get(s, '•')} {MANDATORY_LABEL.get(s, s)}",
                    callback_data=f"mnd:edit:{s}:{group}",
                )
                for s in MANDATORY_SUBS.get(group, [])
            ]
        )
        ikb.add(types.InlineKeyboardButton("⬅️ Назад", callback_data=f"mnd:grp:{group}"))
        bot.answer_callback_query(call.id)
        bot.edit_message_text(
            f"✏️ Обери підкатегорію в «{MANDATORY_EMOJI.get(group, '')} {MANDATORY_LABEL.get(group, group)}»:",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=ikb,
        )

    elif data.startswith("mnd:edit:"):
        parts = data.split(":")
        item = parts[2]
        view = parts[3] if len(parts) > 3 else "main"
        user_states[uid] = {"action": "wait_mandatory_amount", "item": item, "view": view}
        bot.answer_callback_query(call.id)
        bot.send_message(
            call.message.chat.id,
            f"✏️ Введи нову суму для «{MANDATORY_EMOJI.get(item, '')} {MANDATORY_LABEL.get(item, item)}» (грн, можна `0`):",
            parse_mode="Markdown",
        )

    elif data == "mnd:reset":
        with get_conn() as conn:
            conn.execute(
                "UPDATE mandatory_expenses SET is_paid = 0 WHERE user_id = ?",
                (uid,),
            )
        text, ikb = render_mandatory(uid)
        bot.answer_callback_query(call.id, "Галочки знято для нового місяця")
        bot.edit_message_text(
            text,
            call.message.chat.id,
            call.message.message_id,
            parse_mode="Markdown",
            reply_markup=ikb,
        )

    elif data == "mnd:back":
        text, ikb = render_mandatory(uid)
        bot.answer_callback_query(call.id)
        bot.edit_message_text(
            text,
            call.message.chat.id,
            call.message.message_id,
            parse_mode="Markdown",
            reply_markup=ikb,
        )

    elif data.startswith("ind:done:"):
        ym = data.split(":", 2)[2]
        with get_conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO indicator_checks (user_id, ym, done) VALUES (?, ?, 1)",
                (uid, ym),
            )
        bot.answer_callback_query(call.id, "Показники відмічено ✅")
        bot.edit_message_text(
            f"✅ Показники ({ym}) здано! Дякую.",
            call.message.chat.id,
            call.message.message_id,
        )

    elif data == "menu:faq":
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, faq_text(), parse_mode="Markdown")

    elif data == "menu:export":
        with get_conn() as conn:
            rows = conn.execute(
                "SELECT created_at, category, amount, note FROM transactions WHERE user_id = ? ORDER BY id DESC",
                (uid,),
            ).fetchall()
        bot.answer_callback_query(call.id)
        if not rows:
            bot.send_message(call.message.chat.id, "Поки немає витрат для експорту.")
            return

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["Дата", "Категорія", "Сума (грн)", "Нотатка"])
        for created_at, cat, amount, note in rows:
            writer.writerow([created_at[:16].replace("T", " "), cat, f"{amount:.2f}", note])

        bio = io.BytesIO(buf.getvalue().encode("utf-8-sig"))
        bio.name = f"sknara_{now_kyiv().strftime('%Y-%m-%d')}.csv"
        bot.send_document(call.message.chat.id, bio, caption="📤 Експорт твоїх витрат")

    elif data == "undo:last":
        with get_conn() as conn:
            last = conn.execute(
                "SELECT id, category, amount, note FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 1",
                (uid,),
            ).fetchone()
            if not last:
                bot.answer_callback_query(call.id, "Немає чого скасовувати")
                return
            tx_id, cat, amount, note = last
            conn.execute("DELETE FROM transactions WHERE id = ?", (tx_id,))
            conn.execute(
                "UPDATE categories SET spent = MAX(0, spent - ?) WHERE user_id = ? AND name = ?",
                (amount, uid, cat),
            )
            conn.execute(
                "UPDATE user_budget SET bank_balance = bank_balance + ? WHERE user_id = ?",
                (amount, uid),
            )
            sync_total_spent(conn, uid)
        bot.answer_callback_query(call.id, "Скасовано!")
        note_str = f" ({note})" if note else ""
        bot.edit_message_text(
            f"↩️ Скасовано останню витрату: {CAT_EMOJI.get(cat, '')} {cat} — {amount:.2f} грн{note_str}",
            call.message.chat.id,
            call.message.message_id,
        )

    elif data == "exp:дорога":
        user_states[uid] = {"action": "wait_expense_amount", "category": "дорога"}
        ikb = types.InlineKeyboardMarkup(row_width=2)
        ikb.add(
            types.InlineKeyboardButton("🎫 160", callback_data="road:160"),
            types.InlineKeyboardButton("🎫 115", callback_data="road:115"),
            types.InlineKeyboardButton("🎫 50", callback_data="road:50"),
            types.InlineKeyboardButton("🎫 23", callback_data="road:23_menu"),
            types.InlineKeyboardButton("🎫 30", callback_data="road:30"),
        )
        bot.answer_callback_query(call.id)
        bot.send_message(
            call.message.chat.id,
            "🚗 Дорога — обери квиток або введи суму вручну:",
            reply_markup=ikb,
        )

    elif data in ("road:160", "road:115", "road:50", "road:30"):
        amount = float(data.split(":", 1)[1])
        user_states.pop(uid, None)
        reply = apply_expense(uid, "дорога", amount, f"квиток {int(amount)}")
        bot.answer_callback_query(call.id, f"Списано {int(amount)} грн")
        bot.edit_message_text(reply, call.message.chat.id, call.message.message_id)

    elif data == "road:23_menu":
        ikb = types.InlineKeyboardMarkup(row_width=3)
        ikb.add(
            types.InlineKeyboardButton("1 (23 грн)", callback_data="road:23:1"),
            types.InlineKeyboardButton("2 (46 грн)", callback_data="road:23:2"),
            types.InlineKeyboardButton("3 (69 грн)", callback_data="road:23:3"),
        )
        bot.answer_callback_query(call.id)
        bot.edit_message_text(
            "🎫 Квитки по 23 грн — обери кількість:",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=ikb,
        )

    elif data.startswith("road:23:"):
        qty = int(data.split(":")[2])
        amount = 23.0 * qty
        user_states.pop(uid, None)
        reply = apply_expense(uid, "дорога", amount, f"{qty} квит. по 23")
        bot.answer_callback_query(call.id, f"Списано {int(amount)} грн")
        bot.edit_message_text(reply, call.message.chat.id, call.message.message_id)

    elif data.startswith("exp:"):
        cat = data.split(":", 1)[1]
        user_states[uid] = {"action": "wait_expense_amount", "category": cat}
        bot.answer_callback_query(call.id)
        bot.send_message(
            call.message.chat.id,
            f"{CAT_EMOJI.get(cat, '')} Скільки витратили на «{cat}»? (введи число або «число нотатка»)",
        )

    elif data.startswith("setb:"):
        target = data.split(":", 1)[1]
        user_states[uid] = {"action": "wait_budget_amount", "target": target}
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, f"Введи ліміт для «{CAT_EMOJI.get(target, '')} {target}» (грн):")


@bot.message_handler(func=lambda m: bool(m.text))
def handle_text(message):
    uid = message.from_user.id
    ensure_user(uid)
    text = message.text.strip()
    state = user_states.get(uid)

    if state:
        action = state["action"]

        if action == "wait_special_days":
            days = parse_days(text)
            if days is None:
                bot.reply_to(message, "Введи ціле число від 1 до 365, наприклад: 5")
                return
            user_states[uid] = {"action": "wait_special_budget", "days": days}
            bot.reply_to(
                message,
                f"✨ Особливий цикл: {days} дн.\n💰 Який орієнтовний бюджет? (грн, за замовчуванням піде в 📦 інше):",
            )
            return

        if action == "wait_special_budget":
            budget = parse_amount(text)
            if budget is None:
                bot.reply_to(message, "Введи коректну суму більше за 0, наприклад: 2000")
                return
            days = state["days"]
            user_states.pop(uid, None)
            with get_conn() as conn:
                total_budget, total_spent = conn.execute(
                    "SELECT total_budget, total_spent FROM user_budget WHERE user_id = ?",
                    (uid,),
                ).fetchone()
            left = total_budget - total_spent
            bot.send_message(
                message.chat.id,
                f"✨ Запуск особливого циклу ({days} дн., бюджет {budget:.2f} грн у 📦 інше)\n"
                f"Залишок попереднього бюджету: {left:.2f} грн\n\n"
                "Що зробити із залишком та витратами?",
                reply_markup=build_cycle_confirm_markup("special", days, left, budget),
            )
            return

        if action == "wait_days":
            days = parse_days(text)
            if days is None:
                bot.reply_to(message, "Введи ціле число від 1 до 365, наприклад: 7")
                return
            user_states.pop(uid, None)
            with get_conn() as conn:
                total_budget, total_spent = conn.execute(
                    "SELECT total_budget, total_spent FROM user_budget WHERE user_id = ?",
                    (uid,),
                ).fetchone()
            left = total_budget - total_spent
            bot.send_message(
                message.chat.id,
                f"📅 Запуск циклу на {days} дн.\n"
                f"Залишок попереднього бюджету: {left:.2f} грн\n\n"
                "Що зробити із залишком та витратами?",
                reply_markup=build_cycle_confirm_markup("custom", days, left),
            )
            return

        if action == "wait_expense_amount":
            parts = text.split(maxsplit=1)
            amount = parse_amount(parts[0])
            if amount is None:
                bot.reply_to(message, "Введи коректне число більше за 0, наприклад: 250 або 250 обід")
                return
            note = parts[1].strip() if len(parts) > 1 else ""
            user_states.pop(uid, None)
            bot.reply_to(message, apply_expense(uid, state["category"], amount, note), reply_markup=main_keyboard())
            return

        if action == "wait_mandatory_amount":
            try:
                val = float(text.replace(",", "."))
                if val < 0:
                    raise ValueError
            except ValueError:
                bot.reply_to(message, "Введи коректне число (0 або більше), наприклад: 2500")
                return
            item = state["item"]
            user_states.pop(uid, None)
            with get_conn() as conn:
                old_amt, paid = conn.execute(
                    "SELECT amount, is_paid FROM mandatory_expenses WHERE user_id = ? AND name = ?",
                    (uid, item),
                ).fetchone()
                conn.execute(
                    "UPDATE mandatory_expenses SET amount = ? WHERE user_id = ? AND name = ?",
                    (val, uid, item),
                )
                if paid and val != old_amt:
                    conn.execute(
                        "UPDATE user_budget SET bank_balance = bank_balance - ? WHERE user_id = ?",
                        (val - old_amt, uid),
                    )
            view = state.get("view", "main")
            if view in MANDATORY_SUBS:
                m_text, ikb = render_mandatory_group(uid, view)
            else:
                m_text, ikb = render_mandatory(uid)
            bot.send_message(message.chat.id, m_text, parse_mode="Markdown", reply_markup=ikb)
            return

        if action == "wait_bank_set":
            try:
                val = float(text.replace(",", "."))
            except ValueError:
                bot.reply_to(message, "Введи коректне число, наприклад: 15000")
                return
            user_states.pop(uid, None)
            with get_conn() as conn:
                conn.execute("UPDATE user_budget SET bank_balance = ? WHERE user_id = ?", (val, uid))
            bot.reply_to(
                message,
                f"🏦 Баланс банку оновлено: {val:.2f} грн",
                reply_markup=main_keyboard(),
            )
            return

        amount = parse_amount(text)
        if amount is None:
            bot.reply_to(message, "Введи коректне число більше за 0, наприклад: 250")
            return

        user_states.pop(uid, None)

        if action == "wait_transfer_amount":
            reply = apply_transfer(uid, state["from_cat"], state["to_cat"], amount)
            bot.reply_to(message, reply, reply_markup=main_keyboard())
            return

        if action == "wait_cat_income":
            cat = state["category"]
            with get_conn() as conn:
                conn.execute(
                    "UPDATE categories SET budget = budget + ? WHERE user_id = ? AND name = ?",
                    (amount, uid, cat),
                )
                total = sync_total_budget(conn, uid)
            bot.reply_to(
                message,
                f"💵 Додано +{amount:.2f} грн до «{CAT_EMOJI.get(cat, '')} {cat}».\n"
                f"💰 Новий загальний бюджет циклу: {total:.2f} грн",
                reply_markup=main_keyboard(),
            )
            return

        if action == "wait_tetyanka_lend":
            bot.reply_to(message, apply_tetyanka_lend(uid, amount), reply_markup=main_keyboard())
            return

        if action == "wait_bank_add":
            with get_conn() as conn:
                conn.execute(
                    "UPDATE user_budget SET bank_balance = bank_balance + ? WHERE user_id = ?",
                    (amount, uid),
                )
                bank_balance = conn.execute(
                    "SELECT bank_balance FROM user_budget WHERE user_id = ?", (uid,)
                ).fetchone()[0]
            bot.reply_to(
                message,
                f"🏦 Зараховано {amount:.2f} грн у банк.\nПоточний баланс банку: {bank_balance:.2f} грн",
                reply_markup=main_keyboard(),
            )
            return

        if action == "wait_budget_amount":
            target = state["target"]
            with get_conn() as conn:
                conn.execute(
                    "UPDATE categories SET budget = ? WHERE user_id = ? AND name = ?",
                    (amount, uid, target),
                )
                total = sync_total_budget(conn, uid)
            bot.reply_to(
                message,
                f"{CAT_EMOJI.get(target, '📂')} Ліміт для «{target}» встановлено: {amount:.2f} грн\n"
                f"💰 Загальний бюджет циклу тепер: {total:.2f} грн",
                reply_markup=main_keyboard(),
            )
            return

    m_plus = re.match(r"^\+\s*(\d+(?:[.,]\d+)?)\s+(\S+)$", text)
    if m_plus:
        amount = parse_amount(m_plus.group(1))
        target = m_plus.group(2).strip().lower()
        if amount is None:
            bot.reply_to(message, "Сума має бути більшою за 0.")
            return
        if target == "банк":
            with get_conn() as conn:
                conn.execute(
                    "UPDATE user_budget SET bank_balance = bank_balance + ? WHERE user_id = ?",
                    (amount, uid),
                )
                bank_balance = conn.execute(
                    "SELECT bank_balance FROM user_budget WHERE user_id = ?", (uid,)
                ).fetchone()[0]
            bot.reply_to(
                message,
                f"🏦 Зараховано +{amount:.2f} грн у банк.\nПоточний баланс банку: {bank_balance:.2f} грн",
                reply_markup=main_keyboard(),
            )
            return
        if target == "скарбничка":
            bot.reply_to(message, apply_piggy_deposit(uid, amount), reply_markup=main_keyboard())
            return
        if target == "неділя":
            bot.reply_to(message, apply_sunday_adjust(uid, amount, "deposit"), reply_markup=main_keyboard())
            return
        if target in ("тетянка", "тетянці"):
            bot.reply_to(message, apply_tetyanka_repay(uid, amount), reply_markup=main_keyboard())
            return
        target = CAT_ALIASES.get(target, target)
        if target not in CATEGORIES:
            bot.reply_to(
                message,
                f"Невідома категорія «{target}».\nДоступні: {', '.join(CATEGORIES)}, банк, скарбничка",
            )
            return
        with get_conn() as conn:
            conn.execute(
                "UPDATE categories SET budget = budget + ? WHERE user_id = ? AND name = ?",
                (amount, uid, target),
            )
            total = sync_total_budget(conn, uid)
        bot.reply_to(
            message,
            f"💵 Додано +{amount:.2f} грн до «{CAT_EMOJI.get(target, '')} {target}».\n"
            f"💰 Новий загальний бюджет циклу: {total:.2f} грн",
            reply_markup=main_keyboard(),
        )
        return

    m_spent_tr = re.match(r"^(\d+(?:[.,]\d+)?)\s+(\S+?)\s*\+\s*(\S+)$", text)
    if m_spent_tr:
        amount = parse_amount(m_spent_tr.group(1))
        raw_from = m_spent_tr.group(2).strip().lower()
        raw_to = m_spent_tr.group(3).strip().lower()
        from_cat = CAT_ALIASES.get(raw_from, raw_from)
        to_cat = CAT_ALIASES.get(raw_to, raw_to)
        if amount is None:
            bot.reply_to(message, "Сума має бути більшою за 0.")
            return
        if from_cat not in CATEGORIES:
            bot.reply_to(
                message,
                f"Перевір категорію витрат «{raw_from}».\nДоступні: {', '.join(CATEGORIES)}",
            )
            return
        if to_cat in CATEGORIES:
            bot.reply_to(message, apply_spent_transfer(uid, from_cat, to_cat, amount), reply_markup=main_keyboard())
            return
        if raw_to in ("тетянка", "тетянці"):
            bot.reply_to(message, apply_expense_to_tetyanka(uid, from_cat, amount), reply_markup=main_keyboard())
            return
        mnd_key = MANDATORY_ALIASES.get(raw_to)
        if mnd_key in MANDATORY_ITEMS:
            bot.reply_to(message, apply_expense_to_mandatory(uid, from_cat, mnd_key, amount), reply_markup=main_keyboard())
            return
        if mnd_key in MANDATORY_SUBS:
            subs_str = ", ".join(MANDATORY_LABEL[s] for s in MANDATORY_SUBS[mnd_key])
            bot.reply_to(
                message,
                f"Вкажи підкатегорію для «{MANDATORY_LABEL[mnd_key]}»: {subs_str}",
            )
            return
        bot.reply_to(
            message,
            f"Невідома категорія «{raw_to}».\n"
            f"Витрати: {', '.join(CATEGORIES)}\n"
            "Обов'язкові: комуналка, спотіфай, кс, інтернет, гуггл, моно, пб, корм, наповнювач, борг",
        )
        return

    m_tr = re.match(r"^(\d+(?:[.,]\d+)?)\s+(\S+?)\s*-\s*(\S+)$", text)
    if m_tr:
        amount = parse_amount(m_tr.group(1))
        from_cat = CAT_ALIASES.get(m_tr.group(2).strip().lower(), m_tr.group(2).strip().lower())
        to_cat = CAT_ALIASES.get(m_tr.group(3).strip().lower(), m_tr.group(3).strip().lower())
        if amount is None:
            bot.reply_to(message, "Сума має бути більшою за 0.")
            return
        if from_cat == "скарбничка":
            if to_cat not in CATEGORIES:
                bot.reply_to(message, f"Невідома категорія «{to_cat}».\nДоступні: {', '.join(CATEGORIES)}")
                return
            bot.reply_to(message, apply_piggy_to_cat(uid, to_cat, amount), reply_markup=main_keyboard())
            return
        if to_cat == "скарбничка":
            if from_cat not in CATEGORIES:
                bot.reply_to(message, f"Невідома категорія «{from_cat}».\nДоступні: {', '.join(CATEGORIES)}")
                return
            bot.reply_to(message, apply_cat_to_piggy(uid, from_cat, amount), reply_markup=main_keyboard())
            return
        if from_cat not in CATEGORIES or to_cat not in CATEGORIES:
            bot.reply_to(
                message,
                f"Перевір назви категорій.\nДоступні: {', '.join(CATEGORIES)}",
            )
            return
        bot.reply_to(message, apply_transfer(uid, from_cat, to_cat, amount), reply_markup=main_keyboard())
        return

    m_sun_set = re.match(r"^неділя\s+(\d+(?:[.,]\d+)?)$", text.lower())
    if m_sun_set:
        val = float(m_sun_set.group(1).replace(",", "."))
        bot.reply_to(message, apply_sunday_adjust(uid, val, "set"), reply_markup=main_keyboard())
        return

    m1 = re.match(r"^(\d+(?:[.,]\d+)?)\s+(\S+)(?:\s+(.+))?$", text)
    m2 = re.match(r"^(\S+)\s+(\d+(?:[.,]\d+)?)(?:\s+(.+))?$", text)

    if m1:
        amount = parse_amount(m1.group(1))
        cat_input = m1.group(2).strip().lower()
        note = (m1.group(3) or "").strip()
    elif m2:
        cat_input = m2.group(1).strip().lower()
        amount = parse_amount(m2.group(2))
        note = (m2.group(3) or "").strip()
    else:
        bot.reply_to(
            message,
            "Обери дію на панелі або напиши:\n• 150 їжа шаурма\n• +200 їжа / +5000 банк\n• 100 скарбничка / +100 скарбничка\n• 100 маркет-паби",
            reply_markup=main_keyboard(),
        )
        return

    if amount is None:
        bot.reply_to(message, "Сума має бути більшою за 0.")
        return

    if cat_input == "скарбничка":
        bot.reply_to(
            message,
            "Вкажи категорію, куди зняти зі скарбнички, наприклад:\n`100 скарбничка-маркет`",
            parse_mode="Markdown",
            reply_markup=main_keyboard(),
        )
        return

    if cat_input == "неділя":
        bot.reply_to(message, apply_sunday_adjust(uid, amount, "withdraw"), reply_markup=main_keyboard())
        return

    if cat_input in ("тетянка", "тетянці"):
        bot.reply_to(message, apply_tetyanka_lend(uid, amount), reply_markup=main_keyboard())
        return

    cat_input = CAT_ALIASES.get(cat_input, cat_input)

    if cat_input not in CATEGORIES:
        bot.reply_to(
            message,
            f"Невідома категорія «{cat_input}».\nДоступні: {', '.join(CATEGORIES)}, скарбничка",
        )
        return

    bot.reply_to(message, apply_expense(uid, cat_input, amount, note), reply_markup=main_keyboard())


if __name__ == "__main__":
    init_db()
    bot.infinity_polling()
