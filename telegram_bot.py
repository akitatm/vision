"""Telegram-бот VISION.

Працює всередині server.py (long polling — без публічної адреси), поки сервер запущений.
Відповідає лише одному чату: тому, хто першим надіслав /start (або telegram_chat_id з config.json).
"""
import datetime as dt
import html
import json
import re
import os
import statistics
import threading
import time
import traceback
import urllib.error
import urllib.request

import db

API = "https://api.telegram.org/bot%s/%s"
KEYBOARD = {
    "keyboard": [
        [{"text": "Вчора"}, {"text": "Тиждень"}, {"text": "Місяць"}],
        [{"text": "Топ постів"}, {"text": "Reels"}, {"text": "Підсумки місяця"}],
        [{"text": "Оновити дані"}],
    ],
    "resize_keyboard": True, "is_persistent": True,
}
BUTTONS = {
    "Вчора": "/today", "Тиждень": "/week", "Місяць": "/month", "Топ постів": "/top",
    "Reels": "/reels", "Підсумки місяця": "/report", "Оновити дані": "/collect",
}
COMMANDS = [
    ("today", "Зведення за вчора"), ("week", "Останні 7 днів"), ("month", "Останні 30 днів"),
    ("top", "Найкращі публікації за 30 днів"), ("reels", "Утримання в Reels"),
    ("report", "Підсумки місяця"), ("collect", "Оновити дані з Instagram"), ("help", "Що вміє бот"),
]
HELP = """<b>VISION-бот</b>

Щоранку надсилаю зведення за вчора і пишу сам, якщо:
— свіжий пост залітає (охоплення в 2+ рази вище звичайного);
— за день відписалося помітно більше, ніж зазвичай.

Команди — кнопками внизу або так:
/today — вчора
/week — 7 днів
/month — 30 днів
/top — найкращі публікації
/reels — утримання в Reels
/report — підсумки місяця (/report 2026-11 — за конкретний)
/collect — оновити дані

Працюю, поки на Mac запущений VISION."""

server = None  # модуль server.py, підставляється в start()


# ---------- налаштування і Telegram API ----------

