import os
import calendar
import datetime
import sqlite3
from dotenv import load_dotenv
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup, BotCommand
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes
)

load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_IDS = list(map(int, os.getenv("ADMIN_IDS", "").split(",")))

DB_FILE = "diary.db"


def init_db():
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            name TEXT,
            description TEXT DEFAULT 'Без описания',
            features TEXT DEFAULT '—'
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS notes (
            id INTEGER PRIMARY KEY,
            user_id INTEGER,
            date TEXT,
            text TEXT,
            UNIQUE(user_id, date),
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)

    cur.execute("PRAGMA table_info(users)")
    columns = [row[1] for row in cur.fetchall()]

    if "price_month" not in columns:
        cur.execute("ALTER TABLE users ADD COLUMN price_month REAL DEFAULT 0")
    if "price_single" not in columns:
        cur.execute("ALTER TABLE users ADD COLUMN price_single REAL DEFAULT 0")

    conn.commit()
    conn.close()


def get_user(user_id, name=None):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()

    cur.execute("SELECT * FROM users WHERE id=?", (user_id,))
    user = cur.fetchone()

    if not user:  
        cur.execute(
            "INSERT INTO users (id, name) VALUES (?, ?)",
            (user_id, name or "User")
        )
        conn.commit()

    conn.close()


def update_user_field(user_id, field, value):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute(f"UPDATE users SET {field}=? WHERE id=?", (value, user_id))
    conn.commit()
    conn.close()


def get_all_users():
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT id, name, description, features FROM users")
    rows = cur.fetchall()
    conn.close()
    return rows


def get_notes(user_id):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT date, text FROM notes WHERE user_id=?", (user_id,))
    rows = dict(cur.fetchall())
    conn.close()
    return rows


def get_note(user_id, date_str):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute(
        "SELECT text FROM notes WHERE user_id=? AND date=?", (user_id, date_str)
    )
    row = cur.fetchone()
    conn.close()
    return row[0] if row else None


def save_note(user_id, date_str, text):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO notes (user_id, date, text) VALUES (?, ?, ?) "
        "ON CONFLICT(user_id, date) DO UPDATE SET text=excluded.text",
        (user_id, date_str, text)
    )
    conn.commit()
    conn.close()


def get_user_prices(user_id):
    """Возвращает (price_month, price_single)"""
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT price_month, price_single FROM users WHERE id=?", (user_id,))
    row = cur.fetchone()
    conn.close()
    return row if row else (0, 0)


def get_calendar(year: int, month: int, user_id: int):
    kb = []
    cal = calendar.monthcalendar(year, month)

    month_name = calendar.month_name[month]
    header = [[InlineKeyboardButton(f"📅 {month_name} {year} (🟩 = есть запись)", callback_data="ignore")]]
    kb.extend(header)

    notes = get_notes(user_id)

    for week in cal:
        row = []
        for day in week:
            if day == 0:
                row.append(InlineKeyboardButton(" ", callback_data="ignore"))
            else:
                date_str = f"{year}-{month:02d}-{day:02d}"
                text = str(day)

                if date_str in notes:
                    text = f"🟩{day}"

                row.append(
                    InlineKeyboardButton(text, callback_data=f"date:{user_id}:{date_str}")
                )
        kb.append(row)

    prev_month = datetime.date(year, month, 1) - datetime.timedelta(days=1)
    next_month = (datetime.date(year, month, 28) + datetime.timedelta(days=4)).replace(day=1)

    kb.append([
        InlineKeyboardButton("◀️", callback_data=f"month:{user_id}:{prev_month.year}:{prev_month.month}"),
        InlineKeyboardButton("▶️", callback_data=f"month:{user_id}:{next_month.year}:{next_month.month}")
    ])

    return InlineKeyboardMarkup(kb)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    get_user(user.id, user.first_name)
    await update.message.reply_text(
        f"Привет, {user.first_name}! 👋\n\n"
        "Я твой личный дневник.\n\n"
        "📌 Команды:\n"
        "• /calendar – открыть календарь\n"
        "• /profile – посмотреть свой профиль\n"
        "• /set_month <цена> – установить цену абонемента\n"
        "• /set_single <цена> – установить цену за разовое посещение"
    )


