"""Збирач статистики через офіційний Instagram API.

Запуск:  python3 collector.py
Токен і налаштування беруться з config.json (див. config.example.json).
"""
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import db

CONFIG_PATH = os.path.join(db.BASE_DIR, "config.json")
HOST = "https://graph.instagram.com"     # токени «вхід через Instagram» (починаються з IG)
FB_HOST = "https://graph.facebook.com"   # токени «вхід через Facebook / Unified login» (починаються з EAA)

# Денні метрики акаунта, які API віддає як total_value за період.
TOTAL_VALUE_METRICS = [
    "views", "reach", "accounts_engaged", "total_interactions", "likes",
    "comments", "shares", "saves", "replies", "profile_links_taps",
]
# Метрики публікацій за форматами. Непідтримувані API відкидаються автоматично.
MEDIA_METRICS = {
    "REELS": ["reach", "views", "likes", "comments", "saved", "shares",
              "total_interactions", "ig_reels_avg_watch_time",
              "ig_reels_video_view_total_time"],
    "FEED": ["reach", "views", "likes", "comments", "saved", "shares",
             "total_interactions", "follows", "profile_visits"],
    "STORY": ["reach", "views", "replies", "shares", "total_interactions",
              "follows", "profile_visits"],
}
MEDIA_FIELDS = ("id,caption,media_type,media_product_type,timestamp,permalink,"
                "thumbnail_url,media_url,like_count,comments_count")


class ApiError(Exception):
    pass


def log(msg):
    print("[%s] %s" % (dt.datetime.now().strftime("%H:%M:%S"), msg), flush=True)


def load_config():
    if not os.path.exists(CONFIG_PATH):
        raise SystemExit(
            "Немає файлу config.json. Скопіюйте config.example.json у config.json "
            "і вставте свій токен (інструкція в README.md).")
    with open(CONFIG_PATH, encoding="utf-8") as f:
        cfg = json.load(f)
    if not cfg.get("access_token") or "ВСТАВ" in cfg["access_token"]:
        raise SystemExit("У config.json не вказано access_token (токен).")
    cfg.setdefault("api_version", "v23.0")
    cfg.setdefault("max_media", 300)
    return cfg


def save_config(cfg):
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)


class Client:
    def __init__(self, cfg):
        self.cfg = cfg
        self.facebook = cfg["access_token"].strip().startswith("EAA")
        self.base = "%s/%s" % (FB_HOST if self.facebook else HOST, cfg["api_version"])
        self.calls = 0

    def get(self, path, params=None, absolute=False):
        params = dict(params or {})
        params["access_token"] = self.cfg["access_token"]
        url = path if absolute else "%s/%s" % (self.base, path)
        if "?" not in url:
            url += "?" + urllib.parse.urlencode(params)
        for attempt in range(3):
            self.calls += 1
            try:
                with urllib.request.urlopen(url, timeout=30) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", "replace")
                try:
                    err = json.loads(body).get("error", {})
                except ValueError:
                    err = {"message": body[:200]}
                code = err.get("code")
                # 4/17/32/613 — ліміти запитів: чекаємо і пробуємо знову.
                if code in (4, 17, 32, 613) and attempt < 2:
                    log("Ліміт запитів API, чекаю 60 с…")
                    time.sleep(60)
                    continue
                raise ApiError("%s (код %s)" % (err.get("message", "помилка API"), code))
            except urllib.error.URLError as e:
                if attempt < 2:
                    time.sleep(5)
                    continue
                raise ApiError("Немає зв'язку з API: %s" % e.reason)
        raise ApiError("API не відповів")

    def paged(self, path, params, limit):
        out = []
        page = self.get(path, params)
        while True:
            out.extend(page.get("data", []))
            nxt = page.get("paging", {}).get("next")
            if not nxt or len(out) >= limit:
                return out[:limit]
            page = self.get(nxt, absolute=True)

    def insights(self, path, metrics, params):
        """Запитує метрики пачкою; якщо API свариться — по одній, пропускаючи непідтримувані."""
        try:
            p = dict(params, metric=",".join(metrics))
            return self.get(path, p).get("data", [])
        except ApiError:
            if len(metrics) == 1:
                return []
        data = []
        for m in metrics:
            try:
                data.extend(self.get(path, dict(params, metric=m)).get("data", []))
            except ApiError:
                pass
        return data


def day_bounds(day):
    start = dt.datetime.combine(day, dt.time.min, tzinfo=dt.timezone.utc)
    return int(start.timestamp()), int((start + dt.timedelta(days=1)).timestamp())


def metric_value(item):
    if "total_value" in item:
        return item["total_value"].get("value")
    vals = item.get("values") or []
    return vals[0].get("value") if vals else None


