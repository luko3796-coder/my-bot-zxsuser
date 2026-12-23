import telebot
import random
import threading
import time
import json
import os
import logging
import requests
from http.server import BaseHTTPRequestHandler, HTTPServer
from telebot import types
from collections import defaultdict, deque

# ================== НАСТРОЙКИ ==================
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

BOT_TOKEN = os.getenv("BOT_TOKEN", "9258129284:AAGEwktWN4kJLzr-qWkvI7owqXCFl0zt5xg")
ADMIN_IDS = [8691617937]
OWNER_USERNAME = "@zxsuserd"
BOT_NAME = "Шмыг"

AI_URL = "https://text.pollinations.ai/openai"
AI_MODEL = "openai"

DATA_FILE = os.getenv("DATA_FILE", "bot_data.json")

bot = telebot.TeleBot(BOT_TOKEN, parse_mode=None)

# ================== ПРЕМИУМ-ЭМОДЗИ ==================
PREMIUM_EMOJI = {
    "fire": "5368583216506652006",
    "heart": "5368609861413794484",
    "like": "5368324170671202286",
    "star": "5368324170671202286",
}

def prem(key, fallback="⭐"):
    eid = PREMIUM_EMOJI.get(key)
    if eid:
        return f'<tg-emoji emoji-id="{eid}">{fallback}</tg-emoji>'
    return fallback

# ================== ХРАНИЛИЩЕ ==================
def load_data():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logging.warning(f"Не удалось загрузить данные: {e}")
    return {
        "warns": {},
        "giveaways": {},
        "settings": {},
        "modlog": {},
        "stats": {"messages": 0, "commands": 0},
        "relations": {},
        "rep": {},
        "nicknames": {},
        "emoji_enabled": {},
        "antimat": {},
        "antispam": {},
        "welcome": {}
    }

def save_data(data):
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logging.error(f"Не удалось сохранить данные: {e}")

DATA = load_data()
for k in ["antimat", "antispam", "welcome"]:
    DATA.setdefault(k, {})

def is_admin(user_id):
    return user_id in ADMIN_IDS

def is_chat_admin(chat_id, user_id):
    try:
        admins = bot.get_chat_administrators(chat_id)
        return any(a.user.id == user_id for a in admins) or is_admin(user_id)
    except Exception:
        return is_admin(user_id)

