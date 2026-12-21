import asyncio
import base64
import hashlib
import logging
import os
import random
import threading
import time
import uuid as uuid_lib
from datetime import datetime, timedelta
from http.server import HTTPServer, BaseHTTPRequestHandler
from typing import Dict, Optional
from urllib.parse import quote

import aiohttp

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatMemberStatus, ParseMode
from aiogram.filters import Command, CommandObject, ChatMemberUpdatedFilter, IS_MEMBER, IS_NOT_MEMBER
from aiogram.types import (
    Message, ChatPermissions, ChatMemberUpdated, BotCommand,
    InlineKeyboardMarkup, InlineKeyboardButton, BufferedInputFile,
    CallbackQuery
)

# ============ НАСТРОЙКИ ============
BOT_TOKEN = "9258129284:AAGEwktWN4kJLzr-qWkvI7owqXCFl0zt5xg"
ADMIN_IDS = [8691617937]
OWNER_USERNAME = "@zxsuserd"
GIVEAWAY_DURATION = 120
WARN_LIMIT = 3
# =====================================

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

bot = Bot(
    token=BOT_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML)
)
dp = Dispatcher()

warns: Dict[int, Dict[int, int]] = {}
welcome_texts: Dict[int, str] = {}
rules_texts: Dict[int, str] = {}
antimat_on: Dict[int, bool] = {}
message_stats: Dict[int, int] = {}

active_giveaway: Optional[dict] = None
giveaway_task: Optional[asyncio.Task] = None

BAD_WORDS = ["блять", "сука", "хуй", "пизда", "ебать", "ебал", "нахуй", "долбоеб", "мудак", "говно"]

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

def is_owner(user_id: int) -> bool:
    return user_id in ADMIN_IDS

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

async def http_get_text(url: str, timeout: int = 20) -> Optional[str]:
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                if resp.status == 200:
                    return await resp.text()
    except Exception as e:
        logger.warning(f"HTTP error {url}: {e}")
    return None

async def http_get_json(url: str, timeout: int = 20):
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                if resp.status == 200:
                    return await resp.json()
    except Exception as e:
        logger.warning(f"HTTP json error {url}: {e}")
    return None

# ------------------- СПРАВКА -------------------
@dp.message(Command("start", "help"))
async def cmd_start(message: Message):
    await message.answer(
        f"🤖 <b>Мега-бот для чата</b>\n"
        f"👑 Владелец: {OWNER_USERNAME}\n\n"
        "<b>🎁 Ивент «Перебивание»:</b>\n"
        "/giveaway &lt;приз&gt; — начать\n"
        "/stopgiveaway — остановить\n\n"
        "<b>🛡 Модерация:</b> /mute, /unmute, /warn, /warns, /unwarn, /ban, /unban, /kick\n"
        "/muteall, /unmuteall, /clear, /pin, /lock, /unlock\n\n"
        "<b>⚙️ Настройки:</b> /setwelcome, /setrules, /rules, /antimat, /admins, /stats\n"
        "<b>🛠 Админ-панель:</b> /admin\n\n"
        "<b>🎨 Развлечения:</b> /img, /song, /ai, /typing, /dice, /coin, /joke, /anekdot\n"
        "/quote, /advice, /calc, /time, /tr, /meme, /randomsong, /roulette\n"
        "<b>🕵️ OSINT:</b> /osint &lt;запрос&gt;\n"
        "<b>😈 Троллинг:</b> /troll\n"
        "<b>🧰 Утилиты:</b> /reverse, /upper, /lower, /mock, /len, /count\n"
        "/b64, /unb64, /sha256, /md5, /uuid, /password, /qr, /ascii, /define, /wiki\n"
        "<b>🎲 Игры:</b> /rand, /choose, /8ball, /roll, /flip, /rps\n"
        "<b>🐾 Животные:</b> /cat, /dog, /fox, /duck, /panda, /koala, /shiba, /waifu, /anime\n"
        "<b>📊 Полезное:</b> /weather, /short, /rate, /id, /ping, /all\n\n"
        "💬 <b>Общение:</b> напиши в чат — бот ответит. В личке — через ИИ."
    )

# ------------------- GIVEADM -------------------
@dp.message(Command("giveadm"))
async def cmd_giveadm(message: Message):
    if not is_owner(message.from_user.id):
        return await message.reply("⛔ Только для владельца бота.")
    if not await is_bot_admin(message.chat.id):
        return await message.reply("⚠️ Бот не админ в этом чате. Добавьте бота в админы с правом «Добавлять администраторов».")
    try:
        await bot.promote_chat_member(
            message.chat.id, message.from_user.id,
            can_manage_chat=True, can_delete_messages=True, can_manage_video_chats=True,
            can_restrict_members=True, can_promote_members=True, can_change_info=True,
            can_invite_users=True, can_post_messages=True, can_edit_messages=True, can_pin_messages=True,
        )
        await message.reply(f"👑 Вам выдана админка в этом чате, {OWNER_USERNAME}.")
    except Exception as e:
        await message.reply(f"❌ Не удалось выдать админку: {e}")

# ------------------- ПРИВЕТСТВИЕ -------------------
@dp.message(Command("setwelcome"))
async def cmd_setwelcome(message: Message, command: CommandObject):
    if not await is_admin(message.chat.id, message.from_user.id):
        return await message.reply("⛔ Только для админов.")
    if not command.args:
        return await message.reply("Использование: <code>/setwelcome Привет, {name}! Добро пожаловать в {chat}</code>")
    welcome_texts[message.chat.id] = command.args
    await message.reply("✅ Приветствие установлено.")

@dp.chat_member(ChatMemberUpdatedFilter(IS_NOT_MEMBER >> IS_MEMBER))
async def on_join(event: ChatMemberUpdated):
    tmpl = welcome_texts.get(event.chat.id, "👋 Добро пожаловать, {name}!")
    try:
        await bot.send_message(event.chat.id, tmpl.format(name=event.new_chat_member.user.full_name, chat=event.chat.title or "чат"))
    except Exception as e:
        logger.warning(e)

