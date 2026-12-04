import os
import re
import sqlite3
from datetime import datetime, timedelta
import telebot
from telebot import types

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TOKEN = os.environ.get("BOT_TOKEN", "")
DB_PATH = os.path.join(BASE_DIR, "expenses.db")

CATEGORIES = ["дорога", "маркет", "їжа", "паби", "інше"]
CAT_EMOJI = {
    "дорога": "🚗",
    "маркет": "🛒",
    "їжа": "🍔",
    "паби": "🍺",
    "інше": "📦",
}

BTN_EXPENSES = "💸 Витрати"
BTN_INCOME = "💵 Надходження"
BTN_BUDGET = "⚙️ Встановити бюджет"
BTN_DAYS = "📅 Кількість днів"
BTN_RESET = "🔄 Перезапустити бюджет"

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
                cycle_days INTEGER DEFAULT 3
            )
        """)
        cols = [r[1] for r in conn.execute("PRAGMA table_info(user_budget)").fetchall()]
        if "cycle_days" not in cols:
            conn.execute("ALTER TABLE user_budget ADD COLUMN cycle_days INTEGER DEFAULT 3")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS categories (
                user_id INTEGER,
                name TEXT,
                budget REAL DEFAULT 0,
                spent REAL DEFAULT 0,
                PRIMARY KEY (user_id, name)
            )
        """)


def ensure_user(user_id: int):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT user_id FROM user_budget WHERE user_id = ?", (user_id,)
        ).fetchone()
        if not row:
            conn.execute(
                "INSERT INTO user_budget (user_id, total_budget, total_spent, cycle_start, cycle_days) VALUES (?, 0, 0, ?, 3)",
                (user_id, datetime.now().isoformat()),
            )
        for cat in CATEGORIES:
            conn.execute(
                "INSERT OR IGNORE INTO categories (user_id, name, budget, spent) VALUES (?, ?, 0, 0)",
                (user_id, cat),
            )


def main_keyboard():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(BTN_EXPENSES, BTN_INCOME)
    kb.row(BTN_BUDGET, BTN_DAYS)
    kb.row(BTN_RESET)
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


def apply_expense(user_id: int, category: str, amount: float):
    with get_conn() as conn:
        conn.execute(
            "UPDATE categories SET spent = spent + ? WHERE user_id = ? AND name = ?",
            (amount, user_id, category),
        )
        conn.execute(
            "UPDATE user_budget SET total_spent = total_spent + ? WHERE user_id = ?",
            (amount, user_id),
        )
        cat_budget, cat_spent = conn.execute(
            "SELECT budget, spent FROM categories WHERE user_id = ? AND name = ?",
            (user_id, category),
        ).fetchone()
        total_budget, total_spent = conn.execute(
            "SELECT total_budget, total_spent FROM user_budget WHERE user_id = ?",
            (user_id,),
        ).fetchone()

    cat_left = cat_budget - cat_spent
    total_left = total_budget - total_spent
    emoji = CAT_EMOJI.get(category, "📂")

    reply = (
        f"✅ Списано {amount:.2f} грн ({emoji} {category})\n"
        f"{emoji} Залишок «{category}»: {cat_left:.2f} грн\n"
        f"💰 Загальний залишок: {total_left:.2f} грн"
    )
    if cat_left < 0 or total_left < 0:
        reply += "\n⚠️ Увага: ліміт перевищено!"
    return reply


@bot.message_handler(commands=["start", "help"])
def cmd_start(message):
    ensure_user(message.from_user.id)
    user_states.pop(message.from_user.id, None)
    bot.send_message(
        message.chat.id,
        "Привіт! Панель управління готова.\n"
        "Щоб записати витрату, натисни «💸 Витрати» або просто напиши в чат, наприклад:\n"
        "180 їжа",
        reply_markup=main_keyboard(),
    )


@bot.message_handler(func=lambda m: m.text == BTN_EXPENSES)
def btn_expenses(message):
    uid = message.from_user.id
    ensure_user(uid)
    user_states.pop(uid, None)

    with get_conn() as conn:
        total_budget, total_spent, cycle_start, cycle_days = conn.execute(
            "SELECT total_budget, total_spent, cycle_start, cycle_days FROM user_budget WHERE user_id = ?",
            (uid,),
        ).fetchone()
        cats = conn.execute(
            "SELECT name, budget, spent FROM categories WHERE user_id = ?",
            (uid,),
        ).fetchall()

    cycle_days = cycle_days or 3
    cat_map = {name: (budget, spent) for name, budget, spent in cats}
    end_dt = datetime.fromisoformat(cycle_start) + timedelta(days=cycle_days)
    rem = end_dt - datetime.now()
    if rem.total_seconds() > 0:
        time_str = f"{rem.days} дн. {rem.seconds // 3600} год. (період: {cycle_days} дн.)"
    else:
        time_str = f"період ({cycle_days} дн.) завершився — натисни «{BTN_RESET}»"

    lines = [
        f"⏳ До кінця циклу: {time_str}",
        f"💰 Загальний залишок: {total_budget - total_spent:.2f} / {total_budget:.2f} грн\n",
        "📂 Залишки по категоріях:",
    ]
    for cat in CATEGORIES:
        b, s = cat_map.get(cat, (0, 0))
        lines.append(f"{CAT_EMOJI[cat]} {cat}: {b - s:.2f} / {b:.2f} грн")

    lines.append("\nОбери категорію для запису або напиши «сума категорія»:")

    ikb = types.InlineKeyboardMarkup(row_width=3)
    ikb.add(
        *[
            types.InlineKeyboardButton(f"{CAT_EMOJI[c]} {c}", callback_data=f"exp:{c}")
            for c in CATEGORIES
        ]
    )

    bot.send_message(message.chat.id, "\n".join(lines), reply_markup=ikb)


