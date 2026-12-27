import telebot
import os
import re
import socket
import time
import logging
import urllib.parse
import requests
from telebot import types

# ================== НАСТРОЙКИ ==================
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

BOT_TOKEN = os.getenv("BOT_TOKEN", "9258129284:AAGEwktWN4kJLzr-qWkvI7owqXCFl0zt5xg")
ADMIN_IDS = [8691617937]
OWNER_USERNAME = "@zxsuserd"

bot = telebot.TeleBot(BOT_TOKEN, parse_mode=None)

# ================== ОПЕРАТОРЫ РФ ==================
OPERATORS_RU = {
    "900": "Tele2", "901": "Tele2", "902": "Tele2", "903": "Билайн",
    "904": "Tele2", "905": "Билайн", "906": "Билайн", "908": "Tele2",
    "909": "Билайн", "910": "МТС", "911": "МТС", "912": "МТС", "913": "МТС",
    "914": "МТС", "915": "МТС", "916": "МТС", "917": "МТС", "918": "МТС",
    "919": "МТС", "920": "МегаФон", "921": "МегаФон", "922": "МегаФон",
    "923": "МегаФон", "924": "МегаФон", "925": "МегаФон", "926": "МегаФон",
    "927": "МегаФон", "928": "МегаФон", "929": "МегаФон", "930": "МегаФон",
    "931": "МегаФон", "932": "МегаФон", "933": "МегаФон", "934": "МегаФон",
    "936": "МегаФон", "937": "МегаФон", "938": "МегаФон", "939": "МегаФон",
    "950": "Tele2", "951": "Tele2", "952": "Tele2", "953": "Tele2",
    "955": "Tele2", "956": "Tele2", "958": "Tele2", "960": "Билайн",
    "961": "Билайн", "962": "Билайн", "963": "Билайн", "964": "Билайн",
    "965": "Билайн", "966": "Билайн", "967": "Билайн", "968": "Билайн",
    "969": "Билайн", "977": "МТС", "978": "МТС", "980": "МТС",
    "981": "МТС", "982": "МТС", "983": "МТС", "984": "МТС",
    "985": "МТС", "986": "МТС", "987": "МТС", "988": "МТС",
    "989": "МТС", "991": "Tele2", "992": "Tele2", "993": "Tele2",
    "994": "Tele2", "995": "Tele2", "996": "Tele2", "997": "Tele2",
    "999": "Tele2",
}

# ================== УТИЛИТЫ ==================
def normalize_phone(raw):
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 11 and digits.startswith("8"):
        digits = "7" + digits[1:]
    if len(digits) == 10:
        digits = "7" + digits
    return "+" + digits if digits else ""

def _http_head(url, timeout=5):
    try:
        r = requests.head(url, timeout=timeout, allow_redirects=True,
                          headers={"User-Agent": "Mozilla/5.0"})
        return r.status_code
    except Exception:
        return 0

# ================== OSINT-ФУНКЦИИ ==================
def osint_phone_full(raw):
    phone = normalize_phone(raw)
    if not phone or len(phone) < 12:
        return "Некорректный номер. Пример: +79001234567"
    digits = re.sub(r"\D", "", phone)
    op = OPERATORS_RU.get(digits[1:4], "неизвестен")
    q = urllib.parse.quote(phone)
    return "\n".join([
        f"📞 Номер: {phone}",
        f"🇷🇺 Оператор (по префиксу): {op}",
        "",
        "🔗 Открытый поиск:",
        f"Google: https://www.google.com/search?q={q}",
        f"Yandex: https://yandex.ru/search/?text={q}",
        f"Avito: https://www.avito.ru/all?q={q}",
        f"Truecaller: https://www.truecaller.com/search/ru/{phone.lstrip('+')}",
        f"Getcontact: https://getcontact.com/ru/search?q={q}",
        "",
        "📇 ВКонтакте (только через импорт контактов):",
        "1. Сохрани номер в телефонной книге",
        "2. ВК → Друзья → Добавить друзей из контактов → Импорт",
        "3. ВК покажет профили, привязанные к номеру (если пользователь разрешил поиск)",
        "",
        "ℹ️ Только открытые источники. Без закрытых баз.",
    ])

