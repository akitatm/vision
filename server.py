"""Локальний дашборд статистики Instagram.

Запуск:
    python3 server.py          — ваші реальні дані (потрібен config.json)
    python3 server.py --demo   — демо-дані, без токена
Потім відкрийте http://localhost:8765
"""
import datetime as dt
import json
import os
import sys
import threading
import time
import traceback
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import db

PORT = int(os.environ.get("PORT", 8765))
STATIC_DIR = os.path.join(db.BASE_DIR, "static")
DEMO = "--demo" in sys.argv
DB_PATH = db.DEMO_DB if DEMO else db.REAL_DB

TYPE_LABELS = {"REELS": "Reels", "CAROUSEL_ALBUM": "Карусель", "IMAGE": "Фото",
               "VIDEO": "Відео", "STORY": "Сторіс"}
WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд"]

collect_state = {"running": False, "last_error": None, "last_finished": None}
collect_lock = threading.Lock()
bot_enabled = False


def parse_ts(s):
    return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%S%z").astimezone()


def media_format(row):
    if row["product_type"] == "REELS":
        return "Reels"
    if row["product_type"] == "STORY":
        return "Сторіс"
    return TYPE_LABELS.get(row["media_type"], row["media_type"] or "Пост")


def load_media(conn, since):
    rows = conn.execute("SELECT * FROM media ORDER BY timestamp DESC").fetchall()
    ins = {}
    for r in conn.execute("SELECT media_id, metric, value FROM media_insights"):
        ins.setdefault(r["media_id"], {})[r["metric"]] = r["value"]
    out = []
    for r in rows:
        ts = parse_ts(r["timestamp"])
        if ts.date() < since:
            continue
        m = ins.get(r["id"], {})
        likes = m.get("likes", r["like_count"] or 0) or 0
        comments = m.get("comments", r["comments_count"] or 0) or 0
        saved = m.get("saved", 0) or 0
        shares = m.get("shares", 0) or 0
        reach = m.get("reach") or 0
        interactions = m.get("total_interactions") or (likes + comments + saved + shares)
        out.append({
            "id": r["id"], "format": media_format(r), "caption": (r["caption"] or "")[:600],
            "permalink": r["permalink"], "thumbnail": r["thumbnail"],
            "timestamp": ts.isoformat(), "date": ts.date().isoformat(),
            "weekday": ts.weekday(), "hour": ts.hour,
            "reach": reach, "views": m.get("views") or 0, "likes": likes,
            "comments": comments, "saved": saved, "shares": shares,
            "follows": m.get("follows"), "profile_visits": m.get("profile_visits"),
            "replies": m.get("replies"),
            "avg_watch": (m.get("ig_reels_avg_watch_time") or 0) / 1000 or None,
            "total_watch": (m.get("ig_reels_video_view_total_time") or 0) / 1000 or None,
            "interactions": interactions,
            "er": round(interactions / reach * 100, 2) if reach else None,
        })
    return out


def sum_metric(conn, metric, start, end, min_coverage=0.0):
    """Сума за період. Якщо даних менше за min_coverage від кількості днів — None (порівнювати нечесно)."""
    row = conn.execute(
        "SELECT SUM(value) s, COUNT(*) c FROM daily_insights WHERE metric=? AND date BETWEEN ? AND ?",
        (metric, start.isoformat(), end.isoformat())).fetchone()
    days = (end - start).days + 1
    if not row["c"] or row["c"] < days * min_coverage:
        return None
    return row["s"]


def followers_at(conn, day, before=True):
    op, order = ("<=", "DESC") if before else (">=", "ASC")
    row = conn.execute(
        "SELECT date, followers FROM account_snapshots WHERE date %s ? ORDER BY date %s LIMIT 1"
        % (op, order), (day.isoformat(),)).fetchone()
    return (row["date"], row["followers"]) if row else (None, None)