@bot.message_handler(func=lambda m: m.text == BTN_INCOME)
def btn_income(message):
    uid = message.from_user.id
    ensure_user(uid)
    user_states[uid] = {"action": "wait_income"}
    bot.send_message(
        message.chat.id,
        "💵 Введи суму надходження (грн), щоб додати до загального бюджету:",
    )


@bot.message_handler(func=lambda m: m.text == BTN_BUDGET)
def btn_set_budget(message):
    uid = message.from_user.id
    ensure_user(uid)
    user_states.pop(uid, None)

    with get_conn() as conn:
        cycle_days = conn.execute(
            "SELECT cycle_days FROM user_budget WHERE user_id = ?", (uid,)
        ).fetchone()[0] or 3

    ikb = types.InlineKeyboardMarkup(row_width=2)
    ikb.add(types.InlineKeyboardButton(f"💰 Загальний (на {cycle_days} дн.)", callback_data="setb:total"))
    ikb.add(
        *[
            types.InlineKeyboardButton(f"{CAT_EMOJI[c]} {c}", callback_data=f"setb:{c}")
            for c in CATEGORIES
        ]
    )

    bot.send_message(message.chat.id, "⚙️ Що саме хочеш встановити?", reply_markup=ikb)


@bot.message_handler(func=lambda m: m.text == BTN_DAYS)
def btn_set_days(message):
    uid = message.from_user.id
    ensure_user(uid)
    user_states[uid] = {"action": "wait_days"}

    with get_conn() as conn:
        cycle_days = conn.execute(
            "SELECT cycle_days FROM user_budget WHERE user_id = ?", (uid,)
        ).fetchone()[0] or 3

    ikb = types.InlineKeyboardMarkup(row_width=3)
    ikb.add(
        types.InlineKeyboardButton("3 дні", callback_data="days:3"),
        types.InlineKeyboardButton("5 днів", callback_data="days:5"),
        types.InlineKeyboardButton("7 днів", callback_data="days:7"),
        types.InlineKeyboardButton("14 днів", callback_data="days:14"),
        types.InlineKeyboardButton("30 днів", callback_data="days:30"),
    )
    bot.send_message(
        message.chat.id,
        f"📅 Поточний період: {cycle_days} дн.\n"
        "Обери готовий варіант або напиши своє число (від 1 до 365):",
        reply_markup=ikb,
    )


@bot.message_handler(func=lambda m: m.text == BTN_RESET)
def btn_reset(message):
    uid = message.from_user.id
    ensure_user(uid)
    user_states.pop(uid, None)

    with get_conn() as conn:
        cycle_days = conn.execute(
            "SELECT cycle_days FROM user_budget WHERE user_id = ?", (uid,)
        ).fetchone()[0] or 3

    ikb = types.InlineKeyboardMarkup()
    ikb.add(
        types.InlineKeyboardButton("✅ Так, перезапустити", callback_data="reset:yes"),
        types.InlineKeyboardButton("❌ Скасувати", callback_data="reset:no"),
    )
    bot.send_message(
        message.chat.id,
        f"🔄 Обнулити всі витрати та почати новий цикл на {cycle_days} дн.?",
        reply_markup=ikb,
    )