def osint_email_full(email):
    email = email.strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        return "Некорректный email."
    domain = email.split("@")[1]
    lines = [f"📧 Email: {email}", f"🌐 Домен: {domain}", ""]
    try:
        r = requests.get("https://dns.google/resolve",
                         params={"name": domain, "type": "MX"}, timeout=10).json()
        mx = [a.get("data") for a in r.get("Answer", []) if a.get("type") == 15]
        lines.append("📮 MX-запись: " + (", ".join(mx) if mx else "не найдена"))
    except Exception:
        lines.append("📮 MX-запись: ошибка проверки")
    try:
        r = requests.get(
            f"https://haveibeenpwned.com/api/v3/breachedaccount/{urllib.parse.quote(email)}",
            headers={"User-Agent": "OSINTBot/1.0"}, timeout=10
        )
        if r.status_code == 200:
            breaches = r.json()
            names = ", ".join(b.get("Name", "?") for b in breaches[:10])
            lines.append(f"⚠️ Найден в утечках: {len(breaches)} шт.")
            lines.append(f"   Список: {names}")
        elif r.status_code == 404:
            lines.append("✅ В известных утечках HIBP не найден.")
        else:
            lines.append(f"ℹ️ HIBP: код {r.status_code} (нужен API-ключ для деталей).")
    except Exception:
        lines.append("ℹ️ HIBP: ошибка запроса.")
    lines += ["", "🔗 Поиск:", f"Google: https://www.google.com/search?q={urllib.parse.quote(email)}"]
    return "\n".join(lines)

def osint_ip_full(ip):
    ip = ip.strip()
    try:
        r = requests.get(
            f"http://ip-api.com/json/{ip}?fields=status,country,regionName,city,isp,org,as,query",
            timeout=10
        ).json()
        if r.get("status") != "success":
            return "Не удалось получить данные по IP."
        return (
            f"🌐 IP: {r.get('query')}\n"
            f"🌍 Страна: {r.get('country')}\n"
            f"📍 Регион: {r.get('regionName')}\n"
            f"🏙 Город: {r.get('city')}\n"
            f"📡 Провайдер: {r.get('isp')}\n"
            f"🏢 Организация: {r.get('org')}\n"
            f"🔢 ASN: {r.get('as')}"
        )
    except Exception as e:
        return f"Ошибка: {e}"

def osint_domain_full(domain):
    domain = domain.strip().lower().replace("http://", "").replace("https://", "").split("/")[0]
    lines = [f"🌐 Домен: {domain}", ""]
    try:
        r = requests.get(f"https://rdap.org/domain/{domain}", timeout=10)
        if r.status_code == 200:
            j = r.json()
            for e in j.get("events", []):
                if e.get("eventAction") in ("registration", "expiration"):
                    lines.append(f"📅 {e.get('eventAction')}: {e.get('eventDate')}")
            ns = [n.get("ldhName") for n in j.get("nameservers", [])]
            if ns:
                lines.append("🖧 NS: " + ", ".join(ns))
        else:
            lines.append(f"WHOIS: код {r.status_code}")
    except Exception as e:
        lines.append(f"WHOIS: ошибка ({e})")
    try:
        ip = socket.gethostbyname(domain)
        lines.append(f"📌 A-запись: {ip}")
    except Exception:
        lines.append("📌 A-запись: не найдена")
    return "\n".join(lines)

PLATFORMS = [
    ("Telegram", "https://t.me/{}"),
    ("GitHub", "https://github.com/{}"),
    ("TikTok", "https://www.tiktok.com/@{}"),
    ("Instagram", "https://www.instagram.com/{}"),
    ("X", "https://x.com/{}"),
    ("VK", "https://vk.com/{}"),
    ("YouTube", "https://www.youtube.com/@{}"),
    ("Twitch", "https://www.twitch.tv/{}"),
    ("Reddit", "https://www.reddit.com/user/{}"),
    ("Pinterest", "https://www.pinterest.com/{}"),
    ("Steam", "https://steamcommunity.com/id/{}"),
    ("SoundCloud", "https://soundcloud.com/{}"),
    ("Medium", "https://medium.com/@{}"),
    ("Behance", "https://www.behance.net/{}"),
    ("Dribbble", "https://dribbble.com/{}"),
    ("Flickr", "https://www.flickr.com/people/{}"),
    ("DeviantArt", "https://www.deviantart.com/{}"),
    ("GitLab", "https://gitlab.com/{}"),
    ("Habr", "https://habr.com/ru/users/{}/"),
    ("Pikabu", "https://pikabu.ru/@{}"),
]

def osint_nick_full(nick):
    nick = nick.strip().lstrip("@")
    if not re.match(r"^[A-Za-z0-9_.-]{2,32}$", nick):
        return "Некорректный никнейм."
    lines = [f"🔎 Никнейм: {nick}", ""]
    found = []
    for name, tmpl in PLATFORMS:
        url = tmpl.format(nick)
        code = _http_head(url)
        if code and code < 400:
            found.append(f"✅ {name}: {url}")
        elif code in (403, 429):
            found.append(f"❓ {name}: {url} (проверка недоступна)")
    lines += found if found else ["Ничего не найдено по HEAD-запросам."]
    lines += ["", "ℹ️ Часть платформ блокирует HEAD-запросы — открой ссылки вручную."]
    return "\n".join(lines)