# ------------------- ПРАВИЛА -------------------
@dp.message(Command("setrules"))
async def cmd_setrules(message: Message, command: CommandObject):
    if not await is_admin(message.chat.id, message.from_user.id):
        return await message.reply("⛔ Только для админов.")
    if not command.args:
        return await message.reply("Использование: <code>/setrules текст правил</code>")
    rules_texts[message.chat.id] = command.args
    await message.reply("✅ Правила установлены.")

@dp.message(Command("rules"))
async def cmd_rules(message: Message):
    text = rules_texts.get(message.chat.id)
    if not text:
        return await message.reply("📜 Правила не установлены.")
    await message.reply(f"📜 <b>Правила чата:</b>\n\n{text}")

# ------------------- АНТИ-МАТ -------------------
@dp.message(Command("antimat"))
async def cmd_antimat(message: Message, command: CommandObject):
    if not await is_admin(message.chat.id, message.from_user.id):
        return await message.reply("⛔ Только для админов.")
    arg = (command.args or "").strip().lower()
    if arg == "on":
        antimat_on[message.chat.id] = True
        await message.reply("✅ Анти-мат включён.")
    elif arg == "off":
        antimat_on[message.chat.id] = False
        await message.reply("✅ Анти-мат выключен.")
    else:
        await message.reply("Использование: /antimat on | off")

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
        permissions=ChatPermissions(can_send_messages=True, can_send_media_messages=True, can_send_other_messages=True, can_add_web_page_previews=True),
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

@dp.message(Command("unwarn"))
async def cmd_unwarn(message: Message, command: CommandObject):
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
    warns.setdefault(message.chat.id, {})[uid] = 0
    await message.reply("✅ Варны сброшены.")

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

@dp.message(Command("muteall"))
async def cmd_muteall(message: Message):
    if not await is_admin(message.chat.id, message.from_user.id):
        return await message.reply("⛔ Только для админов.")
    try:
        await bot.set_chat_permissions(message.chat.id, ChatPermissions(can_send_messages=False))
        await message.reply("🔇 Все заглушены.")
    except Exception as e:
        await message.reply(f"❌ {e}")

@dp.message(Command("unmuteall"))
async def cmd_unmuteall(message: Message):
    if not await is_admin(message.chat.id, message.from_user.id):
        return await message.reply("⛔ Только для админов.")
    try:
        await bot.set_chat_permissions(message.chat.id, ChatPermissions(can_send_messages=True, can_send_media_messages=True, can_send_other_messages=True, can_add_web_page_previews=True))
        await message.reply("🔊 Все размучены.")
    except Exception as e:
        await message.reply(f"❌ {e}")

@dp.message(Command("clear"))
async def cmd_clear(message: Message, command: CommandObject):
    if not await is_admin(message.chat.id, message.from_user.id):
        return await message.reply("⛔ Только для админов.")
    n = parse_minutes(command.args) or 10
    n = min(n, 100)
    deleted = 0
    for i in range(n):
        try:
            await bot.delete_message(message.chat.id, message.message_id - i)
            deleted += 1
        except Exception:
            pass
    await message.reply(f"🧹 Удалено {deleted} сообщений.")

@dp.message(Command("pin"))
async def cmd_pin(message: Message):
    if not await is_admin(message.chat.id, message.from_user.id):
        return await message.reply("⛔ Только для админов.")
    if not message.reply_to_message:
        return await message.reply("Ответьте на сообщение, чтобы закрепить.")
    try:
        await bot.pin_chat_message(message.chat.id, message.reply_to_message.message_id)
        await message.reply("📌 Закреплено.")
    except Exception as e:
        await message.reply(f"❌ {e}")

@dp.message(Command("lock"))
async def cmd_lock(message: Message):
    if not await is_admin(message.chat.id, message.from_user.id):
        return await message.reply("⛔ Только для админов.")
    try:
        await bot.set_chat_permissions(message.chat.id, ChatPermissions(can_send_messages=False))
        await message.reply("🔒 Чат закрыт.")
    except Exception as e:
        await message.reply(f"❌ {e}")

@dp.message(Command("unlock"))
async def cmd_unlock(message: Message):
    if not await is_admin(message.chat.id, message.from_user.id):
        return await message.reply("⛔ Только для админов.")
    try:
        await bot.set_chat_permissions(message.chat.id, ChatPermissions(can_send_messages=True, can_send_media_messages=True, can_send_other_messages=True, can_add_web_page_previews=True))
        await message.reply("🔓 Чат открыт.")
    except Exception as e:
        await message.reply(f"❌ {e}")

@dp.message(Command("admins"))
async def cmd_admins(message: Message):
    try:
        admins = await bot.get_chat_administrators(message.chat.id)
        lines = [f"• {a.user.full_name} (@{a.user.username or '—'})" for a in admins]
        await message.reply("👥 <b>Админы чата:</b>\n" + "\n".join(lines))
    except Exception as e:
        await message.reply(f"❌ {e}")

@dp.message(Command("stats"))
async def cmd_stats(message: Message):
    cnt = message_stats.get(message.chat.id, 0)
    try:
        members = await bot.get_chat_member_count(message.chat.id)
    except Exception:
        members = "?"
    await message.reply(f"📊 <b>Статистика чата</b>\n👥 Участников: {members}\n💬 Сообщений (учтено ботом): {cnt}")

@dp.message(Command("all"))
async def cmd_all(message: Message, command: CommandObject):
    if not await is_admin(message.chat.id, message.from_user.id):
        return await message.reply("⛔ Только для админов.")
    text = command.args.strip() if command.args else "Внимание!"
    try:
        admins = await bot.get_chat_administrators(message.chat.id)
        mentions = " ".join(a.user.mention_html() for a in admins)
        await message.reply(f"📢 {text}\n\n{mentions}")
    except Exception as e:
        await message.reply(f"❌ {e}")

