import asyncio
import base64
import hashlib
import json
import logging
import os
import random
import threading
import time
import uuid as uuid_lib
from datetime import datetime, timedelta, date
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
    CallbackQuery, ReactionTypeEmoji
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
antilink_on: Dict[int, bool] = {}
antispam_on: Dict[int, bool] = {}
reactions_on: Dict[int, bool] = {}
message_stats: Dict[int, int] = {}
user_scores: Dict[int, int] = {}
saved_notes: Dict[int, list] = {}
troll_templates: Dict[int, list] = {}
mimic_on: Dict[int, bool] = {}
chatty_on: Dict[int, bool] = {}
_games: Dict[int, dict] = {}
bears: Dict[int, int] = {}
bears_today: Dict[tuple, int] = {}
spam_tracker: Dict[tuple, list] = {}
captcha_pending: Dict[int, dict] = {}
daily_claimed: Dict[tuple, str] = {}
duels: Dict[int, dict] = {}

active_giveaway: Optional[dict] = None
giveaway_task: Optional[asyncio.Task] = None

BAD_WORDS = ["блять", "сука", "хуй", "пизда", "ебать", "ебал", "нахуй", "долбоеб", "мудак", "говно"]
LINK_PATTERNS = ["t.me/", "http://", "https://", "www.", ".com", ".ru", ".net", ".org"]

BEAR_PHOTO = "https://images.unsplash.com/photo-1589656966895-2f33e7653819?w=800"

# ------------------- HEALTH CHECK ДЛЯ RENDER -------------------
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/webapp":
            try:
                with open("index.html", "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except Exception:
                self.send_response(404)
                self.end_headers()
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def do_POST(self):
        if self.path == "/api/webapp":
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length).decode()
                data = json.loads(body)
                action = data.get("action")
                chat_id = data.get("chat_id")
                message = "OK"
                if action == "lock":
                    asyncio.run_coroutine_threadsafe(bot.set_chat_permissions(chat_id, ChatPermissions(can_send_messages=False)), asyncio.get_event_loop())
                    message = "Чат закрыт"
                elif action == "unlock":
                    asyncio.run_coroutine_threadsafe(bot.set_chat_permissions(chat_id, ChatPermissions(can_send_messages=True, can_send_media_messages=True, can_send_other_messages=True, can_add_web_page_previews=True)), asyncio.get_event_loop())
                    message = "Чат открыт"
                resp = json.dumps({"message": message}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(resp)
            except Exception as e:
                self.send_response(500)
                self.end_headers()
                self.wfile.write(json.dumps({"message": str(e)}).encode())
            return
        self.send_response(404)
        self.end_headers()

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

async def check_staff(message: Message) -> bool:
    if is_owner(message.from_user.id):
        return True
    return await is_admin(message.chat.id, message.from_user.id)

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

def frame(title: str, body: str) -> str:
    return (
        f"╔══════════════════════╗\n"
        f"║  {title}  ║\n"
        f"╚══════════════════════╝\n\n"
        f"{body}"
    )
# ------------------- /start -------------------
@dp.message(Command("start"))
async def cmd_start(message: Message):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Все команды", callback_data="help_menu"),
         InlineKeyboardButton(text="Админ-панель", callback_data="panel_menu")],
        [InlineKeyboardButton(text="Игры", callback_data="games_menu"),
         InlineKeyboardButton(text="Развлечения", callback_data="fun_menu")],
    ])
    await message.answer(
        frame("Шмыг — менеджер чата",
              f"Здравствуйте, <b>{message.from_user.first_name}</b>.\n\n"
              "Я — смотритель этого чата, его тихий распорядитель и ночной сторож. "
              f"Меня создал {OWNER_USERNAME} — человек, чьи замыслы я исполняю.\n\n"
              "━━━━━━━━━━━━━━━━━━━━\n"
              "<b>Что я умею:</b>\n"
              "• Модерация чата\n"
              "• Ивенты и конкурсы\n"
              "• Картинки, музыка, ИИ\n"
              "• Мини-игры\n"
              "• OSINT-поиск\n"
              "• Мишки за активность\n"
              "• Озвучка текста\n"
              "• Реакции на сообщения\n"
              "━━━━━━━━━━━━━━━━━━━━\n\n"
              "Выберите раздел ниже"),
        reply_markup=kb
    )

# ------------------- /help -------------------
@dp.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer(
        frame("Все команды бота",
              "<b>Владелец:</b> /giveadm\n\n"
              "<b>Модерация:</b> /mute, /unmute, /warn, /warns, /unwarn, /ban, /unban, /kick\n"
              "/muteall, /unmuteall, /clear, /pin, /lock, /unlock\n\n"
              "<b>Настройки:</b> /setwelcome, /setrules, /rules, /antimat, /antilink, /antispam, /react, /admins, /stats, /panel\n\n"
              "<b>Ивент:</b> /giveaway &lt;приз&gt;, /stopgiveaway\n\n"
              "<b>Режимы:</b> /mimic on/off, /chatty on/off\n\n"
              "<b>Развлечения:</b> /img, /say, /song, /ai, /typing, /dice, /coin, /joke, /anekdot\n"
              "/quote, /advice, /calc, /time, /tr, /meme, /randomsong, /roulette\n\n"
              "<b>OSINT:</b> /osint &lt;запрос&gt;\n"
              "<b>Троллинг:</b> /troll, /addtroll, /trolls, /deltroll\n"
              "<b>Утилиты:</b> /reverse, /upper, /lower, /mock, /len, /count, /b64, /unb64, /sha256, /md5, /uuid, /password, /qr, /ascii, /define, /wiki\n\n"
              "<b>Игры:</b> /rand, /choose, /8ball, /roll, /flip, /rps, /game, /trivia, /duel\n"
              "<b>Животные:</b> /cat, /dog, /fox, /duck, /panda, /koala, /shiba, /waifu, /anime\n"
              "<b>Мишки:</b> /bears, /daily\n"
              "<b>Профиль:</b> /profile\n"
              "<b>Шмыг:</b> /шмыг\n\n"
              "<b>Полезное:</b> /weather, /short, /rate, /id, /ping, /all, /top, /remind, /poll, /save, /list, /horoscope")
    )

# ------------------- CALLBACK-КНОПКИ -------------------
@dp.callback_query(F.data == "help_menu")
async def cb_help_menu(callback: CallbackQuery):
    await cmd_help(callback.message)
    await callback.answer()

@dp.callback_query(F.data == "panel_menu")
async def cb_panel_menu(callback: CallbackQuery):
    if not is_owner(callback.from_user.id) and not await is_admin(callback.message.chat.id, callback.from_user.id):
        await callback.answer("Только для админов.", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Сводка", callback_data="panel_stats"),
         InlineKeyboardButton(text="Состав", callback_data="panel_admins")],
        [InlineKeyboardButton(text="Устав", callback_data="panel_rules"),
         InlineKeyboardButton(text="Код чата", callback_data="panel_chatid")],
        [InlineKeyboardButton(text="Запуск конкурса", callback_data="panel_giveaway"),
         InlineKeyboardButton(text="Остановить конкурс", callback_data="panel_stopgiveaway")],
        [InlineKeyboardButton(text="Смыть 10", callback_data="panel_clear10"),
         InlineKeyboardButton(text="Смыть 50", callback_data="panel_clear50")],
        [InlineKeyboardButton(text="Запереть", callback_data="panel_lock"),
         InlineKeyboardButton(text="Отпереть", callback_data="panel_unlock")],
        [InlineKeyboardButton(text="Фильтр ВКЛ", callback_data="panel_antimat_on"),
         InlineKeyboardButton(text="Фильтр ВЫКЛ", callback_data="panel_antimat_off")],
        [InlineKeyboardButton(text="Подарок (подсказка)", callback_data="panel_nft"),
         InlineKeyboardButton(text="Свернуть", callback_data="panel_close")],
    ])
    await callback.message.answer(frame("Панель управления", "Выберите действие:"), reply_markup=kb)
    await callback.answer()

@dp.callback_query(F.data == "games_menu")
async def cb_games_menu(callback: CallbackQuery):
    await callback.message.answer(frame("Игры",
        "• /dice — кубик\n"
        "• /coin — монетка\n"
        "• /8ball &lt;вопрос&gt; — шар\n"
        "• /roll 2d6 — кубики\n"
        "• /flip — монетка\n"
        "• /rps камень — КНБ\n"
        "• /rand 1 100 — число\n"
        "• /choose a, b, c — выбор\n"
        "• /game — угадай число\n"
        "• /trivia — викторина\n"
        "• /duel — дуэль"))
    await callback.answer()