def refresh_token_if_needed(client, conn):
    if client.facebook:
        return  # цей токен не потребує продовження
    last = db.get_meta(conn, "token_refreshed_at")
    now = dt.datetime.now(dt.timezone.utc)
    if last and now - dt.datetime.fromisoformat(last) < dt.timedelta(days=7):
        return
    try:
        res = client.get("%s/refresh_access_token" % HOST,
                         {"grant_type": "ig_refresh_token"}, absolute=True)
    except ApiError as e:
        log("Не вдалося продовжити токен: %s" % e)
        return
    if res.get("access_token"):
        client.cfg["access_token"] = res["access_token"]
        save_config(client.cfg)
        expires = now + dt.timedelta(seconds=int(res.get("expires_in", 0)))
        db.set_meta(conn, "token_refreshed_at", now.isoformat())
        db.set_meta(conn, "token_expires_at", expires.isoformat())
        log("Токен продовжено до %s" % expires.date())


def find_ig_user_id(client):
    """Для Facebook-токена: id Instagram-акаунта з config.json або з прив'язаних сторінок."""
    uid = str(client.cfg.get("ig_user_id") or "").strip()
    if uid:
        return uid
    for path in ("me/accounts", "me/assigned_pages"):
        try:
            pages = client.get(path, {"fields": "name,instagram_business_account"})
        except ApiError:
            continue
        for page in pages.get("data", []):
            ig = page.get("instagram_business_account")
            if ig and ig.get("id"):
                return ig["id"]
    raise ApiError("Не знайдено id Instagram-акаунта. Впишіть його в config.json "
                   "у поле ig_user_id (число під іменем акаунта на сторінці Meta).")


def collect_account(client, conn):
    fields = ("username,name,biography,website,profile_picture_url,"
              "followers_count,follows_count,media_count")
    if client.facebook:
        uid = find_ig_user_id(client)
        me = client.get(uid, {"fields": fields})
        me["user_id"] = uid
    else:
        me = client.get("me", {"fields": "user_id,account_type," + fields})
    today = dt.date.today().isoformat()
    conn.execute(
        "INSERT OR REPLACE INTO account_snapshots (date, username, name, picture, followers, "
        "follows, media_count, biography, website) VALUES (?,?,?,?,?,?,?,?,?)",
        (today, me.get("username"), me.get("name"), me.get("profile_picture_url"),
         me.get("followers_count"), me.get("follows_count"), me.get("media_count"),
         me.get("biography"), me.get("website")))
    log("Акаунт @%s: %s підписників" % (me.get("username"), me.get("followers_count")))
    return me.get("user_id") or me.get("id")


def collect_daily(client, conn, uid):
    today = dt.date.today()
    first_run = db.get_meta(conn, "last_collect") is None
    back = 29 if first_run else 4

    # Нові підписники по днях (API зберігає лише останні 30 днів).
    since, _ = day_bounds(today - dt.timedelta(days=back))
    _, until = day_bounds(today - dt.timedelta(days=1))
    for item in client.insights("%s/insights" % uid, ["follower_count"],
                                {"period": "day", "since": since, "until": until}):
        for v in item.get("values", []):
            end = dt.datetime.fromisoformat(v["end_time"].replace("+0000", "+00:00"))
            day = (end - dt.timedelta(days=1)).date().isoformat()
            conn.execute("INSERT OR REPLACE INTO daily_insights VALUES (?,?,?)",
                         (day, "new_followers", v.get("value") or 0))

    # Решта метрик — окремо за кожен день.
    for i in range(back, -1, -1):
        day = today - dt.timedelta(days=i)
        s, u = day_bounds(day)
        data = client.insights("%s/insights" % uid, TOTAL_VALUE_METRICS,
                               {"period": "day", "metric_type": "total_value",
                                "since": s, "until": u})
        for item in data:
            val = metric_value(item)
            if val is not None:
                conn.execute("INSERT OR REPLACE INTO daily_insights VALUES (?,?,?)",
                             (day.isoformat(), item["name"], val))
    log("Денну статистику за %d дн. зібрано" % (back + 1))
    collect_follows(client, conn, uid)