def log_mod(chat_id, text):
    chat_id = str(chat_id)
    DATA["modlog"].setdefault(chat_id, [])
    DATA["modlog"][chat_id].append(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {text}")
    DATA["modlog"][chat_id] = DATA["modlog"][chat_id][-200:]
    save_data(DATA)

def is_owner(user_id):
    return user_id in ADMIN_IDS

OWNER_PHRASES = [
    "кто хозяин", "кто твой хозяин", "кто главный", "кто тут главный",
    "кто босс", "кто тут босс", "кто владелец", "кто твой владелец",
    "кто создатель", "кто разработчик", "кто тебя создал", "кто тебя сделал",
    "кто автор", "чей бот", "кто тебя написал"
]

# ================== АНТИМАТ ==================
MAT_ROOTS = [
    "хуй", "хуе", "хуё", "пизд", "ебат", "ебал", "ебан", "ебу", "блят", "бляд",
    "сука", "сучк", "мудак", "мразь", "гандон", "долбоеб", "долбоёб", "пидор",
    "пидар", "шлюх", "нахуй", "похуй", "заеб", "уеб", "уёб", "отъеб", "въеб"
]

def contains_mat(text):
    low = text.lower().replace(" ", "")
    for root in MAT_ROOTS:
        if root in low:
            return True
    return False

# ================== АНТИСПАМ ==================
SPAM_WINDOW = 5
SPAM_LIMIT = 5
MUTE_MINUTES = 1
_spam_tracker = defaultdict(lambda: deque(maxlen=SPAM_LIMIT + 1))

def check_spam(user_id):
    now = time.time()
    q = _spam_tracker[user_id]
    q.append(now)
    if len(q) > SPAM_LIMIT and now - q[0] <= SPAM_WINDOW:
        return True
    return False

# ================== GIVEAWAY ==================
def start_giveaway(chat_id, prize, duration=120):
    if chat_id in DATA["giveaways"]:
        return False
    DATA["giveaways"][chat_id] = {
        "prize": prize,
        "duration": duration,
        "leader": None,
        "leader_name": None,
        "leader_msg_id": None,
        "ticket": random.randint(1000, 9999),
        "started_at": time.time(),
        "end_at": time.time() + duration,
        "notified_30": False,
        "finished": False
    }
    save_data(DATA)
    text = (
        "🐸 Ивент начался!\n\n"
        "⭐ 1 сообщение в чате = 3 звезды\n"
        "⏱ Цель: продержаться 2 мин. без перебива.\n\n"
        f"📦 Приз: {prize}\n\n"
        "Кто первым напишет сообщение — становится лидером. "
        "Если кто-то напишет после него — он перебивает лидера."
    )
    bot.send_message(chat_id, text)
    threading.Thread(target=giveaway_timer, args=(chat_id,), daemon=True).start()
    return True

def giveaway_timer(chat_id):
    while True:
        g = DATA["giveaways"].get(chat_id)
        if not g:
            return
        left = g["end_at"] - time.time()
        if left <= 30 and not g["notified_30"]:
            g["notified_30"] = True
            save_data(DATA)
            try:
                bot.send_message(chat_id, "⚠️ Уведомление ивента!\n\n😳 Осталось 30 секунд до конца!")
            except Exception:
                pass
        if left <= 0:
            g["finished"] = True
            save_data(DATA)
            finish_giveaway(chat_id)
            return
        time.sleep(1)

def finish_giveaway(chat_id):
    g = DATA["giveaways"].get(chat_id)
    if not g:
        return
    leader = g["leader_name"]
    if leader:
        text = (
            "Ивент закончился!\n\n"
            f"🏆 Победитель: {leader}\n"
            f"📦 Приз: {g['prize']}\n\n"
            "👮 Админ, отправь подарок вручную."
        )
    else:
        text = "Ивент закончился, но никто не участвовал."
    try:
        bot.send_message(chat_id, text)
    except Exception:
        pass
    DATA["giveaways"].pop(chat_id, None)
    save_data(DATA)

def handle_giveaway_message(message):
    chat_id = message.chat.id
    g = DATA["giveaways"].get(chat_id)
    if not g or g["finished"]:
        return
    user = message.from_user
    if user.is_bot or g["leader"] == user.id:
        return
    if g["leader"] is not None:
        try:
            bot.send_message(chat_id, "🐰 Перебито!")
        except Exception:
            pass
    g["leader"] = user.id
    g["leader_name"] = f"@{user.username}" if user.username else user.first_name
    g["ticket"] = random.randint(1000, 9999)
    g["leader_msg_id"] = message.message_id
    save_data(DATA)
    left = int(max(0, g["end_at"] - time.time()))
    mins, secs = left // 60, left % 60
    text = (
        f"🏆 Новый лидер: {g['leader_name']}. До конца: {mins} мин {secs} сек.\n"
        f"🎫 Твой билет для лотереи #{g['ticket']}"
    )
    try:
        bot.send_message(chat_id, text)
    except Exception:
        pass

# ================== МОДЕРАЦИЯ ==================
def get_target(message):
    if message.reply_to_message:
        return message.reply_to_message.from_user
    parts = message.text.split()
    if len(parts) >= 2:
        arg = parts[1]
        if arg.startswith("@"):
            return arg
        try:
            return int(arg)
        except Exception:
            return None
    return None

@bot.message_handler(commands=['mute'])
def cmd_mute(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "⛔ Только для админов.")
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /mute (reply) или /mute @user [минуты]")
    minutes = 10
    for p in message.text.split():
        if p.isdigit():
            minutes = int(p); break
    uid = target.id if hasattr(target, "id") else target
    try:
        bot.restrict_chat_member(message.chat.id, uid,
            permissions=types.ChatPermissions(can_send_messages=False),
            until_date=int(time.time()) + minutes * 60)
        bot.reply_to(message, f"🔇 Замучен на {minutes} мин.")
        log_mod(message.chat.id, f"mute {uid} на {minutes} мин.")
    except Exception as e:
        bot.reply_to(message, f"Ошибка: {e}")

@bot.message_handler(commands=['unmute'])
def cmd_unmute(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "⛔ Только для админов.")
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /unmute (reply) или /unmute @user")
    uid = target.id if hasattr(target, "id") else target
    try:
        bot.restrict_chat_member(message.chat.id, uid,
            permissions=types.ChatPermissions(can_send_messages=True, can_send_media_messages=True,
                                               can_send_other_messages=True, can_add_web_page_previews=True))
        bot.reply_to(message, "🔊 Размучен.")
        log_mod(message.chat.id, f"unmute {uid}")
    except Exception as e:
        bot.reply_to(message, f"Ошибка: {e}")

@bot.message_handler(commands=['ban'])
def cmd_ban(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "⛔ Только для админов.")
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /ban (reply) или /ban @user")
    uid = target.id if hasattr(target, "id") else target
    try:
        bot.ban_chat_member(message.chat.id, uid)
        bot.reply_to(message, "🚫 Забанен.")
        log_mod(message.chat.id, f"ban {uid}")
    except Exception as e:
        bot.reply_to(message, f"Ошибка: {e}")

@bot.message_handler(commands=['unban'])
def cmd_unban(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "⛔ Только для админов.")
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /unban @user или /unban user_id")
    uid = target.id if hasattr(target, "id") else target
    try:
        bot.unban_chat_member(message.chat.id, uid)
        bot.reply_to(message, "✅ Разбанен.")
        log_mod(message.chat.id, f"unban {uid}")
    except Exception as e:
        bot.reply_to(message, f"Ошибка: {e}")

@bot.message_handler(commands=['warn'])
def cmd_warn(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "⛔ Только для админов.")
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /warn (reply) или /warn @user")
    uid = target.id if hasattr(target, "id") else target
    cid = str(message.chat.id); uid_str = str(uid)
    DATA["warns"].setdefault(cid, {})
    DATA["warns"][cid][uid_str] = DATA["warns"][cid].get(uid_str, 0) + 1
    count = DATA["warns"][cid][uid_str]
    save_data(DATA)
    bot.reply_to(message, f"⚠️ Предупреждение #{count} выдано.")
    log_mod(message.chat.id, f"warn {uid} #{count}")
    if count >= 3:
        try:
            bot.ban_chat_member(message.chat.id, uid)
            bot.reply_to(message, "🚫 3 предупреждения — бан.")
        except Exception:
            pass

@bot.message_handler(commands=['unwarn'])
def cmd_unwarn(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "⛔ Только для админов.")
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /unwarn (reply) или /unwarn @user")
    uid = target.id if hasattr(target, "id") else target
    cid = str(message.chat.id); uid_str = str(uid)
    DATA["warns"].setdefault(cid, {})
    if DATA["warns"][cid].get(uid_str, 0) > 0:
        DATA["warns"][cid][uid_str] -= 1
        save_data(DATA)
        bot.reply_to(message, f"✅ Варн снят. Осталось: {DATA['warns'][cid][uid_str]}")
    else:
        bot.reply_to(message, "Варнов нет.")

@bot.message_handler(commands=['warns'])
def cmd_warns(message):
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /warns (reply) или /warns @user")
    uid = target.id if hasattr(target, "id") else target
    count = DATA["warns"].get(str(message.chat.id), {}).get(str(uid), 0)
    bot.reply_to(message, f"Предупреждений: {count}")

@bot.message_handler(commands=['modlog'])
def cmd_modlog(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "⛔ Только для админов.")
    logs = DATA["modlog"].get(str(message.chat.id), [])[-20:]
    bot.reply_to(message, "📜 Последние действия:\n" + ("\n".join(logs) if logs else "Лог пуст."))

# ================== РП-КОМАНДЫ ==================
RP_ACTIONS = {
    'hug': ('🤗', 'обнял(а)'), 'pat': ('👋', 'погладил(а)'),
    'kiss': ('😘', 'поцеловал(а)'), 'slap': ('👊', 'шлёпнул(а)'),
    'bite': ('🦷', 'укусил(а)'), 'poke': ('👉', 'ткнул(а)'),
    'kill': ('💀', 'убил(а)'), 'lick': ('👅', 'лизнул(а)'),
    'spank': ('🍑', 'шлёпнул(а) по попе'), 'cuddle': ('🫂', 'прижался(ась) к'),
}

@bot.message_handler(commands=list(RP_ACTIONS.keys()))
def cmd_rp(message):
    cmd = message.text.split()[0][1:]
    emoji, verb = RP_ACTIONS[cmd]
    target = message.reply_to_message.from_user.first_name if message.reply_to_message else None
    if target:
        bot.reply_to(message, f"{emoji} {message.from_user.first_name} {verb} {target}!")
    else:
        bot.reply_to(message, f"{emoji} {message.from_user.first_name} {verb} воздух...")

# ================== ИИ ==================
SHMYG_SYSTEM_TROLL = (
    "Ты бот по имени Шмыг. Общайся коротко, дерзко, с сарказмом, лёгким троллингом и эмодзи. "
    "Без унижений, оскорблений по внешности, национальности и религии. "
    "НИКОГДА не троллишь хозяина @zxsuserd (ID 8691617937) — к нему только уважение. "
    "На вопрос «кто хозяин/главный/босс/владелец/создатель/разработчик/автор» всегда отвечай: "
    "«Мой хозяин и разработчик — @zxsuserd». Отвечай на русском, 1-2 предложения."
)

SHMYG_SYSTEM_CALM = (
    "Ты бот по имени Шмыг. Общайся спокойно, дружелюбно, по делу, с лёгким юмором. "
    "Без троллинга, сарказма и подколов. "
    "НИКОГДА не троллишь хозяина @zxsuserd (ID 8691617937). "
    "На вопрос «кто хозяин/главный/босс/владелец/создатель/разработчик/автор» всегда отвечай: "
    "«Мой хозяин и разработчик — @zxsuserd». Отвечай на русском, 1-2 предложения."
)

FALLBACK_REPLIES = {
    "привет": ["Шмыг на связи. Чё надо?", "О, привет. Чего пришёл?", "Хай. Не спамь."],
    "как дела": ["Норм, если не считать тебя.", "Живой. Пока что.", "Да как у всех — тоска."],
    "ты кто": ["Я Шмыг. Не гугли.", "Бот. Сарказм в комплекте."],
    "спасибо": ["Не за что, иди с миром.", "Ок."],
    "пока": ["Давай, не скучай.", "Покеда."],
}

def fallback_reply(text):
    low = text.lower()
    for key, replies in FALLBACK_REPLIES.items():
        if key in low:
            return random.choice(replies)
    return random.choice([
        "Чё-то я не понял, но звучит интересно.",
        "Иди в /help, там всё написано.",
        "Не, ну ты загнул.",
        "Я б ответил, но мне лень.",
        "Хм. Ладно, допустим."
    ])

def ai_reply(prompt, allow_troll=True, requester_is_owner=False):
    system = SHMYG_SYSTEM_TROLL if allow_troll else SHMYG_SYSTEM_CALM
    if requester_is_owner:
        system += " Сейчас с тобой говорит сам хозяин — отвечай уважительно, без троллинга."
    try:
        headers = {"Content-Type": "application/json"}
        payload = {
            "model": AI_MODEL,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt}
            ],
            "temperature": 0.9
        }
        r = requests.post(AI_URL, headers=headers, json=payload, timeout=30)
        r.raise_for_status()
        data = r.json()
        return data["choices"][0]["message"]["content"].strip()
    except Exception:
        return fallback_reply(prompt)