@dp.callback_query(F.data == "fun_menu")
async def cb_fun_menu(callback: CallbackQuery):
    await callback.message.answer(frame("Развлечения",
        "• /img &lt;запрос&gt; — картинка\n"
        "• /say &lt;текст&gt; — озвучка\n"
        "• /song &lt;название&gt; — песня\n"
        "• /ai &lt;вопрос&gt; — ИИ\n"
        "• /meme — мем\n"
        "• /joke — шутка\n"
        "• /anekdot — анекдот\n"
        "• /quote — цитата\n"
        "• /advice — совет\n"
        "• /randomsong — случайная песня\n"
        "• /roulette — рулетка\n"
        "• /шмыг — обезьяна"))
    await callback.answer()

# ------------------- GIVEADM -------------------
@dp.message(Command("giveadm"))
async def cmd_giveadm(message: Message):
    if not is_owner(message.from_user.id):
        return await message.reply("Только для владельца бота.")
    if not await is_bot_admin(message.chat.id):
        return await message.reply("Бот не админ в этом чате.")
    try:
        await bot.promote_chat_member(
            message.chat.id, message.from_user.id,
            can_manage_chat=True, can_delete_messages=True, can_manage_video_chats=True,
            can_restrict_members=True, can_promote_members=True, can_change_info=True,
            can_invite_users=True, can_post_messages=True, can_edit_messages=True, can_pin_messages=True,
        )
        await message.reply(f"Вам выдана админка, {OWNER_USERNAME}.")
    except Exception as e:
        await message.reply(f"Ошибка: {e}")

# ------------------- ПРИВЕТСТВИЕ / ПРАВИЛА / АНТИ-МАТ / АНТИ-ССЫЛКИ / АНТИ-СПАМ -------------------
@dp.message(Command("setwelcome"))
async def cmd_setwelcome(message: Message, command: CommandObject):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    if not command.args:
        return await message.reply("Использование: /setwelcome Привет, {name}!")
    welcome_texts[message.chat.id] = command.args
    await message.reply("Приветствие установлено.")

@dp.chat_member(ChatMemberUpdatedFilter(IS_NOT_MEMBER >> IS_MEMBER))
async def on_join(event: ChatMemberUpdated):
    tmpl = welcome_texts.get(event.chat.id, "Добро пожаловать, {name}!")
    try:
        await bot.send_message(event.chat.id, tmpl.format(name=event.new_chat_member.user.full_name, chat=event.chat.title or "чат"))
    except Exception as e:
        logger.warning(e)

@dp.message(Command("setrules"))
async def cmd_setrules(message: Message, command: CommandObject):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    if not command.args:
        return await message.reply("Использование: /setrules текст")
    rules_texts[message.chat.id] = command.args
    await message.reply("Правила установлены.")

@dp.message(Command("rules"))
async def cmd_rules(message: Message):
    await message.reply(f"<b>Правила:</b>\n\n{rules_texts.get(message.chat.id, 'Правила не установлены.')}")

@dp.message(Command("antimat"))
async def cmd_antimat(message: Message, command: CommandObject):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    arg = (command.args or "").strip().lower()
    if arg == "on":
        antimat_on[message.chat.id] = True
        await message.reply("Анти-мат включён.")
    elif arg == "off":
        antimat_on[message.chat.id] = False
        await message.reply("Анти-мат выключен.")
    else:
        await message.reply("Использование: /antimat on | off")

@dp.message(Command("antilink"))
async def cmd_antilink(message: Message, command: CommandObject):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    arg = (command.args or "").strip().lower()
    if arg == "on":
        antilink_on[message.chat.id] = True
        await message.reply("Анти-ссылки включены.")
    elif arg == "off":
        antilink_on[message.chat.id] = False
        await message.reply("Анти-ссылки выключены.")
    else:
        await message.reply("Использование: /antilink on | off")

@dp.message(Command("antispam"))
async def cmd_antispam(message: Message, command: CommandObject):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    arg = (command.args or "").strip().lower()
    if arg == "on":
        antispam_on[message.chat.id] = True
        await message.reply("Анти-спам и капча включены.")
    elif arg == "off":
        antispam_on[message.chat.id] = False
        await message.reply("Анти-спам выключен.")
    else:
        await message.reply("Использование: /antispam on | off")

@dp.message(Command("react"))
async def cmd_react(message: Message, command: CommandObject):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    arg = (command.args or "").strip().lower()
    if arg == "on":
        reactions_on[message.chat.id] = True
        await message.reply("Реакции включены (100%).")
    elif arg == "off":
        reactions_on[message.chat.id] = False
        await message.reply("Реакции выключены.")
    else:
        await message.reply("Использование: /react on | off")

# ------------------- МОДЕРАЦИЯ -------------------
@dp.message(Command("mute"))
async def cmd_mute(message: Message, command: CommandObject):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    if not await is_bot_admin(message.chat.id):
        return await message.reply("Сделайте бота админом.")
    uid, uname = get_target(message, command)
    if not uid and uname:
        try:
            uid = (await bot.get_chat(f"@{uname}")).id
        except Exception:
            return await message.reply("Не найден.")
    if not uid:
        return await message.reply("Ответьте на сообщение или укажите @username.")
    minutes = parse_minutes(command.args) or 5
    try:
        await bot.restrict_chat_member(message.chat.id, uid, permissions=ChatPermissions(can_send_messages=False), until_date=datetime.now() + timedelta(minutes=minutes))
        await message.reply(f"Замучен на {minutes} мин.")
    except Exception as e:
        await message.reply(f"Ошибка: {e}")

@dp.message(Command("unmute"))
async def cmd_unmute(message: Message, command: CommandObject):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    uid, uname = get_target(message, command)
    if not uid and uname:
        try:
            uid = (await bot.get_chat(f"@{uname}")).id
        except Exception:
            return await message.reply("Не найден.")
    if not uid:
        return await message.reply("Ответьте на сообщение или укажите @username.")
    await bot.restrict_chat_member(message.chat.id, uid, permissions=ChatPermissions(can_send_messages=True, can_send_media_messages=True, can_send_other_messages=True, can_add_web_page_previews=True))
    await message.reply("Размучен.")

@dp.message(Command("warn"))
async def cmd_warn(message: Message, command: CommandObject):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    uid, uname = get_target(message, command)
    if not uid and uname:
        try:
            uid = (await bot.get_chat(f"@{uname}")).id
        except Exception:
            return await message.reply("Не найден.")
    if not uid:
        return await message.reply("Ответьте на сообщение или укажите @username.")
    cw = warns.setdefault(message.chat.id, {})
    cw[uid] = cw.get(uid, 0) + 1
    n = cw[uid]
    await message.reply(f"Варн {n}/{WARN_LIMIT}.")
    if n >= WARN_LIMIT:
        try:
            await bot.ban_chat_member(message.chat.id, uid)
            await message.reply("Бан за 3 варна.")
            cw[uid] = 0
        except Exception as e:
            await message.reply(f"Ошибка: {e}")

@dp.message(Command("warns"))
async def cmd_warns(message: Message, command: CommandObject):
    uid, uname = get_target(message, command)
    if not uid and uname:
        try:
            uid = (await bot.get_chat(f"@{uname}")).id
        except Exception:
            return await message.reply("Не найден.")
    uid = uid or message.from_user.id
    await message.reply(f"Варнов: {warns.get(message.chat.id, {}).get(uid, 0)}")

@dp.message(Command("unwarn"))
async def cmd_unwarn(message: Message, command: CommandObject):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    uid, uname = get_target(message, command)
    if not uid and uname:
        try:
            uid = (await bot.get_chat(f"@{uname}")).id
        except Exception:
            return await message.reply("Не найден.")
    if not uid:
        return await message.reply("Ответьте или укажите @username.")
    warns.setdefault(message.chat.id, {})[uid] = 0
    await message.reply("Варны сброшены.")

@dp.message(Command("ban"))
async def cmd_ban(message: Message, command: CommandObject):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    if not await is_bot_admin(message.chat.id):
        return await message.reply("Сделайте бота админом с правом банить.")
    uid, uname = get_target(message, command)
    if not uid and uname:
        try:
            uid = (await bot.get_chat(f"@{uname}")).id
        except Exception:
            return await message.reply("Не найден.")
    if not uid:
        return await message.reply("Ответьте или укажите @username.")
    try:
        await bot.ban_chat_member(message.chat.id, uid)
        await message.reply("Забанен.")
    except Exception as e:
        await message.reply(f"Ошибка: {e}")

