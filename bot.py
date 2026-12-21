import asyncio
import logging
import os
import threading
import time
from datetime import datetime, timedelta
from http.server import HTTPServer, BaseHTTPRequestHandler
from typing import Dict, Optional

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatMemberStatus, ParseMode
from aiogram.filters import Command, CommandObject, ChatMemberUpdatedFilter, IS_MEMBER, IS_NOT_MEMBER
from aiogram.types import (
    Message, ChatPermissions, ChatMemberUpdated, BotCommand,
    InlineKeyboardMarkup, InlineKeyboardButton
)

# ============ НАСТРОЙКИ ============
BOT_TOKEN = "9258129284:AAGEwktWN4kJLzr-qWkvI7owqXCFl0zt5xg"
ADMIN_IDS = [8691617937]
GIVEAWAY_DURATION = 90          # 1 мин 30 сек
WARN_LIMIT = 3
# =====================================

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Новая инициализация бота для aiogram 3.7+
bot = Bot(
    token=BOT_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML)
)
dp = Dispatcher()

warns: Dict[int, Dict[int, int]] = {}
welcome_texts: Dict[int, str] = {}

active_giveaway: Optional[dict] = None
giveaway_task: Optional[asyncio.Task] = None

# ------------------- HEALTH CHECK ДЛЯ RENDER -------------------
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, format, *args):
        pass

def run_health_server():
    port = int(os.environ.get("PORT", 10000))
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    logger.info(f"Health server started on port {port}")
    server.serve_forever()

threading.Thread(target=run_health_server, daemon=True).start()

# ------------------- УТИЛИТЫ -------------------
async def is_admin(chat_id: int, user_id: int) -> bool:
    try:
        m = await bot.get_chat_member(chat_id, user_id)
        return m.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR)
    except Exception:
        return False

async def is_bot_admin(chat_id: int) -> bool:
    me = await bot.get_me()
    m = await bot.get_chat_member(chat_id, me.id)
    return m.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR)

def get_target(message: Message, command: CommandObject):
    if message.reply_to_message:
        u = message.reply_to_message.from_user
        return u.id, u.username
    if command.args:
        for p in command.args.split():
            if p.startswith("@"):
                return None, p[1:]
    return None, None

def parse_minutes(args: str) -> Optional[int]:
    if not args:
        return None
    for p in args.split():
        if p.isdigit():
            return int(p)
    return None

# ------------------- СПРАВКА -------------------
@dp.message(Command("start", "help"))
async def cmd_start(message: Message):
    await message.answer(
        "🤖 <b>Менеджер чата + ивенты</b>\n\n"
        "<b>🎁 Ивенты (приз выдаёт админ вручную):</b>\n"
        "/giveaway &lt;приз&gt; — начать ивент\n"
        "   <i>Пример:</i> <code>/giveaway Telegram-подарок «Медведь»</code>\n"
        "   <i>Или ответом на сообщение с подарком:</i> <code>/giveaway</code>\n"
        "/stopgiveaway — остановить ивент\n\n"
        "<b>🛡 Модерация:</b>\n"
        "/mute [мин], /unmute, /warn, /warns, /ban, /unban, /kick\n\n"
        "<b>👋 Приветствие:</b>\n"
        "/setwelcome Текст (плейсхолдеры: {name}, {chat})\n\n"
        "💡 <b>Как работает ивент:</b>\n"
        "1) Админ запускает /giveaway с описанием приза\n"
        "2) Участники пишут сообщения — таймер 1:30 сбрасывается\n"
        "3) На 60 сек: «осталось 30 секунд»\n"
        "4) Через 90 сек бот объявляет победителя\n"
        "5) <b>Админ сам отправляет приз победителю</b>"
    )

