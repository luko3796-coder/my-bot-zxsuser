import asyncio
import logging
import os
import random
import threading
import time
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
    InlineKeyboardMarkup, InlineKeyboardButton, BufferedInputFile
)

# ============ НАСТРОЙКИ ============
BOT_TOKEN = "9258129284:AAGEwktWN4kJLzr-qWkvI7owqXCFl0zt5xg"
ADMIN_IDS = [8691617937]
OWNER_USERNAME = "@zxsuserd"
GIVEAWAY_DURATION = 90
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

# ------------------- СПРАВКА -------------------
@dp.message(Command("start", "help"))
async def cmd_start(message: Message):
    await message.answer(
        f"🤖 <b>Мега-бот для чата</b>\n"
        f"👑 Владелец: {OWNER_USERNAME}\n\n"
        "<b>👑 Владелец:</b>\n"
        "/giveadm — получить админку в чате\n\n"
        "<b>🎁 Ивенты:</b>\n"
        "/giveaway &lt;приз&gt;, /stopgiveaway\n\n"
        "<b>🛡 Модерация:</b>\n"
        "/mute, /unmute, /warn, /warns, /unwarn, /ban, /unban, /kick\n"
        "/muteall, /unmuteall, /clear &lt;N&gt;, /pin, /lock, /unlock\n\n"
        "<b>⚙️ Настройки:</b>\n"
        "/setwelcome, /setrules, /rules, /antimat on/off, /admins, /stats\n\n"
        "<b>🎨 Развлечения:</b>\n"
        "/img, /song, /ai, /typing, /dice, /coin, /joke, /anekdot\n"
        "/quote, /advice, /calc, /time, /tr, /meme, /randomsong, /roulette\n\n"
        "<b>📊 Полезное:</b>\n"
        "/weather, /short, /rate, /id, /ping, /all &lt;текст&gt;\n\n"
        "💬 <b>Общение:</b> напиши боту в личку любой текст или упомяни его в чате — он ответит через ИИ."
    )

# ------------------- GIVEADM -------------------
@dp.message(Command("giveadm"))
async def cmd_giveadm(message: Message):
    if not is_owner(message.from_user.id):
        return await message.reply("⛔ Только для владельца бота.")
    if not await is_bot_admin(message.chat.id):
        return await message.reply(
            "⚠️ Бот не админ в этом чате. Добавьте бота в админы с правом «Добавлять администраторов»."
        )
    try:
        await bot.promote_chat_member(
            message.chat.id,
            message.from_user.id,
            can_manage_chat=True,
            can_delete_messages=True,
            can_manage_video_chats=True,
            can_restrict_members=True,
            can_promote_members=True,
            can_change_info=True,
            can_invite_users=True,
            can_post_messages=True,
            can_edit_messages=True,
            can_pin_messages=True,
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
        await bot.set_chat_permissions(
            message.chat.id,
            ChatPermissions(
                can_send_messages=True, can_send_media_messages=True,
                can_send_other_messages=True, can_add_web_page_previews=True,
            ),
        )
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
        await bot.set_chat_permissions(
            message.chat.id,
            ChatPermissions(
                can_send_messages=True, can_send_media_messages=True,
                can_send_other_messages=True, can_add_web_page_previews=True,
            ),
        )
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
    await message.reply(
        f"📊 <b>Статистика чата</b>\n"
        f"👥 Участников: {members}\n"
        f"💬 Сообщений (учтено ботом): {cnt}"
    )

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
                        f"🔔 <b>Ивент завершён</b>\nЧат: <b>{giveaway['chat_title']}</b>\n"
                        f"Победитель: {user.mention_html()}\nПриз: <b>{giveaway['prize']}</b>",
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
        return await message.reply("Использование: /giveaway &lt;приз&gt;")
    active_giveaway = {
        "id": time.time_ns(),
        "chat_id": message.chat.id,
        "chat_title": message.chat.title or "чат",
        "prize": prize,
        "last_user": None,
        "initiator": message.from_user.id,
    }
    await message.answer(
        f"🎁 <b>НАЧАЛСЯ ИВЕНТ!</b>\n\n🏆 Приз: <b>{prize}</b>\n\n"
        f"📝 Напиши любое сообщение. Через 1:30 после последнего — победитель!"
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
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=90)) as resp:
                if resp.status != 200:
                    return await message.reply(f"❌ Не удалось сгенерировать (код {resp.status})")
                data = await resp.read()
        await message.reply_photo(BufferedInputFile(data, filename="image.jpg"), caption=f"🎨 {prompt}")
    except Exception as e:
        await message.reply(f"❌ Ошибка: {e}")