# ------------------- АДМИН-ПАНЕЛЬ -------------------
@dp.message(Command("admin"))
async def cmd_admin(message: Message):
    if not await is_admin(message.chat.id, message.from_user.id) and not is_owner(message.from_user.id):
        return await message.reply("⛔ Только для админов.")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton("📊 Статистика", callback_data="admin_stats")],
        [InlineKeyboardButton("📜 Правила", callback_data="admin_rules")],
        [InlineKeyboardButton("👥 Админы", callback_data="admin_admins")],
        [InlineKeyboardButton("🎁 Запустить ивент", callback_data="admin_giveaway")],
        [InlineKeyboardButton("🧹 Очистить 10 сообщений", callback_data="admin_clear")],
        [InlineKeyboardButton("🔒 Закрыть чат", callback_data="admin_lock")],
        [InlineKeyboardButton("🔓 Открыть чат", callback_data="admin_unlock")],
        [InlineKeyboardButton("❌ Закрыть", callback_data="admin_close")],
    ])
    await message.answer("🛠 <b>Админ-панель</b>\nВыберите действие:", reply_markup=kb)

@dp.callback_query(F.data.startswith("admin_"))
async def admin_callback(callback: CallbackQuery):
    data = callback.data
    chat_id = callback.message.chat.id

    if data == "admin_stats":
        cnt = message_stats.get(chat_id, 0)
        try:
            members = await bot.get_chat_member_count(chat_id)
        except Exception:
            members = "?"
        await callback.message.answer(f"📊 Статистика:\n👥 Участников: {members}\n💬 Сообщений: {cnt}")
    elif data == "admin_rules":
        text = rules_texts.get(chat_id, "Правила не установлены.")
        await callback.message.answer(f"📜 Правила:\n{text}")
    elif data == "admin_admins":
        admins = await bot.get_chat_administrators(chat_id)
        lines = [f"• {a.user.full_name}" for a in admins]
        await callback.message.answer("👥 Админы:\n" + "\n".join(lines))
    elif data == "admin_giveaway":
        await callback.message.answer("Для запуска ивента используйте:\n<code>/giveaway Приз</code>")
    elif data == "admin_clear":
        deleted = 0
        for i in range(10):
            try:
                await bot.delete_message(chat_id, callback.message.message_id - i)
                deleted += 1
            except Exception:
                pass
        await callback.message.answer(f"🧹 Удалено {deleted} сообщений.")
    elif data == "admin_lock":
        await bot.set_chat_permissions(chat_id, ChatPermissions(can_send_messages=False))
        await callback.message.answer("🔒 Чат закрыт.")
    elif data == "admin_unlock":
        await bot.set_chat_permissions(chat_id, ChatPermissions(can_send_messages=True, can_send_media_messages=True, can_send_other_messages=True, can_add_web_page_previews=True))
        await callback.message.answer("🔓 Чат открыт.")
    elif data == "admin_close":
        await callback.message.delete()
    await callback.answer()