@bot.callback_query_handler(func=lambda call: True)
def handle_callbacks(call):
    uid = call.from_user.id
    ensure_user(uid)
    data = call.data

    if data.startswith("exp:"):
        cat = data.split(":", 1)[1]
        user_states[uid] = {"action": "wait_expense_amount", "category": cat}
        bot.answer_callback_query(call.id)
        bot.send_message(
            call.message.chat.id,
            f"{CAT_EMOJI.get(cat, '')} Скільки витратили на «{cat}»? (введи число)",
        )

    elif data.startswith("setb:"):
        target = data.split(":", 1)[1]
        user_states[uid] = {"action": "wait_budget_amount", "target": target}
        label = "загальний бюджет" if target == "total" else f"ліміт для «{target}»"
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, f"Введи суму для {label} (грн):")

    elif data.startswith("days:"):
        days = int(data.split(":", 1)[1])
        user_states.pop(uid, None)
        with get_conn() as conn:
            conn.execute(
                "UPDATE user_budget SET cycle_days = ? WHERE user_id = ?",
                (days, uid),
            )
        bot.answer_callback_query(call.id, f"Встановлено {days} дн.")
        bot.edit_message_text(
            f"📅 Період бюджету оновлено: {days} дн.",
            call.message.chat.id,
            call.message.message_id,
        )

    elif data == "reset:yes":
        with get_conn() as conn:
            conn.execute(
                "UPDATE user_budget SET total_spent = 0, cycle_start = ? WHERE user_id = ?",
                (datetime.now().isoformat(), uid),
            )
            conn.execute("UPDATE categories SET spent = 0 WHERE user_id = ?", (uid,))
            cycle_days = conn.execute(
                "SELECT cycle_days FROM user_budget WHERE user_id = ?", (uid,)
            ).fetchone()[0] or 3
        bot.answer_callback_query(call.id, "Перезапущено!")
        bot.edit_message_text(
            f"🔄 Новий цикл на {cycle_days} дн. розпочато! Усі витрати обнулено.",
            call.message.chat.id,
            call.message.message_id,
        )

    elif data == "reset:no":
        bot.answer_callback_query(call.id, "Скасовано")
        bot.edit_message_text("❌ Перезапуск скасовано.", call.message.chat.id, call.message.message_id)


@bot.message_handler(func=lambda m: bool(m.text))
def handle_text(message):
    uid = message.from_user.id
    ensure_user(uid)
    text = message.text.strip()
    state = user_states.get(uid)

    if state:
        action = state["action"]

        if action == "wait_days":
            days = parse_days(text)
            if days is None:
                bot.reply_to(message, "Введи ціле число від 1 до 365, наприклад: 7")
                return
            user_states.pop(uid, None)
            with get_conn() as conn:
                conn.execute(
                    "UPDATE user_budget SET cycle_days = ? WHERE user_id = ?",
                    (days, uid),
                )
            bot.reply_to(
                message,
                f"📅 Період бюджету оновлено: {days} дн.",
                reply_markup=main_keyboard(),
            )
            return

        amount = parse_amount(text)
        if amount is None:
            bot.reply_to(message, "Введи коректне число більше за 0, наприклад: 250")
            return

        user_states.pop(uid, None)

        if action == "wait_expense_amount":
            reply = apply_expense(uid, state["category"], amount)
            bot.reply_to(message, reply, reply_markup=main_keyboard())
            return

        if action == "wait_income":
            with get_conn() as conn:
                conn.execute(
                    "UPDATE user_budget SET total_budget = total_budget + ? WHERE user_id = ?",
                    (amount, uid),
                )
                total_budget, total_spent = conn.execute(
                    "SELECT total_budget, total_spent FROM user_budget WHERE user_id = ?",
                    (uid,),
                ).fetchone()
            bot.reply_to(
                message,
                f"💵 Додано {amount:.2f} грн.\n💰 Загальний залишок: {total_budget - total_spent:.2f} / {total_budget:.2f} грн",
                reply_markup=main_keyboard(),
            )
            return

        if action == "wait_budget_amount":
            target = state["target"]
            with get_conn() as conn:
                if target == "total":
                    conn.execute(
                        "UPDATE user_budget SET total_budget = ? WHERE user_id = ?",
                        (amount, uid),
                    )
                    cycle_days = conn.execute(
                        "SELECT cycle_days FROM user_budget WHERE user_id = ?", (uid,)
                    ).fetchone()[0] or 3
                    msg = f"💰 Загальний бюджет на {cycle_days} дн. встановлено: {amount:.2f} грн"
                else:
                    conn.execute(
                        "UPDATE categories SET budget = ? WHERE user_id = ? AND name = ?",
                        (amount, uid, target),
                    )
                    msg = f"{CAT_EMOJI.get(target, '📂')} Ліміт для «{target}» встановлено: {amount:.2f} грн"
            bot.reply_to(message, msg, reply_markup=main_keyboard())
            return

    m1 = re.match(r"^(\d+(?:[.,]\d+)?)\s+(.+)$", text)
    m2 = re.match(r"^(.+?)\s+(\d+(?:[.,]\d+)?)$", text)

    if m1:
        amount = parse_amount(m1.group(1))
        cat_input = m1.group(2).strip().lower()
    elif m2:
        cat_input = m2.group(1).strip().lower()
        amount = parse_amount(m2.group(2))
    else:
        bot.reply_to(
            message,
            "Обери дію на панелі або напиши витрату, наприклад: 150 їжа",
            reply_markup=main_keyboard(),
        )
        return

    if amount is None:
        bot.reply_to(message, "Сума має бути більшою за 0.")
        return

    if cat_input not in CATEGORIES:
        bot.reply_to(
            message,
            f"Невідома категорія «{cat_input}».\nДоступні: {', '.join(CATEGORIES)}",
        )
        return

    bot.reply_to(message, apply_expense(uid, cat_input, amount), reply_markup=main_keyboard())


if __name__ == "__main__":
    init_db()
    bot.infinity_polling()