# ------------------- ПРИВЕТСТВИЕ -------------------
@dp.message(Command("setwelcome"))
async def cmd_setwelcome(message: Message, command: CommandObject):
    if not await is_admin(message.chat.id, message.from_user.id):
        return await message.reply("⛔ Только для админов.")
    if not command.args:
        return await message.reply(
            "Использование: <code>/setwelcome Привет, {name}! Добро пожаловать в {chat}</code>"
        )
    welcome_texts[message.chat.id] = command.args
    await message.reply("✅ Приветствие установлено.")

@dp.chat_member(ChatMemberUpdatedFilter(IS_NOT_MEMBER >> IS_MEMBER))
async def on_join(event: ChatMemberUpdated):
    tmpl = welcome_texts.get(event.chat.id, "👋 Добро пожаловать, {name}!")
    try:
        await bot.send_message(
            event.chat.id,
            tmpl.format(name=event.new_chat_member.user.full_name,
                        chat=event.chat.title or "чат")
        )
    except Exception as e:
        logger.warning(e)

# ------------------- МОДЕРАЦИЯ -------------------
@dp.message(Command("mute"))
async def cmd_mute(message: Message, command: CommandObject):
    if not await is_admin(message.chat.id, message.from_user.id):
        return await message.reply("⛔ Только для админов.")
    if not await is_bot_admin(message.chat.id):
        return await message.reply("⚠️ Сделайте бота админом с правом ограничивать участников.")
    uid, uname = get_target(message, command)
    if not uid and uname:
        try:
            uid = (await bot.get_chat(f"@{uname}")).id
        except Exception:
            return await message.reply("❌ Пользователь не найден.")
    if not uid:
        return await message.reply("Ответьте на сообщение или укажите @username.")
    minutes = parse_minutes(command.args) or 5
    try:
        await bot.restrict_chat_member(
            message.chat.id, uid,
            permissions=ChatPermissions(can_send_messages=False),
            until_date=datetime.now() + timedelta(minutes=minutes),
        )
        await message.reply(f"🔇 Замучен на {minutes} мин.")
    except Exception as e:
        await message.reply(f"❌ {e}")

@dp.message(Command("unmute"))
async def cmd_unmute(message: Message, command: CommandObject):
    if not await is_admin(message.chat.id, message.from_user.id):
        return await message.reply("⛔ Только для админов.")
    uid, uname = get_target(message, command)
    if not uid and uname:
        try:
            uid = (await bot.get_chat(f"@{uname}")).id
        except Exception:
            return await message.reply("❌ Не найден.")
    if not uid:
        return await message.reply("Ответьте на сообщение или укажите @username.")
    await bot.restrict_chat_member(
        message.chat.id, uid,
        permissions=ChatPermissions(
            can_send_messages=True, can_send_media_messages=True,
            can_send_other_messages=True, can_add_web_page_previews=True,
        ),
    )
    await message.reply("🔊 Размучен.")

@dp.message(Command("warn"))
async def cmd_warn(message: Message, command: CommandObject):
    if not await is_admin(message.chat.id, message.from_user.id):
        return await message.reply("⛔ Только для админов.")
    uid, uname = get_target(message, command)
    if not uid and uname:
        try:
            uid = (await bot.get_chat(f"@{uname}")).id
        except Exception:
            return await message.reply("❌ Не найден.")
    if not uid:
        return await message.reply("Ответьте на сообщение или укажите @username.")
    cw = warns.setdefault(message.chat.id, {})
    cw[uid] = cw.get(uid, 0) + 1
    n = cw[uid]
    await message.reply(f"⚠️ Варн {n}/{WARN_LIMIT}.")
    if n >= WARN_LIMIT:
        try:
            await bot.ban_chat_member(message.chat.id, uid)
            await message.reply("🚫 Бан за 3 варна.")
            cw[uid] = 0
        except Exception as e:
            await message.reply(f"❌ {e}")

