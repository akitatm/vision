"""Генерує демо-базу з правдоподібними даними, щоб подивитися дашборд без токена.

Запуск:  python3 demo.py   (створює data/demo.db; реальну базу не чіпає)
"""
import datetime as dt
import os
import random

import db

CAPTIONS = [
    "Як я планую контент на тиждень уперед", "5 помилок новачків у зйомці Reels",
    "Ранок без телефона: мій експеримент", "Розбір: чому цей ролик залетів",
    "Мій сетап для зйомки за 15 000 ₴", "Відповідаю на ваші запитання",
    "Закулісся знімального дня", "Топ-3 застосунки для монтажу",
    "Що змінилося за рік ведення блогу", "Простий рецепт продуктивного дня",
    "Порівняла 3 способи робити обкладинки", "Тиждень із життя за 30 секунд",
    "Чек-лист перед публікацією", "Як писати підписи, які читають",
]


def build(path=db.DEMO_DB, seed=7):
    rnd = random.Random(seed)
    if os.path.exists(path):
        os.remove(path)
    conn = db.connect(path)
    today = dt.date.today()
    days = 120
    followers = 1040

    # Публікації: ~3-4 на тиждень, Reels охоплюють більше.
    media = []
    for i in range(days, 0, -1):
        day = today - dt.timedelta(days=i)
        if rnd.random() < 0.5:
            kind = rnd.choices(["REELS", "CAROUSEL_ALBUM", "IMAGE"], [5, 3, 2])[0]
            hour = rnd.choice([9, 12, 13, 18, 19, 20, 21])
            ts = dt.datetime.combine(day, dt.time(hour, rnd.randint(0, 59))).astimezone()
            boost = 1.6 if day.weekday() in (1, 3) else 1.0
            boost *= 1.4 if hour in (19, 20) else 1.0
            base = {"REELS": 900, "CAROUSEL_ALBUM": 520, "IMAGE": 330}[kind]
            viral = 6 if rnd.random() < 0.05 else 1
            reach = int(base * boost * viral * rnd.uniform(0.6, 1.5))
            media.append((day, ts, kind, reach))

    for n, (day, ts, kind, reach) in enumerate(media):
        mid = "demo_%03d" % n
        product = "REELS" if kind == "REELS" else "FEED"
        likes = int(reach * rnd.uniform(0.05, 0.11))
        comments = int(likes * rnd.uniform(0.04, 0.12))
        saved = int(reach * rnd.uniform(0.005, 0.04) * (1.8 if kind == "CAROUSEL_ALBUM" else 1))
        shares = int(reach * rnd.uniform(0.003, 0.025))
        views = int(reach * rnd.uniform(1.3, 2.2))
        caption = rnd.choice(CAPTIONS)
        conn.execute("INSERT INTO media VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (mid, "VIDEO" if kind == "REELS" else kind, product, caption,
                      "https://www.instagram.com/", None,
                      ts.strftime("%Y-%m-%dT%H:%M:%S%z"), likes, comments,
                      ts.isoformat()))
        vals = {"reach": reach, "views": views, "likes": likes, "comments": comments,
                "saved": saved, "shares": shares,
                "total_interactions": likes + comments + saved + shares}
        if kind == "REELS":
            vals["ig_reels_avg_watch_time"] = int(rnd.uniform(3500, 11000))
        else:
            vals["follows"] = int(reach * rnd.uniform(0.001, 0.006))
            vals["profile_visits"] = int(reach * rnd.uniform(0.01, 0.04))
        for k, v in vals.items():
            conn.execute("INSERT INTO media_insights VALUES (?,?,?,?)",
                         (mid, k, v, ts.isoformat()))

    # Сторіс за останні дні.
    for i in range(14):
        ts = dt.datetime.combine(today - dt.timedelta(days=i), dt.time(10, 0)).astimezone()
        for j in range(rnd.randint(0, 3)):
            mid = "demo_story_%d_%d" % (i, j)
            reach = int(rnd.uniform(140, 320))
            conn.execute("INSERT INTO media VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (mid, "IMAGE", "STORY", None, "https://www.instagram.com/",
                          None, (ts + dt.timedelta(hours=j * 3)).strftime(
                              "%Y-%m-%dT%H:%M:%S%z"), None, None, ts.isoformat()))
            for k, v in {"reach": reach, "views": int(reach * 1.2),
                         "replies": rnd.randint(0, 4), "shares": rnd.randint(0, 3),
                         "total_interactions": rnd.randint(1, 12)}.items():
                conn.execute("INSERT INTO media_insights VALUES (?,?,?,?)",
                             (mid, k, v, ts.isoformat()))

    # Денна статистика акаунта, пов'язана з публікаціями.
    reach_by_day = {}
    for day, _, _, reach in media:
        for lag, share in ((0, 0.55), (1, 0.3), (2, 0.15)):
            d = day + dt.timedelta(days=lag)
            reach_by_day[d] = reach_by_day.get(d, 0) + reach * share
    for i in range(days, -1, -1):
        day = today - dt.timedelta(days=i)
        reach = int(reach_by_day.get(day, 0) + rnd.uniform(120, 260))
        new = max(0, int(reach * rnd.uniform(0.004, 0.012)))
        lost = rnd.randint(0, 4)
        followers += new - lost
        interactions = int(reach * rnd.uniform(0.06, 0.1))
        iso = day.isoformat()
        conn.execute("INSERT INTO account_snapshots (date, username, name, picture, followers, "
                     "follows, media_count, biography, website) VALUES (?,?,?,?,?,?,?,?,?)",
                     (iso, "demo_account", "Демо-акаунт", None, followers, 310,
                      len([m for m in media if m[0] <= day]),
                      "пишу про блог і контент ✍️\nдопомагаю запускати особистий бренд\nнові відео щотижня 👇",
                      "https://example.com"))
        for k, v in {"new_followers": new, "follows": new, "unfollows": lost, "reach": reach,
                     "views": int(reach * rnd.uniform(1.8, 2.6)),
                     "accounts_engaged": int(interactions * 0.7),
                     "total_interactions": interactions,
                     "likes": int(interactions * 0.75),
                     "comments": int(interactions * 0.06),
                     "saves": int(interactions * 0.1),
                     "shares": int(interactions * 0.09),
                     "profile_links_taps": rnd.randint(0, 9)}.items():
            conn.execute("INSERT INTO daily_insights VALUES (?,?,?)", (iso, k, v))

    demo = {
        "country": {"UA": 0.62, "PL": 0.11, "DE": 0.08, "CZ": 0.04, "US": 0.04,
                    "GB": 0.03, "CA": 0.03},
        "city": {"Київ, Україна": 0.24, "Львів, Україна": 0.11,
                 "Харків, Україна": 0.05, "Варшава, Польща": 0.05,
                 "Одеса, Україна": 0.04, "Дніпро, Україна": 0.03,
                 "Берлін, Німеччина": 0.03},
        "age": {"13-17": 0.03, "18-24": 0.27, "25-34": 0.41, "35-44": 0.18,
                "45-54": 0.07, "55-64": 0.03, "65+": 0.01},
        "gender": {"F": 0.68, "M": 0.29, "U": 0.03},
    }
    for breakdown, values in demo.items():
        for key, share in values.items():
            conn.execute("INSERT INTO demographics VALUES (?,?,?,?)",
                         (today.isoformat(), breakdown, key, int(share * followers)))
    db.set_meta(conn, "last_collect", dt.datetime.now(dt.timezone.utc).isoformat())
    conn.commit()
    conn.close()
    return path


if __name__ == "__main__":
    print("Демо-базу створено:", build())