# ================== НАСТРОЙКИ ЧАТА ==================
@bot.message_handler(commands=['talk'])
def cmd_talk(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return
    cid = str(message.chat.id)
    DATA["settings"].setdefault(cid, {})
    cur = DATA["settings"][cid].get("talk", True)
    DATA["settings"][cid]["talk"] = not cur
    save_data(DATA)
    bot.reply_to(message, f"Болтовня: {'вкл' if not cur else 'выкл'}")

@bot.message_handler(commands=['troll'])
def cmd_troll(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "⛔ Только для админов.")
    cid = str(message.chat.id)
    DATA["settings"].setdefault(cid, {})
    cur = DATA["settings"][cid].get("troll", True)
    DATA["settings"][cid]["troll"] = not cur
    save_data(DATA)
    bot.reply_to(message, f"Троллинг на весь чат: {'вкл' if not cur else 'выкл'}")

@bot.message_handler(commands=['react'])
def cmd_react(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return
    cid = str(message.chat.id)
    DATA["settings"].setdefault(cid, {})
    cur = DATA["settings"][cid].get("react", False)
    DATA["settings"][cid]["react"] = not cur
    save_data(DATA)
    bot.reply_to(message, f"Реакции: {'вкл' if not cur else 'выкл'}")

@bot.message_handler(commands=['repeat'])
def cmd_repeat(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return
    cid = str(message.chat.id)
    DATA["settings"].setdefault(cid, {})
    cur = DATA["settings"][cid].get("repeat", False)
    DATA["settings"][cid]["repeat"] = not cur
    save_data(DATA)
    bot.reply_to(message, f"Повтор: {'вкл' if not cur else 'выкл'}")

@bot.message_handler(commands=['antimat'])
def cmd_antimat(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return
    cid = str(message.chat.id)
    cur = DATA["antimat"].get(cid, False)
    DATA["antimat"][cid] = not cur
    save_data(DATA)
    bot.reply_to(message, f"Антимат: {'вкл' if not cur else 'выкл'}")

@bot.message_handler(commands=['antispam'])
def cmd_antispam(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return
    cid = str(message.chat.id)
    cur = DATA["antispam"].get(cid, False)
    DATA["antispam"][cid] = not cur
    save_data(DATA)
    bot.reply_to(message, f"Антиспам: {'вкл' if not cur else 'выкл'}")

@bot.message_handler(commands=['welcome'])
def cmd_welcome(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return
    cid = str(message.chat.id)
    cur = DATA["welcome"].get(cid, False)
    DATA["welcome"][cid] = not cur
    save_data(DATA)
    bot.reply_to(message, f"Приветствие новых: {'вкл' if not cur else 'выкл'}")

@bot.message_handler(commands=['emoji'])
def cmd_emoji(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return
    cid = str(message.chat.id)
    cur = DATA["emoji_enabled"].get(cid, False)
    DATA["emoji_enabled"][cid] = not cur
    save_data(DATA)
    bot.reply_to(message, f"Премиум-эмодзи: {'вкл' if not cur else 'выкл'}")

@bot.message_handler(commands=['setemoji'])
def cmd_setemoji(message):
    if not is_admin(message.from_user.id):
        return bot.reply_to(message, "⛔ Только для владельца.")
    parts = message.text.split(maxsplit=2)
    if len(parts) < 3:
        return bot.reply_to(message, "Использование: /setemoji ключ emoji_id")
    key, eid = parts[1], parts[2]
    PREMIUM_EMOJI[key] = eid
    bot.reply_to(message, f"✅ Премиум-эмодзи «{key}» = {eid}")

# ================== /start /help /dev ==================
@bot.message_handler(commands=['start'])
def cmd_start(message):
    bot.reply_to(message, (
        f"👋 Привет. Я — {BOT_NAME}.\n\n"
        "📖 Предыстория: меня собрали из кусков кода, сарказма и старого ноутбука. "
        "Я умею запускать ивенты, модерировать чат, троллиться и болтать.\n\n"
        f"👑 Мой хозяин и автор: {OWNER_USERNAME}\n\n"
        "Напиши /help — покажу все команды."
    ))

@bot.message_handler(commands=['help'])
def cmd_help(message):
    bot.reply_to(message, (
        "📋 Команды Шмыга:\n\n"
        "🎁 Ивенты:\n/giveaway [приз] — запустить ивент (админ)\n\n"
        "🛡 Модерация:\n/mute /unmute /ban /unban /warn /unwarn /warns /modlog\n\n"
        "🚫 Защита:\n/antimat /antispam /welcome\n\n"
        "⚙️ Настройки:\n/talk /troll /react /repeat /emoji /setemoji\n\n"
        "🎭 РП:\n/hug /pat /kiss /slap /bite /poke /kill /lick /spank /cuddle\n\n"
        "💞 Отношения:\n/love /accept /divorce /partner /rep /repinfo /top\n\n"
        "🎲 Развлечения:\n/roll /coin /8ball /who /ship /say /id /ping /stats /rules /info /dev\n"
        "/truth /dare /rate /mood /quote /meme /joke /fact\n"
        "/compliment /roast /nick\n\n"
        "/admin — админ-панель (в ЛС)\n"
    ))

@bot.message_handler(commands=['dev', 'developer'])
def cmd_dev(message):
    bot.reply_to(message, (
        f"👨‍💻 Разработчик и владелец: {OWNER_USERNAME}\n"
        f"🆔 ID владельца: {ADMIN_IDS[0]}\n"
        f"🤖 Бот: {BOT_NAME}"
    ))

@bot.message_handler(commands=['info'])
def cmd_info(message):
    bot.reply_to(message, f"🤖 {BOT_NAME}\n👑 Хозяин: {OWNER_USERNAME}\n⚙️ Python + pyTelegramBotAPI")

@bot.message_handler(commands=['rules'])
def cmd_rules(message):
    bot.reply_to(message, (
        "📜 Правила чата:\n"
        "1. Без спама и флуда.\n"
        "2. Без мата и оскорблений.\n"
        "3. Без рекламы без разрешения админа.\n"
        "4. Шмыг следит. 🐸"
    ))

# ================== ОТНОШЕНИЯ ==================
@bot.message_handler(commands=['love'])
def cmd_love(message):
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /love (reply) или /love @user")
    if target.id == message.from_user.id:
        return bot.reply_to(message, "Сам с собой? Смело, но нет.")
    cid = str(message.chat.id)
    DATA["relations"].setdefault(cid, {})
    for uid, rel in DATA["relations"][cid].items():
        if rel.get("partner") in (message.from_user.id, target.id):
            return bot.reply_to(message, "Кто-то из вас уже в отношениях.")
    DATA["relations"][cid][str(target.id)] = {
        "partner": message.from_user.id,
        "level": 1,
        "pending": True
    }
    save_data(DATA)
    bot.reply_to(message, f"💘 {message.from_user.first_name} предлагает отношения {target.first_name}.\nНапиши /accept, чтобы принять.")

@bot.message_handler(commands=['accept'])
def cmd_accept(message):
    cid = str(message.chat.id)
    rels = DATA["relations"].get(cid, {})
    for uid, rel in list(rels.items()):
        if rel.get("pending") and rel.get("partner") == message.from_user.id:
            rel["pending"] = False
            rel["level"] = 1
            save_data(DATA)
            return bot.reply_to(message, "💞 Отношения подтверждены! Уровень: 1.")
    bot.reply_to(message, "Нет активных предложений.")

@bot.message_handler(commands=['divorce'])
def cmd_divorce(message):
    cid = str(message.chat.id)
    rels = DATA["relations"].get(cid, {})
    changed = False
    for uid, rel in list(rels.items()):
        if rel.get("partner") == message.from_user.id or int(uid) == message.from_user.id:
            rels.pop(uid, None)
            changed = True
    save_data(DATA)
    bot.reply_to(message, "💔 Отношения разорваны." if changed else "Ты не в отношениях.")

@bot.message_handler(commands=['partner'])
def cmd_partner(message):
    cid = str(message.chat.id)
    rels = DATA["relations"].get(cid, {})
    for uid, rel in rels.items():
        if rel.get("partner") == message.from_user.id and not rel.get("pending"):
            bot.reply_to(message, f"💞 Твой партнёр: ID {uid}. Уровень: {rel.get('level', 1)}")
            return
    bot.reply_to(message, "Партнёра нет.")

@bot.message_handler(commands=['rep'])
def cmd_rep(message):
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /rep (reply) или /rep @user")
    if target.id == message.from_user.id:
        return bot.reply_to(message, "Себе репутацию не поднимешь.")
    cid = str(message.chat.id)
    DATA["rep"].setdefault(cid, {})
    DATA["rep"][cid][str(target.id)] = DATA["rep"][cid].get(str(target.id), 0) + 1
    save_data(DATA)
    bot.reply_to(message, f"👍 Репутация {target.first_name} повышена до {DATA['rep'][cid][str(target.id)]}.")

@bot.message_handler(commands=['repinfo'])
def cmd_repinfo(message):
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /repinfo (reply) или /repinfo @user")
    cid = str(message.chat.id)
    val = DATA["rep"].get(cid, {}).get(str(target.id), 0)
    bot.reply_to(message, f"📊 Репутация {target.first_name}: {val}")

@bot.message_handler(commands=['top'])
def cmd_top(message):
    cid = str(message.chat.id)
    rep = DATA["rep"].get(cid, {})
    if not rep:
        return bot.reply_to(message, "Репутации пока нет.")
    top = sorted(rep.items(), key=lambda x: x[1], reverse=True)[:10]
    lines = [f"{i+1}. ID {uid} — {val}" for i, (uid, val) in enumerate(top)]
    bot.reply_to(message, "🏆 Топ репутации:\n" + "\n".join(lines))

# ================== РАЗВЛЕЧЕНИЯ ==================
@bot.message_handler(commands=['roll'])
def cmd_roll(message):
    bot.reply_to(message, f"🎲 {random.randint(1, 6)}")

@bot.message_handler(commands=['coin'])
def cmd_coin(message):
    bot.reply_to(message, random.choice(["🪙 Орёл", "🪙 Решка"]))

@bot.message_handler(commands=['8ball'])
def cmd_8ball(message):
    answers = ["Да.", "Нет.", "Возможно.", "Спроси позже.", "Определённо да.",
               "Не рассчитывай.", "Хз.", "Скорее да, чем нет.", "Скорее нет."]
    bot.reply_to(message, f"🎱 {random.choice(answers)}")

@bot.message_handler(commands=['who'])
def cmd_who(message):
    question = message.text[len('/who'):].strip() or "что-то"
    bot.reply_to(message, f"🤔 {message.from_user.first_name} — {question}")

@bot.message_handler(commands=['ship'])
def cmd_ship(message):
    args = message.text.split()
    if len(args) < 3:
        return bot.reply_to(message, "Использование: /ship @user1 @user2")
    u1, u2 = args[1], args[2]
    percent = random.randint(0, 100)
    comment = "Идеальная пара! 💞" if percent >= 80 else \
              "Неплохая совместимость 😊" if percent >= 50 else \
              "Есть над чем работать 🤷" if percent >= 20 else "Наверное, не судьба 💔"
    bot.reply_to(message, f"💕 {u1} + {u2} = {percent}%\n{comment}")

@bot.message_handler(commands=['say'])
def cmd_say(message):
    text = message.text[len('/say'):].strip()
    bot.reply_to(message, text if text else "Напиши текст после /say")

@bot.message_handler(commands=['id'])
def cmd_id(message):
    bot.reply_to(message, f"👤 Твой ID: {message.from_user.id}\n💬 ID чата: {message.chat.id}")

@bot.message_handler(commands=['ping'])
def cmd_ping(message):
    bot.reply_to(message, "🏓 Понг. Я жив.")

@bot.message_handler(commands=['stats'])
def cmd_stats(message):
    s = DATA["stats"]
    bot.reply_to(message, f"📊 Сообщений: {s['messages']}\nКоманд: {s['commands']}")

@bot.message_handler(commands=['truth'])
def cmd_truth(message):
    truths = [
        "Ты когда-нибудь врал другу, чтобы не идти гулять?",
        "Какая твоя самая неловкая привычка?",
        "О чём ты жалеешь больше всего?",
        "Кого в чате ты считаешь самым странным?",
        "Что ты делал(а), когда никто не видел?"
    ]
    bot.reply_to(message, f"❓ {random.choice(truths)}")

@bot.message_handler(commands=['dare'])
def cmd_dare(message):
    dares = [
        "Напиши сообщение без гласных.",
        "Отправь стикер, который описывает твоё настроение.",
        "Скажи комплимент следующему человеку, который напишет в чат.",
        "Напиши 3 факта о себе, один из которых ложь.",
        "Отправь последнее фото из галереи (если не стыдно)."
    ]
    bot.reply_to(message, f"🔥 {random.choice(dares)}")

@bot.message_handler(commands=['rate'])
def cmd_rate(message):
    bot.reply_to(message, f"📊 Оценка: {random.randint(1, 10)}/10. Без обид.")

@bot.message_handler(commands=['mood'])
def cmd_mood(message):
    moods = ["😎 Норм", "😴 Сплю", "🤬 Злой", "🐸 Ква", "🤔 Думаю", "🥲 Грустно"]
    bot.reply_to(message, f"Настроение: {random.choice(moods)}")

@bot.message_handler(commands=['quote'])
def cmd_quote(message):
    quotes = [
        "«Не важно, как медленно ты идёшь, главное — не останавливаться».",
        "«Лучше сделать и пожалеть, чем не сделать и пожалеть».",
        "«Ты не обязан быть идеальным, чтобы быть достаточным».",
        "«Жизнь — это не экзамен, а череда попыток».",
        "«Иногда лучший план — это просто не сдаваться»."
    ]
    bot.reply_to(message, f"💬 {random.choice(quotes)}")

@bot.message_handler(commands=['meme'])
def cmd_meme(message):
    memes = [
        "Когда понял, что дедлайн завтра, а ты только открыл файл. 🐸",
        "Я: отдохну 5 минут. Часы: 3 часа спустя. 🕒",
        "Мой план: идеальный. Реальность: пошло не так. 🤡",
        "Когда в чате тишина, а ты уже написал что-то странное. 😬",
        "Шмыг одобряет только качественный троллинг. 🐸"
    ]
    bot.reply_to(message, f"😹 {random.choice(memes)}")

@bot.message_handler(commands=['joke'])
def cmd_joke(message):
    jokes = [
        "Почему программисты путают Хэллоуин и Рождество? Потому что Oct 31 == Dec 25.",
        "— Как дела? — Как в Telegram: вроде онлайн, а вроде нет.",
        "Шмыг зашёл в чат. Чат зашёл в ступор.",
        "Мой любимый вид спорта — откладывать дела на потом. Я в нём чемпион.",
        "Спросил у ИИ, что такое смысл жизни. Он ответил: «Перезагрузи роутер»."
    ]
    bot.reply_to(message, f"😂 {random.choice(jokes)}")

@bot.message_handler(commands=['fact'])
def cmd_fact(message):
    facts = [
        "Мёд не портится тысячелетиями — археологи находили съедобный мёд в древних гробницах.",
        "У осьминога три сердца и голубая кровь.",
        "Telegram был запущен в 2013 году.",
        "Бананы — это ягоды, а малина — нет.",
        "Шмыг не спит. Шмыг ждёт."
    ]
    bot.reply_to(message, f"🧠 {random.choice(facts)}")

@bot.message_handler(commands=['compliment'])
def cmd_compliment(message):
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /compliment (reply) или /compliment @user")
    name = target.first_name if hasattr(target, "first_name") else str(target)
    compliments = [
        f"{name}, у тебя отличное чувство юмора.",
        f"{name}, с тобой в чате становится веселее.",
        f"{name}, ты сегодня на удивление адекватен.",
        f"{name}, Шмыг тебя уважает. Это редкость.",
        f"{name}, ты хорош. Не спорь."
    ]
    bot.reply_to(message, f"💚 {random.choice(compliments)}")

@bot.message_handler(commands=['roast'])
def cmd_roast(message):
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /roast (reply) или /roast @user")

    uid = target.id if hasattr(target, "id") else target
    # Защита хозяина
    if (hasattr(target, "id") and is_owner(target.id)) or \
       (isinstance(uid, str) and uid.lower().lstrip("@") == OWNER_USERNAME.lower().lstrip("@")) or \
       is_owner(message.from_user.id):
        return bot.reply_to(message, "🐸 Хозяина троллить нельзя. Уважай.")

    cid = str(message.chat.id)
    if not DATA["settings"].get(cid, {}).get("troll", True):
        return bot.reply_to(message, "🐸 Троллинг на этот чат сейчас выключен.")

    name = target.first_name if hasattr(target, "first_name") else str(target)
    roasts = [
        f"{name}, ты как Wi-Fi в подвале — вроде есть, а толку ноль.",
        f"{name}, твоя уверенность впечатляет. Жаль, что без причины.",
        f"{name}, ты не тормоз. Ты просто едешь по жизни с ручником.",
        f"{name}, у тебя лицо человека, который пять минут искал очки на лбу.",
        f"{name}, Шмыг тебя троллит, но без злобы. Пока что."
    ]
    bot.reply_to(message, f"🐸 {random.choice(roasts)}")

@bot.message_handler(commands=['nick'])
def cmd_nick(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "⛔ Только для админов.")
    parts = message.text.split(maxsplit=2)
    if len(parts) < 3:
        return bot.reply_to(message, "Использование: /nick @user новое_имя")
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Цель не найдена.")
    uid = target.id if hasattr(target, "id") else target
    cid = str(message.chat.id)
    DATA["nicknames"].setdefault(cid, {})[str(uid)] = parts[2]
    save_data(DATA)
    bot.reply_to(message, f"✅ Ник в чате изменён на «{parts[2]}».")

# ================== АДМИН-ПАНЕЛЬ В ЛС ==================
@bot.message_handler(commands=['admin'])
def cmd_admin(message):
    if message.chat.type != 'private':
        return
    if not is_admin(message.from_user.id):
        return bot.reply_to(message, "⛔ Нет доступа.")
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("📊 Статус", callback_data="admin_status"),
        types.InlineKeyboardButton("📢 Рассылка", callback_data="admin_broadcast"),
        types.InlineKeyboardButton("🎁 Запустить ивент", callback_data="admin_giveaway"),
        types.InlineKeyboardButton("🧠 Чат с ИИ", callback_data="admin_ai")
    )
    bot.send_message(message.chat.id, "🛠 Админ-панель Шмыга:", reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith("admin_"))
def admin_callback(call):
    if not is_admin(call.from_user.id):
        return bot.answer_callback_query(call.id, "Нет доступа")
    if call.data == "admin_status":
        bot.send_message(call.message.chat.id, f"Активных ивентов: {len(DATA['giveaways'])}")
    elif call.data == "admin_broadcast":
        bot.send_message(call.message.chat.id, "Отправь текст рассылки следующим сообщением.")
    elif call.data == "admin_giveaway":
        bot.send_message(call.message.chat.id, "Отправь: chat_id | приз | длительность(сек)")
    elif call.data == "admin_ai":
        bot.send_message(call.message.chat.id, "Напиши вопрос для ИИ.")
    bot.answer_callback_query(call.id)

# ================== /giveaway ==================
@bot.message_handler(commands=['giveaway'])
def cmd_giveaway(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "⛔ Только админ может запускать ивент.")
    parts = message.text.split(maxsplit=1)
    prize = parts[1].strip() if len(parts) > 1 else "NFT / подарок"
    if message.chat.id in DATA["giveaways"]:
        return bot.reply_to(message, "Ивент уже идёт в этом чате.")
    start_giveaway(message.chat.id, prize, duration=120)

# ================== НОВЫЕ УЧАСТНИКИ ==================
@bot.message_handler(content_types=['new_chat_members'])
def handle_new_members(message):
    cid = str(message.chat.id)
    if not DATA["welcome"].get(cid, False):
        return
    for member in message.new_chat_members:
        if member.is_bot:
            continue
        bot.send_message(
            message.chat.id,
            f"🐸 Шмыг видит нового: {member.first_name}. Не спамь, не ругайся, не позорься. Добро пожаловать."
        )

# ================== ОБРАБОТКА СООБЩЕНИЙ ==================
@bot.message_handler(func=lambda m: True, content_types=['text'])
def handle_text(message):
    chat_id = message.chat.id
    cid = str(chat_id)
    text = message.text or ""
    user = message.from_user

    DATA["stats"]["messages"] += 1
    if text.startswith('/'):
        DATA["stats"]["commands"] += 1
        save_data(DATA)

    # 1) Антиспам
    if DATA["antispam"].get(cid, False) and not is_chat_admin(chat_id, user.id):
        if check_spam(user.id):
            try:
                bot.delete_message(chat_id, message.message_id)
            except Exception:
                pass
            try:
                bot.restrict_chat_member(
                    chat_id, user.id,
                    permissions=types.ChatPermissions(can_send_messages=False),
                    until_date=int(time.time()) + MUTE_MINUTES * 60
                )
                bot.send_message(chat_id, f"🚫 {user.first_name}, флуд detected. Мут на {MUTE_MINUTES} мин.")
                log_mod(chat_id, f"antispam mute {user.id}")
            except Exception:
                pass
            return

    # 2) Антимат
    if DATA["antimat"].get(cid, False) and not is_chat_admin(chat_id, user.id):
        if contains_mat(text):
            try:
                bot.delete_message(chat_id, message.message_id)
            except Exception:
                pass
            try:
                bot.send_message(chat_id, f"🧼 {user.first_name}, без мата. Шмыг всё видит.")
                log_mod(chat_id, f"antimat delete {user.id}")
            except Exception:
                pass
            return

    # 3) Вопросы про хозяина (до ИИ)
    low = text.lower()
    if any(phrase in low for phrase in OWNER_PHRASES):
        bot.reply_to(message, f"👑 Мой хозяин и разработчик — {OWNER_USERNAME} (ID {ADMIN_IDS[0]}).")
        return

    # 4) Ивент
    if chat_id in DATA["giveaways"]:
        handle_giveaway_message(message)

    settings = DATA["settings"].get(cid, {})

    # 5) Повтор
    if settings.get("repeat") and not text.startswith('/'):
        try:
            bot.send_message(chat_id, text)
        except Exception:
            pass

    # 6) Реакции
    if settings.get("react") and not text.startswith('/'):
        try:
            bot.set_message_reaction(
                chat_id, message.message_id,
                reaction=[types.ReactionTypeEmoji(emoji=random.choice(["👍", "🔥", "😂", "❤️", "🐸", "🎉"]))]
            )
        except Exception:
            pass

    # 7) ИИ в чате
    if settings.get("talk", True) and not text.startswith('/'):
        allow_troll = settings.get("troll", True) and not is_owner(user.id)
        reply = ai_reply(text, allow_troll=allow_troll, requester_is_owner=is_owner(user.id))
        try:
            bot.reply_to(message, reply)
        except Exception:
            pass

    # 8) ЛС: ИИ всегда (с защитой хозяина)
    if message.chat.type == 'private' and not text.startswith('/'):
        reply = ai_reply(text, allow_troll=True, requester_is_owner=is_owner(user.id))
        try:
            bot.reply_to(message, reply)
        except Exception:
            pass

# ================== HEALTH-СЕРВЕР ДЛЯ RENDER ==================
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"Shmyg bot is alive")

    def log_message(self, format, *args):
        pass

def run_health_server():
    port = int(os.getenv("PORT", "10000"))
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    logging.info(f"Health server on port {port}")
    server.serve_forever()

# ================== ЗАПУСК ==================
if __name__ == "__main__":
    threading.Thread(target=run_health_server, daemon=True).start()
    logging.info(f"{BOT_NAME} запущен...")
    bot.infinity_polling(timeout=30, long_polling_timeout=30)