def osint_username_tg(username):
    uname = username.lstrip("@").strip()
    if not re.match(r"^[A-Za-z0-9_]{3,32}$", uname):
        return "Некорректный юзернейм. Пример: @username"
    try:
        chat = bot.get_chat("@" + uname)
        tg = f"Telegram: есть ({chat.first_name or chat.title or 'аккаунт'}, {chat.type})"
    except Exception:
        tg = "Telegram: не найден или скрыт"
    return "\n".join([
        f"👤 Юзернейм: @{uname}",
        tg,
        "",
        "🔗 Ссылки:",
        f"https://t.me/{uname}",
        f"https://www.google.com/search?q=%40{uname}",
        f"https://yandex.ru/search/?text=%40{uname}",
        f"https://github.com/{uname}",
        f"https://www.tiktok.com/@{uname}",
        f"https://www.instagram.com/{uname}",
        f"https://x.com/{uname}",
    ])

# ================== КОМАНДЫ ==================
@bot.message_handler(commands=['start'])
def cmd_start(message):
    bot.reply_to(message, (
        "👁 OSINT-бот запущен.\n\n"
        "Команды:\n"
        "/phone +79001234567 — номер\n"
        "/email test@mail.ru — email и утечки\n"
        "/ip 8.8.8.8 — геолокация IP\n"
        "/domain example.com — WHOIS и DNS\n"
        "/nick username — поиск никнейма\n"
        "/user @username — Telegram-юзернейм\n"
        "/vk_phone +79001234567 — проверка через ВК\n"
        "/help — справка"
    ))

@bot.message_handler(commands=['help'])
def cmd_help(message):
    bot.reply_to(message, (
        "Команды OSINT:\n\n"
        "/phone +79001234567\n"
        "/email test@mail.ru\n"
        "/ip 8.8.8.8\n"
        "/domain example.com\n"
        "/nick username\n"
        "/user @username\n"
        "/vk_phone +79001234567\n\n"
        "Только открытые источники."
    ))

@bot.message_handler(commands=['phone'])
def cmd_phone(message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return bot.reply_to(message, "Использование: /phone +79001234567")
    bot.reply_to(message, osint_phone_full(parts[1]))

@bot.message_handler(commands=['email'])
def cmd_email(message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return bot.reply_to(message, "Использование: /email test@mail.ru")
    bot.reply_to(message, osint_email_full(parts[1]))

@bot.message_handler(commands=['ip'])
def cmd_ip(message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return bot.reply_to(message, "Использование: /ip 8.8.8.8")
    bot.reply_to(message, osint_ip_full(parts[1]))

@bot.message_handler(commands=['domain'])
def cmd_domain(message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return bot.reply_to(message, "Использование: /domain example.com")
    bot.reply_to(message, osint_domain_full(parts[1]))

@bot.message_handler(commands=['nick'])
def cmd_nick(message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return bot.reply_to(message, "Использование: /nick username")
    bot.reply_to(message, osint_nick_full(parts[1]))

@bot.message_handler(commands=['user'])
def cmd_user(message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return bot.reply_to(message, "Использование: /user @username")
    bot.reply_to(message, osint_username_tg(parts[1]))

@bot.message_handler(commands=['vk_phone'])
def cmd_vk_phone(message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return bot.reply_to(message, "Использование: /vk_phone +79001234567")
    phone = normalize_phone(parts[1])
    bot.reply_to(message, (
        f"📇 Проверка номера {phone} через ВКонтакте:\n\n"
        "1. Сохрани номер в телефонной книге\n"
        "2. Открой ВК → Друзья → Добавить друзей из контактов\n"
        "3. Нажми «Импортировать»\n"
        "4. ВК покажет профили, привязанные к этому номеру\n\n"
        "⚠️ ВК может подмешивать посторонних — это защита от поиска.\n"
        "ℹ️ Без импорта контактов автоматически проверить номер через ВК нельзя."
    ))

# ================== ЗАПУСК ==================
if __name__ == "__main__":
    logging.info("OSINT-бот запущен...")
    while True:
        try:
            bot.infinity_polling(timeout=30, long_polling_timeout=30)
        except Exception as e:
            logging.error(f"Polling error: {e}")
            time.sleep(5)