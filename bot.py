import html
import logging
import os

import psycopg
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    BotCommand, BotCommandScopeChat, BotCommandScopeDefault,
)
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, filters, ContextTypes,
)

TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = int(os.environ["ADMIN_ID"])
DATABASE_URL = os.environ["DATABASE_URL"]

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)  # чтобы токен не попадал в логи
logger = logging.getLogger(__name__)

blocked_users: set[int] = set()


# ==================== БАЗА ДАННЫХ ====================
async def db_execute(query: str, params: tuple = ()):
    # новое соединение на каждый запрос: не страшно, если база "засыпала"
    async with await psycopg.AsyncConnection.connect(DATABASE_URL) as conn:
        cur = await conn.execute(query, params)
        if cur.description:
            return await cur.fetchall()
        return []


async def init_db():
    await db_execute(
        "CREATE TABLE IF NOT EXISTS blocked_users (user_id BIGINT PRIMARY KEY)"
    )
    rows = await db_execute("SELECT user_id FROM blocked_users")
    blocked_users.update(row[0] for row in rows)
    logger.info("Загружено заблокированных: %s", len(blocked_users))


async def block_user(uid: int):
    await db_execute(
        "INSERT INTO blocked_users (user_id) VALUES (%s) ON CONFLICT DO NOTHING",
        (uid,),
    )
    blocked_users.add(uid)


async def unblock_user(uid: int):
    await db_execute("DELETE FROM blocked_users WHERE user_id = %s", (uid,))
    blocked_users.discard(uid)


# ==================== ЗАПУСК БАЗЫ И КОМАНД ====================
async def post_init(app: Application):
    await init_db()

    default_commands = [
        BotCommand("start", "Запустить бота"),
        BotCommand("help", "Помощь"),
    ]
    admin_commands = default_commands + [
        BotCommand("block", "Заблокировать пользователя (ID)"),
        BotCommand("unblock", "Разблокировать пользователя (ID)"),
        BotCommand("blocked", "Список заблокированных"),
    ]

    try:
        await app.bot.set_my_commands(default_commands, scope=BotCommandScopeDefault())
        await app.bot.set_my_commands(admin_commands, scope=BotCommandScopeChat(chat_id=ADMIN_ID))
        logger.info("Команды бота успешно установлены")
    except Exception as e:
        logger.warning("Не удалось установить команды бота: %s", e)
        # Не падаем — бот всё равно должен работать


# ==================== ОБРАБОТЧИКИ ====================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id in blocked_users:
        await update.message.reply_text("Вы заблокированы и не можете пользоваться ботом.")
        return
    await update.message.reply_text(
        "Привет! Это бот-предложка.\n"
        "Просто отправь любое сообщение — оно придёт владельцу."
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id == ADMIN_ID:
        text = (
            "Команды админа:\n"
            "/block ID — заблокировать\n"
            "/unblock ID — разблокировать\n"
            "/blocked — список заблокированных\n\n"
            "Также можно использовать кнопки под сообщениями."
        )
    else:
        text = "Просто отправь любое сообщение — оно придёт владельцу."
    await update.message.reply_text(text)


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    message = update.message

    if user.id == ADMIN_ID and "reply_to" in context.user_data:
        uid = context.user_data.pop("reply_to")
        try:
            await message.copy(chat_id=uid)
            await message.reply_text("✅ Ответ отправлен!")
        except Exception as e:
            await message.reply_text(f"Ошибка: {e}")
        return

    if user.id in blocked_users:
        await message.reply_text("Вы заблокированы.")
        return

    user_info = (
        f"👤 <b>Новое сообщение</b>\n\n"
        f"ID: <code>{user.id}</code>\n"
        f"Имя: {html.escape(user.full_name)}\n"
        f"Username: @{user.username or 'нет'}"
    )
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🚫 Заблокировать", callback_data=f"block_{user.id}"),
            InlineKeyboardButton("✅ Разблокировать", callback_data=f"unblock_{user.id}"),
        ],
        [InlineKeyboardButton("💬 Ответить", callback_data=f"reply_{user.id}")],
    ])

    try:
        forwarded = await message.forward(chat_id=ADMIN_ID)
        await context.bot.send_message(
            chat_id=ADMIN_ID, text=user_info, parse_mode="HTML",
            reply_markup=keyboard, reply_to_message_id=forwarded.message_id,
        )
        await message.reply_text("✅ Сообщение отправлено владельцу!")
    except Exception:
        logger.exception("Ошибка")
        await message.reply_text("Не удалось отправить сообщение, попробуйте позже.")


