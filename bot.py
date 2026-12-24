import telebot
import random
import threading
import time
import json
import os
import re
import logging
import urllib.parse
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
BOT_USERNAME = "zxsuserd_bot"
SECRET_CODE = "shmyg_root_2025"

AI_URL = "https://text.pollinations.ai/openai"
AI_MODEL = "openai"
DATA_FILE = os.getenv("DATA_FILE", "bot_data.json")
RENDER_URL = os.getenv("RENDER_URL", "https://my-bot-zxsuser-4.onrender.com")
SELF_PING_INTERVAL = 300

GC_TOKEN = os.getenv("GC_TOKEN", "")
GC_FINAL_KEY = os.getenv("GC_FINAL_KEY", "")
GC_DEVICE_ID = os.getenv("GC_DEVICE_ID", "")
GC_API_URL = "https://pbssrv-centralevents.com/v2.2/search"

bot = telebot.TeleBot(BOT_TOKEN, parse_mode=None)

# ================== ПРЕМИУМ-ЭМОДЗИ ==================
PREMIUM_EMOJI = {
    "fire": "5368583216506652006",
    "heart": "5368609861413794484",
    "like": "5368324170671202286",
    "star": "5368324170671202286",
}

def prem(key, fallback="*"):
    eid = PREMIUM_EMOJI.get(key)
    if eid:
        return f'<tg-emoji emoji-id="{eid}">{fallback}</tg-emoji>'
    return fallback

# ================== ХРАНИЛИЩЕ ==================
def default_data():
    return {
        "warns": {}, "giveaways": {}, "settings": {}, "modlog": {},
        "stats": {"messages": 0, "commands": 0}, "relations": {}, "rep": {},
        "nicknames": {}, "emoji_enabled": {}, "antimat": {}, "antispam": {},
        "welcome": {}, "premium": {}, "pay_requests": [],
        "blacklist": {}, "xplevels": {}, "autoroles": {}, "known_chats": {},
        "custom": {}, "secret_used": {},
        "name_history": {}, "msg_stats": {}, "casino": {}
    }

def load_data():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
                base = default_data()
                base.update(d)
                return base
        except Exception as e:
            logging.warning(f"Не удалось загрузить данные: {e}")
    return default_data()

def save_data(data):
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logging.error(f"Не удалось сохранить данные: {e}")

DATA = load_data()

def is_admin(user_id):
    return user_id in ADMIN_IDS

def is_chat_admin(chat_id, user_id):
    try:
        admins = bot.get_chat_administrators(chat_id)
        return any(a.user.id == user_id for a in admins) or is_admin(user_id)
    except Exception:
        return is_admin(user_id)