@dp.message(Command("unban"))
async def cmd_unban(message: Message, command: CommandObject):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    uid, uname = get_target(message, command)
    if not uid and uname:
        try:
            uid = (await bot.get_chat(f"@{uname}")).id
        except Exception:
            return await message.reply("Не найден.")
    if not uid:
        return await message.reply("Укажите @username.")
    try:
        await bot.unban_chat_member(message.chat.id, uid)
        await message.reply("Разбанен.")
    except Exception as e:
        await message.reply(f"Ошибка: {e}")

@dp.message(Command("kick"))
async def cmd_kick(message: Message, command: CommandObject):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    uid, uname = get_target(message, command)
    if not uid and uname:
        try:
            uid = (await bot.get_chat(f"@{uname}")).id
        except Exception:
            return await message.reply("Не найден.")
    if not uid:
        return await message.reply("Ответьте или укажите @username.")
    try:
        await bot.ban_chat_member(message.chat.id, uid)
        await bot.unban_chat_member(message.chat.id, uid)
        await message.reply("Кикнут.")
    except Exception as e:
        await message.reply(f"Ошибка: {e}")

@dp.message(Command("muteall"))
async def cmd_muteall(message: Message):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    await bot.set_chat_permissions(message.chat.id, ChatPermissions(can_send_messages=False))
    await message.reply("Все заглушены.")

@dp.message(Command("unmuteall"))
async def cmd_unmuteall(message: Message):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    await bot.set_chat_permissions(message.chat.id, ChatPermissions(can_send_messages=True, can_send_media_messages=True, can_send_other_messages=True, can_add_web_page_previews=True))
    await message.reply("Все размучены.")

@dp.message(Command("clear"))
async def cmd_clear(message: Message, command: CommandObject):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    n = min(parse_minutes(command.args) or 10, 100)
    deleted = 0
    for i in range(n):
        try:
            await bot.delete_message(message.chat.id, message.message_id - i)
            deleted += 1
        except Exception:
            pass
    await message.reply(f"Удалено {deleted} сообщений.")

@dp.message(Command("pin"))
async def cmd_pin(message: Message):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    if not message.reply_to_message:
        return await message.reply("Ответьте на сообщение.")
    await bot.pin_chat_message(message.chat.id, message.reply_to_message.message_id)
    await message.reply("Закреплено.")

@dp.message(Command("lock"))
async def cmd_lock(message: Message):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    await bot.set_chat_permissions(message.chat.id, ChatPermissions(can_send_messages=False))
    await message.reply("Чат закрыт.")

@dp.message(Command("unlock"))
async def cmd_unlock(message: Message):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    await bot.set_chat_permissions(message.chat.id, ChatPermissions(can_send_messages=True, can_send_media_messages=True, can_send_other_messages=True, can_add_web_page_previews=True))
    await message.reply("Чат открыт.")

@dp.message(Command("admins"))
async def cmd_admins(message: Message):
    admins = await bot.get_chat_administrators(message.chat.id)
    lines = [f"• {a.user.full_name}" for a in admins]
    await message.reply("<b>Админы:</b>\n" + "\n".join(lines))

@dp.message(Command("stats"))
async def cmd_stats(message: Message):
    cnt = message_stats.get(message.chat.id, 0)
    members = await bot.get_chat_member_count(message.chat.id)
    await message.reply(f"Статистика:\nУчастников: {members}\nСообщений: {cnt}")

@dp.message(Command("all"))
async def cmd_all(message: Message, command: CommandObject):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    text = command.args.strip() if command.args else "Внимание!"
    admins = await bot.get_chat_administrators(message.chat.id)
    mentions = " ".join(a.user.mention_html() for a in admins)
    await message.reply(f"{text}\n\n{mentions}")

# ------------------- РЕЖИМЫ ПОВТОРА И БОЛТОВНИ -------------------
@dp.message(Command("mimic"))
async def cmd_mimic(message: Message, command: CommandObject):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    arg = (command.args or "").strip().lower()
    if arg == "on":
        mimic_on[message.chat.id] = True
        await message.reply("Режим повтора включён.")
    elif arg == "off":
        mimic_on[message.chat.id] = False
        await message.reply("Режим повтора выключен.")
    else:
        await message.reply("Использование: /mimic on | off")

@dp.message(Command("chatty"))
async def cmd_chatty(message: Message, command: CommandObject):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    arg = (command.args or "").strip().lower()
    if arg == "on":
        chatty_on[message.chat.id] = True
        await message.reply("Режим болтовни включён.")
    elif arg == "off":
        chatty_on[message.chat.id] = False
        await message.reply("Режим болтовни выключен.")
    else:
        await message.reply("Использование: /chatty on | off")
# ------------------- НОВЫЕ ФУНКЦИИ -------------------
@dp.message(Command("top"))
async def cmd_top(message: Message):
    top_users = sorted(user_scores.items(), key=lambda x: x[1], reverse=True)[:10]
    if not top_users:
        return await message.reply("Пока нет данных.")
    lines = [f"{i}. <a href='tg://user?id={uid}'>{uid}</a> — {score}" for i, (uid, score) in enumerate(top_users, 1)]
    await message.reply("<b>Топ активности:</b>\n" + "\n".join(lines))