@dp.message(Command("song"))
async def cmd_song(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/song название песни</code>")
    query = command.args.strip()
    await message.reply("🔎 Ищу песню...")
    api = f"https://itunes.apple.com/search?term={quote(query)}&media=music&limit=3"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(api, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                data = await resp.json()
        results = data.get("results", [])
        if not results:
            return await message.reply("❌ Ничего не найдено.")
        lines = []
        for i, r in enumerate(results, 1):
            title = r.get("trackName", "?")
            artist = r.get("artistName", "?")
            link = r.get("trackViewUrl", "")
            lines.append(f"{i}. <b>{title}</b> — {artist}\n{link}")
        await message.reply("🎵 Найдено:\n\n" + "\n\n".join(lines), disable_web_page_preview=True)
    except Exception as e:
        await message.reply(f"❌ Ошибка: {e}")

@dp.message(Command("ai"))
async def cmd_ai(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/ai вопрос</code>")
    prompt = command.args.strip()
    await message.reply("🤔 Думаю...")
    api = f"https://text.pollinations.ai/{quote(prompt)}"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(api, timeout=aiohttp.ClientTimeout(total=90)) as resp:
                if resp.status != 200:
                    return await message.reply(f"❌ Ошибка API (код {resp.status})")
                text = await resp.text()
        if len(text) > 4000:
            text = text[:4000] + "..."
        await message.reply(f"🤖 {text}")
    except Exception as e:
        await message.reply(f"❌ Ошибка: {e}")

@dp.message(Command("typing"))
async def cmd_typing(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/typing текст сообщения</code>")
    text = command.args.strip()
    if not text:
        return await message.reply("❌ Пустой текст.")
    words = text.split()
    chunks = []
    current = ""
    for w in words:
        if len(current) + len(w) + 1 > 200:
            chunks.append(current)
            current = w
        else:
            current = (current + " " + w).strip()
    if current:
        chunks.append(current)
    await message.reply(f"⌨️ Отправляю {len(chunks)} сообщений...")
    for chunk in chunks:
        await bot.send_message(message.chat.id, chunk)
        await asyncio.sleep(0.7)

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
    api = "https://official-joke-api.appspot.com/random_joke"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(api, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                data = await resp.json()
        await message.reply(f"😂 {data.get('setup')}\n\n{data.get('punchline')}")
    except Exception as e:
        await message.reply(f"❌ Ошибка: {e}")

@dp.message(Command("quote"))
async def cmd_quote(message: Message):
    api = "https://api.quotable.io/random"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(api, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                data = await resp.json()
        await message.reply(f"📖 «{data.get('content')}»\n— {data.get('author')}")
    except Exception as e:
        await message.reply(f"❌ Ошибка: {e}")

@dp.message(Command("advice"))
async def cmd_advice(message: Message):
    api = "https://api.adviceslip.com/advice"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(api, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                data = await resp.json()
        await message.reply(f"💡 {data['slip']['advice']}")
    except Exception as e:
        await message.reply(f"❌ Ошибка: {e}")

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
    api = f"https://api.mymemory.translated.net/get?q={quote(text)}&langpair=ru|en"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(api, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                data = await resp.json()
        translated = data["responseData"]["translatedText"]
        await message.reply(f"🌐 {translated}")
    except Exception as e:
        await message.reply(f"❌ Ошибка: {e}")

@dp.message(Command("meme"))
async def cmd_meme(message: Message):
    api = "https://meme-api.com/gimme"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(api, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                data = await resp.json()
        await message.reply_photo(data["url"], caption=data.get("title", ""))
    except Exception as e:
        await message.reply(f"❌ Ошибка: {e}")

@dp.message(Command("randomsong"))
async def cmd_randomsong(message: Message):
    genres = ["pop", "rock", "rap", "jazz", "electronic"]
    q = random.choice(genres)
    api = f"https://itunes.apple.com/search?term={q}&media=music&limit=1"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(api, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                data = await resp.json()
        r = data["results"][0]
        await message.reply(f"🎵 <b>{r['trackName']}</b> — {r['artistName']}\n{r['trackViewUrl']}")
    except Exception as e:
        await message.reply(f"❌ Ошибка: {e}")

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
    url = f"https://wttr.in/{quote(city)}?format=3"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                text = await resp.text()
        await message.reply(f"🌍 {text}")
    except Exception as e:
        await message.reply(f"❌ Ошибка: {e}")

@dp.message(Command("short"))
async def cmd_short(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/short https://example.com</code>")
    url = command.args.strip()
    api = f"https://is.gd/create.php?format=simple&url={quote(url)}"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(api, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                text = await resp.text()
        await message.reply(f"🔗 {text}")
    except Exception as e:
        await message.reply(f"❌ Ошибка: {e}")

@dp.message(Command("rate"))
async def cmd_rate(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: <code>/rate USD</code>")
    cur = command.args.strip().upper()
    api = f"https://api.exchangerate-api.com/v4/latest/{cur}"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(api, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                if resp.status != 200:
                    return await message.reply("❌ Валюта не найдена.")
                data = await resp.json()
        rates = data.get("rates", {})
        lines = [f"💱 1 {cur} ="]
        for c in ["USD", "EUR", "RUB", "BYN", "KZT", "UAH"]:
            if c in rates:
                lines.append(f"{rates[c]:.4f} {c}")
        await message.reply("\n".join(lines))
    except Exception as e:
        await message.reply(f"❌ Ошибка: {e}")

# ------------------- ОБРАБОТКА ОБЫЧНЫХ СООБЩЕНИЙ + ЧАТ С БОТОМ -------------------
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

    # Розыгрыш
    if active_giveaway and message.chat.id == active_giveaway["chat_id"] and not message.from_user.is_bot:
        active_giveaway["last_user"] = message.from_user
        if giveaway_task:
            giveaway_task.cancel()
        giveaway_task = asyncio.create_task(giveaway_timer(message.chat.id, active_giveaway))

    # Общение с ботом в личке или при упоминании
    bot_me = await bot.get_me()
    is_private = message.chat.type == "private"
    is_mention = bot_me.username and f"@{bot_me.username.lower()}" in message.text.lower()

    if (is_private or is_mention) and not message.from_user.is_bot:
        owner = message.from_user.id in ADMIN_IDS
        prefix = f"👑 Слушаю, хозяин {OWNER_USERNAME}!" if owner else ""

        if message.text.startswith("/ai"):
            return

        prompt = message.text
        if is_mention and bot_me.username:
            prompt = prompt.replace(f"@{bot_me.username}", "").strip()
        if not prompt:
            return

        try:
            api = f"https://text.pollinations.ai/{quote(prompt)}"
            async with aiohttp.ClientSession() as session:
                async with session.get(api, timeout=aiohttp.ClientTimeout(total=90)) as resp:
                    if resp.status != 200:
                        return
                    reply_text = await resp.text()
            if len(reply_text) > 4000:
                reply_text = reply_text[:4000] + "..."
            if prefix:
                reply_text = f"{prefix}\n\n{reply_text}"
            await message.reply(reply_text)
        except Exception as e:
            logger.warning(f"AI chat error: {e}")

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
        BotCommand(command="img", description="Сгенерировать картинку"),
        BotCommand(command="song", description="Найти песню"),
        BotCommand(command="ai", description="Спросить у ИИ"),
        BotCommand(command="typing", description="Текст по сообщениям"),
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
    ])

async def main():
    await set_commands()
    logger.info("Бот запущен")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())