@dp.message(Command("warns"))
async def cmd_warns(message: Message, command: CommandObject):
    uid, uname = get_target(message, command)
    if not uid and uname:
        try:
            uid = (await bot.get_chat(f"@{uname}")).id
        except Exception:
            return await message.reply("❌ Не найден.")
    uid = uid or message.from_user.id
    cnt = warns.get(message.chat.id, {}).get(uid, 0)
    await message.reply(f"📋 Варнов: {cnt}")

@dp.message(Command("ban"))
async def cmd_ban(message: Message, command: CommandObject):
    if not await is_admin(message.chat.id, message.from_user.id):
        return await message.reply("⛔ Только для админов.")
    uid, uname = get_target(message, command)
    if not uid and uname:
        try:
            uid = (await bot.get_chat(f"@{uname}")).id
        except Exception:
            return await message.reply("❌ Не найден.")
    if not uid:
        return await message.reply("Ответьте или укажите @username.")
    try:
        await bot.ban_chat_member(message.chat.id, uid)
        await message.reply("🚫 Забанен.")
    except Exception as e:
        await message.reply(f"❌ {e}")

@dp.message(Command("unban"))
async def cmd_unban(message: Message, command: CommandObject):
    if not await is_admin(message.chat.id, message.from_user.id):
        return await message.reply("⛔ Только для админов.")
    uid, uname = get_target(message, command)
    if not uid and uname:
        try:
            uid = (await bot.get_chat(f"@{uname}")).id
        except Exception:
            return await message.reply("❌ Не найден.")
    if not uid:
        return await message.reply("Укажите @username.")
    try:
        await bot.unban_chat_member(message.chat.id, uid)
        await message.reply("✅ Разбанен.")
    except Exception as e:
        await message.reply(f"❌ {e}")

@dp.message(Command("kick"))
async def cmd_kick(message: Message, command: CommandObject):
    if not await is_admin(message.chat.id, message.from_user.id):
        return await message.reply("⛔ Только для админов.")
    uid, uname = get_target(message, command)
    if not uid and uname:
        try:
            uid = (await bot.get_chat(f"@{uname}")).id
        except Exception:
            return await message.reply("❌ Не найден.")
    if not uid:
        return await message.reply("Ответьте или укажите @username.")
    try:
        await bot.ban_chat_member(message.chat.id, uid)
        await bot.unban_chat_member(message.chat.id, uid)
        await message.reply("👢 Кикнут.")
    except Exception as e:
        await message.reply(f"❌ {e}")

# ------------------- ИВЕНТ -------------------
async def giveaway_timer(chat_id: int, giveaway: dict):
    global active_giveaway
    try:
        await asyncio.sleep(60)
        if active_giveaway and active_giveaway["id"] == giveaway["id"]:
            await bot.send_message(chat_id, "⏳ Осталось <b>30 секунд</b>! Успейте написать сообщение!")
        await asyncio.sleep(30)
        if active_giveaway and active_giveaway["id"] == giveaway["id"]:
            user = giveaway["last_user"]
            active_giveaway = None

            if user is None:
                await bot.send_message(chat_id, "😔 Ивент завершён, никто не участвовал.")
                return

            kb = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton("💬 Написать победителю", url=f"tg://user?id={user.id}")
            ]])

            await bot.send_message(
                chat_id,
                f"🎉 <b>ИВЕНТ ЗАВЕРШЁН!</b>\n\n"
                f"🏆 Победитель: {user.mention_html()}\n"
                f"🎁 Приз: <b>{giveaway['prize']}</b>\n\n"
                f"👮 <b>Админ, отправьте приз победителю вручную!</b>",
                reply_markup=kb
            )

            for admin_id in ADMIN_IDS:
                try:
                    await bot.send_message(
                        admin_id,
                        f"🔔 <b>Ивент завершён</b>\n"
                        f"Чат: <b>{giveaway['chat_title']}</b>\n"
                        f"Победитель: {user.mention_html()} "
                        f"(<a href='tg://user?id={user.id}'>написать</a>)\n"
                        f"Приз: <b>{giveaway['prize']}</b>\n\n"
                        f"⚠️ Не забудьте отправить приз вручную!",
                        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                            InlineKeyboardButton("💬 Написать победителю", url=f"tg://user?id={user.id}")
                        ]])
                    )
                except Exception as e:
                    logger.warning(f"Не удалось уведомить админа {admin_id}: {e}")
    except asyncio.CancelledError:
        pass
    except Exception as e:
        logger.error(f"Таймер ошибка: {e}")