async def show_calendar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    today = datetime.date.today()
    user_id = update.effective_user.id

    kb = get_calendar(today.year, today.month, user_id)
    await update.message.reply_text("Выбери дату:", reply_markup=kb)



async def profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT name, description, features, price_month, price_single FROM users WHERE id=?", (user_id,))
    row = cur.fetchone()
    conn.close()

    if not row:
        await update.message.reply_text("Профиль не найден. Попробуй снова /start")
        return

    name, desc, feat, price_month, price_single = row
    msg = (
        f"👤 <b>{name}</b>\n"
        f"📝 Коментарий: {desc}\n"
        f"✨ Особенности, акцент: {feat}\n\n"
    )

    if price_month > 0 and price_single > 0:
        breakeven = int(price_month // price_single) + (1 if price_month % price_single else 0)
        msg += (
            f"💳 Абонемент: {price_month:.0f} ₽ / месяц\n"
            f"🎟 Разовое: {price_single:.0f} ₽\n"
            f"📊 Выгодно, если ходить ≥ <b>{breakeven}</b> раз в месяц\n"
        )

    await update.message.reply_text(msg, parse_mode="HTML")


async def set_month(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not context.args:
        await update.message.reply_text("❌ Укажи цену: /set_month 3000")
        return
    try:
        price = float(context.args[0])
    except ValueError:
        await update.message.reply_text("❌ Нужно ввести число.")
        return
    update_user_field(user_id, "price_month", price)
    await update.message.reply_text(f"✅ Цена абонемента обновлена: {price:.0f} ₽")


async def set_single(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not context.args:
        await update.message.reply_text("❌ Укажи цену: /set_single 500")
        return
    try:
        price = float(context.args[0])
    except ValueError:
        await update.message.reply_text("❌ Нужно ввести число.")
        return
    update_user_field(user_id, "price_single", price)
    await update.message.reply_text(f"✅ Цена разового посещения обновлена: {price:.0f} ₽")


async def handle_date(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    _, uid, date_str = query.data.split(":")
    uid = int(uid)

    note = get_note(uid, date_str) or "Пока пусто 📝"
    await query.message.reply_text(
        f"👤 User {uid}\n📅 {date_str}\nЗапись: {note}\n\nНапиши новую запись:",
    )

    context.user_data["mode"] = "note"
    context.user_data["selected_date"] = date_str
    context.user_data["selected_user"] = uid


async def handle_month(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    _, uid, year, month = query.data.split(":")
    uid, year, month = int(uid), int(year), int(month)

    kb = get_calendar(year, month, uid)
    await query.message.edit_reply_markup(reply_markup=kb)


async def admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in ADMIN_IDS:
        await update.message.reply_text("⛔ У тебя нет доступа.")
        return

    users = get_all_users()
    if not users:
        await update.message.reply_text("📂 Нет зарегистрированных пользователей.")
        return

    kb = []
    for uid, name, desc, feat in users:
        kb.append([InlineKeyboardButton(name, callback_data=f"profile:{uid}")])

    await update.message.reply_text("👥 Пользователи:", reply_markup=InlineKeyboardMarkup(kb))


async def view_profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    _, uid = query.data.split(":")
    uid = int(uid)

    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT name, description, features, price_month, price_single FROM users WHERE id=?", (uid,))
    row = cur.fetchone()
    conn.close()

    if not row:
        await query.message.reply_text("Пользователь не найден.")
        return

    name, desc, feat, price_month, price_single = row
    msg = (
        f"👤 <b>{name}</b>\n"
        f"📝 Коментарий : {desc}\n"
        f"✨ Особенности: {feat}\n"
    )

    if price_month > 0 and price_single > 0:
        breakeven = int(price_month // price_single) + (1 if price_month % price_single else 0)
        msg += (
            f"\n💳 Абонемент: {price_month:.0f} ₽ / месяц\n"
            f"🎟 Разовое: {price_single:.0f} ₽\n"
            f"📊 Выгодно, если ходить ≥ <b>{breakeven}</b> раз/мес\n"
        )

    kb = [
        [InlineKeyboardButton("📅 Календарь", callback_data=f"admin_calendar:{uid}")],
        [InlineKeyboardButton("✏️ Изменить Коментарий", callback_data=f"edit_desc:{uid}")],
        [InlineKeyboardButton("⚙️ Изменить Особенности", callback_data=f"edit_features:{uid}")],
    ]
    await query.message.reply_text(msg, reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")


async def admin_calendar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    _, uid = query.data.split(":")
    uid = int(uid)

    today = datetime.date.today()

    price_month, price_single = get_user_prices(uid)
    if price_month > 0 and price_single > 0:
        breakeven = int(price_month // price_single) + (1 if price_month % price_single else 0)
        msg = (
            f"💳 Абонемент: {price_month:.0f} ₽ / месяц\n"
            f"🎟 Разовое: {price_single:.0f} ₽\n"
            f"📊 Выгодно, если ходить ≥ <b>{breakeven}</b> раз/мес\n\n"
        )
        await query.message.reply_text(msg, parse_mode="HTML")

    kb = get_calendar(today.year, today.month, uid)
    await query.message.reply_text(f"📅 Календарь пользователя {uid}:", reply_markup=kb)


async def edit_profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    action, uid = query.data.split(":")
    uid = int(uid)

    if action == "edit_desc":
        await query.message.reply_text("Напиши новый Коментарий:")
        context.user_data["mode"] = "profile"
        context.user_data["edit_field"] = "description"
    elif action == "edit_features":
        await query.message.reply_text("Напиши новые Особенности, акцент:")
        context.user_data["mode"] = "profile"
        context.user_data["edit_field"] = "features"

    context.user_data["edit_user"] = uid


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mode = context.user_data.get("mode")

    if mode == "note":
        uid = context.user_data["selected_user"]
        date_str = context.user_data["selected_date"]
        save_note(uid, date_str, update.message.text)

        await update.message.reply_text(f"✅ Запись сохранена на {date_str}")
        kb = get_calendar(*map(int, date_str.split("-")[:2]), uid)
        await update.message.reply_text("Обновлённый календарь:", reply_markup=kb)
        context.user_data.clear()

    elif mode == "profile":
        uid = context.user_data["edit_user"]
        field = context.user_data["edit_field"]
        update_user_field(uid, field, update.message.text)

        await update.message.reply_text(f"✅ Поле '{field}' обновлено!")
        context.user_data.clear()


async def set_commands(app: Application):
    await app.bot.set_my_commands([
        BotCommand("start", "Запуск бота"),
        BotCommand("calendar", "Открыть календарь"),
        BotCommand("profile", "Посмотреть профиль"),
        BotCommand("set_month", "Установить цену абонемента (/set_month 3000)"),
        BotCommand("set_single", "Установить цену за раз (/set_single 500)"),
        BotCommand("admin", "Админка"),
    ])


def main():
    init_db()

    app = Application.builder().token(BOT_TOKEN).build()
    app.post_init = set_commands

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("calendar", show_calendar))
    app.add_handler(CommandHandler("profile", profile))
    app.add_handler(CommandHandler("set_month", set_month))
    app.add_handler(CommandHandler("set_single", set_single))
    app.add_handler(CommandHandler("admin", admin))

    app.add_handler(CallbackQueryHandler(handle_date, pattern=r"^date:"))
    app.add_handler(CallbackQueryHandler(handle_month, pattern=r"^month:"))
    app.add_handler(CallbackQueryHandler(view_profile, pattern=r"^profile:"))
    app.add_handler(CallbackQueryHandler(admin_calendar, pattern=r"^admin_calendar:"))
    app.add_handler(CallbackQueryHandler(edit_profile, pattern=r"^edit_"))

    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    app.run_polling()


if __name__ == "__main__":
    main()