@dp.message(Command("remind"))
async def cmd_remind(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /remind 10 текст")
    parts = command.args.strip().split(maxsplit=1)
    if len(parts) < 2 or not parts[0].isdigit():
        return await message.reply("Использование: /remind 10 текст")
    minutes = int(parts[0])
    text = parts[1]
    await message.reply(f"Напомню через {minutes} мин.")
    async def remind_task():
        await asyncio.sleep(minutes * 60)
        await message.reply(f"{message.from_user.mention_html()}, напоминание: {text}")
    asyncio.create_task(remind_task())

@dp.message(Command("poll"))
async def cmd_poll(message: Message, command: CommandObject):
    if not command.args or "|" not in command.args:
        return await message.reply("Использование: /poll Вопрос | Вариант1 | Вариант2")
    parts = [x.strip() for x in command.args.split("|") if x.strip()]
    if len(parts) < 3:
        return await message.reply("Нужно минимум 2 варианта.")
    await bot.send_poll(message.chat.id, question=parts[0], options=parts[1:], is_anonymous=False)

@dp.message(Command("save"))
async def cmd_save(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /save текст")
    saved_notes.setdefault(message.from_user.id, []).append(command.args.strip())
    await message.reply("Заметка сохранена.")

@dp.message(Command("list"))
async def cmd_list(message: Message):
    notes = saved_notes.get(message.from_user.id, [])
    if not notes:
        return await message.reply("Заметок нет.")
    lines = [f"{i}. {n}" for i, n in enumerate(notes, 1)]
    await message.reply("<b>Ваши заметки:</b>\n" + "\n".join(lines))

@dp.message(Command("game"))
async def cmd_game(message: Message):
    num = random.randint(1, 100)
    _games[message.from_user.id] = {"num": num, "tries": 0}
    await message.reply(frame("Угадай число", "Я загадал число от 1 до 100.\nНапиши догадку в чат!"))

@dp.message(Command("trivia"))
async def cmd_trivia(message: Message):
    questions = [
        ("Столица России?", "москва"),
        ("Сколько дней в году?", "365"),
        ("Цвет неба?", "голубой"),
        ("2+2*2?", "6"),
        ("Самая большая планета?", "юпитер"),
    ]
    q, a = random.choice(questions)
    _games[message.from_user.id] = {"trivia": a}
    await message.reply(frame("Викторина", q))

@dp.message(Command("horoscope"))
async def cmd_horoscope(message: Message, command: CommandObject):
    signs = ["Овен", "Телец", "Близнецы", "Рак", "Лев", "Дева", "Весы", "Скорпион", "Стрелец", "Козерог", "Водолей", "Рыбы"]
    sign = command.args.strip() if command.args else random.choice(signs)
    preds = [
        "Звёзды говорят: сегодня хороший день для новых начинаний.",
        "Будьте осторожны с деньгами.",
        "Сегодня вас ждёт приятная неожиданность.",
        "Не откладывайте важные дела на потом.",
        "Хороший день для общения.",
    ]
    await message.reply(f"<b>Гороскоп для {sign}</b>\n\n{random.choice(preds)}")

@dp.message(Command("bears"))
async def cmd_bears(message: Message):
    top = sorted(bears.items(), key=lambda x: x[1], reverse=True)[:10]
    if not top:
        return await message.reply("Мишек пока нет.")
    lines = [f"{i}. <a href='tg://user?id={uid}'>{uid}</a> — {c}" for i, (uid, c) in enumerate(top, 1)]
    await message.reply("<b>Топ по мишкам:</b>\n" + "\n".join(lines))

@dp.message(Command("daily"))
async def cmd_daily(message: Message):
    key = (message.chat.id, message.from_user.id)
    today = date.today().isoformat()
    if daily_claimed.get(key) == today:
        return await message.reply("Сегодня уже получал.")
    daily_claimed[key] = today
    bears[message.from_user.id] = bears.get(message.from_user.id, 0) + 1
    await message.reply(
        f"{message.from_user.mention_html()} получает ежедневный подарок — Мишку!\n"
        f"Всего мишек: <b>{bears[message.from_user.id]}</b>"
    )

@dp.message(Command("profile"))
async def cmd_profile(message: Message, command: CommandObject):
    uid = message.from_user.id
    if command.args and command.args.startswith("@"):
        uname = command.args[1:]
        try:
            chat = await bot.get_chat(f"@{uname}")
            uid = chat.id
        except Exception:
            return await message.reply("Не найден.")
    elif message.reply_to_message:
        uid = message.reply_to_message.from_user.id
    msgs = user_scores.get(uid, 0)
    bear = bears.get(uid, 0)
    warns_cnt = warns.get(message.chat.id, {}).get(uid, 0)
    await message.reply(
        f"<b>Профиль</b>\n"
        f"ID: <code>{uid}</code>\n"
        f"Сообщений: <b>{msgs}</b>\n"
        f"Мишек: <b>{bear}</b>\n"
        f"Варнов: <b>{warns_cnt}</b>"
    )

@dp.message(Command("duel"))
async def cmd_duel(message: Message, command: CommandObject):
    if not message.reply_to_message:
        return await message.reply("Ответьте на сообщение соперника.")
    a = message.from_user
    b = message.reply_to_message.from_user
    if a.id == b.id:
        return await message.reply("Нельзя сражаться с собой.")
    duels[message.chat.id] = {"a": a.id, "b": b.id, "a_score": 0, "b_score": 0, "end": time.time() + 300}
    await message.reply(
        f"Дуэль началась!\n"
        f"{a.mention_html()} vs {b.mention_html()}\n"
        f"У кого больше сообщений за 5 минут — тот победил."
    )
    async def finish():
        await asyncio.sleep(300)
        d = duels.pop(message.chat.id, None)
        if not d:
            return
        if d["a_score"] > d["b_score"]:
            winner = a
        elif d["b_score"] > d["a_score"]:
            winner = b
        else:
            winner = None
        if winner:
            await bot.send_message(message.chat.id, f"Победитель дуэли: {winner.mention_html()}!")
        else:
            await bot.send_message(message.chat.id, "Дуэль окончена вничью.")
    asyncio.create_task(finish())

# ------------------- АДМИН-ПАНЕЛЬ -------------------
@dp.message(Command("panel", "админка"))
async def cmd_panel(message: Message):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Сводка", callback_data="panel_stats"),
         InlineKeyboardButton(text="Состав", callback_data="panel_admins")],
        [InlineKeyboardButton(text="Устав", callback_data="panel_rules"),
         InlineKeyboardButton(text="Код чата", callback_data="panel_chatid")],
        [InlineKeyboardButton(text="Запуск конкурса", callback_data="panel_giveaway"),
         InlineKeyboardButton(text="Остановить конкурс", callback_data="panel_stopgiveaway")],
        [InlineKeyboardButton(text="Смыть 10", callback_data="panel_clear10"),
         InlineKeyboardButton(text="Смыть 50", callback_data="panel_clear50")],
        [InlineKeyboardButton(text="Запереть", callback_data="panel_lock"),
         InlineKeyboardButton(text="Отпереть", callback_data="panel_unlock")],
        [InlineKeyboardButton(text="Фильтр ВКЛ", callback_data="panel_antimat_on"),
         InlineKeyboardButton(text="Фильтр ВЫКЛ", callback_data="panel_antimat_off")],
        [InlineKeyboardButton(text="Подарок (подсказка)", callback_data="panel_nft"),
         InlineKeyboardButton(text="Свернуть", callback_data="panel_close")],
    ])
    await message.answer(frame("Панель управления", "Выберите действие:"), reply_markup=kb)

@dp.callback_query(F.data.startswith("panel_"))
async def panel_callback(callback: CallbackQuery):
    global active_giveaway, giveaway_task
    data = callback.data
    chat_id = callback.message.chat.id
    user_id = callback.from_user.id
    if not is_owner(user_id) and not await is_admin(chat_id, user_id):
        return await callback.answer("Только для админов.", show_alert=True)
    if data == "panel_stats":
        cnt = message_stats.get(chat_id, 0)
        members = await bot.get_chat_member_count(chat_id)
        await callback.message.answer(
            frame("Сводка",
                  f"Участников: {members}\n"
                  f"Сообщений: {cnt}\n"
                  f"Конкурс: {'идёт' if active_giveaway else 'нет'}\n"
                  f"Фильтр: {'вкл' if antimat_on.get(chat_id) else 'выкл'}")
        )
    elif data == "panel_admins":
        admins = await bot.get_chat_administrators(chat_id)
        lines = [f"• {a.user.full_name} (@{a.user.username or '—'})" for a in admins]
        await callback.message.answer(frame("Состав", "\n".join(lines)))
    elif data == "panel_rules":
        await callback.message.answer(frame("Устав", rules_texts.get(chat_id, "Не установлен.")))
    elif data == "panel_chatid":
        await callback.message.answer(f"Код чата: <code>{chat_id}</code>")
    elif data == "panel_giveaway":
        await callback.message.answer("Запуск: <code>/giveaway Приз</code>")
    elif data == "panel_stopgiveaway":
        if active_giveaway:
            if giveaway_task:
                giveaway_task.cancel()
            active_giveaway = None
            await callback.message.answer("Конкурс остановлен.")
        else:
            await callback.message.answer("Нет активного конкурса.")
    elif data in ("panel_clear10", "panel_clear50"):
        n = 10 if data == "panel_clear10" else 50
        deleted = 0
        for i in range(n):
            try:
                await bot.delete_message(chat_id, callback.message.message_id - i)
                deleted += 1
            except Exception:
                pass
        await callback.message.answer(f"Смыто {deleted} сообщений.")
    elif data == "panel_lock":
        await bot.set_chat_permissions(chat_id, ChatPermissions(can_send_messages=False))
        await callback.message.answer("Чат заперт.")
    elif data == "panel_unlock":
        await bot.set_chat_permissions(chat_id, ChatPermissions(can_send_messages=True, can_send_media_messages=True, can_send_other_messages=True, can_add_web_page_previews=True))
        await callback.message.answer("Чат отперт.")
    elif data == "panel_antimat_on":
        antimat_on[chat_id] = True
        await callback.message.answer("Фильтр включён.")
    elif data == "panel_antimat_off":
        antimat_on[chat_id] = False
        await callback.message.answer("Фильтр выключен.")
    elif data == "panel_nft":
        await callback.message.answer("Бот не может передавать NFT через API. Отправьте вручную через профиль получателя.")
    elif data == "panel_close":
        await callback.message.delete()
    await callback.answer()

# ------------------- MINI APP: КНОПКА ОТКРЫТИЯ -------------------
@dp.message(Command("webapp", "panelapp"))
async def cmd_webapp(message: Message):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    host = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "my-bot-zxsuser-3.onrender.com")
    url = f"https://{host}/webapp"
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Открыть панель", web_app={"url": url})
    ]])
    await message.reply("Панель управления чатом:", reply_markup=kb)