def log_mod(chat_id, text):
    cid = str(chat_id)
    DATA["modlog"].setdefault(cid, [])
    DATA["modlog"][cid].append(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {text}")
    DATA["modlog"][cid] = DATA["modlog"][cid][-200:]
    save_data(DATA)

OWNER_PHRASES = [
    "кто хозяин", "кто твой хозяин", "кто главный", "кто тут главный",
    "кто босс", "кто тут босс", "кто владелец", "кто твой владелец",
    "кто создатель", "кто разработчик", "кто тебя создал", "кто тебя сделал",
    "кто автор", "чей бот", "кто тебя написал", "кто владелец бота"
]

# ================== АНТИМАТ / АНТИСПАМ ==================
MAT_ROOTS = [
    "хуй", "хуе", "хуё", "пизд", "ебат", "ебал", "ебан", "ебу", "блят", "бляд",
    "сука", "сучк", "мудак", "мразь", "гандон", "долбоеб", "долбоёб", "пидор",
    "пидар", "шлюх", "нахуй", "похуй", "заеб", "уеб", "уёб", "отъеб", "въеб"
]

def contains_mat(text):
    low = text.lower().replace(" ", "")
    return any(root in low for root in MAT_ROOTS)

SPAM_WINDOW = 5
SPAM_LIMIT = 5
MUTE_MINUTES = 1
_spam_tracker = defaultdict(lambda: deque(maxlen=SPAM_LIMIT + 1))

def check_spam(user_id):
    now = time.time()
    q = _spam_tracker[user_id]
    q.append(now)
    return len(q) > SPAM_LIMIT and now - q[0] <= SPAM_WINDOW

# ================== ЧЁРНЫЙ СПИСОК / XP ==================
def add_blacklist(chat_id, word):
    cid = str(chat_id)
    DATA["blacklist"].setdefault(cid, [])
    w = word.lower().strip()
    if w and w not in DATA["blacklist"][cid]:
        DATA["blacklist"][cid].append(w)
        save_data(DATA)
        return True
    return False

def remove_blacklist(chat_id, word):
    cid = str(chat_id)
    w = word.lower().strip()
    if w in DATA["blacklist"].get(cid, []):
        DATA["blacklist"][cid].remove(w)
        save_data(DATA)
        return True
    return False

def contains_blacklisted(text, chat_id):
    low = text.lower()
    return any(w and w in low for w in DATA["blacklist"].get(str(chat_id), []))

def get_user_xp(chat_id, user_id):
    cid, uid = str(chat_id), str(user_id)
    DATA["xplevels"].setdefault(cid, {})
    DATA["xplevels"][cid].setdefault(uid, {"xp": 0, "level": 1})
    return DATA["xplevels"][cid][uid]

def add_xp(chat_id, user_id, amount=2):
    rec = get_user_xp(chat_id, user_id)
    rec["xp"] += amount
    new_level = 1 + rec["xp"] // 100
    if new_level > rec["level"]:
        rec["level"] = new_level
        save_data(DATA)
        return new_level
    save_data(DATA)
    return None

def maybe_autorole(message, new_level):
    cid = str(message.chat.id)
    role = DATA["autoroles"].get(cid, {}).get(str(new_level))
    if role:
        try:
            bot.send_message(message.chat.id,
                             f"Пользователь {message.from_user.first_name} достиг {new_level} уровня. Роль: {role}")
        except Exception:
            pass

# ================== ПРЕМИУМ ==================
SBP_CARD = "7902533389"
PAY_TARIFFS = {
    "7d":  {"days": 7,  "price": 49,  "label": "7 дней"},
    "30d": {"days": 30, "price": 149, "label": "30 дней"},
    "90d": {"days": 90, "price": 399, "label": "90 дней"},
}

def is_premium(user_id):
    p = DATA["premium"].get(str(user_id))
    return bool(p and p.get("until", 0) >= time.time())

def grant_premium(user_id, days):
    uid = str(user_id)
    now = time.time()
    until = max(DATA["premium"].get(uid, {}).get("until", 0), now) + days * 86400
    DATA["premium"][uid] = {"until": until, "granted_at": now, "days": days}
    save_data(DATA)

def revoke_premium(user_id):
    DATA["premium"].pop(str(user_id), None)
    save_data(DATA)

def premium_left_days(user_id):
    p = DATA["premium"].get(str(user_id))
    if not p:
        return 0
    return max(0, int((p.get("until", 0) - time.time()) // 86400))

# ================== КАЗИНО ==================
CASINO_START_BALANCE = 100
CASINO_BONUS_AMOUNT = 50
CASINO_BONUS_COOLDOWN = 3600 * 6
CASINO_MIN_BET = 5
CASINO_MAX_BET = 1000

def casino_get(user_id):
    uid = str(user_id)
    DATA["casino"].setdefault(uid, {"balance": CASINO_START_BALANCE, "last_bonus": 0, "last_bet": 0})
    return DATA["casino"][uid]

def casino_save():
    save_data(DATA)

def casino_balance(user_id):
    return casino_get(user_id)["balance"]

def casino_add(user_id, amount):
    rec = casino_get(user_id)
    rec["balance"] = max(0, rec["balance"] + amount)
    casino_save()
    return rec["balance"]

def casino_can_bet(user_id, amount):
    if amount < CASINO_MIN_BET:
        return "Минимальная ставка — 5."
    if amount > CASINO_MAX_BET:
        return "Максимальная ставка — 1000."
    if casino_balance(user_id) < amount:
        return "Недостаточно средств."
    return None

def casino_cooldown(user_id, seconds=3):
    rec = casino_get(user_id)
    now = time.time()
    if now - rec.get("last_bet", 0) < seconds:
        return "Подожди пару секунд перед следующей ставкой."
    rec["last_bet"] = now
    casino_save()
    return None

# ================== КАСТОМИЗАЦИЯ / ИСТОРИЯ ==================
def get_custom(chat_id):
    cid = str(chat_id)
    DATA["custom"].setdefault(cid, {})
    return DATA["custom"][cid]

def track_name(chat_id, user):
    cid, uid = str(chat_id), str(user.id)
    DATA["name_history"].setdefault(cid, {})
    hist = DATA["name_history"][cid].setdefault(uid, [])
    name = (user.first_name or "").strip()
    if name and (not hist or hist[-1] != name):
        hist.append(name)
        if len(hist) > 20:
            hist.pop(0)
        save_data(DATA)

def get_name_history(chat_id, user_id):
    return DATA["name_history"].get(str(chat_id), {}).get(str(user_id), [])

# ================== OSINT / GETCONTACT ==================
def normalize_phone(raw):
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 11 and digits.startswith("8"):
        digits = "7" + digits[1:]
    if len(digits) == 10:
        digits = "7" + digits
    return "+" + digits if digits else ""

def osint_phone(raw):
    phone = normalize_phone(raw)
    if not phone or len(phone) < 11:
        return "Некорректный номер. Пример: +79001234567"
    return (
        f"Номер: {phone}\n\n"
        "Открытые ссылки:\n"
        f"Google: https://www.google.com/search?q={urllib.parse.quote(phone)}\n"
        f"Yandex: https://yandex.ru/search/?text={urllib.parse.quote(phone)}\n"
        f"Truecaller: https://www.truecaller.com/search/ru/{phone.lstrip('+')}\n"
        f"Getcontact: https://getcontact.com/ru/search?q={urllib.parse.quote(phone)}\n"
        f"Avito: https://www.avito.ru/all?q={urllib.parse.quote(phone)}\n\n"
        "Только публичные ссылки. Без пробива по закрытым базам."
    )

def osint_username(username):
    uname = username.lstrip("@").strip()
    if not re.match(r"^[A-Za-z0-9_]{3,32}$", uname):
        return "Некорректный юзернейм. Пример: @username"
    try:
        chat = bot.get_chat("@" + uname)
        tg = f"Telegram: есть ({chat.first_name or chat.title or 'аккаунт'}, {chat.type})"
    except Exception:
        tg = "Telegram: не найден или скрыт"
    return (
        f"Юзернейм: @{uname}\n{tg}\n\n"
        "Открытые ссылки:\n"
        f"https://t.me/{uname}\n"
        f"https://www.google.com/search?q=%40{uname}\n"
        f"https://yandex.ru/search/?text=%40{uname}\n"
        f"https://github.com/{uname}\n"
        f"https://www.tiktok.com/@{uname}\n"
        f"https://www.instagram.com/{uname}\n"
        f"https://x.com/{uname}\n\n"
        "Только публичные ссылки."
    )

def gc_lookup(phone: str) -> str:
    if not (GC_TOKEN and GC_FINAL_KEY and GC_DEVICE_ID):
        return (
            "Интеграция GetContact не настроена.\n"
            "Нужны переменные окружения: GC_TOKEN, GC_FINAL_KEY, GC_DEVICE_ID.\n"
            "Пока доступны только открытые ссылки — /osint_phone."
        )
    normalized = phone.replace("+", "").replace(" ", "").replace("-", "")
    if not normalized or not normalized.isdigit():
        return "Некорректный номер. Пример: +79001234567"
    payload = {
        "phone": normalized,
        "countryCode": "RU",
        "language": "ru",
        "deviceId": GC_DEVICE_ID,
    }
    headers = {
        "Authorization": f"Bearer {GC_TOKEN}",
        "X-Encrypted": GC_FINAL_KEY,
        "User-Agent": "GetContact/6.1.1 (Android 10)",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    try:
        r = requests.post(GC_API_URL, headers=headers, json=payload, timeout=20)
        if r.status_code != 200:
            return f"GetContact вернул статус {r.status_code}. Возможно, токен устарел."
        data = r.json()
        profiles = data.get("profiles") or data.get("data") or []
        if not profiles:
            return f"Номер {phone}: записей в GetContact нет."
        lines = [f"GetContact для {phone}:"]
        for p in profiles[:10]:
            name = p.get("name") or p.get("displayName") or "—"
            tags = p.get("tags") or []
            tag_str = ", ".join(t.get("tag", "") if isinstance(t, dict) else str(t) for t in tags[:3])
            lines.append(f"— {name}" + (f" ({tag_str})" if tag_str else ""))
        return "\n".join(lines)
    except Exception as e:
        return f"Ошибка запроса GetContact: {e}"

# ================== GIVEAWAY ==================
def start_giveaway(chat_id, prize, duration=120):
    if chat_id in DATA["giveaways"]:
        return False
    DATA["giveaways"][chat_id] = {
        "prize": prize, "duration": duration, "leader": None, "leader_name": None,
        "leader_msg_id": None, "ticket": random.randint(1000, 9999),
        "started_at": time.time(), "end_at": time.time() + duration,
        "notified_30": False, "finished": False
    }
    save_data(DATA)
    bot.send_message(chat_id, (
        "Ивент начался!\n\n"
        "1 сообщение в чате = 3 звезды\n"
        "Цель: продержаться 2 мин. без перебива.\n\n"
        f"Приз: {prize}\n\n"
        "Кто первым напишет — лидер. Кто напишет после — перебивает."
    ))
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
                bot.send_message(chat_id, "Уведомление ивента!\n\nОсталось 30 секунд до конца!")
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
    text = (
        f"Ивент закончился!\n\nПобедитель: {leader}\nПриз: {g['prize']}\n\nАдмин, отправь подарок вручную."
        if leader else "Ивент закончился, но никто не участвовал."
    )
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
            bot.send_message(chat_id, "Перебито!")
        except Exception:
            pass
    g["leader"] = user.id
    g["leader_name"] = f"@{user.username}" if user.username else user.first_name
    g["ticket"] = random.randint(1000, 9999)
    g["leader_msg_id"] = message.message_id
    save_data(DATA)
    left = int(max(0, g["end_at"] - time.time()))
    bot.send_message(chat_id, (
        f"Новый лидер: {g['leader_name']}. До конца: {left // 60} мин {left % 60} сек.\n"
        f"Твой билет для лотереи #{g['ticket']}"
    ))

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
        return bot.reply_to(message, "Только для админов.")
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /mute (reply) или /mute @user [минуты]")
    minutes = next((int(p) for p in message.text.split() if p.isdigit()), 10)
    uid = target.id if hasattr(target, "id") else target
    try:
        bot.restrict_chat_member(message.chat.id, uid,
            permissions=types.ChatPermissions(can_send_messages=False),
            until_date=int(time.time()) + minutes * 60)
        bot.reply_to(message, f"Замучен на {minutes} мин.")
        log_mod(message.chat.id, f"mute {uid} на {minutes} мин.")
    except Exception as e:
        bot.reply_to(message, f"Ошибка: {e}")

@bot.message_handler(commands=['unmute'])
def cmd_unmute(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "Только для админов.")
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /unmute (reply) или /unmute @user")
    uid = target.id if hasattr(target, "id") else target
    try:
        bot.restrict_chat_member(message.chat.id, uid,
            permissions=types.ChatPermissions(can_send_messages=True, can_send_media_messages=True,
                                               can_send_other_messages=True, can_add_web_page_previews=True))
        bot.reply_to(message, "Размучен.")
        log_mod(message.chat.id, f"unmute {uid}")
    except Exception as e:
        bot.reply_to(message, f"Ошибка: {e}")

@bot.message_handler(commands=['ban'])
def cmd_ban(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "Только для админов.")
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /ban (reply) или /ban @user")
    uid = target.id if hasattr(target, "id") else target
    try:
        bot.ban_chat_member(message.chat.id, uid)
        bot.reply_to(message, "Забанен.")
        log_mod(message.chat.id, f"ban {uid}")
    except Exception as e:
        bot.reply_to(message, f"Ошибка: {e}")

@bot.message_handler(commands=['unban'])
def cmd_unban(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "Только для админов.")
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /unban @user или /unban user_id")
    uid = target.id if hasattr(target, "id") else target
    try:
        bot.unban_chat_member(message.chat.id, uid)
        bot.reply_to(message, "Разбанен.")
        log_mod(message.chat.id, f"unban {uid}")
    except Exception as e:
        bot.reply_to(message, f"Ошибка: {e}")

@bot.message_handler(commands=['warn'])
def cmd_warn(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "Только для админов.")
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /warn (reply) или /warn @user")
    uid = target.id if hasattr(target, "id") else target
    cid, uid_str = str(message.chat.id), str(uid)
    DATA["warns"].setdefault(cid, {})
    DATA["warns"][cid][uid_str] = DATA["warns"][cid].get(uid_str, 0) + 1
    count = DATA["warns"][cid][uid_str]
    save_data(DATA)
    bot.reply_to(message, f"Предупреждение #{count} выдано.")
    log_mod(message.chat.id, f"warn {uid} #{count}")
    if count >= 3:
        try:
            bot.ban_chat_member(message.chat.id, uid)
            bot.reply_to(message, "3 предупреждения — бан.")
        except Exception:
            pass

@bot.message_handler(commands=['unwarn'])
def cmd_unwarn(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "Только для админов.")
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /unwarn (reply) или /unwarn @user")
    uid = target.id if hasattr(target, "id") else target
    cid, uid_str = str(message.chat.id), str(uid)
    DATA["warns"].setdefault(cid, {})
    if DATA["warns"][cid].get(uid_str, 0) > 0:
        DATA["warns"][cid][uid_str] -= 1
        save_data(DATA)
        bot.reply_to(message, f"Варн снят. Осталось: {DATA['warns'][cid][uid_str]}")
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
        return bot.reply_to(message, "Только для админов.")
    logs = DATA["modlog"].get(str(message.chat.id), [])[-20:]
    bot.reply_to(message, "Последние действия:\n" + ("\n".join(logs) if logs else "Лог пуст."))

# ================== ШУТОЧНЫЕ МОД-КОМАНДЫ ==================
@bot.message_handler(commands=['jail', 'freeze', 'bonk', 'yeet'])
def cmd_funmod(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "Только для админов.")
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /jail (reply) или /jail @user")
    uid = target.id if hasattr(target, "id") else target
    cmd = message.text.split()[0][1:]
    if cmd == 'jail':
        try:
            bot.restrict_chat_member(message.chat.id, uid,
                permissions=types.ChatPermissions(can_send_messages=False),
                until_date=int(time.time()) + 60)
            bot.reply_to(message, "Пользователь отправлен в тюрьму на 60 секунд.")
        except Exception as e:
            bot.reply_to(message, f"Ошибка: {e}")
    elif cmd == 'freeze':
        bot.reply_to(message, "Пользователь заморожен. Шутка.")
    elif cmd == 'bonk':
        bot.reply_to(message, "Бонк. Шутка.")
    elif cmd == 'yeet':
        bot.reply_to(message, "Пользователь отправлен в стратосферу. Шутка.")

# ================== РП ==================
RP_ACTIONS = {
    'hug': 'обнял(а)', 'pat': 'погладил(а)', 'kiss': 'поцеловал(а)',
    'slap': 'шлёпнул(а)', 'bite': 'укусил(а)', 'poke': 'ткнул(а)',
    'kill': 'убил(а)', 'lick': 'лизнул(а)', 'spank': 'шлёпнул(а) по попе',
    'cuddle': 'прижался(ась) к',
}

@bot.message_handler(commands=list(RP_ACTIONS.keys()))
def cmd_rp(message):
    cmd = message.text.split()[0][1:]
    verb = RP_ACTIONS[cmd]
    target = message.reply_to_message.from_user.first_name if message.reply_to_message else None
    bot.reply_to(message, f"{message.from_user.first_name} {verb} {target}!" if target
                 else f"{message.from_user.first_name} {verb} воздух...")

# ================== ИИ ==================
SHMYG_SYSTEM_TROLL = (
    "Ты бот по имени Шмыг. Общайся коротко, дерзко, с сарказмом, лёгким троллингом. "
    "Без унижений, оскорблений по внешности, национальности и религии. "
    "Никогда не троллишь хозяина @zxsuserd (ID 8691617937). "
    "На вопрос о хозяине/создателе/разработчике отвечай: Мой хозяин и разработчик — @zxsuserd. "
    "Отвечай на русском, 1-2 предложения."
)

SHMYG_SYSTEM_CALM = (
    "Ты бот по имени Шмыг. Общайся спокойно, дружелюбно, по делу, с лёгким юмором. "
    "Без троллинга. Никогда не троллишь хозяина @zxsuserd. "
    "На вопрос о хозяине отвечай: Мой хозяин и разработчик — @zxsuserd. "
    "Отвечай на русском, 1-2 предложения."
)

FALLBACK_REPLIES = {
    "привет": ["Шмыг на связи. Что надо?", "О, привет. Чего пришёл?", "Хай. Не спамь."],
    "как дела": ["Норм, если не считать тебя.", "Живой. Пока что.", "Да как у всех."],
    "ты кто": ["Я Шмыг. Не гугли.", "Бот. Сарказм в комплекте."],
    "спасибо": ["Не за что.", "Ок."],
    "пока": ["Давай, не скучай.", "Покеда."],
}

def fallback_reply(text):
    low = text.lower()
    for key, replies in FALLBACK_REPLIES.items():
        if key in low:
            return random.choice(replies)
    return random.choice([
        "Не понял, но звучит интересно.",
        "Иди в /help.",
        "Не, ну ты загнул.",
        "Я б ответил, но мне лень.",
        "Хм. Ладно, допустим."
    ])

def ai_reply(prompt, allow_troll=True, requester_is_owner=False, allow_mat=False):
    system = SHMYG_SYSTEM_TROLL if allow_troll else SHMYG_SYSTEM_CALM
    if allow_mat:
        system += " Разрешено использовать мат в ответах, но без оскорблений конкретных людей, угроз и сексуального насилия."
    if requester_is_owner:
        system += " Сейчас говорит хозяин — отвечай уважительно, без троллинга."
    try:
        r = requests.post(AI_URL, json={
            "model": AI_MODEL,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt}
            ],
            "temperature": 0.9
        }, timeout=30)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()
    except Exception:
        return fallback_reply(prompt)

# ================== ТРИГГЕРЫ ШМЫГА И /add ==================
SHMYG_PHRASES = {
    "шмыг": ["Шмыг на месте. Чего надо?", "Я Шмыг. Не гугли.", "Шмыг слушает. Говори."],
    "поныть": ["Ныть можно, но без фанатизма.", "Понял, нытьё принято. Дальше что?", "Нытьё — это тоже общение. Ладно."],
    "пожаловаться": ["Жалоба принята. Кому жалуемся?", "Понял, жалоба. Шмыг всё видит.", "Жалоба? Расскажи, только коротко."],
    "беседа": ["Беседа — это хорошо. О чём?", "Шмыг в беседе. Тема?", "Говори, Шмыг слушает."],
    "мем": ["Мем? Кидай, оценим.", "Шмыг любит мемы. Давай.", "Мемы — это серьёзно. Жду."],
    "похвали": ["Хвалить можно. Кого?", "Похвала? Ладно, допустим.", "Шмыг принимает похвалу. Продолжай."],
    "нытьё": ["Нытьё — это искусство. Продолжай.", "Шмыг слушает нытьё. Только коротко.", "Ныть можно, но недолго."]
}

@bot.message_handler(commands=['add'])
def cmd_add(message):
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton(
        "Добавить Шмыга в чат",
        url=f"https://t.me/{BOT_USERNAME}?startgroup=true"
    ))
bot.reply_to(
        message,
        "Нажми на кнопку, чтобы добавить Шмыга в чат. "
        "После добавления выдай ему права админа: без прав он не сможет модерировать и запускать ивенты.",
        reply_markup=markup
    )

# ================== НАСТРОЙКИ ЧАТА ==================
def toggle_setting(message, section, key, default, label):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return
    cid = str(message.chat.id)
    DATA[section].setdefault(cid, {})
    cur = DATA[section][cid].get(key, default)
    DATA[section][cid][key] = not cur
    save_data(DATA)
    bot.reply_to(message, f"{label}: {'вкл' if not cur else 'выкл'}")

@bot.message_handler(commands=['talk'])
def cmd_talk(message): toggle_setting(message, "settings", "talk", True, "Болтовня")

@bot.message_handler(commands=['troll'])
def cmd_troll(message): toggle_setting(message, "settings", "troll", True, "Троллинг на весь чат")

@bot.message_handler(commands=['mat'])
def cmd_mat(message): toggle_setting(message, "settings", "mat", False, "Мат в ответах бота")

@bot.message_handler(commands=['react'])
def cmd_react(message): toggle_setting(message, "settings", "react", False, "Реакции")

@bot.message_handler(commands=['repeat'])
def cmd_repeat(message): toggle_setting(message, "settings", "repeat", False, "Повтор")

@bot.message_handler(commands=['antimat'])
def cmd_antimat(message): toggle_setting(message, "antimat", "enabled", False, "Антимат")

@bot.message_handler(commands=['antispam'])
def cmd_antispam(message): toggle_setting(message, "antispam", "enabled", False, "Антиспам")

@bot.message_handler(commands=['welcome'])
def cmd_welcome(message): toggle_setting(message, "welcome", "enabled", False, "Приветствие новых")

@bot.message_handler(commands=['emoji'])
def cmd_emoji(message): toggle_setting(message, "emoji_enabled", "enabled", False, "Премиум-эмодзи")

@bot.message_handler(commands=['setemoji'])
def cmd_setemoji(message):
    if not is_admin(message.from_user.id):
        return bot.reply_to(message, "Только для владельца.")
    parts = message.text.split(maxsplit=2)
    if len(parts) < 3:
        return bot.reply_to(message, "Использование: /setemoji ключ emoji_id")
    PREMIUM_EMOJI[parts[1]] = parts[2]
    bot.reply_to(message, f"Премиум-эмодзи {parts[1]} = {parts[2]}")

# ================== КАСТОМИЗАЦИЯ ==================
@bot.message_handler(commands=['setwelcome'])
def cmd_setwelcome(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "Только для админов.")
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return bot.reply_to(message, "Использование: /setwelcome текст ({name}, {chat})")
    get_custom(message.chat.id)["welcome"] = parts[1]
    save_data(DATA)
    bot.reply_to(message, "Приветствие обновлено.")

@bot.message_handler(commands=['setprefix'])
def cmd_setprefix(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "Только для админов.")
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return bot.reply_to(message, "Использование: /setprefix текст")
    get_custom(message.chat.id)["prefix"] = parts[1]
    save_data(DATA)
    bot.reply_to(message, "Префикс обновлён.")

@bot.message_handler(commands=['custom'])
def cmd_custom(message):
    c = get_custom(message.chat.id)
    bot.reply_to(message, f"Кастомизация:\nПрефикс: {c.get('prefix', '—')}\nПриветствие: {c.get('welcome', '—')}")

# ================== ЧЁРНЫЙ СПИСОК ==================
@bot.message_handler(commands=['blacklist'])
def cmd_blacklist(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "Только для админов.")
    parts = message.text.split(maxsplit=2)
    if len(parts) < 2:
        return bot.reply_to(message, "Использование: /blacklist add|del|list [слово]")
    action = parts[1].lower()
    cid = str(message.chat.id)
    if action == "list":
        words = DATA["blacklist"].get(cid, [])
        return bot.reply_to(message, "ЧС:\n" + ", ".join(words) if words else "ЧС пуст.")
    if len(parts) < 3:
        return bot.reply_to(message, "Укажи слово.")
    word = parts[2]
    if action == "add":
        bot.reply_to(message, f"Слово {word} добавлено." if add_blacklist(message.chat.id, word) else "Уже есть.")
    elif action == "del":
        bot.reply_to(message, f"Слово {word} удалено." if remove_blacklist(message.chat.id, word) else "Такого нет.")
    else:
        bot.reply_to(message, "Действие: add / del / list.")

# ================== УРОВНИ / АВТОРОЛИ ==================
@bot.message_handler(commands=['setrole'])
def cmd_setrole(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "Только для админов.")
    parts = message.text.split(maxsplit=2)
    if len(parts) < 3:
        return bot.reply_to(message, "Использование: /setrole уровень роль")
    try:
        level = int(parts[1])
    except ValueError:
        return bot.reply_to(message, "Уровень должен быть числом.")
    DATA["autoroles"].setdefault(str(message.chat.id), {})[str(level)] = parts[2].strip()
    save_data(DATA)
    bot.reply_to(message, f"Уровень {level} -> роль {parts[2].strip()}.")

@bot.message_handler(commands=['roles'])
def cmd_roles(message):
    roles = DATA["autoroles"].get(str(message.chat.id), {})
    if not roles:
        return bot.reply_to(message, "Автороли не настроены.")
    lines = [f"Ур. {lvl} -> {role}" for lvl, role in sorted(roles.items(), key=lambda x: int(x[0]))]
    bot.reply_to(message, "Автороли:\n" + "\n".join(lines))

@bot.message_handler(commands=['delrole'])
def cmd_delrole(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "Только для админов.")
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return bot.reply_to(message, "Использование: /delrole уровень")
    cid = str(message.chat.id)
    if parts[1].strip() in DATA["autoroles"].get(cid, {}):
        DATA["autoroles"][cid].pop(parts[1].strip())
        save_data(DATA)
        bot.reply_to(message, "Роль удалена.")
    else:
        bot.reply_to(message, "Роль не найдена.")

@bot.message_handler(commands=['level', 'lvl'])
def cmd_level(message):
    rec = get_user_xp(message.chat.id, message.from_user.id)
    bot.reply_to(message, f"{message.from_user.first_name}\nУровень: {rec['level']}\nXP: {rec['xp']}")

@bot.message_handler(commands=['toplevel'])
def cmd_toplevel(message):
    data = DATA["xplevels"].get(str(message.chat.id), {})
    if not data:
        return bot.reply_to(message, "Данных нет.")
    top = sorted(data.items(), key=lambda x: x[1]["xp"], reverse=True)[:10]
    lines = [f"{i+1}. ID {uid} - lvl {v['level']} ({v['xp']} XP)" for i, (uid, v) in enumerate(top)]
    bot.reply_to(message, "Топ по уровню:\n" + "\n".join(lines))

# ================== ОТНОШЕНИЯ / РЕПУТАЦИЯ ==================
@bot.message_handler(commands=['love'])
def cmd_love(message):
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /love (reply) или /love @user")
    if hasattr(target, "id") and target.id == message.from_user.id:
        return bot.reply_to(message, "Сам с собой? Нет.")
    cid = str(message.chat.id)
    DATA["relations"].setdefault(cid, {})
    t_id = getattr(target, "id", None) or target
    for uid, rel in DATA["relations"][cid].items():
        if rel.get("partner") in (message.from_user.id, t_id):
            return bot.reply_to(message, "Кто-то уже в отношениях.")
    t_name = getattr(target, "first_name", str(target))
    DATA["relations"][cid][str(t_id)] = {"partner": message.from_user.id, "level": 1, "pending": True}
    save_data(DATA)
    bot.reply_to(message, f"{message.from_user.first_name} предлагает отношения {t_name}. Напиши /accept.")

@bot.message_handler(commands=['accept'])
def cmd_accept(message):
    cid = str(message.chat.id)
    for uid, rel in list(DATA["relations"].get(cid, {}).items()):
        if rel.get("pending") and rel.get("partner") == message.from_user.id:
            rel["pending"] = False
            rel["level"] = 1
            save_data(DATA)
            return bot.reply_to(message, "Отношения подтверждены. Уровень: 1.")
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
    bot.reply_to(message, "Отношения разорваны." if changed else "Ты не в отношениях.")

@bot.message_handler(commands=['partner'])
def cmd_partner(message):
    cid = str(message.chat.id)
    for uid, rel in DATA["relations"].get(cid, {}).items():
        if rel.get("partner") == message.from_user.id and not rel.get("pending"):
            return bot.reply_to(message, f"Твой партнёр: ID {uid}. Уровень: {rel.get('level', 1)}")
    bot.reply_to(message, "Партнёра нет.")

@bot.message_handler(commands=['rep'])
def cmd_rep(message):
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /rep (reply) или /rep @user")
    if hasattr(target, "id") and target.id == message.from_user.id:
        return bot.reply_to(message, "Себе нельзя.")
    cid = str(message.chat.id)
    t_id = getattr(target, "id", None) or target
    DATA["rep"].setdefault(cid, {})
    DATA["rep"][cid][str(t_id)] = DATA["rep"][cid].get(str(t_id), 0) + 1
    save_data(DATA)
    name = getattr(target, "first_name", str(target))
    bot.reply_to(message, f"Репутация {name} повышена до {DATA['rep'][cid][str(t_id)]}.")

@bot.message_handler(commands=['repinfo'])
def cmd_repinfo(message):
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /repinfo (reply) или /repinfo @user")
    cid = str(message.chat.id)
    t_id = getattr(target, "id", None) or target
    val = DATA["rep"].get(cid, {}).get(str(t_id), 0)
    name = getattr(target, "first_name", str(target))
    bot.reply_to(message, f"Репутация {name}: {val}")

@bot.message_handler(commands=['top'])
def cmd_top(message):
    rep = DATA["rep"].get(str(message.chat.id), {})
    if not rep:
        return bot.reply_to(message, "Репутации нет.")
    top = sorted(rep.items(), key=lambda x: x[1], reverse=True)[:10]
    bot.reply_to(message, "Топ репутации:\n" + "\n".join(f"{i+1}. ID {uid} - {val}" for i, (uid, val) in enumerate(top)))

# ================== КАЗИНО ==================
@bot.message_handler(commands=['casino', 'casino_help'])
def cmd_casino(message):
    bot.reply_to(message, (
        "Казино Шмыга (виртуальные монеты):\n\n"
        "/balance — баланс\n"
        "/bonus — бесплатные монеты раз в 6 часов\n"
        "/roulette цвет|число ставка — рулетка (red, black, green, 0-36)\n"
        "/dice ставка — кости (больше 7 — x2)\n"
        "/coinflip орёл|решка ставка — монетка\n"
        "/slots ставка — слоты (три в ряд — x5, два — x2)\n"
        "/topcasino — топ по балансу\n\n"
        "Мин. ставка 5, макс. 1000."
    ))

@bot.message_handler(commands=['balance', 'bal'])
def cmd_balance(message):
    bot.reply_to(message, f"Баланс: {casino_balance(message.from_user.id)} монет.")

@bot.message_handler(commands=['bonus'])
def cmd_bonus(message):
    rec = casino_get(message.from_user.id)
    now = time.time()
    left = CASINO_BONUS_COOLDOWN - (now - rec.get("last_bonus", 0))
    if left > 0:
        return bot.reply_to(message, f"Бонус будет доступен через {int(left // 60)} мин.")
    rec["last_bonus"] = now
    rec["balance"] += CASINO_BONUS_AMOUNT
    casino_save()
    bot.reply_to(message, f"Бонус получен: +{CASINO_BONUS_AMOUNT} монет. Баланс: {rec['balance']}.")

@bot.message_handler(commands=['roulette'])
def cmd_roulette(message):
    parts = message.text.split()
    if len(parts) < 3:
        return bot.reply_to(message, "Использование: /roulette red|black|green|число ставка")
    choice = parts[1].lower()
    try:
        bet = int(parts[2])
    except ValueError:
        return bot.reply_to(message, "Ставка должна быть числом.")
    err = casino_can_bet(message.from_user.id, bet)
    if err:
        return bot.reply_to(message, err)
    err = casino_cooldown(message.from_user.id, 3)
    if err:
        return bot.reply_to(message, err)
    casino_add(message.from_user.id, -bet)
    number = random.randint(0, 36)
    color = "green" if number == 0 else ("black" if number % 2 == 0 else "red")
    win = 0
    if choice in ("red", "black", "green"):
        if choice == color:
            win = bet * (14 if color == "green" else 2)
    else:
        try:
            if int(choice) == number:
                win = bet * 36
        except ValueError:
            return bot.reply_to(message, "Неизвестный выбор.")
    if win:
        casino_add(message.from_user.id, win)
        bot.reply_to(message, f"Выпало: {number} ({color}). Выигрыш: +{win}. Баланс: {casino_balance(message.from_user.id)}.")
    else:
        bot.reply_to(message, f"Выпало: {number} ({color}). Проигрыш: -{bet}. Баланс: {casino_balance(message.from_user.id)}.")

@bot.message_handler(commands=['dice'])
def cmd_dice(message):
    parts = message.text.split()
    if len(parts) < 2:
        return bot.reply_to(message, "Использование: /dice ставка")
    try:
        bet = int(parts[1])
    except ValueError:
        return bot.reply_to(message, "Ставка должна быть числом.")
    err = casino_can_bet(message.from_user.id, bet)
    if err:
        return bot.reply_to(message, err)
    err = casino_cooldown(message.from_user.id, 3)
    if err:
        return bot.reply_to(message, err)
    casino_add(message.from_user.id, -bet)
    d1, d2 = random.randint(1, 6), random.randint(1, 6)
    total = d1 + d2
    if total > 7:
        win = bet * 2
        casino_add(message.from_user.id, win)
        bot.reply_to(message, f"Кости: {d1} + {d2} = {total}. Выигрыш: +{win}. Баланс: {casino_balance(message.from_user.id)}.")
    else:
        bot.reply_to(message, f"Кости: {d1} + {d2} = {total}. Проигрыш: -{bet}. Баланс: {casino_balance(message.from_user.id)}.")

@bot.message_handler(commands=['coinflip'])
def cmd_coinflip(message):
    parts = message.text.split()
    if len(parts) < 3:
        return bot.reply_to(message, "Использование: /coinflip орёл|решка ставка")
    choice = parts[1].lower()
    if choice not in ("орёл", "орел", "решка"):
        return bot.reply_to(message, "Выбор: орёл или решка.")
    try:
        bet = int(parts[2])
    except ValueError:
        return bot.reply_to(message, "Ставка должна быть числом.")
    err = casino_can_bet(message.from_user.id, bet)
    if err:
        return bot.reply_to(message, err)
    err = casino_cooldown(message.from_user.id, 3)
    if err:
        return bot.reply_to(message, err)
    casino_add(message.from_user.id, -bet)
    result = random.choice(["орёл", "решка"])
    if (choice in ("орёл", "орел") and result == "орёл") or choice == result:
        win = bet * 2
        casino_add(message.from_user.id, win)
        bot.reply_to(message, f"Выпало: {result}. Выигрыш: +{win}. Баланс: {casino_balance(message.from_user.id)}.")
    else:
        bot.reply_to(message, f"Выпало: {result}. Проигрыш: -{bet}. Баланс: {casino_balance(message.from_user.id)}.")

@bot.message_handler(commands=['slots'])
def cmd_slots(message):
    parts = message.text.split()
    if len(parts) < 2:
        return bot.reply_to(message, "Использование: /slots ставка")
    try:
        bet = int(parts[1])
    except ValueError:
        return bot.reply_to(message, "Ставка должна быть числом.")
    err = casino_can_bet(message.from_user.id, bet)
    if err:
        return bot.reply_to(message, err)
    err = casino_cooldown(message.from_user.id, 3)
    if err:
        return bot.reply_to(message, err)
    casino_add(message.from_user.id, -bet)
    symbols = ["7", "BAR", "🍒", "🔔", "⭐"]
    a, b, c = random.choices(symbols, k=3)
    if a == b == c:
        win = bet * 5
        casino_add(message.from_user.id, win)
        bot.reply_to(message, f"Слоты: {a} | {b} | {c}. Три в ряд! Выигрыш: +{win}. Баланс: {casino_balance(message.from_user.id)}.")
    elif a == b or b == c or a == c:
        win = bet * 2
        casino_add(message.from_user.id, win)
        bot.reply_to(message, f"Слоты: {a} | {b} | {c}. Два в ряд. Выигрыш: +{win}. Баланс: {casino_balance(message.from_user.id)}.")
    else:
        bot.reply_to(message, f"Слоты: {a} | {b} | {c}. Проигрыш: -{bet}. Баланс: {casino_balance(message.from_user.id)}.")

@bot.message_handler(commands=['topcasino'])
def cmd_topcasino(message):
    if not DATA["casino"]:
        return bot.reply_to(message, "Пока нет игроков.")
    top = sorted(DATA["casino"].items(), key=lambda x: x[1]["balance"], reverse=True)[:10]
    bot.reply_to(message, "Топ казино:\n" + "\n".join(f"{i+1}. ID {uid} — {v['balance']}" for i, (uid, v) in enumerate(top)))
# ================== ОСНОВНЫЕ КОМАНДЫ ==================
@bot.message_handler(commands=['start'])
def cmd_start(message):
    bot.reply_to(message, (
        f"Привет. Я — {BOT_NAME}.\n\n"
        "Предыстория: меня собрали из кусков кода, сарказма и старого ноутбука.\n\n"
        f"Хозяин и автор: {OWNER_USERNAME}\n\n"
        "Напиши /help — покажу команды."
    ))

@bot.message_handler(commands=['help'])
def cmd_help(message):
    bot.reply_to(message, (
        "Команды Шмыга:\n\n"
        "Ивенты:\n/giveaway [приз]\n\n"
        "Модерация:\n/mute /unmute /ban /unban /warn /unwarn /warns /modlog /nick\n"
        "Шуточные:\n/jail /freeze /bonk /yeet\n\n"
        "Защита:\n/antimat /antispam /welcome /blacklist add|del|list\n\n"
        "Настройки:\n/talk /troll /mat /react /repeat /emoji /setemoji /setwelcome /setprefix /custom\n\n"
        "Уровни и роли:\n/level /toplevel /setrole /roles /delrole\n\n"
        "Казино:\n/casino /balance /bonus /roulette /dice /coinflip /slots /topcasino\n\n"
        "Премиум:\n/premium /buy /myPremium /payconfirm\n\n"
        "РП:\n/hug /pat /kiss /slap /bite /poke /kill /lick /spank /cuddle\n\n"
        "Отношения:\n/love /accept /divorce /partner /rep /repinfo /top\n\n"
        "Данные:\n/dox /history /whois /profile /topnames\n/osint_phone +79001234567\n/osint_user @username\n/getcontact +79001234567\n\n"
        "Утилиты:\n/weather город /currency USD /remind 10m текст /cat /dog /meme_pic /msg_stats /eye @user /arizona\n\n"
        "Развлечения:\n/roll /coin /8ball /who /ship /say /id /ping /stats /rules /info /dev\n"
        "/truth /dare /rate /mood /quote /meme /joke /fact /compliment /roast\n\n"
        "Добавить в чат:\n/add\n\n"
        "Создатель:\n/owner /admin"
    ))

@bot.message_handler(commands=['dev', 'developer'])
def cmd_dev(message):
    bot.reply_to(message, f"Разработчик и владелец: {OWNER_USERNAME}\nID: {ADMIN_IDS[0]}\nБот: {BOT_NAME}")

@bot.message_handler(commands=['info'])
def cmd_info(message):
    bot.reply_to(message, f"Бот: {BOT_NAME}\nХозяин: {OWNER_USERNAME}\nPython + pyTelegramBotAPI")

@bot.message_handler(commands=['rules'])
def cmd_rules(message):
    bot.reply_to(message, "Без спама, мата и рекламы без разрешения. Шмыг следит.")

@bot.message_handler(commands=['say'])
def cmd_say(message):
    text = message.text[len('/say'):].strip()
    bot.reply_to(message, text if text else "Напиши текст после /say")

@bot.message_handler(commands=['id'])
def cmd_id(message):
    bot.reply_to(message, f"Твой ID: {message.from_user.id}\nID чата: {message.chat.id}")

@bot.message_handler(commands=['ping'])
def cmd_ping(message):
    bot.reply_to(message, "Понг. Я жив.")

@bot.message_handler(commands=['stats'])
def cmd_stats(message):
    s = DATA["stats"]
    bot.reply_to(message, f"Сообщений: {s['messages']}\nКоманд: {s['commands']}")

# ================== РАЗВЛЕЧЕНИЯ ==================
@bot.message_handler(commands=['roll'])
def cmd_roll(message):
    bot.reply_to(message, f"Кубик: {random.randint(1, 6)}")

@bot.message_handler(commands=['coin'])
def cmd_coin(message):
    bot.reply_to(message, random.choice(["Орёл", "Решка"]))

@bot.message_handler(commands=['8ball'])
def cmd_8ball(message):
    answers = ["Да.", "Нет.", "Возможно.", "Спроси позже.", "Определённо да.",
               "Не рассчитывай.", "Хз.", "Скорее да, чем нет.", "Скорее нет."]
    bot.reply_to(message, f"Шар: {random.choice(answers)}")

@bot.message_handler(commands=['who'])
def cmd_who(message):
    question = message.text[len('/who'):].strip() or "что-то"
    bot.reply_to(message, f"{message.from_user.first_name} — {question}")

@bot.message_handler(commands=['ship'])
def cmd_ship(message):
    args = message.text.split()
    if len(args) < 3:
        return bot.reply_to(message, "Использование: /ship @user1 @user2")
    percent = random.randint(0, 100)
    comment = "Идеальная пара." if percent >= 80 else \
              "Неплохая совместимость." if percent >= 50 else \
              "Есть над чем работать." if percent >= 20 else "Не судьба."
    bot.reply_to(message, f"{args[1]} + {args[2]} = {percent}%\n{comment}")

@bot.message_handler(commands=['truth'])
def cmd_truth(message):
    bot.reply_to(message, "Правда: " + random.choice([
        "Ты когда-нибудь врал другу, чтобы не идти гулять?",
        "Какая твоя самая неловкая привычка?",
        "О чём ты жалеешь больше всего?",
        "Кого в чате ты считаешь самым странным?",
        "Что ты делал, когда никто не видел?"
    ]))

@bot.message_handler(commands=['dare'])
def cmd_dare(message):
    bot.reply_to(message, "Действие: " + random.choice([
        "Напиши сообщение без гласных.",
        "Отправь стикер, который описывает твоё настроение.",
        "Скажи комплимент следующему человеку в чате.",
        "Напиши 3 факта о себе, один из которых ложь.",
        "Отправь последнее фото из галереи, если не стыдно."
    ]))

@bot.message_handler(commands=['rate'])
def cmd_rate(message):
    bot.reply_to(message, f"Оценка: {random.randint(1, 10)}/10. Без обид.")

@bot.message_handler(commands=['mood'])
def cmd_mood(message):
    bot.reply_to(message, "Настроение: " + random.choice(["Норм", "Сплю", "Злой", "Ква", "Думаю", "Грустно"]))

@bot.message_handler(commands=['quote'])
def cmd_quote(message):
    bot.reply_to(message, random.choice([
        "«Не важно, как медленно ты идёшь, главное — не останавливаться».",
        "«Лучше сделать и пожалеть, чем не сделать и пожалеть».",
        "«Ты не обязан быть идеальным, чтобы быть достаточным».",
        "«Жизнь — это не экзамен, а череда попыток».",
        "«Иногда лучший план — это просто не сдаваться»."
    ]))

@bot.message_handler(commands=['meme'])
def cmd_meme(message):
    bot.reply_to(message, random.choice([
        "Когда понял, что дедлайн завтра, а ты только открыл файл.",
        "Я: отдохну 5 минут. Часы: 3 часа спустя.",
        "Мой план: идеальный. Реальность: пошло не так.",
        "Когда в чате тишина, а ты уже написал что-то странное.",
        "Шмыг одобряет только качественный троллинг."
    ]))

@bot.message_handler(commands=['joke'])
def cmd_joke(message):
    bot.reply_to(message, random.choice([
        "Почему программисты путают Хэллоуин и Рождество? Потому что Oct 31 == Dec 25.",
        "— Как дела? — Как в Telegram: вроде онлайн, а вроде нет.",
        "Шмыг зашёл в чат. Чат зашёл в ступор.",
        "Мой любимый вид спорта — откладывать дела на потом. Я в нём чемпион.",
        "Спросил у ИИ, что такое смысл жизни. Он ответил: перезагрузи роутер."
    ]))

@bot.message_handler(commands=['fact'])
def cmd_fact(message):
    bot.reply_to(message, random.choice([
        "Мёд не портится тысячелетиями.",
        "У осьминога три сердца и голубая кровь.",
        "Telegram был запущен в 2013 году.",
        "Бананы — это ягоды, а малина — нет.",
        "Шмыг не спит. Шмыг ждёт."
    ]))

@bot.message_handler(commands=['compliment'])
def cmd_compliment(message):
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /compliment (reply) или /compliment @user")
    name = getattr(target, "first_name", str(target))
    bot.reply_to(message, random.choice([
        f"{name}, у тебя отличное чувство юмора.",
        f"{name}, с тобой в чате веселее.",
        f"{name}, ты сегодня на удивление адекватен.",
        f"{name}, Шмыг тебя уважает. Это редкость.",
        f"{name}, ты хорош. Не спорь."
    ]))

@bot.message_handler(commands=['roast'])
def cmd_roast(message):
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /roast (reply) или /roast @user")
    uid = getattr(target, "id", None)
    if (uid and is_admin(uid)) or is_admin(message.from_user.id):
        return bot.reply_to(message, "Хозяина троллить нельзя.")
    cid = str(message.chat.id)
    if not DATA["settings"].get(cid, {}).get("troll", True) and not is_premium(message.from_user.id):
        return bot.reply_to(message, "Троллинг выключен.")
    name = getattr(target, "first_name", str(target))
    bot.reply_to(message, random.choice([
        f"{name}, ты как Wi-Fi в подвале — вроде есть, а толку ноль.",
        f"{name}, твоя уверенность впечатляет. Жаль, что без причины.",
        f"{name}, ты не тормоз. Ты просто едешь по жизни с ручником.",
        f"{name}, у тебя лицо человека, который пять минут искал очки на лбу.",
        f"{name}, Шмыг тебя троллит, но без злобы. Пока что."
    ]))

@bot.message_handler(commands=['nick'])
def cmd_nick(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "Только для админов.")
    parts = message.text.split(maxsplit=2)
    if len(parts) < 3:
        return bot.reply_to(message, "Использование: /nick @user новое_имя")
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Цель не найдена.")
    uid = getattr(target, "id", target)
    DATA["nicknames"].setdefault(str(message.chat.id), {})[str(uid)] = parts[2]
    save_data(DATA)
    bot.reply_to(message, f"Ник изменён на {parts[2]}.")

# ================== ПРЕМИУМ ==================
@bot.message_handler(commands=['premium'])
def cmd_premium(message):
    lines = [
        "Премиум-подписка Шмыга",
        "Что даёт:",
        "Обход антиспама, антимата и ЧС",
        "Доступ к /roast при выкл. /troll",
        "Тарифы:"
    ]
    for t in PAY_TARIFFS.values():
        lines.append(f"{t['label']} — {t['price']} руб.")
    lines += ["", f"Перевод на карту СБП: {SBP_CARD}", "После перевода: /payconfirm тариф сумма последние4цифры"]
    bot.reply_to(message, "\n".join(lines))

@bot.message_handler(commands=['buy'])
def cmd_buy(message):
    bot.reply_to(message, f"Перевод по СБП на карту: {SBP_CARD}\nТарифы: 7д — 49 руб., 30д — 149 руб., 90д — 399 руб.\nПосле оплаты: /payconfirm 30d 149 1234")

@bot.message_handler(commands=['myPremium', 'mypremium'])
def cmd_mypremium(message):
    if is_premium(message.from_user.id):
        bot.reply_to(message, f"Премиум активен. Осталось: {premium_left_days(message.from_user.id)} дн.")
    else:
        bot.reply_to(message, "Премиума нет. Напиши /premium.")

@bot.message_handler(commands=['payconfirm'])
def cmd_payconfirm(message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return bot.reply_to(message, "Использование: /payconfirm тариф сумма последние4цифры")
    req = {"user_id": message.from_user.id, "username": message.from_user.username or "",
           "name": message.from_user.first_name, "details": parts[1], "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    DATA["pay_requests"].append(req)
    save_data(DATA)
    for admin_id in ADMIN_IDS:
        try:
            bot.send_message(admin_id, f"Заявка на премиум:\n{req['name']} (@{req['username']}) ID {req['user_id']}\n{req['details']}\n{req['time']}")
        except Exception:
            pass
    bot.reply_to(message, "Заявка отправлена админу.")

# ================== OSINT / GETCONTACT ==================
@bot.message_handler(commands=['osint_phone', 'phone'])
def cmd_osint_phone(message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return bot.reply_to(message, "Использование: /osint_phone +79001234567")
    bot.reply_to(message, osint_phone(parts[1]))

@bot.message_handler(commands=['osint_user', 'userinfo'])
def cmd_osint_user(message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return bot.reply_to(message, "Использование: /osint_user @username")
    bot.reply_to(message, osint_username(parts[1]))

@bot.message_handler(commands=['getcontact', 'gc'])
def cmd_getcontact(message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return bot.reply_to(
            message,
            "Использование: /getcontact +79001234567\n"
            "Покажет, как номер записан в GetContact (требуется настроенный токен)."
        )
    bot.reply_to(message, gc_lookup(parts[1].strip()))

# ================== DOX / ИСТОРИЯ ==================
@bot.message_handler(commands=['dox'])
def cmd_dox(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "Только для админов.")
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /dox (reply) или /dox @user или /dox user_id")
    uid = getattr(target, "id", None)
    if uid is None:
        try:
            uid = int(str(target))
        except Exception:
            uid = None
    if uid is None:
        return bot.reply_to(message, "Не удалось получить ID.")
    info = {}
    try:
        chat = bot.get_chat(uid)
        info["username"] = chat.username
        info["first_name"] = chat.first_name
        info["last_name"] = chat.last_name
        info["type"] = chat.type
        info["bio"] = getattr(chat, "bio", None)
    except Exception:
        pass
    cid = str(message.chat.id)
    hist = get_name_history(message.chat.id, uid)
    xp = DATA["xplevels"].get(cid, {}).get(str(uid), {})
    rep = DATA["rep"].get(cid, {}).get(str(uid), 0)
    warns = DATA["warns"].get(cid, {}).get(str(uid), 0)
    lines = [
        "Dox (открытые данные):",
        f"ID: {uid}",
        f"Username: @{info.get('username')}" if info.get("username") else "Username: нет",
        f"Имя: {info.get('first_name', '—')}",
        f"Фамилия: {info.get('last_name', '—')}" if info.get("last_name") else "Фамилия: —",
        f"Тип: {info.get('type', '—')}",
        f"Био: {info.get('bio')}" if info.get("bio") else "Био: —",
        "",
        "В этом чате:",
        f"XP: {xp.get('xp', 0)} | Уровень: {xp.get('level', 1)}",
        f"Репутация: {rep}",
        f"Варны: {warns}",
        f"Премиум: {'да' if is_premium(uid) else 'нет'}",
        "",
        "История имён:"
    ]
    lines += [f"— {n}" for n in hist] if hist else ["— нет данных"]
    bot.reply_to(message, "\n".join(lines))

@bot.message_handler(commands=['history'])
def cmd_history(message):
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /history (reply) или /history @user")
    uid = getattr(target, "id", None)
    if uid is None:
        try:
            uid = int(str(target))
        except Exception:
            uid = None
    if uid is None:
        return bot.reply_to(message, "Не удалось получить ID.")
    hist = get_name_history(message.chat.id, uid)
    if not hist:
        return bot.reply_to(message, "История имён пуста.")
    bot.reply_to(message, f"История имён ({uid}):\n" + "\n".join(f"— {n}" for n in hist))

@bot.message_handler(commands=['whois'])
def cmd_whois(message):
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /whois (reply) или /whois @user")
    uid = getattr(target, "id", None)
    if uid is None:
        try:
            uid = int(str(target))
        except Exception:
            uid = None
    if uid is None:
        return bot.reply_to(message, "Не удалось получить ID.")
    cid = str(message.chat.id)
    xp = DATA["xplevels"].get(cid, {}).get(str(uid), {})
    rep = DATA["rep"].get(cid, {}).get(str(uid), 0)
    warns = DATA["warns"].get(cid, {}).get(str(uid), 0)
    bot.reply_to(message, f"Whois:\nID: {uid}\nУровень: {xp.get('level', 1)} (XP {xp.get('xp', 0)})\nРепутация: {rep}\nВарны: {warns}\nПремиум: {'да' if is_premium(uid) else 'нет'}")

@bot.message_handler(commands=['profile'])
def cmd_profile(message):
    cid = str(message.chat.id)
    uid = message.from_user.id
    xp = DATA["xplevels"].get(cid, {}).get(str(uid), {})
    rep = DATA["rep"].get(cid, {}).get(str(uid), 0)
    warns = DATA["warns"].get(cid, {}).get(str(uid), 0)
    hist = get_name_history(message.chat.id, uid)
    bot.reply_to(message, f"Профиль:\nID: {uid}\nУровень: {xp.get('level', 1)} (XP {xp.get('xp', 0)})\nРепутация: {rep}\nВарны: {warns}\nПремиум: {'да' if is_premium(uid) else 'нет'}\nИмён в истории: {len(hist)}")

@bot.message_handler(commands=['topnames'])
def cmd_topnames(message):
    hist = DATA["name_history"].get(str(message.chat.id), {})
    if not hist:
        return bot.reply_to(message, "Нет данных.")
    top = sorted(hist.items(), key=lambda x: len(x[1]), reverse=True)[:10]
    bot.reply_to(message, "Топ смены имён:\n" + "\n".join(f"{i+1}. ID {uid} — {len(names)} имён" for i, (uid, names) in enumerate(top)))
# ================== УТИЛИТЫ ==================
def get_weather(city):
    try:
        geo = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                           params={"name": city, "count": 1, "language": "ru"}, timeout=10).json()
        if not geo.get("results"):
            return "Город не найден."
        lat = geo["results"][0]["latitude"]
        lon = geo["results"][0]["longitude"]
        name = geo["results"][0]["name"]
        w = requests.get("https://api.open-meteo.com/v1/forecast",
                         params={"latitude": lat, "longitude": lon, "current_weather": "true"}, timeout=10).json()
        cur = w.get("current_weather", {})
        return f"Погода {name}:\nТемпература: {cur.get('temperature')} C\nВетер: {cur.get('windspeed')} км/ч"
    except Exception as e:
        return f"Ошибка: {e}"

@bot.message_handler(commands=['weather'])
def cmd_weather(message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return bot.reply_to(message, "Использование: /weather город")
    bot.reply_to(message, get_weather(parts[1]))

def get_currency(base):
    try:
        r = requests.get(f"https://open.er-api.com/v6/latest/{base.upper()}", timeout=10).json()
        if r.get("result") != "success":
            return "Не удалось получить курс."
        rates = r.get("rates", {})
        return f"Курс к {base.upper()}:\nRUB: {rates.get('RUB', '—')}\nUSD: {rates.get('USD', '—')}\nEUR: {rates.get('EUR', '—')}"
    except Exception as e:
        return f"Ошибка: {e}"

@bot.message_handler(commands=['currency'])
def cmd_currency(message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return bot.reply_to(message, "Использование: /currency USD")
    bot.reply_to(message, get_currency(parts[1]))

def schedule_reminder(chat_id, text, seconds):
    def run():
        time.sleep(seconds)
        try:
            bot.send_message(chat_id, f"Напоминание: {text}")
        except Exception:
            pass
    threading.Thread(target=run, daemon=True).start()

@bot.message_handler(commands=['remind'])
def cmd_remind(message):
    parts = message.text.split(maxsplit=2)
    if len(parts) < 3:
        return bot.reply_to(message, "Использование: /remind 10m текст")
    when = parts[1].lower()
    text = parts[2]
    try:
        if when.endswith("s"):
            seconds = int(when[:-1])
        elif when.endswith("m"):
            seconds = int(when[:-1]) * 60
        elif when.endswith("h"):
            seconds = int(when[:-1]) * 3600
        else:
            seconds = int(when)
    except Exception:
        return bot.reply_to(message, "Время: 30s, 10m, 2h")
    if seconds <= 0 or seconds > 86400:
        return bot.reply_to(message, "Время от 1 секунды до 24 часов.")
    schedule_reminder(message.chat.id, text, seconds)
    bot.reply_to(message, f"Напоминание через {when}: {text}")

@bot.message_handler(commands=['cat'])
def cmd_cat(message):
    try:
        r = requests.get("https://api.thecatapi.com/v1/images/search", timeout=10).json()
        bot.send_photo(message.chat.id, r[0]["url"])
    except Exception as e:
        bot.reply_to(message, f"Ошибка: {e}")

@bot.message_handler(commands=['dog'])
def cmd_dog(message):
    try:
        r = requests.get("https://dog.ceo/api/breeds/image/random", timeout=10).json()
        bot.send_photo(message.chat.id, r["message"])
    except Exception as e:
        bot.reply_to(message, f"Ошибка: {e}")

@bot.message_handler(commands=['meme_pic'])
def cmd_meme_pic(message):
    try:
        r = requests.get("https://meme-api.com/gimme", timeout=10).json()
        url = r.get("url")
        title = r.get("title", "")
        if url:
            bot.send_photo(message.chat.id, url, caption=title)
        else:
            bot.reply_to(message, "Мем не найден.")
    except Exception as e:
        bot.reply_to(message, f"Ошибка: {e}")

@bot.message_handler(commands=['msg_stats'])
def cmd_msg_stats(message):
    stats = DATA["msg_stats"].get(str(message.chat.id), {})
    if not stats:
        return bot.reply_to(message, "Статистики нет.")
    top = sorted(stats.items(), key=lambda x: x[1]["count"], reverse=True)[:10]
    bot.reply_to(message, "Топ по сообщениям:\n" + "\n".join(f"{i+1}. ID {uid} — {v['count']} сообщений ({v['chars']} символов)" for i, (uid, v) in enumerate(top)))

@bot.message_handler(commands=['eye'])
def cmd_eye(message):
    target = get_target(message)
    if not target:
        return bot.reply_to(message, "Использование: /eye (reply) или /eye @user")
    uid = getattr(target, "id", None)
    if uid is None:
        return bot.reply_to(message, "Не удалось получить ID.")
    cid = str(message.chat.id)
    warns = DATA["warns"].get(cid, {}).get(str(uid), 0)
    msgs = DATA["msg_stats"].get(cid, {}).get(str(uid), {}).get("count", 0)
    score = min(100, warns * 20 + msgs // 10)
    level = "низкий" if score < 30 else "средний" if score < 60 else "высокий"
    bot.reply_to(message, f"Уровень подозрительности: {score}% ({level})\nСообщений: {msgs}, варнов: {warns}")

# ================== ARIZONA RP ==================
ARIZONA_API_URL = "https://online.g-rp.me/api/v1/projects/arizona-rp"

@bot.message_handler(commands=['arizona'])
def cmd_arizona(message):
    try:
        r = requests.get(ARIZONA_API_URL, timeout=15)
        r.raise_for_status()
        data = r.json()
    except Exception as e:
        return bot.reply_to(message, f"Не удалось получить данные Arizona RP: {e}")
    servers = data.get("servers") or data.get("data") or data
    if isinstance(servers, dict):
        servers = servers.get("servers", [])
    if not isinstance(servers, list) or not servers:
        return bot.reply_to(message, "API вернул пустой список серверов.")
    lines = ["Онлайн Arizona RP:"]
    for s in servers[:15]:
        name = s.get("name") or s.get("title") or s.get("server") or "?"
        online = s.get("online") or s.get("players") or s.get("current") or 0
        maxp = s.get("max") or s.get("maxPlayers") or s.get("slots") or 1000
        free = maxp - online if isinstance(online, int) and isinstance(maxp, int) else "?"
        lines.append(f"{name}: {online}/{maxp} (свободно {free})")
    if len(servers) > 15:
        lines.append(f"... и ещё {len(servers) - 15} серверов")
    bot.reply_to(message, "\n".join(lines))

# ================== АДМИН-ПАНЕЛЬ В ЛС ==================
@bot.message_handler(commands=['admin'])
def cmd_admin(message):
    if message.chat.type != 'private' or not is_admin(message.from_user.id):
        return
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("Статус", callback_data="admin_status"),
        types.InlineKeyboardButton("Рассылка", callback_data="admin_broadcast"),
        types.InlineKeyboardButton("Ивент", callback_data="admin_giveaway"),
        types.InlineKeyboardButton("ИИ", callback_data="admin_ai"),
        types.InlineKeyboardButton("Чаты", callback_data="admin_chats"),
        types.InlineKeyboardButton("Премиумы", callback_data="admin_prem"),
        types.InlineKeyboardButton("Заявки", callback_data="admin_payreq"),
        types.InlineKeyboardButton("ЧС", callback_data="admin_blacklist"),
        types.InlineKeyboardButton("Логи", callback_data="admin_logs"),
        types.InlineKeyboardButton("Команды", callback_data="admin_owner_cmds"),
    )
    bot.send_message(message.chat.id, "Админ-панель Шмыга:", reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith("admin_"))
def admin_callback(call):
    if not is_admin(call.from_user.id):
        return bot.answer_callback_query(call.id, "Нет доступа")
    chat = call.message.chat.id
    data = call.data
    if data == "admin_status":
        bot.send_message(chat, f"Статус:\nЧатов: {len(DATA['known_chats'])}\nИвентов: {len(DATA['giveaways'])}\nПремиум: {len(DATA['premium'])}\nЗаявок: {len(DATA['pay_requests'])}\nСообщений: {DATA['stats']['messages']}\nКоманд: {DATA['stats']['commands']}")
    elif data == "admin_broadcast":
        bot.send_message(chat, "Отправь текст рассылки следующим сообщением.")
    elif data == "admin_giveaway":
        bot.send_message(chat, "Отправь: chat_id | приз | длительность")
    elif data == "admin_ai":
        bot.send_message(chat, "Напиши вопрос для ИИ.")
    elif data == "admin_chats":
        chats = DATA["known_chats"]
        bot.send_message(chat, "Чаты:\n" + ("\n".join(f"{cid}: {t}" for cid, t in list(chats.items())[-20:]) if chats else "Нет чатов."))
    elif data == "admin_prem":
        bot.send_message(chat, "Премиумы:\n" + ("\n".join(f"{uid}: {premium_left_days(int(uid))} дн." for uid in DATA["premium"]) if DATA["premium"] else "Нет."))
    elif data == "admin_payreq":
        bot.send_message(chat, "Заявки:\n" + ("\n".join(f"{r['time']} — {r['name']} ({r['user_id']}): {r['details']}" for r in DATA["pay_requests"][-20:]) if DATA["pay_requests"] else "Нет."))
    elif data == "admin_blacklist":
        bot.send_message(chat, f"Слов в ЧС: {sum(len(v) for v in DATA['blacklist'].values())}")
    elif data == "admin_logs":
        logs = [f"[{cid}] {l}" for cid, ls in DATA["modlog"].items() for l in ls[-5:]]
        bot.send_message(chat, "Логи:\n" + ("\n".join(logs[-20:]) if logs else "Пусто."))
    elif data == "admin_owner_cmds":
        bot.send_message(chat, "Команды создателя — напиши /owner")
    bot.answer_callback_query(call.id)

# ================== КОМАНДЫ СОЗДАТЕЛЯ ==================
@bot.message_handler(commands=['owner'])
def cmd_owner(message):
    if not is_admin(message.from_user.id):
        return
    bot.reply_to(message, (
        "Команды создателя:\n\n"
        "/admin — админ-панель (в ЛС)\n"
        "/owner — эта справка\n"
        "/root_stats — статистика\n"
        "/root_dump — скачать bot_data.json\n"
        "/root_reset — сбросить ивенты\n"
        "/root_chats — список чатов\n"
        "/root_prem — премиумы\n"
        "/root_broadcast текст — рассылка\n"
        "/prem_approve <id> <дней>\n"
        "/prem_revoke <id>\n"
        "/prem_list\n"
        "/prem_requests\n"
        "/setemoji ключ id\n"
        "/secret shmyg_root_2025\n"
        "/doctor — диагностика"
    ))

@bot.message_handler(commands=['secret'])
def cmd_secret(message):
    if not is_admin(message.from_user.id):
        return
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2 or parts[1].strip() != SECRET_CODE:
        return bot.reply_to(message, "Неверный код.")
    bot.reply_to(message, "Секретный доступ активирован. Используй /owner для списка.")

@bot.message_handler(commands=['root_stats'])
def cmd_root_stats(message):
    if not is_admin(message.from_user.id):
        return
    bot.reply_to(message, json.dumps({
        "chats": len(DATA["known_chats"]),
        "premium": len(DATA["premium"]),
        "warns_total": sum(len(v) for v in DATA["warns"].values()),
        "blacklist_total": sum(len(v) for v in DATA["blacklist"].values()),
        "giveaways": len(DATA["giveaways"]),
        "stats": DATA["stats"]
    }, ensure_ascii=False, indent=2))

@bot.message_handler(commands=['root_dump'])
def cmd_root_dump(message):
    if not is_admin(message.from_user.id):
        return
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "rb") as f:
            bot.send_document(message.chat.id, f, caption="bot_data.json")
    else:
        bot.reply_to(message, "Файл ещё не создан.")

@bot.message_handler(commands=['root_reset'])
def cmd_root_reset(message):
    if not is_admin(message.from_user.id):
        return
    DATA["giveaways"].clear()
    save_data(DATA)
    bot.reply_to(message, "Ивенты сброшены.")

@bot.message_handler(commands=['root_chats'])
def cmd_root_chats(message):
    if not is_admin(message.from_user.id):
        return
    chats = DATA["known_chats"]
    bot.reply_to(message, "\n".join(f"{cid}: {t}" for cid, t in chats.items()) if chats else "Чатов нет.")

@bot.message_handler(commands=['root_prem'])
def cmd_root_prem(message):
    if not is_admin(message.from_user.id):
        return
    bot.reply_to(message, "\n".join(f"{uid}: {premium_left_days(int(uid))} дн." for uid in DATA["premium"]) if DATA["premium"] else "Премиумов нет.")

@bot.message_handler(commands=['root_broadcast'])
def cmd_root_broadcast(message):
    if not is_admin(message.from_user.id):
        return
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return bot.reply_to(message, "Использование: /root_broadcast текст")
    text = parts[1]
    sent = 0
    for cid in DATA["known_chats"]:
        try:
            bot.send_message(int(cid), text)
            sent += 1
        except Exception:
            pass
    bot.reply_to(message, f"Отправлено в {sent} чатов.")

@bot.message_handler(commands=['prem_approve'])
def cmd_prem_approve(message):
    if not is_admin(message.from_user.id):
        return
    parts = message.text.split()
    if len(parts) < 3:
        return bot.reply_to(message, "Использование: /prem_approve user_id дней")
    try:
        uid = int(parts[1]); days = int(parts[2])
    except ValueError:
        return bot.reply_to(message, "user_id и дни должны быть числами.")
    grant_premium(uid, days)
    bot.reply_to(message, f"Премиум выдан {uid} на {days} дн.")
    try:
        bot.send_message(uid, f"Премиум активирован на {days} дн.")
    except Exception:
        pass

@bot.message_handler(commands=['prem_revoke'])
def cmd_prem_revoke(message):
    if not is_admin(message.from_user.id):
        return
    parts = message.text.split()
    if len(parts) < 2:
        return bot.reply_to(message, "Использование: /prem_revoke user_id")
    try:
        uid = int(parts[1])
    except ValueError:
        return bot.reply_to(message, "user_id должно быть числом.")
    revoke_premium(uid)
    bot.reply_to(message, f"Премиум снят с {uid}.")

@bot.message_handler(commands=['prem_list'])
def cmd_prem_list(message):
    if not is_admin(message.from_user.id):
        return
    bot.reply_to(message, "\n".join(f"{uid}: {premium_left_days(int(uid))} дн." for uid in DATA["premium"]) if DATA["premium"] else "Нет премиумов.")

@bot.message_handler(commands=['prem_requests'])
def cmd_prem_requests(message):
    if not is_admin(message.from_user.id):
        return
    if not DATA["pay_requests"]:
        return bot.reply_to(message, "Заявок нет.")
    bot.reply_to(message, "Заявки:\n" + "\n".join(f"{r['time']} — {r['name']} ({r['user_id']}): {r['details']}" for r in DATA["pay_requests"][-20:]))

@bot.message_handler(commands=['doctor'])
def cmd_doctor(message):
    if not is_admin(message.from_user.id):
        return
    checks = []
    try:
        r = requests.post(AI_URL, json={
            "model": AI_MODEL,
            "messages": [{"role": "user", "content": "ping"}],
            "temperature": 0
        }, timeout=15)
        checks.append(f"AI: {'ok' if r.status_code == 200 else 'fail ' + str(r.status_code)}")
    except Exception as e:
        checks.append(f"AI: fail ({e})")
    if GC_TOKEN and GC_FINAL_KEY and GC_DEVICE_ID:
        checks.append("GetContact: настроен")
    else:
        checks.append("GetContact: не настроен")
    try:
        save_data(DATA)
        checks.append("Data: ok")
    except Exception as e:
        checks.append(f"Data: fail ({e})")
    try:
        r = requests.get(RENDER_URL, timeout=10)
        checks.append(f"Render: {r.status_code}")
    except Exception as e:
        checks.append(f"Render: fail ({e})")
    bot.reply_to(message, "Диагностика:\n" + "\n".join(checks))

# ================== GIVEAWAY ==================
@bot.message_handler(commands=['giveaway'])
def cmd_giveaway(message):
    if not is_chat_admin(message.chat.id, message.from_user.id):
        return bot.reply_to(message, "Только админ может запускать ивент.")
    parts = message.text.split(maxsplit=1)
    prize = parts[1].strip() if len(parts) > 1 else "NFT / подарок"
    if message.chat.id in DATA["giveaways"]:
        return bot.reply_to(message, "Ивент уже идёт.")
    start_giveaway(message.chat.id, prize, duration=120)

# ================== НОВЫЕ УЧАСТНИКИ ==================
@bot.message_handler(content_types=['new_chat_members'])
def handle_new_members(message):
    cid = str(message.chat.id)
    if not DATA["welcome"].get(cid, False):
        return
    tpl = get_custom(message.chat.id).get("welcome")
    for member in message.new_chat_members:
        if member.is_bot:
            continue
        text = tpl.replace("{name}", member.first_name).replace("{chat}", message.chat.title or "чат") if tpl else \
               f"Шмыг видит нового: {member.first_name}. Не спамь, не ругайся, не позорься."
        bot.send_message(message.chat.id, text)

# ================== WEB_APP_DATA ==================
@bot.message_handler(content_types=['web_app_data'])
def handle_webapp(message):
    data = (message.web_app_data.data or "").strip()
    if data.startswith('/'):
        class Fake: pass
        fake = Fake()
        fake.text = data
        fake.chat = message.chat
        fake.from_user = message.from_user
        fake.message_id = message.message_id
        fake.reply_to_message = None
        handle_text(fake)

# ================== ОБРАБОТКА СООБЩЕНИЙ ==================
@bot.message_handler(func=lambda m: True, content_types=['text'])
def handle_text(message):
    chat_id = message.chat.id
    cid = str(chat_id)
    text = message.text or ""
    user = message.from_user

    DATA["known_chats"].setdefault(cid, message.chat.title or message.chat.username or "ЛС")
    track_name(chat_id, user)
    DATA["stats"]["messages"] += 1
    if text.startswith('/'):
        DATA["stats"]["commands"] += 1
        save_data(DATA)

    # 1) Антиспам
    if DATA["antispam"].get(cid, {}).get("enabled", False) and not is_chat_admin(chat_id, user.id) and not is_premium(user.id):
        if check_spam(user.id):
            try: bot.delete_message(chat_id, message.message_id)
            except Exception: pass
            try:
                bot.restrict_chat_member(chat_id, user.id,
                    permissions=types.ChatPermissions(can_send_messages=False),
                    until_date=int(time.time()) + MUTE_MINUTES * 60)
                bot.send_message(chat_id, f"{user.first_name}, флуд. Мут на {MUTE_MINUTES} мин.")
                log_mod(chat_id, f"antispam mute {user.id}")
            except Exception: pass
            return

    # 2) Антимат
    if DATA["antimat"].get(cid, {}).get("enabled", False) and not is_chat_admin(chat_id, user.id) and not is_premium(user.id):
        if contains_mat(text):
            try: bot.delete_message(chat_id, message.message_id)
            except Exception: pass
            try: bot.send_message(chat_id, f"{user.first_name}, без мата.")
            except Exception: pass
            return

    # 3) ЧС
    if contains_blacklisted(text, chat_id) and not is_chat_admin(chat_id, user.id) and not is_premium(user.id):
        try: bot.delete_message(chat_id, message.message_id)
        except Exception: pass
        try: bot.send_message(chat_id, f"{user.first_name}, это слово в ЧС.")
        except Exception: pass
        return

    # 4) Про хозяина
    low = text.lower()
    if any(p in low for p in OWNER_PHRASES):
        bot.reply_to(message, f"Мой хозяин и разработчик — {OWNER_USERNAME} (ID {ADMIN_IDS[0]}).")
        return

    # 4.5) Фразы Шмыга
    if not text.startswith('/'):
        for key, replies in SHMYG_PHRASES.items():
            if key in low:
                bot.reply_to(message, random.choice(replies))
                return

    # 5) XP и статистика сообщений
    if not text.startswith('/'):
        new_level = add_xp(chat_id, user.id, amount=2)
        if new_level:
            maybe_autorole(message, new_level)
        DATA["msg_stats"].setdefault(cid, {})
        rec = DATA["msg_stats"][cid].setdefault(str(user.id), {"count": 0, "chars": 0})
        rec["count"] += 1
        rec["chars"] += len(text)
        save_data(DATA)

    # 6) Ивент
    if chat_id in DATA["giveaways"]:
        handle_giveaway_message(message)

    settings = DATA["settings"].get(cid, {})

    # 7) Повтор
    if settings.get("repeat") and not text.startswith('/'):
        try: bot.send_message(chat_id, text)
        except Exception: pass

    # 8) Реакции
    if settings.get("react") and not text.startswith('/'):
        try:
            bot.set_message_reaction(
                chat_id, message.message_id,
                reaction=[types.ReactionTypeEmoji(emoji=random.choice(["👍", "🔥", "😂", "❤️", "🐸", "🎉"]))]
            )
        except Exception: pass

    # 9) ИИ в чате
    if settings.get("talk", True) and not text.startswith('/'):
        allow_troll = settings.get("troll", True) and not is_admin(user.id)
        allow_mat = settings.get("mat", False)
        reply = ai_reply(text, allow_troll=allow_troll, requester_is_owner=is_admin(user.id), allow_mat=allow_mat)
        try: bot.reply_to(message, reply)
        except Exception: pass

    # 10) ЛС: ИИ всегда
    if message.chat.type == 'private' and not text.startswith('/'):
        reply = ai_reply(text, allow_troll=True, requester_is_owner=is_admin(user.id))
        try: bot.reply_to(message, reply)
        except Exception: pass

# ================== HEALTH-СЕРВЕР ДЛЯ RENDER ==================
class HealthHandler(BaseHTTPRequestHandler):
    def _send(self, code, body, content_type="text/html; charset=utf-8"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/health", "/healthz"):
            payload = json.dumps({
                "status": "ok",
                "bot": BOT_NAME,
                "owner": OWNER_USERNAME,
                "giveaways": len(DATA.get("giveaways", {})),
                "chats": len(DATA.get("known_chats", {})),
                "premium": len(DATA.get("premium", {})),
                "messages": DATA.get("stats", {}).get("messages", 0),
            }, ensure_ascii=False)
            return self._send(200, payload, "application/json; charset=utf-8")

        html = f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{BOT_NAME} · status</title>
<style>
  :root {{ --bg:#000; --text:#fff; --muted:#888; --border:rgba(255,255,255,.14); }}
  * {{ box-sizing:border-box; }}
  body {{
    margin:0; min-height:100vh; background:var(--bg); color:var(--text);
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
    display:flex; align-items:center; justify-content:center; padding:20px;
  }}
  .card {{
    width:100%; max-width:460px; padding:24px;
    background:rgba(255,255,255,.05); border:1px solid var(--border);
    border-radius:20px; backdrop-filter:blur(18px);
    box-shadow:0 8px 32px rgba(0,0,0,.6);
  }}
  h1 {{ font-size:1.25rem; margin:0 0 4px; }}
  .sub {{ color:var(--muted); font-size:.85rem; margin-bottom:18px; }}
  .row {{
    display:flex; justify-content:space-between; padding:9px 0;
    border-bottom:1px solid rgba(255,255,255,.08); font-size:.92rem;
  }}
  .row:last-child {{ border-bottom:none; }}
  .label {{ color:var(--muted); }}
  .value {{ font-weight:600; }}
  .dot {{
    display:inline-block; width:8px; height:8px; border-radius:50%;
    background:#fff; margin-right:7px; box-shadow:0 0 10px rgba(255,255,255,.7);
  }}
  .footer {{ margin-top:16px; font-size:.75rem; color:var(--muted); text-align:center; }}
</style>
</head>
<body>
  <div class="card">
    <h1><span class="dot"></span>{BOT_NAME}</h1>
    <div class="sub">Сервис запущен и отвечает</div>
    <div class="row"><span class="label">Статус</span><span class="value">онлайн</span></div>
    <div class="row"><span class="label">Автор</span><span class="value">{OWNER_USERNAME}</span></div>
    <div class="row"><span class="label">Чатов</span><span class="value">{len(DATA.get("known_chats", {}))}</span></div>
    <div class="row"><span class="label">Ивентов</span><span class="value">{len(DATA.get("giveaways", {}))}</span></div>
    <div class="row"><span class="label">Премиум</span><span class="value">{len(DATA.get("premium", {}))}</span></div>
    <div class="row"><span class="label">Сообщений</span><span class="value">{DATA.get("stats", {}).get("messages", 0)}</span></div>
    <div class="footer">/health — JSON · /healthz — JSON</div>
  </div>
</body>
</html>"""
        self._send(200, html)

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()

    def log_message(self, format, *args):
        pass

def run_health_server():
    port = int(os.getenv("PORT", "10000"))
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    logging.info(f"Health server on port {port}")
    server.serve_forever()

def self_ping_loop():
    while True:
        try:
            requests.get(RENDER_URL, timeout=10)
            logging.info("Self-ping OK")
        except Exception as e:
            logging.warning(f"Self-ping failed: {e}")
        time.sleep(SELF_PING_INTERVAL)

# ================== ЗАПУСК ==================
if __name__ == "__main__":
    threading.Thread(target=run_health_server, daemon=True).start()
    threading.Thread(target=self_ping_loop, daemon=True).start()
    logging.info(f"{BOT_NAME} запущен...")
    while True:
        try:
            bot.infinity_polling(timeout=30, long_polling_timeout=30)
        except Exception as e:
            logging.error(f"Polling error: {e}")
            time.sleep(5)