def collect_follows(client, conn, uid):
    """Підписки та відписки по днях (follows_and_unfollows з розбивкою за follow_type)."""
    today = dt.date.today()
    back = 4 if db.get_meta(conn, "follows_backfilled") else 29
    got = 0
    for i in range(back, -1, -1):
        day = today - dt.timedelta(days=i)
        s, u = day_bounds(day)
        data = client.insights("%s/insights" % uid, ["follows_and_unfollows"],
                               {"period": "day", "metric_type": "total_value",
                                "breakdown": "follow_type", "since": s, "until": u})
        values = {"follows": 0, "unfollows": 0}
        found = False
        for item in data:
            for b in item.get("total_value", {}).get("breakdowns", []):
                for r in b.get("results", []):
                    kind = (r.get("dimension_values") or [""])[0].upper()
                    if kind == "FOLLOWER":
                        values["follows"] = r.get("value") or 0
                    elif kind == "NON_FOLLOWER":
                        values["unfollows"] = r.get("value") or 0
                    found = True
            if not found and "total_value" in item:
                found = True  # день без підписок/відписок
        if found:
            got += 1
            for k, v in values.items():
                conn.execute("INSERT OR REPLACE INTO daily_insights VALUES (?,?,?)",
                             (day.isoformat(), k, v))
    if got:
        db.set_meta(conn, "follows_backfilled", "1")
    log("Підписки та відписки: %d дн." % got)


def store_media(conn, m, product):
    conn.execute(
        "INSERT INTO media VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
        "caption=excluded.caption, thumbnail=excluded.thumbnail, "
        "like_count=excluded.like_count, comments_count=excluded.comments_count, "
        "updated_at=excluded.updated_at",
        (m["id"], m.get("media_type"), product, m.get("caption"), m.get("permalink"),
         m.get("thumbnail_url") or m.get("media_url"), m.get("timestamp"),
         m.get("like_count"), m.get("comments_count"),
         dt.datetime.now(dt.timezone.utc).isoformat()))


def collect_media_insights(client, conn, media_id, product):
    metrics = MEDIA_METRICS.get(product, MEDIA_METRICS["FEED"])
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    for item in client.insights("%s/insights" % media_id, metrics, {}):
        val = metric_value(item)
        if val is not None:
            conn.execute("INSERT OR REPLACE INTO media_insights VALUES (?,?,?,?)",
                         (media_id, item["name"], val, now))


def collect_media(client, conn, uid):
    items = client.paged("%s/media" % uid, {"fields": MEDIA_FIELDS, "limit": 50},
                         client.cfg["max_media"])
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=45)
    known = {r["media_id"] for r in conn.execute(
        "SELECT DISTINCT media_id FROM media_insights")}
    refreshed = 0
    for m in items:
        product = m.get("media_product_type") or "FEED"
        store_media(conn, m, product)
        posted = dt.datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
        # Свіжі публікації оновлюємо щоразу, старі — лише якщо ще не зібрані.
        if posted > cutoff or m["id"] not in known:
            collect_media_insights(client, conn, m["id"], product)
            refreshed += 1
    log("Публікацій: %d, оновлено статистику в %d" % (len(items), refreshed))

    # Сторіс доступні в API лише 24 години — тому збір варто запускати кілька разів на день.
    stories = client.paged("%s/stories" % uid, {"fields": MEDIA_FIELDS}, 100)
    for s in stories:
        store_media(conn, s, "STORY")
        collect_media_insights(client, conn, s["id"], "STORY")
    if stories:
        log("Активних сторіс: %d" % len(stories))


def collect_demographics(client, conn, uid):
    today = dt.date.today().isoformat()
    for breakdown in ("country", "city", "age", "gender"):
        params = {"period": "lifetime", "metric_type": "total_value",
                  "breakdown": breakdown}
        data = client.insights("%s/insights" % uid, ["follower_demographics"], params)
        if not data:
            data = client.insights("%s/insights" % uid, ["follower_demographics"],
                                   dict(params, timeframe="this_month"))
        for item in data:
            for b in item.get("total_value", {}).get("breakdowns", []):
                for r in b.get("results", []):
                    key = ", ".join(r.get("dimension_values", []))
                    conn.execute("INSERT OR REPLACE INTO demographics VALUES (?,?,?,?)",
                                 (today, breakdown, key, r.get("value")))
    log("Демографію оновлено")


def run(conn=None):
    cfg = load_config()
    client = Client(cfg)
    own = conn is None
    conn = conn or db.connect(db.REAL_DB)
    try:
        refresh_token_if_needed(client, conn)
        uid = collect_account(client, conn)
        conn.commit()
        for step in (collect_daily, collect_media, collect_demographics):
            try:
                step(client, conn, uid)
            except ApiError as e:
                log("Крок %s пропущено: %s" % (step.__name__, e))
            conn.commit()
        db.set_meta(conn, "last_collect", dt.datetime.now(dt.timezone.utc).isoformat())
        conn.commit()
        log("Готово. Запитів до API: %d" % client.calls)
    finally:
        if own:
            conn.close()


if __name__ == "__main__":
    try:
        run()
    except ApiError as e:
        sys.exit("Помилка API: %s" % e)