# ------------------- ИВЕНТ «ПЕРЕБИВАНИЕ» -------------------
async def giveaway_timer(chat_id: int, giveaway: dict):
    global active_giveaway
    try:
        msg = None
        for remaining in range(GIVEAWAY_DURATION, 0, -1):
            if not active_giveaway or active_giveaway["id"] != giveaway["id"]:
                return
            user = giveaway["last_user"]
            scores = giveaway.get("scores", {})
            leader = user.mention_html() if user else "—"
            stars = scores.get(user.id, 0) if user else 0
            mins, secs = divmod(remaining, 60)
            text = (
                f"╔══════════════════════╗\n"
                f"║  Конкурс «Перебивание»  ║\n"
                f"╚══════════════════════╝\n\n"
                f"1 сообщение = 1 звезда\n"
                f"До конца: <b>{mins}:{secs:02d}</b>\n"
                f"Лидер: {leader} (<b>{stars}</b>)\n"
                f"Приз: <b>{giveaway['prize']}</b>"
            )
            if msg is None:
                msg = await bot.send_message(chat_id, text)
            else:
                try:
                    await msg.edit_text(text)
                except Exception:
                    pass
            if remaining == 10:
                try:
                    await bot.send_message(
                        chat_id,
                        "Осталось 10 секунд!\n"
                        f"Лидер: {leader} — тот, кого не перебили!"
                    )
                except Exception:
                    pass
            await asyncio.sleep(1)

        if active_giveaway and active_giveaway["id"] == giveaway["id"]:
            user = giveaway["last_user"]
            scores = giveaway.get("scores", {})
            active_giveaway = None
            if user is None:
                if msg:
                    await msg.edit_text("Конкурс завершён, никто не участвовал.")
                else:
                    await bot.send_message(chat_id, "Конкурс завершён, никто не участвовал.")
                return

            kb = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="Написать победителю", url=f"tg://user?id={user.id}")
            ]])

            if msg:
                try:
                    await msg.edit_text(
                        f"╔══════════════════════╗\n"
                        f"║  ИВЕНТ ЗАВЕРШЁН!  ║\n"
                        f"╚══════════════════════╝\n\n"
                        f"До конца: <b>0:00</b>\n"
                        f"Победитель: {user.mention_html()}\n"
                        f"Сообщений: <b>{scores.get(user.id, 0)}</b>\n"
                        f"Приз: <b>{giveaway['prize']}</b>"
                    )
                except Exception:
                    pass

            await bot.send_message(
                chat_id,
                f"╔══════════════════════╗\n"
                f"║  ИВЕНТ ЗАВЕРШЁН!  ║\n"
                f"╚══════════════════════╝\n\n"
                f"Победитель: {user.mention_html()} — его не перебили!\n"
                f"Сообщений: <b>{scores.get(user.id, 0)}</b>\n"
                f"Приз: <b>{giveaway['prize']}</b>\n\n"
                f"Админ, отправьте приз победителю вручную!",
                reply_markup=kb
            )
            for admin_id in ADMIN_IDS:
                try:
                    await bot.send_message(
                        admin_id,
                        f"Ивент завершён\n"
                        f"Чат: <b>{giveaway['chat_title']}</b>\n"
                        f"Победитель: {user.mention_html()}\n"
                        f"Сообщений: <b>{scores.get(user.id, 0)}</b>\n"
                        f"Приз: <b>{giveaway['prize']}</b>",
                        reply_markup=kb
                    )
                except Exception as e:
                    logger.warning(f"Не удалось уведомить админа: {e}")
    except asyncio.CancelledError:
        pass
    except Exception as e:
        logger.error(f"Таймер ошибка: {e}")


@dp.message(Command("giveaway"))
async def cmd_giveaway(message: Message, command: CommandObject):
    global active_giveaway, giveaway_task
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    if active_giveaway:
        return await message.reply("Конкурс уже идёт.")
    prize = command.args.strip() if command.args else None
    if not prize and message.reply_to_message:
        prize = message.reply_to_message.text or "Подарок"
    if not prize:
        return await message.reply("Использование: /giveaway &lt;приз&gt;")
    active_giveaway = {
        "id": time.time_ns(),
        "chat_id": message.chat.id,
        "chat_title": message.chat.title or "чат",
        "prize": prize,
        "last_user": None,
        "scores": {},
        "initiator": message.from_user.id,
    }
    giveaway_task = asyncio.create_task(giveaway_timer(message.chat.id, active_giveaway))


@dp.message(Command("stopgiveaway"))
async def cmd_stopgiveaway(message: Message):
    global active_giveaway, giveaway_task
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    if not active_giveaway:
        return await message.reply("Нет активного конкурса.")
    if giveaway_task:
        giveaway_task.cancel()
    active_giveaway = None
    await message.reply("Конкурс остановлен.")
# ------------------- РАЗВЛЕЧЕНИЯ -------------------
@dp.message(Command("img"))
async def cmd_img(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /img описание")
    prompt = command.args.strip()
    await message.reply("Генерирую...")
    url = f"https://image.pollinations.ai/prompt/{quote(prompt)}?width=1024&height=1024&nologo=true"
    data = None
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=90)) as resp:
                if resp.status == 200:
                    data = await resp.read()
    except Exception:
        pass
    if not data:
        return await message.reply("Не удалось.")
    await message.reply_photo(BufferedInputFile(data, filename="image.jpg"), caption=f"{prompt}")