def avg(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def period_kpis(conn, start, end, posts, followers_end, min_coverage=0.0):
    feed = [p for p in posts if p["format"] != "Сторіс"]
    d_start, f_start = followers_at(conn, start - dt.timedelta(days=1))
    if f_start is None:
        d_start, f_start = followers_at(conn, start, False)
    d_end, f_end = followers_at(conn, end)
    growth = None
    if f_start is not None and f_end is not None and d_start != d_end:
        growth = f_end - f_start

    def s(metric):
        return sum_metric(conn, metric, start, end, min_coverage)
    return {
        "followers": f_end if f_end is not None else followers_end,
        "followers_growth": growth,
        "new_followers": s("new_followers"),
        "follows": s("follows") if s("follows") is not None else s("new_followers"),
        "unfollows": s("unfollows"),
        "reach": s("reach"),
        "views": s("views"),
        "interactions": s("total_interactions"),
        "link_taps": s("profile_links_taps"),
        "posts": len(feed),
        "stories": len(posts) - len(feed),
        "avg_reach": avg([p["reach"] for p in feed]),
        "avg_er": avg([p["er"] for p in feed]),
    }


def build_tips(posts, formats, heat, kpis, prev):
    tips = []
    feed = [p for p in posts if p["format"] != "Сторіс" and p["reach"]]
    if kpis.get("reach") and prev.get("reach"):
        ch = (kpis["reach"] - prev["reach"]) / prev["reach"] * 100
        tips.append("Охоплення %s на %.0f%% порівняно з минулим періодом." % (
            "зросло" if ch >= 0 else "впало", abs(ch)))
    ranked = [f for f in formats if f["count"] >= 2 and f["format"] != "Сторіс"]
    if len(ranked) >= 2:
        ranked.sort(key=lambda f: f["avg_reach"] or 0, reverse=True)
        a, b = ranked[0], ranked[-1]
        if b["avg_reach"]:
            tips.append("Формат «%s» у середньому охоплює в %.1f раза більше людей, ніж «%s»." % (
                a["format"], a["avg_reach"] / b["avg_reach"], b["format"]))
    best_saves = sorted(ranked, key=lambda f: f["save_rate"] or 0, reverse=True)
    if best_saves and best_saves[0]["save_rate"]:
        tips.append("Найчастіше зберігають формат «%s» — %.1f%% від охоплення." % (
            best_saves[0]["format"], best_saves[0]["save_rate"]))
    if heat["best"]:
        tips.append("Найкращий час для публікацій за вашими даними: %s." % heat["best"])
    if feed:
        top = max(feed, key=lambda p: p["reach"])
        med = sorted(p["reach"] for p in feed)[len(feed) // 2]
        if med and top["reach"] > med * 2:
            tips.append("Найкращий пост періоду («%s») набрав охоплення в %.1f раза вище за медіану — "
                        "варто повторити тему або подачу." % (
                            (top["caption"] or "без підпису")[:50], top["reach"] / med))
    return tips


def heatmap_data(conn, today):
    heat_posts = [p for p in load_media(conn, today - dt.timedelta(days=180))
                  if p["format"] != "Сторіс" and p["reach"]]
    slots = ["6–10", "10–14", "14–18", "18–22", "22–6"]

    def slot(h):
        for i, (a, b) in enumerate(((6, 10), (10, 14), (14, 18), (18, 22))):
            if a <= h < b:
                return i
        return 4
    cells = {}
    for p in heat_posts:
        cells.setdefault((p["weekday"], slot(p["hour"])), []).append(p["reach"])
    grid = [[None] * len(slots) for _ in WEEKDAYS]
    counts = [[0] * len(slots) for _ in WEEKDAYS]
    for (w, s), vals in cells.items():
        grid[w][s] = sum(vals) / len(vals)
        counts[w][s] = len(vals)
    best = None
    candidates = [(grid[w][s], w, s) for w in range(7) for s in range(len(slots))
                  if grid[w][s] is not None and counts[w][s] >= 2]
    if candidates:
        _, w, s = max(candidates)
        best = "%s, %s" % (WEEKDAYS[w], slots[s])
    return {"weekdays": WEEKDAYS, "slots": slots, "grid": grid, "counts": counts,
            "best": best, "posts": len(heat_posts)}


WATCH_BUCKETS = [(0, 3, "до 3 с"), (3, 5, "3–5 с"), (5, 8, "5–8 с"), (8, 12, "8–12 с"), (12, 10 ** 6, "12+ с")]


def retention_data(posts):
    reels = [p for p in posts if p["format"] == "Reels" and p.get("avg_watch")]
    if not reels:
        return {"count": 0, "reels": [], "buckets": [], "tips": []}
    watches = sorted(p["avg_watch"] for p in reels)
    total_views = sum(p["views"] or 0 for p in reels)
    total_reach = sum(p["reach"] or 0 for p in reels)
    buckets = []
    for lo, hi, label in WATCH_BUCKETS:
        items = [p for p in reels if lo <= p["avg_watch"] < hi]
        buckets.append({"label": label, "count": len(items),
                        "avg_reach": avg([p["reach"] for p in items]),
                        "avg_er": avg([p["er"] for p in items])})
    tips = []
    if len(reels) >= 8:
        q = len(reels) // 4
        by_watch = sorted(reels, key=lambda p: p["avg_watch"])
        low, high = by_watch[:q], by_watch[-q:]
        lr, hr = avg([p["reach"] for p in low]), avg([p["reach"] for p in high])
        if lr and hr:
            tips.append("Reels, які додивляються найдовше (у середньому %.1f с), набирають охоплення в %.1f раза "
                        "більше, ніж ті, що гортають швидше (%.1f с)." % (
                            avg([p["avg_watch"] for p in high]), hr / lr, avg([p["avg_watch"] for p in low])))
    vpr = total_views / total_reach if total_reach else None
    if vpr and vpr > 1.3:
        tips.append("На одного глядача припадає %.1f перегляду — ролики переглядають повторно." % vpr)
    return {
        "count": len(reels),
        "avg_watch": avg(watches),
        "median_watch": watches[len(watches) // 2],
        "views_per_reach": vpr,
        "total_watch_hours": sum((p.get("total_watch") or 0) for p in reels) / 3600 or None,
        "buckets": buckets,
        "reels": sorted(reels, key=lambda p: p["avg_watch"], reverse=True),
        "tips": tips,
    }


def unfollow_days(conn, start, end, posts, limit=5):
    rows = conn.execute(
        "SELECT date, value FROM daily_insights WHERE metric='unfollows' AND date BETWEEN ? AND ? "
        "AND value > 0 ORDER BY value DESC, date DESC LIMIT ?",
        (start.isoformat(), end.isoformat(), limit)).fetchall()
    out = []
    for r in rows:
        d = dt.date.fromisoformat(r["date"])
        near = [p for p in posts if p["date"] in (d.isoformat(), (d - dt.timedelta(days=1)).isoformat())]
        out.append({"date": r["date"], "unfollows": int(r["value"]),
                    "posts": ["%s «%s»" % (p["format"], " ".join((p["caption"] or "без підпису").split())[:60]) for p in near]})
    return out


def build_period(start, end, prev_start, prev_end, label, period_key):
    conn = db.connect(DB_PATH)
    try:
        today = dt.date.today()
        days = (end - start).days + 1
        acc = conn.execute("SELECT * FROM account_snapshots ORDER BY date DESC LIMIT 1").fetchone()
        account = dict(acc) if acc else None
        all_posts = [p for p in load_media(conn, prev_start) if p["date"] <= end.isoformat()]
        posts = [p for p in all_posts if p["date"] >= start.isoformat()]
        prev_posts = [p for p in all_posts if p["date"] <= prev_end.isoformat()]
        f_now = account["followers"] if account else None
        kpis = period_kpis(conn, start, end, posts, f_now)
        # Минулий період порівнюємо, лише якщо по ньому є дані хоча б за 80% днів.
        prev = period_kpis(conn, prev_start, prev_end, prev_posts, f_now, min_coverage=0.8)

        dates = [(start + dt.timedelta(days=i)).isoformat() for i in range(days)]
        daily = {}
        for r in conn.execute("SELECT * FROM daily_insights WHERE date BETWEEN ? AND ?",
                              (start.isoformat(), end.isoformat())):
            daily.setdefault(r["metric"], {})[r["date"]] = r["value"]
        snaps = {r["date"]: r["followers"] for r in conn.execute(
            "SELECT date, followers FROM account_snapshots WHERE date BETWEEN ? AND ?",
            (start.isoformat(), end.isoformat()))}
        series = {"dates": dates, "followers": [snaps.get(d) for d in dates]}
        for key in ("follows", "unfollows", "new_followers", "reach", "views", "total_interactions"):
            series[key] = [daily.get(key, {}).get(d) for d in dates]
        if not any(v is not None for v in series["follows"]):
            series["follows"] = series["new_followers"]

        groups = {}
        for p in posts:
            groups.setdefault(p["format"], []).append(p)
        formats = []
        for fmt, items in sorted(groups.items(), key=lambda x: -len(x[1])):
            reach_total = sum(p["reach"] for p in items)
            formats.append({
                "format": fmt, "count": len(items),
                "avg_reach": avg([p["reach"] for p in items]),
                "avg_er": avg([p["er"] for p in items]),
                "avg_interactions": avg([p["interactions"] for p in items]),
                "save_rate": sum(p["saved"] for p in items) / reach_total * 100 if reach_total else None,
                "share_rate": sum(p["shares"] for p in items) / reach_total * 100 if reach_total else None,
            })

        heat = heatmap_data(conn, today)
        demo_date = conn.execute("SELECT MAX(date) d FROM demographics").fetchone()["d"]
        demographics = {}
        if demo_date:
            for r in conn.execute("SELECT * FROM demographics WHERE date=? ORDER BY value DESC",
                                  (demo_date,)):
                demographics.setdefault(r["breakdown"], []).append(
                    {"key": r["key"], "value": r["value"]})
        feed = [p for p in posts if p["format"] != "Сторіс"]
        retention = retention_data(feed)
        tips = build_tips(posts, formats, heat, kpis, prev) + retention["tips"][:1]
        if kpis.get("unfollows") is not None and kpis.get("follows"):
            tips.append("Підписалися %d, відписалися %d — чистий приріст %+d." % (
                kpis["follows"], kpis["unfollows"], kpis["follows"] - kpis["unfollows"]))

        return {
            "demo": DEMO, "days": days, "label": label, "period_key": period_key,
            "range": {"start": start.isoformat(), "end": end.isoformat()},
            "account": account, "kpis": kpis, "prev": prev, "series": series,
            "posts": feed,
            "stories": [p for p in posts if p["format"] == "Сторіс"],
            "formats": formats, "heatmap": heat, "demographics": demographics,
            "retention": retention,
            "unfollow_days": unfollow_days(conn, start, end, all_posts),
            "tips": tips,
            "meta": {
                "last_collect": db.get_meta(conn, "last_collect"),
                "token_expires_at": db.get_meta(conn, "token_expires_at"),
                "has_config": os.path.exists(os.path.join(db.BASE_DIR, "config.json")),
            },
            "collect": collect_state,
        }
    finally:
        conn.close()


def dashboard(days):
    today = dt.date.today()
    start = today - dt.timedelta(days=days - 1)
    prev_end = start - dt.timedelta(days=1)
    prev_start = prev_end - dt.timedelta(days=days - 1)
    return build_period(start, today, prev_start, prev_end,
                        "останні %d дн." % days, "last%d" % days)


MONTHS = ["січень", "лютий", "березень", "квітень", "травень", "червень", "липень", "серпень",
          "вересень", "жовтень", "листопад", "грудень"]


def month_bounds(key):
    y, m = map(int, key.split("-"))
    start = dt.date(y, m, 1)
    nxt = dt.date(y + (m == 12), m % 12 + 1, 1)
    end = min(nxt - dt.timedelta(days=1), dt.date.today())
    prev_end = start - dt.timedelta(days=1)
    return start, end, prev_end.replace(day=1), prev_end


def month_report(key):
    start, end, prev_start, prev_end = month_bounds(key)
    y, m = map(int, key.split("-"))
    d = build_period(start, end, prev_start, prev_end, "%s %d" % (MONTHS[m - 1], y), key)
    d["month"] = key
    d["complete"] = end.month != dt.date.today().month or end.year != dt.date.today().year
    d["months"] = available_months()
    return d


def available_months():
    conn = db.connect(DB_PATH)
    try:
        row = conn.execute("SELECT MIN(date) d FROM daily_insights").fetchone()
        first = dt.date.fromisoformat(row["d"]) if row and row["d"] else dt.date.today()
        m_row = conn.execute("SELECT MIN(timestamp) t FROM media").fetchone()
        if m_row and m_row["t"]:
            first = min(first, parse_ts(m_row["t"]).date())
    finally:
        conn.close()
    first = max(first, dt.date.today() - dt.timedelta(days=366))
    out, cur = [], dt.date.today().replace(day=1)
    while cur >= first.replace(day=1):
        out.append({"key": cur.strftime("%Y-%m"), "label": "%s %d" % (MONTHS[cur.month - 1], cur.year)})
        cur = (cur - dt.timedelta(days=1)).replace(day=1)
    return out


def owner_name():
    """Ім'я власника для привітань (config.json → owner_name)."""
    try:
        with open(os.path.join(db.BASE_DIR, "config.json"), encoding="utf-8") as f:
            name = str(json.load(f).get("owner_name") or "").strip()
    except Exception:
        name = ""
    return name if name and "ВАШЕ" not in name else "друже"


def period_for(params):
    """Дані періоду за параметрами запиту: month=YYYY-MM або days=N."""
    month = (params.get("month") or [""])[0] if isinstance(params.get("month"), list) else params.get("month")
    if month:
        return month_report(month)
    days = params.get("days", 30)
    days = int(days[0] if isinstance(days, list) else days)
    return dashboard(max(7, min(days, 365)))


def run_collect():
    if DEMO:
        return False, "У демо-режимі збір не запускається."
    if not collect_lock.acquire(blocking=False):
        return False, "Збір уже триває."

    def worker():
        import collector
        collect_state.update(running=True, last_error=None)
        try:
            collector.run()
            if bot_enabled:
                import telegram_bot
                telegram_bot.check_alerts()
        except BaseException as e:  # SystemExit з load_config теж ловимо
            collect_state["last_error"] = str(e)
            if isinstance(e, (collector.ApiError, SystemExit)):
                print("Збір даних не вдався: %s" % e, flush=True)
            else:
                traceback.print_exc()
        finally:
            collect_state.update(running=False,
                                 last_finished=dt.datetime.now(dt.timezone.utc).isoformat())
            collect_lock.release()
    threading.Thread(target=worker, daemon=True).start()
    return True, "Збір запущено."


def scheduler():
    """Поки сервер відкритий, збирає дані раз на N годин (за замовчуванням 6)."""
    hours = 6
    cfg_path = os.path.join(db.BASE_DIR, "config.json")
    while True:
        try:
            if os.path.exists(cfg_path):
                with open(cfg_path, encoding="utf-8") as f:
                    hours = float(json.load(f).get("collect_every_hours", 6))
                conn = db.connect(DB_PATH)
                last = db.get_meta(conn, "last_collect")
                if bot_enabled:
                    # Поки є свіжий пост (до 48 год), перевіряємо частіше — щоб вчасно помітити, що він залітає.
                    newest = conn.execute("SELECT MAX(timestamp) t FROM media WHERE COALESCE(product_type, '') != 'STORY'").fetchone()["t"]
                    if newest and dt.datetime.now(dt.timezone.utc) - parse_ts(newest) < dt.timedelta(hours=48):
                        hours = min(hours, 2)
                conn.close()
                due = (not last or dt.datetime.now(dt.timezone.utc)
                       - dt.datetime.fromisoformat(last) > dt.timedelta(hours=hours))
                if due:
                    run_collect()
        except Exception:
            traceback.print_exc()
        time.sleep(600)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=STATIC_DIR, **kw)

    def end_headers(self):
        # Браузер завжди звіряється з сервером — після оновлень дизайну не буде старої версії.
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-cache, must-revalidate")
        super().end_headers()

    def log_message(self, fmt, *args):
        if "/api/" in (str(args[0]) if args else ""):
            return
        super().log_message(fmt, *args)

    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlparse(self.path)
        params = parse_qs(url.query)
        routes = {
            "/api/dashboard": lambda: period_for(params),
            "/api/report": lambda: month_report(params.get("month", [dt.date.today().strftime("%Y-%m")])[0]),
            "/api/months": available_months,
            "/api/status": lambda: collect_state,
            "/api/settings": lambda: {"owner_name": owner_name()},
        }
        if url.path in routes:
            try:
                self.send_json(routes[url.path]())
            except Exception as e:
                traceback.print_exc()
                self.send_json({"error": str(e)}, 500)
            return
        super().do_GET()

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/collect":
            ok, msg = run_collect()
            self.send_json({"ok": ok, "message": msg}, 200 if ok else 409)
            return
        self.send_json({"error": "not found"}, 404)


def main():
    if DEMO and not os.path.exists(db.DEMO_DB):
        import demo
        demo.build()
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError as e:
        if e.errno == 48:  # порт зайнятий
            sys.exit("VISION уже запущений (порт %d зайнятий). Відкрийте http://localhost:%d "
                     "або спершу зупиніть його: kill $(lsof -t -iTCP:%d -sTCP:LISTEN)" % (PORT, PORT, PORT))
        raise
    if not DEMO:
        global bot_enabled
        import telegram_bot
        bot_enabled = telegram_bot.start(sys.modules[__name__])
        threading.Thread(target=scheduler, daemon=True).start()
    print("Дашборд%s: http://localhost:%d  (Ctrl+C — зупинити)" % (
        " (демо)" if DEMO else "", PORT), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