def _config():
    path = os.path.join(db.BASE_DIR, "config.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _owner():
    name = str(_config().get("owner_name") or "").strip()
    return name if name and "ВАШЕ" not in name else "друже"


def _token():
    return (_config().get("telegram_token") or "").strip()


def call(method, http_timeout=20, **params):
    req = urllib.request.Request(API % (_token(), method), data=json.dumps(params).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=http_timeout) as r:
            return json.load(r).get("result")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise RuntimeError("Telegram %s: %s %s" % (method, e.code, body[:200])) from None


def chat_id():
    cid = _config().get("telegram_chat_id")
    if cid:
        return int(cid)
    conn = db.connect(db.REAL_DB)
    try:
        v = db.get_meta(conn, "telegram_chat_id")
    finally:
        conn.close()
    return int(v) if v else None


def _meta(key, value=None):
    conn = db.connect(db.REAL_DB)
    try:
        if value is None:
            return db.get_meta(conn, key)
        db.set_meta(conn, key, value)
        conn.commit()
    finally:
        conn.close()


def send(text, cid=None, keyboard=True):
    cid = cid or chat_id()
    if not cid:
        return
    for chunk in _split(text):
        params = {"chat_id": cid, "text": chunk, "parse_mode": "HTML", "disable_web_page_preview": True}
        if keyboard:
            params["reply_markup"] = KEYBOARD
        call("sendMessage", **params)


def _split(text, limit=3900):
    parts, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > limit:
            parts.append(cur)
            cur = ""
        cur += line + "\n"
    parts.append(cur)
    return [p for p in parts if p.strip()]


# ---------- форматування ----------

def esc(s):
    return html.escape(str(s or ""), quote=False)


def n(v, digits=0):
    if v is None:
        return "—"
    s = ("{:,.%df}" % digits).format(v).replace(",", " ")
    return s.replace(".", ",")


def compact(v):
    if v is None:
        return "—"
    if abs(v) >= 10000:
        return n(v / 1000, 1).rstrip("0").rstrip(",") + " тис"
    return n(round(v))


def ch(cur, prev, invert=False):
    if cur is None or not prev:
        return ""
    p = (cur - prev) / abs(prev) * 100
    if abs(p) < 1:
        return " (≈)"
    return " (%+d%%)" % round(p)


def caption(p, size=55):
    c = " ".join((p.get("caption") or "").split()) or "без підпису"
    return c if len(c) <= size else c[:size - 1].rstrip() + "…"


def post_line(p, i=None):
    num = "%d. " % i if i else ""
    return '%s<a href="%s">%s</a>\n     %s · %s охоплення · ER %s' % (
        num, esc(p["permalink"]), esc(caption(p)), p["format"], n(p["reach"]),
        "—" if p["er"] is None else n(p["er"], 1) + "%")


def summary(d, title):
    k, pr = d["kpis"], d["prev"]
    a = d["account"] or {}
    lines = ["<b>%s</b>" % title]
    if a:
        g = k.get("followers_growth")
        lines.append("Підписники: <b>%s</b>%s" % (n(a.get("followers")), "" if g is None else " (%+d)" % g))
    if k.get("follows") is not None:
        net = (k["follows"] or 0) - (k.get("unfollows") or 0)
        lines.append("Підписалися %s · відписалися %s · разом <b>%+d</b>" % (
            n(k["follows"]), n(k.get("unfollows")), net))
    lines += [
        "Охоплення: <b>%s</b>%s" % (compact(k.get("reach")), ch(k.get("reach"), pr.get("reach"))),
        "Перегляди: %s%s" % (compact(k.get("views")), ch(k.get("views"), pr.get("views"))),
        "Взаємодії: %s%s" % (compact(k.get("interactions")), ch(k.get("interactions"), pr.get("interactions"))),
        "Публікацій: %s · сторіс: %s" % (n(k.get("posts")), n(k.get("stories"))),
    ]
    if k.get("avg_er") is not None:
        lines.append("ER від охоплення: %s%%%s" % (n(k["avg_er"], 1), ch(k["avg_er"], pr.get("avg_er"))))
    feed = sorted(d["posts"], key=lambda p: p["reach"], reverse=True)
    if feed and feed[0]["reach"]:
        lines += ["", "Найкращий пост:", post_line(feed[0])]
    if d["tips"]:
        lines += ["", "" + esc(d["tips"][0])]
    return "\n".join(lines)


# ---------- команди ----------

def cmd_today():
    y = dt.date.today() - dt.timedelta(days=1)
    d = server.build_period(y, y, y - dt.timedelta(days=1), y - dt.timedelta(days=1), "вчора", "yesterday")
    text = summary(d, "Вчора, %s" % y.strftime("%d.%m"))
    today_posts = [p for p in server.dashboard(1)["posts"]]
    if today_posts:
        text += "\n\n🆕 Сьогодні опубліковано:\n" + "\n".join(post_line(p) for p in today_posts)
    return text


def cmd_period(days, title):
    return summary(server.dashboard(days), title)


def cmd_top():
    d = server.dashboard(30)
    top = sorted(d["posts"], key=lambda p: p["reach"], reverse=True)[:5]
    if not top:
        return "За 30 днів публікацій немає."
    saved = max(d["posts"], key=lambda p: p["saved"])
    lines = ["<b>Топ-5 за охопленням за 30 днів</b>", ""]
    lines += [post_line(p, i) for i, p in enumerate(top, 1)]
    lines += ["", "Найбільше збережень (%s):" % n(saved["saved"]), post_line(saved)]
    fmts = [f for f in d["formats"] if f["format"] != "Сторіс" and f["count"] >= 2]
    if fmts:
        lines += ["", "<b>Формати</b> (середнє охоплення):"]
        lines += ["• %s — %s (%d шт.)" % (f["format"], compact(f["avg_reach"]), f["count"])
                  for f in sorted(fmts, key=lambda f: -(f["avg_reach"] or 0))]
    return "\n".join(lines)


def cmd_reels():
    r = server.dashboard(30)["retention"]
    if not r.get("count"):
        return "За 30 днів немає Reels з даними про перегляди."
    lines = ["<b>Утримання в Reels за 30 днів</b>", "",
             "У середньому дивляться: <b>%s с</b> (медіана %s с)" % (n(r["avg_watch"], 1), n(r["median_watch"], 1)),
             "Переглядів на глядача: %s" % (n(r["views_per_reach"], 2) if r.get("views_per_reach") else "—"),
             "Загальний час перегляду: %s год" % n(r.get("total_watch_hours")), "",
             "<b>Охоплення за часом перегляду:</b>"]
    lines += ["• %s — %s охоплення (%d шт.)" % (b["label"], compact(b["avg_reach"]), b["count"])
              for b in r["buckets"] if b["count"]]
    lines += ["", "<b>Найдовше дивляться:</b>"]
    lines += ['%d. <a href="%s">%s</a> — %s с, охоплення %s' % (
        i, esc(p["permalink"]), esc(caption(p, 45)), n(p["avg_watch"], 1), n(p["reach"]))
        for i, p in enumerate(r["reels"][:5], 1)]
    if r.get("tips"):
        lines += ["", "" + esc(r["tips"][0])]
    return "\n".join(lines)


def cmd_report(arg):
    key = arg.strip() if arg.strip() else None
    if key is None:
        key = dt.date.today().strftime("%Y-%m")
    try:
        d = server.month_report(key)
    except Exception:
        return "Не зрозумів місяць. Приклад: /report 2026-11"
    y, m = key.split("-")
    title = "Підсумки: %s %s%s" % (server.MONTHS[int(m) - 1], y, "" if d.get("complete") else " (місяць ще триває)")
    k = d["kpis"]
    text = summary(d, title)
    r = d.get("retention") or {}
    if r.get("count"):
        text += "\nReels дивляться в середньому %s с" % n(r["avg_watch"], 1)
    if k.get("posts") is not None:
        text += "\n\nКартинка для сторіс і PDF — на сторінці «Підсумки місяця» у VISION на Mac."
    return text


def cmd_collect(cid):
    ok, msg = server.run_collect()
    if not ok:
        return msg

    def wait():
        for _ in range(120):
            time.sleep(5)
            if not server.collect_state.get("running"):
                break
        err = server.collect_state.get("last_error")
        try:
            send("Збір не вдався: " + esc(err) if err else "Дані оновлено.\n\n" + cmd_period(7, "Останні 7 днів"), cid)
            check_alerts()
        except Exception:
            traceback.print_exc()
    threading.Thread(target=wait, daemon=True).start()
    return "Збираю дані з Instagram… надішлю, коли закінчу (1–3 хв)."


def handle(msg):
    chat = msg.get("chat") or {}
    cid = chat.get("id")
    text = (msg.get("text") or "").strip()
    owner = chat_id()
    if owner is None:
        if chat.get("type") == "private" and text.startswith("/start"):
            _meta("telegram_chat_id", cid)
            send("Привіт, " + _owner() + ". Бот прив'язаний до цього чату — тепер він відповідає тільки тобі.\n\n" + HELP, cid)
        return
    if cid != owner:
        return  # чужим не відповідаємо взагалі
    text = re.sub(r"^[^\w/]+", "", text)
    text = BUTTONS.get(text, text)
    cmd, _, arg = text.partition(" ")
    cmd = cmd.split("@")[0].lower()
    handlers = {
        "/start": lambda: HELP, "/help": lambda: HELP, "/today": cmd_today,
        "/week": lambda: cmd_period(7, "Останні 7 днів"),
        "/month": lambda: cmd_period(30, "Останні 30 днів"),
        "/top": cmd_top, "/reels": cmd_reels, "/report": lambda: cmd_report(arg),
        "/collect": lambda: cmd_collect(cid),
    }
    fn = handlers.get(cmd)
    if not fn:
        send("Не знаю такої команди. Натисни кнопку внизу або /help.", cid)
        return
    call("sendChatAction", chat_id=cid, action="typing")
    try:
        send(fn(), cid)
    except Exception as e:
        traceback.print_exc()
        send("Щось пішло не так: " + esc(e), cid)


# ---------- алерти і ранкове зведення ----------

def check_alerts():
    """Викликається після кожного збору даних."""
    if not chat_id():
        return
    conn = db.connect(db.REAL_DB)
    try:
        since = dt.date.today() - dt.timedelta(days=90)
        feed = [p for p in server.load_media(conn, since) if p["format"] != "Сторіс"]
        now = dt.datetime.now(dt.timezone.utc)
        fresh = [p for p in feed if now - dt.datetime.fromisoformat(p["timestamp"]) < dt.timedelta(hours=72)]
        older = [p["reach"] for p in feed if p not in fresh and p["reach"]][:20]
        if len(older) >= 5:
            norm = statistics.median(older)
            for p in fresh:
                key = "tg_hot_%s" % p["id"]
                if p["reach"] >= max(2 * norm, 300) and not db.get_meta(conn, key):
                    hours = (now - dt.datetime.fromisoformat(p["timestamp"])).total_seconds() / 3600
                    send("<b>Пост залітає!</b>\n\n%s\n\nЗа %d год — %s охоплення, це в %s раза більше за твою норму (%s)."
                         " Саме час закріпити, відповісти на коментарі й підтримати його в сторіс." % (
                             post_line(p), hours, n(p["reach"]), n(p["reach"] / norm, 1), n(norm)))
                    db.set_meta(conn, key, now.isoformat())
                    conn.commit()

        rows = conn.execute("SELECT date, value FROM daily_insights WHERE metric='unfollows' "
                            "ORDER BY date DESC LIMIT 15").fetchall()
        if len(rows) >= 8:
            last, hist = rows[0], [r["value"] for r in rows[1:]]
            base = statistics.mean(hist)
            key = "tg_unf_%s" % last["date"]
            if last["value"] >= max(5, 2 * base) and not db.get_meta(conn, key) \
                    and last["date"] >= (dt.date.today() - dt.timedelta(days=2)).isoformat():
                send("<b>Багато відписок:</b> %s — %d людей (зазвичай близько %s на день).\n"
                     "Подивись, що виходило цього дня, — подробиці в блоці «Підписки та відписки» у VISION." % (
                         dt.date.fromisoformat(last["date"]).strftime("%d.%m"), last["value"], n(base, 1)))
                db.set_meta(conn, key, "1")
                conn.commit()
    finally:
        conn.close()


def daily_loop():
    while True:
        try:
            cfg = _config()
            hour = int(cfg.get("telegram_daily_hour", 9))
            now = dt.datetime.now()
            today = now.date().isoformat()
            if chat_id() and now.hour >= hour and _meta("tg_daily_sent") != today:
                last = _meta("last_collect")
                midnight = dt.datetime.combine(now.date(), dt.time()).astimezone()
                if not last or dt.datetime.fromisoformat(last) < midnight:
                    server.run_collect()  # спершу свіжі дані за вчора
                    for _ in range(120):
                        time.sleep(5)
                        if not server.collect_state.get("running"):
                            break
                send("Доброго ранку, " + _owner() + ".\n\n" + cmd_today())
                _meta("tg_daily_sent", today)
                check_alerts()
        except Exception:
            traceback.print_exc()
        time.sleep(60)


def poll_loop():
    offset = None
    try:
        call("setMyCommands", commands=[{"command": c, "description": d} for c, d in COMMANDS])
    except Exception:
        traceback.print_exc()
    while True:
        try:
            params = {"timeout": 50, "allowed_updates": ["message"]}
            if offset is not None:
                params["offset"] = offset
            for u in call("getUpdates", http_timeout=60, **params) or []:
                offset = u["update_id"] + 1
                if u.get("message"):
                    try:
                        handle(u["message"])
                    except Exception:
                        traceback.print_exc()
        except Exception as e:
            print("[telegram] %s" % e, flush=True)
            time.sleep(10)


def start(server_module):
    global server
    server = server_module
    try:
        if not _token():
            return False
    except Exception:
        return False
    name = ""
    try:
        me = call("getMe") or {}
        name = " @" + me["username"] if me.get("username") else ""
    except RuntimeError as e:
        if " 401 " in str(e) or " 404 " in str(e):
            print("Telegram-бот НЕ запущено: токен бота невірний. Перевірте telegram_token "
                  "у config.json (скопіюйте його з @BotFather ще раз).", flush=True)
            return False
    except Exception:
        pass  # немає інтернету — бот сам підключиться, коли зв'язок з'явиться
    threading.Thread(target=poll_loop, daemon=True).start()
    threading.Thread(target=daily_loop, daemon=True).start()
    print("Telegram-бот запущено%s." % name, flush=True)
    return True