@dp.message(Command("giveaway"))
async def cmd_giveaway(message: Message, command: CommandObject):
    global active_giveaway, giveaway_task

    if not await is_admin(message.chat.id, message.from_user.id):
        return await message.reply("⛔ Только для админов.")
    if active_giveaway:
        return await message.reply("⚠️ Ивент уже идёт. /stopgiveaway чтобы остановить.")

    prize = None
    if command.args:
        prize = command.args.strip()

    if not prize and message.reply_to_message:
        prize = message.reply_to_message.text or message.reply_to_message.caption or "Подарок"

    if not prize:
        return await message.reply(
            "Использование:\n"
            "<code>/giveaway Telegram-подарок «Медведь»</code>\n"
            "или ответом на сообщение с описанием приза: <code>/giveaway</code>"
        )

    active_giveaway = {
        "id": time.time_ns(),
        "chat_id": message.chat.id,
        "chat_title": message.chat.title or "чат",
        "prize": prize,
        "last_user": None,
        "initiator": message.from_user.id,
    }

    await message.answer(
        f"🎁 <b>НАЧАЛСЯ ИВЕНТ!</b>\n\n"
        f"🏆 Приз: <b>{prize}</b>\n\n"
        f"📝 Условие: напиши любое сообщение в чат. "
        f"Через <b>1 мин 30 сек</b> после последнего сообщения победитель будет объявлен!\n"
        f"⚠️ Каждое новое сообщение <b>сбрасывает таймер</b>."
    )
    giveaway_task = asyncio.create_task(giveaway_timer(message.chat.id, active_giveaway))


@dp.message(Command("stopgiveaway"))
async def cmd_stopgiveaway(message: Message):
    global active_giveaway, giveaway_task
    if not await is_admin(message.chat.id, message.from_user.id):
        return await message.reply("⛔ Только для админов.")
    if not active_giveaway:
        return await message.reply("Нет активного ивента.")
    if giveaway_task:
        giveaway_task.cancel()
    active_giveaway = None
    await message.reply("🛑 Ивент остановлен.")


# ------------------- СБРОС ТАЙМЕРА -------------------
@dp.message(F.text & ~F.text.startswith("/"))
async def on_message_giveaway(message: Message):
    global active_giveaway, giveaway_task
    if not active_giveaway:
        return
    if message.chat.id != active_giveaway["chat_id"]:
        return
    if message.from_user.is_bot:
        return

    active_giveaway["last_user"] = message.from_user
    if giveaway_task:
        giveaway_task.cancel()
    giveaway_task = asyncio.create_task(giveaway_timer(message.chat.id, active_giveaway))


# ------------------- ЗАПУСК -------------------
async def set_commands():
    await bot.set_my_commands([
        BotCommand(command="start", description="Помощь"),
        BotCommand(command="giveaway", description="Начать ивент (приз выдаёт админ)"),
        BotCommand(command="stopgiveaway", description="Остановить ивент"),
        BotCommand(command="mute", description="Замутить"),
        BotCommand(command="unmute", description="Размутить"),
        BotCommand(command="warn", description="Варн"),
        BotCommand(command="warns", description="Варны"),
        BotCommand(command="ban", description="Забанить"),
        BotCommand(command="unban", description="Разбанить"),
        BotCommand(command="kick", description="Кикнуть"),
        BotCommand(command="setwelcome", description="Приветствие"),
    ])

async def main():
    await set_commands()
    logger.info("Бот запущен")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())