async def notify(context: ContextTypes.DEFAULT_TYPE, uid: int, text: str):
    try:
        await context.bot.send_message(uid, text)
    except Exception:
        logger.warning("Не удалось уведомить %s", uid)


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.from_user.id != ADMIN_ID:
        return

    action, raw_uid = query.data.split("_", 1)
    uid = int(raw_uid)

    if action == "block":
        await block_user(uid)
        await query.edit_message_text(f"🚫 Пользователь {uid} заблокирован")
        await notify(context, uid, "Вы были заблокированы.")
    elif action == "unblock":
        await unblock_user(uid)
        await query.edit_message_text(f"✅ Пользователь {uid} разблокирован")
        await notify(context, uid, "Вы разблокированы.")
    elif action == "reply":
        context.user_data["reply_to"] = uid
        await query.message.reply_text(f"Напиши ответ пользователю {uid}")


# ==================== КОМАНДЫ АДМИНА ====================
async def cmd_block(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    try:
        uid = int(context.args[0])
    except (IndexError, ValueError):
        await update.message.reply_text("Использование:\n/block 123456789")
        return
    await block_user(uid)
    await update.message.reply_text(f"🚫 Пользователь {uid} заблокирован")
    await notify(context, uid, "Вы были заблокированы.")


async def cmd_unblock(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    try:
        uid = int(context.args[0])
    except (IndexError, ValueError):
        await update.message.reply_text("Использование:\n/unblock 123456789")
        return
    await unblock_user(uid)
    await update.message.reply_text(f"✅ Пользователь {uid} разблокирован")
    await notify(context, uid, "Вы разблокированы.")


async def cmd_blocked(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    if not blocked_users:
        await update.message.reply_text("Список заблокированных пуст.")
        return
    lines = "\n".join(f"• {uid}" for uid in sorted(blocked_users))
    await update.message.reply_text(f"🚫 Заблокированные пользователи:\n\n{lines}")


# ==================== ЗАПУСК ====================
def main():
    import sys
    print("=== DEBUG START ===", flush=True)
    print("PORT =", os.environ.get("PORT"), flush=True)
    print("WEBHOOK_URL =", os.environ.get("WEBHOOK_URL"), flush=True)
    print("WEBHOOK_PATH =", os.environ.get("WEBHOOK_PATH"), flush=True)
    print("WEBHOOK_SECRET exists =", "WEBHOOK_SECRET" in os.environ, flush=True)
    print("=== DEBUG END ===", flush=True)
    sys.stdout.flush()

    app = Application.builder().token(TOKEN).post_init(post_init).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("block", cmd_block))
    app.add_handler(CommandHandler("unblock", cmd_unblock))
    app.add_handler(CommandHandler("blocked", cmd_blocked))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(
        filters.UpdateType.MESSAGE & ~filters.COMMAND, handle_message
    ))

    base_url = os.environ["WEBHOOK_URL"].rstrip("/")
    path = os.environ["WEBHOOK_PATH"].strip("/")

    print("Запускаю webhook...", flush=True)

    try:
        app.run_webhook(
            listen="0.0.0.0",
            port=int(os.environ.get("PORT", "10000")),
            url_path=path,
            webhook_url=f"{base_url}/{path}",
            secret_token=os.environ["WEBHOOK_SECRET"],
            bootstrap_retries=3,
            drop_pending_updates=True,
        )
    except Exception as e:
        print("ОШИБКА ПРИ ЗАПУСКЕ WEBHOOK:", flush=True)
        import traceback
        traceback.print_exc()
        raise

    print("Webhook запущен!", flush=True)

if __name__ == "__main__":
    main()
