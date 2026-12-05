import json
import logging
from pathlib import Path

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    BotCommand,
    BotCommandScopeChat,
    BotCommandScopeDefault,
)
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    filters,
    ContextTypes,
)

# ==================== НАСТРОЙКИ ====================
import os

TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = int(os.environ["ADMIN_ID"])

BLOCKED_FILE = Path("blocked_users.json")

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)


# ==================== РАБОТА С БЛОКИРОВКАМИ ====================
def load_blocked() -> set:
    if BLOCKED_FILE.exists():
        try:
            with open(BLOCKED_FILE, "r", encoding="utf-8") as f:
                return set(json.load(f))
        except Exception as e:
            print("Ошибка загрузки blocked_users.json:", e)
    return set()


def save_blocked(blocked: set):
    with open(BLOCKED_FILE, "w", encoding="utf-8") as f:
        json.dump(list(blocked), f, ensure_ascii=False, indent=2)


blocked_users = load_blocked()
print(f"Загружено заблокированных: {len(blocked_users)}")


# ==================== УСТАНОВКА КОМАНД ====================
async def setup_commands(app: Application):
    # Команды для всех
    default_commands = [
        BotCommand("start", "Запустить бота"),
        BotCommand("help", "Помощь"),
    ]

    # Команды только для админа
    admin_commands = [
        BotCommand("start", "Запустить бота"),
        BotCommand("help", "Помощь"),
        BotCommand("block", "Заблокировать пользователя (ID)"),
        BotCommand("unblock", "Разблокировать пользователя (ID)"),
        BotCommand("blocked", "Список заблокированных"),
    ]

    await app.bot.set_my_commands(default_commands, scope=BotCommandScopeDefault())
    await app.bot.set_my_commands(admin_commands, scope=BotCommandScopeChat(chat_id=ADMIN_ID))
    print("Команды установлены")


# ==================== ОБРАБОТЧИКИ ====================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if user.id in blocked_users:
        await update.message.reply_text("Вы заблокированы и не можете пользоваться ботом.")
        return

    await update.message.reply_text(
        "Привет! Это бот-предложка.\n"
        "Просто отправь любое сообщение — оно придёт владельцу."
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if user.id == ADMIN_ID:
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

    if user.id in blocked_users:
        await message.reply_text("Вы заблокированы.")
        return

    user_info = (
        f"👤 <b>Новое сообщение</b>\n\n"
        f"ID: <code>{user.id}</code>\n"
        f"Имя: {user.full_name}\n"
        f"Username: @{user.username if user.username else 'нет'}"
    )

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🚫 Заблокировать", callback_data=f"block_{user.id}"),
            InlineKeyboardButton("✅ Разблокировать", callback_data=f"unblock_{user.id}"),
        ],
        [InlineKeyboardButton("💬 Ответить", callback_data=f"reply_{user.id}")]
    ])

    try:
        forwarded = await message.forward(chat_id=ADMIN_ID)

        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=user_info,
            parse_mode="HTML",
            reply_markup=keyboard,
            reply_to_message_id=forwarded.message_id
        )

        await message.reply_text("✅ Сообщение отправлено владельцу!")

    except Exception as e:
        logger.exception("Ошибка")
        await message.reply_text(f"Ошибка: {e}")


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.from_user.id != ADMIN_ID:
        await query.edit_message_text("Нет прав")
        return

    data = query.data

    if data.startswith("block_"):
        uid = int(data.split("_")[1])
        blocked_users.add(uid)
        save_blocked(blocked_users)
        await query.edit_message_text(
            f"🚫 Пользователь <code>{uid}</code> заблокирован", parse_mode="HTML"
        )
        try:
            await context.bot.send_message(uid, "Вы были заблокированы.")
        except:
            pass

    elif data.startswith("unblock_"):
        uid = int(data.split("_")[1])
        blocked_users.discard(uid)
        save_blocked(blocked_users)
        await query.edit_message_text(
            f"✅ Пользователь <code>{uid}</code> разблокирован", parse_mode="HTML"
        )
        try:
            await context.bot.send_message(uid, "Вы разблокированы.")
        except:
            pass

    elif data.startswith("reply_"):
        uid = int(data.split("_")[1])
        context.user_data["reply_to"] = uid
        await query.edit_message_text(
            f"Напиши ответ пользователю <code>{uid}</code>", parse_mode="HTML"
        )


async def admin_reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if "reply_to" not in context.user_data:
        return

    uid = context.user_data.pop("reply_to")
    try:
        await context.bot.copy_message(
            chat_id=uid,
            from_chat_id=update.effective_chat.id,
            message_id=update.message.message_id
        )
        await update.message.reply_text("✅ Ответ отправлен!")
    except Exception as e:
        await update.message.reply_text(f"Ошибка: {e}")


# ==================== КОМАНДЫ АДМИНА ====================
async def cmd_block(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return

    if not context.args:
        await update.message.reply_text("Использование:\n/block 123456789")
        return

    try:
        uid = int(context.args[0])
        blocked_users.add(uid)
        save_blocked(blocked_users)
        await update.message.reply_text(
            f"🚫 Пользователь <code>{uid}</code> заблокирован", parse_mode="HTML"
        )
        try:
            await context.bot.send_message(uid, "Вы были заблокированы.")
        except:
            pass
    except ValueError:
        await update.message.reply_text("ID должен быть числом")


async def cmd_unblock(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return

    if not context.args:
        await update.message.reply_text("Использование:\n/unblock 123456789")
        return

    try:
        uid = int(context.args[0])
        blocked_users.discard(uid)
        save_blocked(blocked_users)
        await update.message.reply_text(
            f"✅ Пользователь <code>{uid}</code> разблокирован", parse_mode="HTML"
        )
        try:
            await context.bot.send_message(uid, "Вы разблокированы.")
        except:
            pass
    except ValueError:
        await update.message.reply_text("ID должен быть числом")


async def cmd_blocked(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return

    if not blocked_users:
        await update.message.reply_text("Список заблокированных пуст.")
        return

    text = "🚫 <b>Заблокированные пользователи:</b>\n\n"
    for uid in sorted(blocked_users):
        text += f"• <code>{uid}</code>\n"

    await update.message.reply_text(text, parse_mode="HTML")


# ==================== ЗАПУСК ====================

def main():
    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("block", cmd_block))
    app.add_handler(CommandHandler("unblock", cmd_unblock))
    app.add_handler(CommandHandler("blocked", cmd_blocked))

    app.add_handler(CallbackQueryHandler(button_handler))

    app.add_handler(
        MessageHandler(filters.ALL & ~filters.COMMAND, handle_message)
    )

    app.add_handler(
        MessageHandler(
            filters.ALL & ~filters.COMMAND & filters.User(ADMIN_ID),
            admin_reply
        ),
        group=1
    )

    app.post_init = setup_commands

    import os

    render_url = os.environ["WEBHOOK_URL"].rstrip("/")
    webhook_path = os.environ["WEBHOOK_PATH"]
    webhook_secret = os.environ["WEBHOOK_SECRET"]
    port = int(os.environ.get("PORT", "10000"))

    print("Бот запускается через Webhook...")

    app.run_webhook(
        listen="0.0.0.0",
        port=port,
        url_path=webhook_path,
        webhook_url=f"{render_url}/{webhook_path}",
        secret_token=webhook_secret,
        bootstrap_retries=-1,
    )


if __name__ == "__main__":
    main()