@dp.message(Command("say"))
async def cmd_say(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /say текст")
    text = command.args.strip()
    chunks = [text[i:i+200] for i in range(0, len(text), 200)] if len(text) > 200 else [text]
    for chunk in chunks:
        url = f"https://translate.google.com/translate_tts?ie=UTF-8&q={quote(chunk)}&tl=ru&client=tw-ob"
        data = None
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
                    if resp.status == 200:
                        data = await resp.read()
        except Exception as e:
            logger.warning(f"TTS error: {e}")
        if data:
            await message.reply_voice(BufferedInputFile(data, filename="voice.mp3"))
        else:
            await message.reply("Не удалось озвучить.")

@dp.message(Command("song"))
async def cmd_song(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /song название")
    query = command.args.strip()
    await message.reply("Ищу...")
    data = await http_get_json(f"https://itunes.apple.com/search?term={quote(query)}&media=music&limit=3")
    results = (data or {}).get("results", [])
    if not results:
        return await message.reply("Ничего не найдено.")
    lines = [f"{i}. <b>{r.get('trackName','?')}</b> — {r.get('artistName','?')}\n{r.get('trackViewUrl','')}" for i, r in enumerate(results, 1)]
    await message.reply("Найдено:\n\n" + "\n\n".join(lines), disable_web_page_preview=True)

@dp.message(Command("ai"))
async def cmd_ai(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /ai вопрос")
    await message.reply("Думаю...")
    text = await http_get_text(f"https://text.pollinations.ai/{quote(command.args.strip())}", 90)
    if not text:
        return await message.reply("Ошибка API.")
    await message.reply(f"{text[:4000]}")

@dp.message(Command("typing"))
async def cmd_typing(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /typing [chat_id] текст")
    parts = command.args.strip().split(maxsplit=1)
    target_chat = message.chat.id
    text = command.args.strip()
    if len(parts) == 2 and parts[0].lstrip("-").isdigit():
        target_chat = int(parts[0])
        text = parts[1]
    words = text.split()
    await message.reply(f"Отправляю {len(words)} слов в чат {target_chat}...")
    for word in words:
        try:
            await bot.send_message(target_chat, word)
        except Exception as e:
            await message.reply(f"Ошибка: {e}")
            break
        await asyncio.sleep(0.5)

@dp.message(Command("dice"))
async def cmd_dice(message: Message):
    await message.answer_dice(emoji="🎲")

@dp.message(Command("coin"))
async def cmd_coin(message: Message):
    await message.reply(random.choice(["Орёл", "Решка"]))

@dp.message(Command("joke"))
async def cmd_joke(message: Message):
    jokes = [
        "Почему программисты путают Хэллоуин и Рождество? Потому что Oct 31 == Dec 25.",
        "Есть 10 типов людей: те, кто понимает двоичную систему, и те, кто нет.",
        "Программист — это человек, который решает проблему, о которой вы даже не знали, что она у вас есть.",
        "Чтобы понять рекурсию, нужно сначала понять рекурсию.",
        "99 маленьких багов в коде, исправишь один — и осталось 127.",
    ]
    await message.reply(random.choice(jokes))

@dp.message(Command("anekdot"))
async def cmd_anekdot(message: Message):
    data = await http_get_json("https://official-joke-api.appspot.com/random_joke")
    if not data:
        return await message.reply("Ошибка API.")
    await message.reply(f"{data.get('setup')}\n\n{data.get('punchline')}")

@dp.message(Command("quote"))
async def cmd_quote(message: Message):
    data = await http_get_json("https://api.quotable.io/random")
    if not data:
        return await message.reply("Ошибка API.")
    await message.reply(f"«{data.get('content')}»\n— {data.get('author')}")

@dp.message(Command("advice"))
async def cmd_advice(message: Message):
    data = await http_get_json("https://api.adviceslip.com/advice")
    if not data:
        return await message.reply("Ошибка API.")
    await message.reply(f"{data['slip']['advice']}")

@dp.message(Command("calc"))
async def cmd_calc(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /calc 2+2")
    expr = command.args.strip()
    allowed = set("0123456789+-*/(). ")
    if not set(expr) <= allowed:
        return await message.reply("Только цифры и + - * / ( ) .")
    try:
        result = eval(expr, {"__builtins__": {}})
        await message.reply(f"{expr} = <b>{result}</b>")
    except Exception:
        await message.reply("Не удалось вычислить.")

@dp.message(Command("time"))
async def cmd_time(message: Message):
    await message.reply(f"{datetime.now().strftime('%d.%m.%Y %H:%M:%S')}")

@dp.message(Command("tr"))
async def cmd_tr(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /tr Привет")
    data = await http_get_json(f"https://api.mymemory.translated.net/get?q={quote(command.args.strip())}&langpair=ru|en")
    if not data:
        return await message.reply("Ошибка API.")
    await message.reply(f"{data['responseData']['translatedText']}")

@dp.message(Command("meme"))
async def cmd_meme(message: Message):
    data = await http_get_json("https://meme-api.com/gimme")
    if not data:
        return await message.reply("Ошибка API.")
    await message.reply_photo(data["url"], caption=data.get("title", ""))

@dp.message(Command("randomsong"))
async def cmd_randomsong(message: Message):
    genres = ["pop", "rock", "rap", "jazz", "electronic"]
    q = random.choice(genres)
    data = await http_get_json(f"https://itunes.apple.com/search?term={q}&media=music&limit=1")
    if not data or not data.get("results"):
        return await message.reply("Ошибка API.")
    r = data["results"][0]
    await message.reply(f"<b>{r['trackName']}</b> — {r['artistName']}\n{r['trackViewUrl']}")

@dp.message(Command("roulette"))
async def cmd_roulette(message: Message):
    chance = random.randint(1, 6)
    if chance == 1:
        await message.reply("Бах! Ты проиграл. (шутка)")
    else:
        await message.reply(f"Щелчок... Ты выжил. (шанс {chance}/6)")

@dp.message(Command("id"))
async def cmd_id(message: Message):
    await message.reply(f"Ваш ID: <code>{message.from_user.id}</code>\nID чата: <code>{message.chat.id}</code>")

@dp.message(Command("ping"))
async def cmd_ping(message: Message):
    start = time.time()
    m = await message.reply("Понг!")
    elapsed = (time.time() - start) * 1000
    await m.edit_text(f"Понг! Задержка: {elapsed:.0f} мс")

@dp.message(Command("weather"))
async def cmd_weather(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /weather Москва")
    await message.reply("Узнаю...")
    text = await http_get_text(f"https://wttr.in/{quote(command.args.strip())}?format=3")
    if not text:
        return await message.reply("Ошибка API.")
    await message.reply(f"{text}")

@dp.message(Command("short"))
async def cmd_short(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /short https://example.com")
    text = await http_get_text(f"https://is.gd/create.php?format=simple&url={quote(command.args.strip())}")
    if not text:
        return await message.reply("Ошибка API.")
    await message.reply(f"{text}")

@dp.message(Command("rate"))
async def cmd_rate(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /rate USD")
    cur = command.args.strip().upper()
    data = await http_get_json(f"https://api.exchangerate-api.com/v4/latest/{cur}")
    if not data:
        return await message.reply("Валюта не найдена.")
    rates = data.get("rates", {})
    lines = [f"1 {cur} ="]
    for c in ["USD", "EUR", "RUB", "BYN", "KZT", "UAH"]:
        if c in rates:
            lines.append(f"{rates[c]:.4f} {c}")
    await message.reply("\n".join(lines))

# ------------------- OSINT -------------------
@dp.message(Command("osint"))
async def cmd_osint(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /osint запрос")
    query = command.args.strip()
    await message.reply("Ищу по открытым источникам...")
    data = await http_get_json(
        f"https://ru.wikipedia.org/w/api.php?action=query&list=search&srsearch={quote(query)}&format=json&utf8=1&srlimit=3"
    )
    if data and data.get("query", {}).get("search"):
        results = data["query"]["search"]
        lines = []
        for i, r in enumerate(results, 1):
            title = r["title"]
            snippet = r["snippet"].replace('<span class="searchmatch">', "").replace("</span>", "")
            lines.append(f"{i}. <b>{title}</b>\n{snippet}")
        await message.reply("OSINT (Wikipedia):\n\n" + "\n\n".join(lines), disable_web_page_preview=True)
        return
    dd = await http_get_json(f"https://api.duckduckgo.com/?q={quote(query)}&format=json&no_html=1")
    abstract = (dd or {}).get("AbstractText") or (dd or {}).get("Abstract")
    if abstract:
        await message.reply(f"OSINT:\n\n{abstract[:4000]}", disable_web_page_preview=True)
    else:
        await message.reply("Ничего не найдено.")

# ------------------- ТРОЛЛИНГ -------------------
@dp.message(Command("addtroll"))
async def cmd_addtroll(message: Message, command: CommandObject):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    if not command.args:
        return await message.reply("Использование: /addtroll {name}, ты снова в эфире!")
    troll_templates.setdefault(message.chat.id, []).append(command.args.strip())
    await message.reply(f"Шаблон добавлен (всего: {len(troll_templates[message.chat.id])}).")

@dp.message(Command("trolls"))
async def cmd_trolls(message: Message):
    items = troll_templates.get(message.chat.id, [])
    if not items:
        return await message.reply("Шаблонов троллинга нет.")
    lines = [f"{i}. {t}" for i, t in enumerate(items, 1)]
    await message.reply("<b>Шаблоны троллинга:</b>\n\n" + "\n".join(lines))

@dp.message(Command("deltroll"))
async def cmd_deltroll(message: Message, command: CommandObject):
    if not await check_staff(message):
        return await message.reply("Только для админов.")
    if not command.args or not command.args.strip().isdigit():
        return await message.reply("Использование: /deltroll 1")
    idx = int(command.args.strip()) - 1
    items = troll_templates.get(message.chat.id, [])
    if idx < 0 or idx >= len(items):
        return await message.reply("Такого номера нет.")
    removed = items.pop(idx)
    await message.reply(f"Удалён шаблон: {removed}")

@dp.message(Command("troll"))
async def cmd_troll(message: Message, command: CommandObject):
    target_name = "собеседник"
    if message.reply_to_message and message.reply_to_message.from_user:
        target_name = message.reply_to_message.from_user.first_name or "собеседник"
    if command.args and command.args.strip().isdigit():
        idx = int(command.args.strip()) - 1
        items = troll_templates.get(message.chat.id, [])
        if 0 <= idx < len(items):
            await message.reply(items[idx].format(name=target_name))
            return
        return await message.reply("Шаблон с таким номером не найден.")
    if command.args and not command.args.strip().isdigit():
        target_name = command.args.strip().split()[0]
    items = troll_templates.get(message.chat.id, [])
    if items:
        await message.reply(random.choice(items).format(name=target_name))
    else:
        builtin = [
            f"О, {target_name}, ты снова в эфире.",
            f"{target_name}, у тебя сегодня лицо человека, который проспал будильник.",
            f"{target_name}, твоя мысль глубока. Как лужа после дождя.",
            f"Аплодирую стоя, {target_name}. Ты доказал теорему о бесконечности тупости.",
        ]
        await message.reply(random.choice(builtin))

# ------------------- УТИЛИТЫ -------------------
@dp.message(Command("reverse"))
async def cmd_reverse(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /reverse текст")
    await message.reply(command.args.strip()[::-1])

@dp.message(Command("upper"))
async def cmd_upper(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /upper текст")
    await message.reply(command.args.strip().upper())

@dp.message(Command("lower"))
async def cmd_lower(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /lower текст")
    await message.reply(command.args.strip().lower())

@dp.message(Command("mock"))
async def cmd_mock(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /mock текст")
    text = command.args.strip()
    await message.reply("".join(c.upper() if i % 2 else c.lower() for i, c in enumerate(text)))

@dp.message(Command("len"))
async def cmd_len(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /len текст")
    await message.reply(f"Длина: <b>{len(command.args.strip())}</b>")

@dp.message(Command("count"))
async def cmd_count(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /count текст")
    await message.reply(f"Слов: <b>{len(command.args.strip().split())}</b>")

@dp.message(Command("b64"))
async def cmd_b64(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /b64 текст")
    await message.reply(f"<code>{base64.b64encode(command.args.strip().encode()).decode()}</code>")

@dp.message(Command("unb64"))
async def cmd_unb64(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /unb64 текст")
    try:
        await message.reply(f"<code>{base64.b64decode(command.args.strip()).decode()}</code>")
    except Exception:
        await message.reply("Не удалось.")

@dp.message(Command("sha256"))
async def cmd_sha256(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /sha256 текст")
    await message.reply(f"<code>{hashlib.sha256(command.args.strip().encode()).hexdigest()}</code>")

@dp.message(Command("md5"))
async def cmd_md5(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /md5 текст")
    await message.reply(f"<code>{hashlib.md5(command.args.strip().encode()).hexdigest()}</code>")

@dp.message(Command("uuid"))
async def cmd_uuid(message: Message):
    await message.reply(f"<code>{uuid_lib.uuid4()}</code>")

@dp.message(Command("password"))
async def cmd_password(message: Message, command: CommandObject):
    length = 16
    if command.args and command.args.strip().isdigit():
        length = min(int(command.args.strip()), 64)
    chars = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!@#$%^&*"
    await message.reply(f"<code>{''.join(random.choice(chars) for _ in range(length))}</code>")

# ------------------- ИГРЫ -------------------
@dp.message(Command("rand"))
async def cmd_rand(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /rand 1 100")
    parts = command.args.split()
    if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
        return await message.reply("Использование: /rand 1 100")
    a, b = int(parts[0]), int(parts[1])
    if a > b:
        a, b = b, a
    await message.reply(f"{random.randint(a, b)}")

@dp.message(Command("choose"))
async def cmd_choose(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /choose a, b, c")
    options = [x.strip() for x in command.args.split(",") if x.strip()]
    if len(options) < 2:
        return await message.reply("Нужно минимум 2 варианта.")
    await message.reply(f"{random.choice(options)}")

@dp.message(Command("8ball"))
async def cmd_8ball(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /8ball вопрос")
    answers = ["Да", "Нет", "Возможно", "Скорее да", "Скорее нет", "Спроси позже", "Не могу сказать", "Определённо да", "Определённо нет", "Сомневаюсь"]
    await message.reply(random.choice(answers))

@dp.message(Command("roll"))
async def cmd_roll(message: Message, command: CommandObject):
    args = (command.args or "1d6").strip().lower()
    if "d" not in args:
        return await message.reply("Использование: /roll 2d6")
    try:
        n, sides = args.split("d")
        n = int(n) if n else 1
        sides = int(sides)
        if n < 1 or n > 100 or sides < 2:
            raise ValueError
        results = [random.randint(1, sides) for _ in range(n)]
        await message.reply(f"{n}d{sides}: {results} = <b>{sum(results)}</b>")
    except Exception:
        await message.reply("Формат: /roll 2d6")

@dp.message(Command("flip"))
async def cmd_flip(message: Message):
    await message.reply(random.choice(["Орёл", "Решка"]))

@dp.message(Command("rps"))
async def cmd_rps(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /rps камень|ножницы|бумага")
    choice = command.args.strip().lower()
    if choice not in ("камень", "ножницы", "бумага"):
        return await message.reply("Только камень, ножницы или бумага.")
    bot_choice = random.choice(["камень", "ножницы", "бумага"])
    if choice == bot_choice:
        res = "Ничья!"
    elif (choice == "камень" and bot_choice == "ножницы") or (choice == "ножницы" and bot_choice == "бумага") or (choice == "бумага" and bot_choice == "камень"):
        res = "Ты выиграл!"
    else:
        res = "Ты проиграл."
    await message.reply(f"Ты: {choice}\nБот: {bot_choice}\n\n{res}")

# ------------------- ФАКТЫ / СПРАВКА -------------------
@dp.message(Command("fact"))
async def cmd_fact(message: Message):
    data = await http_get_json("https://uselessfacts.jsph.pl/random.json?language=en")
    if not data:
        return await message.reply("Ошибка API.")
    await message.reply(f"{data.get('text')}")

@dp.message(Command("numberfact"))
async def cmd_numberfact(message: Message, command: CommandObject):
    data = await http_get_json(f"http://numbersapi.com/{quote((command.args or '42').strip())}?json")
    if not data:
        return await message.reply("Ошибка API.")
    await message.reply(f"{data.get('text')}")

@dp.message(Command("yearfact"))
async def cmd_yearfact(message: Message, command: CommandObject):
    data = await http_get_json(f"http://numbersapi.com/{quote((command.args or '2024').strip())}/year?json")
    if not data:
        return await message.reply("Ошибка API.")
    await message.reply(f"{data.get('text')}")

@dp.message(Command("datefact"))
async def cmd_datefact(message: Message):
    data = await http_get_json("http://numbersapi.com/random/date?json")
    if not data:
        return await message.reply("Ошибка API.")
    await message.reply(f"{data.get('text')}")

@dp.message(Command("wiki"))
async def cmd_wiki(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /wiki запрос")
    data = await http_get_json(f"https://ru.wikipedia.org/api/rest_v1/page/summary/{quote(command.args.strip())}")
    if not data or "extract" not in data:
        return await message.reply("Статья не найдена.")
    await message.reply(f"<b>{data.get('title')}</b>\n\n{data['extract']}")

# ------------------- ЖИВОТНЫЕ / КАРТИНКИ -------------------
async def send_animal(message: Message, url: str):
    data = await http_get_json(url)
    if not data:
        return await message.reply("Ошибка API.")
    img = data.get("url") or data.get("image") or (data.get("data") or {}).get("url") or (data.get("data") or {}).get("image")
    if not img:
        return await message.reply("Не удалось получить картинку.")
    await message.reply_photo(img)

@dp.message(Command("cat"))
async def cmd_cat(message: Message):
    await send_animal(message, "https://api.thecatapi.com/v1/images/search")

@dp.message(Command("dog"))
async def cmd_dog(message: Message):
    data = await http_get_json("https://dog.ceo/api/breeds/image/random")
    if not data:
        return await message.reply("Ошибка API.")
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
        return await message.reply("Использование: /qr текст")
    url = f"https://api.qrserver.com/v1/create-qr-code/?size=300x300&data={quote(command.args.strip())}"
    data = None
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                if resp.status == 200:
                    data = await resp.read()
    except Exception:
        pass
    if not data:
        return await message.reply("Не удалось создать QR.")
    await message.reply_photo(BufferedInputFile(data, filename="qr.png"), caption="QR")

@dp.message(Command("define"))
async def cmd_define(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /define word")
    data = await http_get_json(f"https://api.dictionaryapi.dev/api/v2/entries/en/{quote(command.args.strip())}")
    if not data or not isinstance(data, list):
        return await message.reply("Слово не найдено.")
    try:
        await message.reply(f"<b>{command.args.strip()}</b>: {data[0]['meanings'][0]['definitions'][0]['definition']}")
    except Exception:
        await message.reply("Не удалось.")

@dp.message(Command("ascii"))
async def cmd_ascii(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("Использование: /ascii текст")
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(f"https://artii.herokuapp.com/make?text={quote(command.args.strip())}", timeout=aiohttp.ClientTimeout(total=20)) as resp:
                if resp.status == 200:
                    await message.reply(f"<pre>{(await resp.text())[:4000]}</pre>")
                    return
    except Exception:
        pass
    await message.reply("Не удалось.")

# ------------------- ОБЕЗЬЯНА ПО /шмыг -------------------
@dp.message(F.text.lower() == "/шмыг")
async def cmd_shmyg(message: Message):
    data = await http_get_json("https://some-random-api.com/animal/monkey")
    if data and data.get("image"):
        await message.reply_photo(data["image"], caption="Шмыг!")
        return
    @dp.message(F.text.lower() == "/шмыг")
async def cmd_shmyg(message: Message):
    data = await http_get_json("https://some-random-api.com/animal/monkey")
    if data and data.get("image"):
        await message.reply_photo(data["image"], caption="Шмыг!")
        return
    await message.reply_photo(
        "https://images.unsplash.com/photo-1540573133985-87b6da6d54a9?w=800",
        caption="Шмыг!"
    )
# ------------------- ОБРАБОТКА СООБЩЕНИЙ + АВТОЧАТ + ИВЕНТ + МИШКИ + РЕАКЦИИ + КАПЧА + АНТИСПАМ -------------------
@dp.message(F.text & ~F.text.startswith("/"))
async def on_message_giveaway(message: Message):
    global active_giveaway, giveaway_task
    message_stats[message.chat.id] = message_stats.get(message.chat.id, 0) + 1
    user_scores[message.from_user.id] = user_scores.get(message.from_user.id, 0) + 1

    # Реакция на каждое сообщение (100%), если включено
    if reactions_on.get(message.chat.id) and not message.from_user.is_bot:
        try:
            await bot.set_message_reaction(
                message.chat.id,
                message.message_id,
                [ReactionTypeEmoji(emoji=random.choice(["👍", "🔥", "❤️", "😂", "🤔", "👀", "🎉", "😎"]))]
            )
        except Exception:
            pass

    # Анти-мат
    if antimat_on.get(message.chat.id) and message.from_user.id not in ADMIN_IDS:
        text_low = message.text.lower()
        for w in BAD_WORDS:
            if w in text_low:
                try:
                    await message.delete()
                    await message.answer(f"{message.from_user.mention_html()}, мат запрещён!")
                except Exception:
                    pass
                return

    # Анти-ссылки
    if antilink_on.get(message.chat.id) and message.from_user.id not in ADMIN_IDS:
        low = message.text.lower()
        if any(p in low for p in LINK_PATTERNS):
            try:
                await message.delete()
                await message.answer(f"{message.from_user.mention_html()}, ссылки запрещены.")
            except Exception:
                pass
            return

    # Анти-спам (5+ сообщений за 10 сек)
    if antispam_on.get(message.chat.id) and message.from_user.id not in ADMIN_IDS:
        key = (message.chat.id, message.from_user.id)
        now = time.time()
        lst = [t for t in spam_tracker.get(key, []) if now - t < 10]
        lst.append(now)
        spam_tracker[key] = lst
        if len(lst) >= 5:
            try:
                await message.delete()
                await message.answer(f"{message.from_user.mention_html()}, не флуди.")
            except Exception:
                pass
            return

    # Капча
    if message.from_user.id in captcha_pending:
        info = captcha_pending[message.from_user.id]
        if message.chat.id == info["chat_id"]:
            if message.text.strip() == info["answer"]:
                del captcha_pending[message.from_user.id]
                try:
                    await message.reply("Капча пройдена.")
                except Exception:
                    pass
            else:
                try:
                    await message.delete()
                except Exception:
                    pass

    # Дуэль
    if message.chat.id in duels:
        d = duels[message.chat.id]
        if message.from_user.id == d["a"]:
            d["a_score"] += 1
        elif message.from_user.id == d["b"]:
            d["b_score"] += 1

    # Мишка за активность (1%)
    if not message.from_user.is_bot and random.random() < 0.01:
        today_key = (message.chat.id, date.today())
        used = bears_today.get(today_key, 0)
        if used < 74:
            bears_today[today_key] = used + 1
            bears[message.from_user.id] = bears.get(message.from_user.id, 0) + 1
            remaining = 74 - bears_today[today_key]
            try:
                await message.reply_photo(
                    BEAR_PHOTO,
                    caption=(
                        f"{message.from_user.mention_html()} получил Мишку за активность в чате! 😊\n\n"
                        f"🎉 Шанс был: 1%\n"
                        f"🎁 Осталось подарков на сегодня: {remaining}"
                    )
                )
            except Exception:
                pass

    # Ивент «Перебивание»
    if active_giveaway and message.chat.id == active_giveaway["chat_id"] and not message.from_user.is_bot:
        uid = message.from_user.id
        scores = active_giveaway.setdefault("scores", {})
        scores[uid] = scores.get(uid, 0) + 1
        if not active_giveaway["last_user"]:
            active_giveaway["last_user"] = message.from_user
        elif active_giveaway["last_user"].id != uid:
            active_giveaway["last_user"] = message.from_user
        return

    bot_me = await bot.get_me()
    is_private = message.chat.type == "private"
    is_mention = bot_me.username and f"@{bot_me.username.lower()}" in message.text.lower()

    if (is_private or is_mention) and not message.from_user.is_bot:
        owner = message.from_user.id in ADMIN_IDS
        prefix = f"Слушаю, хозяин {OWNER_USERNAME}!" if owner else ""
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

    if not is_private and not message.from_user.is_bot:
        text_low = message.text.lower().strip()
        if "кто тебя создал" in text_low or "кто тебя сделал" in text_low:
            await message.reply(f"Мой отец и хозяин — {OWNER_USERNAME}.")
            return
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

        if mimic_on.get(message.chat.id):
            await message.reply(message.text)
            return

        if chatty_on.get(message.chat.id):
            chatty_phrases = [
                "Ага, понял.",
                "Ну ты даёшь.",
                "Согласен.",
                "Хм, интересно.",
                "Да ладно?",
                "Вот это поворот.",
                "Я всё слышу.",
                "Продолжай, я записываю.",
                "Мне нравится ход твоих мыслей.",
                "А можно подробнее?",
            ]
            await message.reply(random.choice(chatty_phrases))
            return

    # Игры (угадай число / викторина)
    game = _games.get(message.from_user.id)
    if game and not message.text.startswith("/"):
        if "num" in game and message.text.isdigit():
            guess = int(message.text)
            game["tries"] += 1
            if guess == game["num"]:
                await message.reply(f"Угадал! Число было <b>{guess}</b>. Попыток: {game['tries']}")
                del _games[message.from_user.id]
            elif guess < game["num"]:
                await message.reply("Больше!")
            else:
                await message.reply("Меньше!")
            return
        if "trivia" in game:
            if message.text.lower().strip() == game["trivia"]:
                await message.reply("Правильно!")
            else:
                await message.reply(f"Неверно. Правильный ответ: <b>{game['trivia']}</b>")
            del _games[message.from_user.id]
            return

# ------------------- ЗАПУСК -------------------
async def set_commands():
    await bot.set_my_commands([
        BotCommand(command="start", description="Помощь"),
        BotCommand(command="help", description="Все команды"),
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
        BotCommand(command="antilink", description="Анти-ссылки on/off"),
        BotCommand(command="antispam", description="Анти-спам и капча on/off"),
        BotCommand(command="react", description="Реакции на сообщения on/off"),
        BotCommand(command="admins", description="Список админов"),
        BotCommand(command="stats", description="Статистика"),
        BotCommand(command="all", description="Упомянуть всех"),
        BotCommand(command="panel", description="Панель управления"),
        BotCommand(command="webapp", description="Открыть Mini App панель"),
        BotCommand(command="mimic", description="Режим повтора on/off"),
        BotCommand(command="chatty", description="Режим болтовни on/off"),
        BotCommand(command="img", description="Сгенерировать картинку"),
        BotCommand(command="say", description="Озвучить текст"),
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
        BotCommand(command="osint", description="OSINT поиск"),
        BotCommand(command="troll", description="Потроллить"),
        BotCommand(command="addtroll", description="Добавить шаблон троллинга"),
        BotCommand(command="trolls", description="Список шаблонов"),
        BotCommand(command="deltroll", description="Удалить шаблон"),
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
        BotCommand(command="uuid", description="UUID"),
        BotCommand(command="password", description="Пароль"),
        BotCommand(command="rand", description="Случайное число"),
        BotCommand(command="choose", description="Случайный выбор"),
        BotCommand(command="8ball", description="Магический шар"),
        BotCommand(command="roll", description="Кубики"),
        BotCommand(command="flip", description="Монетка"),
        BotCommand(command="rps", description="Камень-ножницы-бумага"),
        BotCommand(command="fact", description="Факт"),
        BotCommand(command="numberfact", description="Факт о числе"),
        BotCommand(command="yearfact", description="Факт о годе"),
        BotCommand(command="datefact", description="Факт о дате"),
        BotCommand(command="wiki", description="Википедия"),
        BotCommand(command="cat", description="Кот"),
        BotCommand(command="dog", description="Собака"),
        BotCommand(command="fox", description="Лиса"),
        BotCommand(command="duck", description="Утка"),
        BotCommand(command="panda", description="Панда"),
        BotCommand(command="koala", description="Коала"),
        BotCommand(command="shiba", description="Сиба-ину"),
        BotCommand(command="waifu", description="Вайфу"),
        BotCommand(command="anime", description="Аниме"),
        BotCommand(command="qr", description="QR-код"),
        BotCommand(command="define", description="Определение"),
        BotCommand(command="ascii", description="ASCII-арт"),
        BotCommand(command="top", description="Топ активности"),
        BotCommand(command="remind", description="Напоминание"),
        BotCommand(command="poll", description="Опрос"),
        BotCommand(command="save", description="Сохранить заметку"),
        BotCommand(command="list", description="Список заметок"),
        BotCommand(command="game", description="Угадай число"),
        BotCommand(command="trivia", description="Викторина"),
        BotCommand(command="horoscope", description="Гороскоп"),
        BotCommand(command="bears", description="Счётчик Мишек"),
        BotCommand(command="daily", description="Ежедневный бонус"),
        BotCommand(command="profile", description="Профиль"),
        BotCommand(command="duel", description="Дуэль"),
    ])

async def main():
    await set_commands()
    logger.info("Бот запущен")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())