# ------------------- ИВЕНТ «ПЕРЕБИВАНИЕ» -------------------
async def giveaway_timer(chat_id: int, giveaway: dict):
    global active_giveaway
    try:
        await asyncio.sleep(GIVEAWAY_DURATION)
        if active_giveaway and active_giveaway["id"] == giveaway["id"]:
            user = giveaway["last_user"]
            scores = giveaway.get("scores", {})
            active_giveaway = None

            if user is None:
                await bot.send_message(chat_id, "😔 Ивент завершён, никто не участвовал.")
                return

            top = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:5]
            kb = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton("💬 Написать победителю", url=f"tg://user?id={user.id}")
            ]])

            await bot.send_message(
                chat_id,
                f"🎉 <b>ИВЕНТ ЗАВЕРШЁН!</b>\n\n"
                f"🏆 Победитель: {user.mention_html()}\n"
                f"📦 Приз: <b>{giveaway['prize']}</b>\n\n"
                f"👮 <b>Админ, отправьте приз победителю вручную!</b>",
                reply_markup=kb
            )

            for admin_id in ADMIN_IDS:
                try:
                    await bot.send_message(
                        admin_id,
                        f"🔔 <b>Ивент завершён</b>\n"
                        f"Чат: <b>{giveaway['chat_title']}</b>\n"
                        f"Победитель: {user.mention_html()}\n"
                        f"📦 Приз: <b>{giveaway['prize']}</b>\n\n"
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

    prize = command.args.strip() if command.args else None
    if not prize and message.reply_to_message:
        prize = message.reply_to_message.text or message.reply_to_message.caption or "Подарок"
    if not prize:
        return await message.reply("Использование: <code>/giveaway &lt;приз&gt;</code>")

    active_giveaway = {
        "id": time.time_ns(),
        "chat_id": message.chat.id,
        "chat_title": message.chat.title or "чат",
        "prize": prize,
        "last_user": None,
        "scores": {},
        "initiator": message.from_user.id,
    }

    await message.answer(
        f"🐸 <b>Ивент начался!</b>\n\n"
        f"⭐ 1 сообщение в чате = 1 звезда\n"
        f"⏱ Цель: продержаться <b>2 мин.</b> без перебива.\n\n"
        f"📦 Приз: <b>{prize}</b>"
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

# ------------------- РАЗВЛЕЧЕНИЯ -------------------
@dp.message(Command("img"))
async def cmd_img(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/img кот в космосе</code>")
    prompt = command.args.strip()
    await message.reply("🎨 Генерирую картинку, подождите...")
    url = f"https://image.pollinations.ai/prompt/{quote(prompt)}?width=1024&height=1024&nologo=true"
    data = None
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=90)) as resp:
                if resp.status == 200:
                    data = await resp.read()
    except Exception as e:
        logger.warning(e)
    if not data:
        return await message.reply("❌ Не удалось сгенерировать картинку.")
    await message.reply_photo(BufferedInputFile(data, filename="image.jpg"), caption=f"🎨 {prompt}")

@dp.message(Command("song"))
async def cmd_song(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/song название песни</code>")
    query = command.args.strip()
    await message.reply("🔎 Ищу песню...")
    data = await http_get_json(f"https://itunes.apple.com/search?term={quote(query)}&media=music&limit=3")
    results = (data or {}).get("results", [])
    if not results:
        return await message.reply("❌ Ничего не найдено.")
    lines = []
    for i, r in enumerate(results, 1):
        lines.append(f"{i}. <b>{r.get('trackName','?')}</b> — {r.get('artistName','?')}\n{r.get('trackViewUrl','')}")
    await message.reply("🎵 Найдено:\n\n" + "\n\n".join(lines), disable_web_page_preview=True)

@dp.message(Command("ai"))
async def cmd_ai(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/ai вопрос</code>")
    prompt = command.args.strip()
    await message.reply("🤔 Думаю...")
    text = await http_get_text(f"https://text.pollinations.ai/{quote(prompt)}", 90)
    if not text:
        return await message.reply("❌ Ошибка API.")
    if len(text) > 4000:
        text = text[:4000] + "..."
    await message.reply(f"🤖 {text}")

@dp.message(Command("typing"))
async def cmd_typing(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/typing [chat_id] текст</code>")
    parts = command.args.strip().split(maxsplit=1)
    target_chat = message.chat.id
    text = command.args.strip()
    if len(parts) == 2 and parts[0].lstrip("-").isdigit():
        target_chat = int(parts[0])
        text = parts[1]
    words = text.split()
    await message.reply(f"⌨️ Отправляю {len(words)} слов в чат {target_chat}...")
    for word in words:
        try:
            await bot.send_message(target_chat, word)
        except Exception as e:
            await message.reply(f"❌ Ошибка: {e}")
            break
        await asyncio.sleep(0.5)

@dp.message(Command("dice"))
async def cmd_dice(message: Message):
    await message.answer_dice(emoji="🎲")

@dp.message(Command("coin"))
async def cmd_coin(message: Message):
    await message.reply(random.choice(["🪙 Орёл", "🪙 Решка"]))

@dp.message(Command("joke"))
async def cmd_joke(message: Message):
    jokes = [
        "Почему программисты путают Хэллоуин и Рождество? Потому что Oct 31 == Dec 25.",
        "Есть 10 типов людей: те, кто понимает двоичную систему, и те, кто нет.",
        "Программист — это человек, который решает проблему, о которой вы даже не знали, что она у вас есть.",
        "Чтобы понять рекурсию, нужно сначала понять рекурсию.",
        "99 маленьких багов в коде, исправишь один — и осталось 127.",
    ]
    await message.reply(f"😂 {random.choice(jokes)}")

@dp.message(Command("anekdot"))
async def cmd_anekdot(message: Message):
    data = await http_get_json("https://official-joke-api.appspot.com/random_joke")
    if not data:
        return await message.reply("❌ Ошибка API.")
    await message.reply(f"😂 {data.get('setup')}\n\n{data.get('punchline')}")

@dp.message(Command("quote"))
async def cmd_quote(message: Message):
    data = await http_get_json("https://api.quotable.io/random")
    if not data:
        return await message.reply("❌ Ошибка API.")
    await message.reply(f"📖 «{data.get('content')}»\n— {data.get('author')}")

@dp.message(Command("advice"))
async def cmd_advice(message: Message):
    data = await http_get_json("https://api.adviceslip.com/advice")
    if not data:
        return await message.reply("❌ Ошибка API.")
    await message.reply(f"💡 {data['slip']['advice']}")

@dp.message(Command("calc"))
async def cmd_calc(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/calc 2+2*2</code>")
    expr = command.args.strip()
    allowed = set("0123456789+-*/(). ")
    if not set(expr) <= allowed:
        return await message.reply("❌ Только цифры и + - * / ( ) .")
    try:
        result = eval(expr, {"__builtins__": {}})
        await message.reply(f"🧮 {expr} = <b>{result}</b>")
    except Exception:
        await message.reply("❌ Не удалось вычислить.")

@dp.message(Command("time"))
async def cmd_time(message: Message):
    await message.reply(f"🕐 {datetime.now().strftime('%d.%m.%Y %H:%M:%S')}")

@dp.message(Command("tr"))
async def cmd_tr(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/tr Привет мир</code>")
    text = command.args.strip()
    data = await http_get_json(f"https://api.mymemory.translated.net/get?q={quote(text)}&langpair=ru|en")
    if not data:
        return await message.reply("❌ Ошибка API.")
    try:
        await message.reply(f"🌐 {data['responseData']['translatedText']}")
    except Exception:
        await message.reply("❌ Не удалось перевести.")

@dp.message(Command("meme"))
async def cmd_meme(message: Message):
    data = await http_get_json("https://meme-api.com/gimme")
    if not data:
        return await message.reply("❌ Ошибка API.")
    await message.reply_photo(data["url"], caption=data.get("title", ""))

@dp.message(Command("randomsong"))
async def cmd_randomsong(message: Message):
    genres = ["pop", "rock", "rap", "jazz", "electronic"]
    q = random.choice(genres)
    data = await http_get_json(f"https://itunes.apple.com/search?term={q}&media=music&limit=1")
    if not data or not data.get("results"):
        return await message.reply("❌ Ошибка API.")
    r = data["results"][0]
    await message.reply(f"🎵 <b>{r['trackName']}</b> — {r['artistName']}\n{r['trackViewUrl']}")

@dp.message(Command("roulette"))
async def cmd_roulette(message: Message):
    chance = random.randint(1, 6)
    if chance == 1:
        await message.reply("💥 Бах! Ты проиграл. (шутка)")
    else:
        await message.reply(f"😅 Щелчок... Ты выжил. (шанс был {chance}/6)")

@dp.message(Command("id"))
async def cmd_id(message: Message):
    await message.reply(
        f"🆔 Ваш ID: <code>{message.from_user.id}</code>\n"
        f"💬 ID чата: <code>{message.chat.id}</code>"
    )

@dp.message(Command("ping"))
async def cmd_ping(message: Message):
    start = time.time()
    m = await message.reply("🏓 Понг!")
    elapsed = (time.time() - start) * 1000
    await m.edit_text(f"🏓 Понг! Задержка: {elapsed:.0f} мс")

@dp.message(Command("weather"))
async def cmd_weather(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/weather Москва</code>")
    city = command.args.strip()
    await message.reply("🌤 Узнаю погоду...")
    text = await http_get_text(f"https://wttr.in/{quote(city)}?format=3")
    if not text:
        return await message.reply("❌ Ошибка API.")
    await message.reply(f"🌍 {text}")

@dp.message(Command("short"))
async def cmd_short(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/short https://example.com</code>")
    url = command.args.strip()
    text = await http_get_text(f"https://is.gd/create.php?format=simple&url={quote(url)}")
    if not text:
        return await message.reply("❌ Ошибка API.")
    await message.reply(f"🔗 {text}")

@dp.message(Command("rate"))
async def cmd_rate(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/rate USD</code>")
    cur = command.args.strip().upper()
    data = await http_get_json(f"https://api.exchangerate-api.com/v4/latest/{cur}")
    if not data:
        return await message.reply("❌ Валюта не найдена.")
    rates = data.get("rates", {})
    lines = [f"💱 1 {cur} ="]
    for c in ["USD", "EUR", "RUB", "BYN", "KZT", "UAH"]:
        if c in rates:
            lines.append(f"{rates[c]:.4f} {c}")
    await message.reply("\n".join(lines))

# ------------------- OSINT -------------------
@dp.message(Command("osint"))
async def cmd_osint(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/osint запрос</code>")
    query = command.args.strip()
    await message.reply("🕵️ Ищу по открытым источникам...")
    data = await http_get_json(
        f"https://api.duckduckgo.com/?q={quote(query)}&format=json&no_html=1&skip_disambig=1"
    )
    if not data:
        return await message.reply("❌ Не удалось получить данные.")
    abstract = data.get("AbstractText") or data.get("Abstract")
    if not abstract:
        related = data.get("RelatedTopics", [])
        if related:
            abstract = related[0].get("Text", "")
    if not abstract:
        return await message.reply("🔍 По этому запросу ничего не найдено.")
    if len(abstract) > 4000:
        abstract = abstract[:4000] + "..."
    await message.reply(f"🕵️ <b>OSINT:</b>\n\n{abstract}", disable_web_page_preview=True)

# ------------------- TROLL -------------------
@dp.message(Command("troll"))
async def cmd_troll(message: Message, command: CommandObject):
    target = "собеседник"
    if message.reply_to_message and message.reply_to_message.from_user:
        target = message.reply_to_message.from_user.first_name or "собеседник"
    elif command.args:
        target = command.args.strip().split()[0]
    trolls = [
        f"О, {target}, ты снова в эфире. Я уж думал, ты ушёл в завязку.",
        f"{target}, у тебя сегодня лицо человека, который проспал будильник. Смирись.",
        f"Я бы ответил {target} что-то умное, но у меня кончились умные ответы. Остались только ироничные.",
        f"{target}, твоя мысль глубока. Как лужа после дождя.",
        f"Аплодирую стоя, {target}. Ты только что доказал теорему о бесконечности тупости.",
        f"{target}, не переживай, даже у меня бывают дни, когда я отвечаю как ты. Потом проходит.",
        f"Слышу {target}, но не могу отделаться от ощущения, что мы с тобой в разных жанрах.",
        f"О, {target}, продолжай. Я записываю. Это войдёт в учебник как пример «как не надо».",
    ]
    await message.reply(random.choice(trolls))

# ------------------- ТЕКСТОВЫЕ УТИЛИТЫ -------------------
@dp.message(Command("reverse"))
async def cmd_reverse(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/reverse текст</code>")
    await message.reply(command.args.strip()[::-1])

@dp.message(Command("upper"))
async def cmd_upper(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/upper текст</code>")
    await message.reply(command.args.strip().upper())

@dp.message(Command("lower"))
async def cmd_lower(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/lower текст</code>")
    await message.reply(command.args.strip().lower())

@dp.message(Command("mock"))
async def cmd_mock(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/mock текст</code>")
    text = command.args.strip()
    result = "".join(c.upper() if i % 2 else c.lower() for i, c in enumerate(text))
    await message.reply(result)

@dp.message(Command("len"))
async def cmd_len(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/len текст</code>")
    text = command.args.strip()
    await message.reply(f"📏 Длина: <b>{len(text)}</b> символов")

@dp.message(Command("count"))
async def cmd_count(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/count текст</code>")
    words = command.args.strip().split()
    await message.reply(f"🔢 Слов: <b>{len(words)}</b>")

# ------------------- ХЕШИ / КОДИРОВАНИЕ -------------------
@dp.message(Command("b64"))
async def cmd_b64(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/b64 текст</code>")
    encoded = base64.b64encode(command.args.strip().encode()).decode()
    await message.reply(f"<code>{encoded}</code>")

@dp.message(Command("unb64"))
async def cmd_unb64(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/unb64 текст</code>")
    try:
        decoded = base64.b64decode(command.args.strip()).decode()
        await message.reply(f"<code>{decoded}</code>")
    except Exception:
        await message.reply("❌ Не удалось декодировать.")

@dp.message(Command("sha256"))
async def cmd_sha256(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/sha256 текст</code>")
    h = hashlib.sha256(command.args.strip().encode()).hexdigest()
    await message.reply(f"<code>{h}</code>")

@dp.message(Command("md5"))
async def cmd_md5(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/md5 текст</code>")
    h = hashlib.md5(command.args.strip().encode()).hexdigest()
    await message.reply(f"<code>{h}</code>")

@dp.message(Command("uuid"))
async def cmd_uuid(message: Message):
    await message.reply(f"<code>{uuid_lib.uuid4()}</code>")

@dp.message(Command("password"))
async def cmd_password(message: Message, command: CommandObject):
    length = 16
    if command.args and command.args.strip().isdigit():
        length = min(int(command.args.strip()), 64)
    chars = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!@#$%^&*"
    pwd = "".join(random.choice(chars) for _ in range(length))
    await message.reply(f"🔐 <code>{pwd}</code>")

# ------------------- ИГРЫ -------------------
@dp.message(Command("rand"))
async def cmd_rand(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/rand 1 100</code>")
    parts = command.args.split()
    if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
        return await message.reply("Использование: <code>/rand 1 100</code>")
    a, b = int(parts[0]), int(parts[1])
    if a > b:
        a, b = b, a
    await message.reply(f"🎲 Случайное число: <b>{random.randint(a, b)}</b>")

@dp.message(Command("choose"))
async def cmd_choose(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/choose вариант1, вариант2</code>")
    options = [x.strip() for x in command.args.split(",") if x.strip()]
    if len(options) < 2:
        return await message.reply("❌ Нужно至少 2 варианта через запятую.")
    await message.reply(f"🎯 Выбор: <b>{random.choice(options)}</b>")

@dp.message(Command("8ball"))
async def cmd_8ball(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/8ball вопрос</code>")
    answers = [
        "Да", "Нет", "Возможно", "Скорее да", "Скорее нет",
        "Спроси позже", "Не могу сказать", "Определённо да",
        "Определённо нет", "Сомневаюсь",
    ]
    await message.reply(f"🎱 {random.choice(answers)}")

@dp.message(Command("roll"))
async def cmd_roll(message: Message, command: CommandObject):
    args = (command.args or "1d6").strip().lower()
    if "d" not in args:
        return await message.reply("Использование: <code>/roll 2d6</code>")
    try:
        n, sides = args.split("d")
        n = int(n) if n else 1
        sides = int(sides)
        if n < 1 or n > 100 or sides < 2:
            raise ValueError
        results = [random.randint(1, sides) for _ in range(n)]
        await message.reply(f"🎲 Бросок {n}d{sides}: {results} = <b>{sum(results)}</b>")
    except Exception:
        await message.reply("❌ Формат: <code>/roll 2d6</code>")

@dp.message(Command("flip"))
async def cmd_flip(message: Message):
    await message.reply(random.choice(["🪙 Орёл", "🪙 Решка"]))

@dp.message(Command("rps"))
async def cmd_rps(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/rps камень|ножницы|бумага</code>")
    choice = command.args.strip().lower()
    if choice not in ("камень", "ножницы", "бумага"):
        return await message.reply("❌ Только камень, ножницы или бумага.")
    bot_choice = random.choice(["камень", "ножницы", "бумага"])
    if choice == bot_choice:
        res = "🤝 Ничья!"
    elif (choice == "камень" and bot_choice == "ножницы") or \
         (choice == "ножницы" and bot_choice == "бумага") or \
         (choice == "бумага" and bot_choice == "камень"):
        res = "🎉 Ты выиграл!"
    else:
        res = "💀 Ты проиграл."
    await message.reply(f"Ты: {choice}\nБот: {bot_choice}\n\n{res}")

# ------------------- ФАКТЫ / СПРАВКА -------------------
@dp.message(Command("fact"))
async def cmd_fact(message: Message):
    data = await http_get_json("https://uselessfacts.jsph.pl/random.json?language=en")
    if not data:
        return await message.reply("❌ Ошибка API.")
    await message.reply(f"🧠 {data.get('text')}")

@dp.message(Command("numberfact"))
async def cmd_numberfact(message: Message, command: CommandObject):
    num = (command.args or "42").strip()
    data = await http_get_json(f"http://numbersapi.com/{quote(num)}?json")
    if not data:
        return await message.reply("❌ Ошибка API.")
    await message.reply(f"🔢 {data.get('text')}")

@dp.message(Command("yearfact"))
async def cmd_yearfact(message: Message, command: CommandObject):
    year = (command.args or "2024").strip()
    data = await http_get_json(f"http://numbersapi.com/{quote(year)}/year?json")
    if not data:
        return await message.reply("❌ Ошибка API.")
    await message.reply(f"📅 {data.get('text')}")

@dp.message(Command("datefact"))
async def cmd_datefact(message: Message):
    data = await http_get_json("http://numbersapi.com/random/date?json")
    if not data:
        return await message.reply("❌ Ошибка API.")
    await message.reply(f"📅 {data.get('text')}")

@dp.message(Command("wiki"))
async def cmd_wiki(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/wiki запрос</code>")
    query = command.args.strip()
    data = await http_get_json(
        f"https://ru.wikipedia.org/api/rest_v1/page/summary/{quote(query)}"
    )
    if not data or "extract" not in data:
        return await message.reply("❌ Статья не найдена.")
    await message.reply(f"📚 <b>{data.get('title')}</b>\n\n{data['extract']}")

# ------------------- ЖИВОТНЫЕ / КАРТИНКИ -------------------
async def send_animal(message: Message, url: str):
    data = await http_get_json(url)
    if not data:
        return await message.reply("❌ Ошибка API.")
    img = data.get("url") or data.get("image") or (data.get("data") or {}).get("url") or (data.get("data") or {}).get("image")
    if not img:
        return await message.reply("❌ Не удалось получить картинку.")
    await message.reply_photo(img)

@dp.message(Command("cat"))
async def cmd_cat(message: Message):
    await send_animal(message, "https://api.thecatapi.com/v1/images/search")

@dp.message(Command("dog"))
async def cmd_dog(message: Message):
    data = await http_get_json("https://dog.ceo/api/breeds/image/random")
    if not data:
        return await message.reply("❌ Ошибка API.")
    await message.reply_photo(data.get("message", ""))

@dp.message(Command("fox"))
async def cmd_fox(message: Message):
    await send_animal(message, "https://randomfox.ca/floof/")

@dp.message(Command("duck"))
async def cmd_duck(message: Message):
    await send_animal(message, "https://random-d.uk/api/random")

@dp.message(Command("panda"))
async def cmd_panda(message: Message):
    await send_animal(message, "https://some-random-api.com/animal/panda")

@dp.message(Command("koala"))
async def cmd_koala(message: Message):
    await send_animal(message, "https://some-random-api.com/animal/koala")

@dp.message(Command("shiba"))
async def cmd_shiba(message: Message):
    await send_animal(message, "https://some-random-api.com/animal/shiba")

@dp.message(Command("waifu"))
async def cmd_waifu(message: Message):
    await send_animal(message, "https://api.waifu.pics/sfw/waifu")

@dp.message(Command("anime"))
async def cmd_anime(message: Message):
    await send_animal(message, "https://api.waifu.pics/sfw/neko")

# ------------------- QR / СЛОВАРЬ / ASCII -------------------
@dp.message(Command("qr"))
async def cmd_qr(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/qr текст</code>")
    text = command.args.strip()
    url = f"https://api.qrserver.com/v1/create-qr-code/?size=300x300&data={quote(text)}"
    data = None
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                if resp.status == 200:
                    data = await resp.read()
    except Exception as e:
        logger.warning(e)
    if not data:
        return await message.reply("❌ Не удалось создать QR.")
    await message.reply_photo(BufferedInputFile(data, filename="qr.png"), caption=f"🔳 QR для: {text}")

@dp.message(Command("define"))
async def cmd_define(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/define word</code>")
    word = command.args.strip()
    data = await http_get_json(f"https://api.dictionaryapi.dev/api/v2/entries/en/{quote(word)}")
    if not data or not isinstance(data, list):
        return await message.reply("❌ Слово не найдено.")
    try:
        meaning = data[0]["meanings"][0]["definitions"][0]["definition"]
        await message.reply(f"📖 <b>{word}</b>: {meaning}")
    except Exception:
        await message.reply("❌ Не удалось получить определение.")

@dp.message(Command("ascii"))
async def cmd_ascii(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/ascii текст</code>")
    text = command.args.strip()
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"https://artii.herokuapp.com/make?text={quote(text)}",
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                if resp.status == 200:
                    art = await resp.text()
                    await message.reply(f"<pre>{art[:4000]}</pre>")
                    return
    except Exception:
        pass
    await message.reply("❌ Не удалось создать ASCII-арт.")

# ------------------- ОБРАБОТКА СООБЩЕНИЙ + АВТОЧАТ + ИВЕНТ -------------------
@dp.message(F.text & ~F.text.startswith("/"))
async def on_message_giveaway(message: Message):
    global active_giveaway, giveaway_task

    message_stats[message.chat.id] = message_stats.get(message.chat.id, 0) + 1

    # Анти-мат
    if antimat_on.get(message.chat.id) and message.from_user.id not in ADMIN_IDS:
        text_low = message.text.lower()
        for w in BAD_WORDS:
            if w in text_low:
                try:
                    await message.delete()
                    await message.answer(f"🚫 {message.from_user.mention_html()}, мат запрещён!")
                except Exception:
                    pass
                return

    # Ивент «Перебивание» со счётчиком
    if active_giveaway and message.chat.id == active_giveaway["chat_id"] and not message.from_user.is_bot:
        uid = message.from_user.id
        scores = active_giveaway.setdefault("scores", {})
        scores[uid] = scores.get(uid, 0) + 1
        stars = scores[uid]

        if active_giveaway["last_user"] and active_giveaway["last_user"].id != uid:
            active_giveaway["last_user"] = message.from_user
            if giveaway_task:
                giveaway_task.cancel()
            giveaway_task = asyncio.create_task(giveaway_timer(message.chat.id, active_giveaway))
            await message.answer(
                f"📦 Приз: <b>{active_giveaway['prize']}</b>\n\n"
                f"🔄 <b>Перебито!</b>\n\n"
                f"🏆 Новый лидер: {message.from_user.mention_html()}\n"
                f"⭐ Сообщений: <b>{stars}</b>\n"
                f"⏳ До конца: <b>2 мин.</b>"
            )
            return

        if not active_giveaway["last_user"]:
            active_giveaway["last_user"] = message.from_user
            if giveaway_task:
                giveaway_task.cancel()
            giveaway_task = asyncio.create_task(giveaway_timer(message.chat.id, active_giveaway))
            await message.answer(
                f"⭐ {message.from_user.mention_html()} — первый участник!\n"
                f"⭐ Сообщений: <b>{stars}</b>\n"
                f"⏳ До конца: <b>2 мин.</b>"
            )
            return

        if active_giveaway["last_user"].id == uid:
            if giveaway_task:
                giveaway_task.cancel()
            giveaway_task = asyncio.create_task(giveaway_timer(message.chat.id, active_giveaway))
            await message.answer(
                f"⭐ {message.from_user.mention_html()} — продлил лидерство!\n"
                f"⭐ Сообщений: <b>{stars}</b>\n"
                f"⏳ До конца: <b>2 мин.</b>"
            )
            return

    bot_me = await bot.get_me()
    is_private = message.chat.type == "private"
    is_mention = bot_me.username and f"@{bot_me.username.lower()}" in message.text.lower()

    # Общение через ИИ (личка или упоминание)
    if (is_private or is_mention) and not message.from_user.is_bot:
        owner = message.from_user.id in ADMIN_IDS
        prefix = f"👑 Слушаю, хозяин {OWNER_USERNAME}!" if owner else ""
        prompt = message.text
        if is_mention and bot_me.username:
            prompt = prompt.replace(f"@{bot_me.username}", "").strip()
        if not prompt:
            return
        try:
            text = await http_get_text(f"https://text.pollinations.ai/{quote(prompt)}", 90)
            if not text:
                return
            if len(text) > 4000:
                text = text[:4000] + "..."
            if prefix:
                text = f"{prefix}\n\n{text}"
            await message.reply(text)
        except Exception as e:
            logger.warning(f"AI chat error: {e}")
        return

    # Автообщение в группе (на каждое сообщение)
    if not is_private and not message.from_user.is_bot:
        text_low = message.text.lower().strip()
        replies = {
            "привет": ["Привет! Чего изволите?", "О, привет. Я уж думал, ты забыл.", "Приветствую. Чем могу?"],
            "хай": ["Хай!", "Привет-привет.", "Здарова."],
            "как дела": ["Нормально. Скриплю потихоньку.", "Дела как у бота: то аптайм, то даун.", "Живу. Спасибо, что спросил."],
            "спасибо": ["Всегда пожалуйста.", "Обращайся.", "Не за что. Я тут для этого."],
            "пока": ["Пока. Не скучай.", "До связи. Я буду тут."],
            "что делаешь": ["Опрашиваю Telegram. Жизнь бота скучна, но стабильна.", "Думаю над смыслом бытия."],
        }
        for key, variants in replies.items():
            if key in text_low:
                await message.reply(random.choice(variants))
                return

# ------------------- ЗАПУСК -------------------
async def set_commands():
    await bot.set_my_commands([
        BotCommand(command="start", description="Помощь"),
        BotCommand(command="giveadm", description="Выдать админку владельцу"),
        BotCommand(command="giveaway", description="Начать ивент"),
        BotCommand(command="stopgiveaway", description="Остановить ивент"),
        BotCommand(command="mute", description="Замутить"),
        BotCommand(command="unmute", description="Размутить"),
        BotCommand(command="warn", description="Варн"),
        BotCommand(command="warns", description="Варны"),
        BotCommand(command="unwarn", description="Сбросить варны"),
        BotCommand(command="ban", description="Забанить"),
        BotCommand(command="unban", description="Разбанить"),
        BotCommand(command="kick", description="Кикнуть"),
        BotCommand(command="muteall", description="Заглушить всех"),
        BotCommand(command="unmuteall", description="Размутить всех"),
        BotCommand(command="clear", description="Очистить сообщения"),
        BotCommand(command="pin", description="Закрепить"),
        BotCommand(command="lock", description="Закрыть чат"),
        BotCommand(command="unlock", description="Открыть чат"),
        BotCommand(command="setwelcome", description="Приветствие"),
        BotCommand(command="setrules", description="Задать правила"),
        BotCommand(command="rules", description="Показать правила"),
        BotCommand(command="antimat", description="Анти-мат on/off"),
        BotCommand(command="admins", description="Список админов"),
        BotCommand(command="stats", description="Статистика"),
        BotCommand(command="all", description="Упомянуть всех"),
        BotCommand(command="admin", description="Админ-панель"),
        BotCommand(command="img", description="Сгенерировать картинку"),
        BotCommand(command="song", description="Найти песню"),
        BotCommand(command="ai", description="Спросить у ИИ"),
        BotCommand(command="typing", description="Текст по одному слову"),
        BotCommand(command="dice", description="Кубик"),
        BotCommand(command="coin", description="Монетка"),
        BotCommand(command="joke", description="Шутка"),
        BotCommand(command="anekdot", description="Анекдот"),
        BotCommand(command="quote", description="Цитата"),
        BotCommand(command="advice", description="Совет"),
        BotCommand(command="calc", description="Калькулятор"),
        BotCommand(command="time", description="Время"),
        BotCommand(command="tr", description="Перевод"),
        BotCommand(command="meme", description="Мем"),
        BotCommand(command="randomsong", description="Случайная песня"),
        BotCommand(command="roulette", description="Рулетка"),
        BotCommand(command="weather", description="Погода"),
        BotCommand(command="short", description="Сократить ссылку"),
        BotCommand(command="rate", description="Курс валют"),
        BotCommand(command="id", description="Узнать ID"),
        BotCommand(command="ping", description="Пинг"),
        BotCommand(command="osint", description="Поиск по открытым источникам"),
        BotCommand(command="troll", description="Литературно потроллить"),
        BotCommand(command="reverse", description="Перевернуть текст"),
        BotCommand(command="upper", description="Верхний регистр"),
        BotCommand(command="lower", description="Нижний регистр"),
        BotCommand(command="mock", description="Чередование регистра"),
        BotCommand(command="len", description="Длина текста"),
        BotCommand(command="count", description="Количество слов"),
        BotCommand(command="b64", description="Base64-кодировать"),
        BotCommand(command="unb64", description="Base64-декодировать"),
        BotCommand(command="sha256", description="SHA-256 хеш"),
        BotCommand(command="md5", description="MD5 хеш"),
        BotCommand(command="uuid", description="Сгенерировать UUID"),
        BotCommand(command="password", description="Случайный пароль"),
        BotCommand(command="rand", description="Случайное число"),
        BotCommand(command="choose", description="Случайный выбор"),
        BotCommand(command="8ball", description="Магический шар"),
        BotCommand(command="roll", description="Бросок кубиков"),
        BotCommand(command="flip", description="Монетка"),
        BotCommand(command="rps", description="Камень-ножницы-бумага"),
        BotCommand(command="fact", description="Случайный факт"),
        BotCommand(command="numberfact", description="Факт о числе"),
        BotCommand(command="yearfact", description="Факт о годе"),
        BotCommand(command="datefact", description="Факт о дате"),
        BotCommand(command="wiki", description="Справка из Википедии"),
        BotCommand(command="cat", description="Случайный кот"),
        BotCommand(command="dog", description="Случайная собака"),
        BotCommand(command="fox", description="Случайная лиса"),
        BotCommand(command="duck", description="Случайная утка"),
        BotCommand(command="panda", description="Случайная панда"),
        BotCommand(command="koala", description="Случайная коала"),
        BotCommand(command="shiba", description="Сиба-ину"),
        BotCommand(command="waifu", description="Случайная вайфу"),
        BotCommand(command="anime", description="Случайная аниме-картинка"),
        BotCommand(command="qr", description="QR-код"),
        BotCommand(command="define", description="Определение слова"),
        BotCommand(command="ascii", description="ASCII-арт"),
    ])

async def main():
    await set_commands()
    logger.info("Бот запущен")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())