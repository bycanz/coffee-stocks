"""Coffee market context: prices, currencies, weather alerts, fund positioning, headlines.

Every section is fetched independently; a failing source is skipped, never fatal.
All sources are free and need no API key.
"""
import datetime as dt
import html
import json
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

UA = {"User-Agent": "Mozilla/5.0 (coffee-stocks report)"}

# Growing regions to watch. heat = daily max (°C) that counts as heat stress.
REGIONS = [
    # name, lat, lon, heat threshold, check dry season (Brazil flowering Sep–Nov)
    ("Sul de Minas (BR)",       -21.55, -45.43, 33, True),
    ("Cerrado Mineiro (BR)",    -18.94, -46.99, 33, True),
    ("Espírito Santo (BR)",     -18.71, -40.40, 36, True),
    ("Central Highlands (VN)",   12.67, 108.04, 36, False),
    ("Huila (CO)",                1.85, -76.05, 33, False),
    ("Copán (HN)",               14.77, -88.78, 33, False),
    ("Uganda (Masaka)",          -0.33,  31.73, 36, False),
]

NEWS_QUERIES = [
    "arabica OR robusta coffee prices",
    "coffee futures",
    "coffee harvest Brazil OR Vietnam OR Colombia",
]
NEWS_SKIP = re.compile(r"market (size|to 20|report|research|outlook)|CAGR|forecast to 20|"
                       r"industry analysis|press release|recipe|starbucks|caf[eé] near",
                       re.I)
NEWS_KEEP = re.compile(r"coffee|arabica|robusta|caf[eé]", re.I)


def _get(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _pct(a, b):
    return (a / b - 1) * 100 if b else 0.0


def _sign(x, digits=1):
    return f"{'+' if x >= 0 else '−'}{_de(abs(x), digits)}"


def _de(x, digits=2):
    """German number format: 5,70 / 3.499,79"""
    s = f"{x:,.{digits}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


# ---------------------------------------------------------------- prices / FX

def _yahoo_closes(symbol):
    data = json.loads(_get(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}"
        "?range=1mo&interval=1d"))
    res = data["chart"]["result"][0]
    closes = [c for c in res["indicators"]["quote"][0]["close"] if c is not None]
    price = res["meta"].get("regularMarketPrice") or closes[-1]
    if closes and abs(closes[-1] - price) > 1e-9:
        closes.append(price)  # today's price not yet in daily closes
    return closes


def _changes(closes):
    last = closes[-1]
    day = _pct(last, closes[-2]) if len(closes) >= 2 else 0.0
    week = _pct(last, closes[-6]) if len(closes) >= 6 else _pct(last, closes[0])
    return last, day, week


def prices():
    lines = []
    try:
        last, day, week = _changes(_yahoo_closes("KC=F"))
        flag = " ⚠️ big move" if abs(day) >= 3 or abs(week) >= 7 else ""
        lines.append(f"☕ Arabica (KC): {_de(last)} ¢/lb ({_sign(day)}% day, {_sign(week)}% week){flag}")
    except Exception as e:
        lines.append(f"☕ Arabica price unavailable ({type(e).__name__})")

    for sym, label, big_day, big_week, note in [
        ("BRL=X", "USD/BRL", 1.0, 3.0, "Brazilian real"),
        ("COP=X", "USD/COP", 1.5, 4.0, "Colombian peso"),
    ]:
        try:
            last, day, week = _changes(_yahoo_closes(sym))
            line = f"💱 {label}: {_de(last)} ({_sign(day)}% day, {_sign(week)}% week)"
            if abs(day) >= big_day or abs(week) >= big_week:
                move = day if abs(day) >= big_day else week
                if move >= 0:  # more local currency per dollar = weaker currency
                    line += f" ⚠️ {note} weaker → farmers sell more, usually bearish"
                else:
                    line += f" ⚠️ {note} stronger → farmers hold back, usually bullish"
            lines.append(line)
        except Exception as e:
            lines.append(f"💱 {label} unavailable ({type(e).__name__})")
    return lines


# ---------------------------------------------------------------- weather

def weather(today=None):
    today = today or dt.date.today()
    lat = ",".join(str(r[1]) for r in REGIONS)
    lon = ",".join(str(r[2]) for r in REGIONS)
    url = ("https://api.open-meteo.com/v1/forecast?"
           f"latitude={lat}&longitude={lon}"
           "&daily=temperature_2m_min,temperature_2m_max,precipitation_sum"
           "&past_days=14&forecast_days=7&timezone=auto")
    try:
        data = json.loads(_get(url))
    except Exception as e:
        return [f"Weather data unavailable ({type(e).__name__})"]
    if isinstance(data, dict):
        data = [data]

    alerts = []
    for (name, _, _, heat, dry_check), d in zip(REGIONS, data):
        days = d["daily"]
        dates = [dt.date.fromisoformat(x) for x in days["time"]]
        fut = [i for i, x in enumerate(dates) if x >= today]
        past = [i for i, x in enumerate(dates) if x < today]
        tmin = days["temperature_2m_min"]
        tmax = days["temperature_2m_max"]
        rain = days["precipitation_sum"]

        cold = [(tmin[i], dates[i]) for i in fut if tmin[i] is not None and tmin[i] <= 3]
        if cold:
            t, day = min(cold)
            sev = "🥶 FROST" if t <= 0 else "🥶 Frost risk"
            alerts.append(f"{sev} {name}: down to {_de(t, 1)} °C on {day:%d.%m.}")

        hot = [(tmax[i], dates[i]) for i in fut if tmax[i] is not None and tmax[i] >= heat]
        if hot:
            t, day = max(hot)
            alerts.append(f"🔥 Heat {name}: up to {_de(t, 1)} °C on {day:%d.%m.}")

        wet = [(rain[i], dates[i]) for i in fut if rain[i] is not None and rain[i] >= 50]
        week_rain = sum(rain[i] or 0 for i in fut)
        if wet:
            r, day = max(wet)
            alerts.append(f"🌧 Heavy rain {name}: {r:.0f} mm on {day:%d.%m.} "
                          f"({week_rain:.0f} mm in 7 days)")
        elif week_rain >= 150:
            alerts.append(f"🌧 Very wet {name}: {week_rain:.0f} mm expected in 7 days")

        if dry_check and today.month in (9, 10, 11):
            total = sum(rain[i] or 0 for i in past + fut)
            if total < 15:
                alerts.append(f"🏜 Dry during flowering {name}: only {total:.0f} mm "
                              "in the last 14 + next 7 days")
    return alerts


# ---------------------------------------------------------------- fund positioning

def positioning(today=None):
    """Managed-money (hedge fund) net position in Coffee C, CFTC report.
    Published Fridays; shown only in the Friday email."""
    today = today or dt.date.today()
    if today.weekday() != 4:
        return []
    url = ("https://publicreporting.cftc.gov/resource/72hh-3qpy.json?"
           + urllib.parse.urlencode({
               "$where": "cftc_contract_market_code='083731'",
               "$order": "report_date_as_yyyy_mm_dd DESC",
               "$limit": "2"}))
    try:
        rows = json.loads(_get(url))
        cur, prev = rows[0], rows[1]
        net = int(cur["m_money_positions_long_all"]) - int(cur["m_money_positions_short_all"])
        pnet = int(prev["m_money_positions_long_all"]) - int(prev["m_money_positions_short_all"])
        d = dt.date.fromisoformat(cur["report_date_as_yyyy_mm_dd"][:10])
        side = "long (betting on higher prices)" if net >= 0 else "short (betting on lower prices)"
        chg = net - pnet
        line = (f"🏦 Hedge funds (CFTC, {d:%d.%m.}): net {side} {_de(abs(net), 0)} contracts, "
                f"{'+' if chg >= 0 else '−'}{_de(abs(chg), 0)} vs. last week")
        if (net >= 0) != (pnet >= 0):
            line += " ⚠️ funds switched sides"
        return [line]
    except Exception as e:
        return [f"🏦 CFTC positioning unavailable ({type(e).__name__})"]


# ---------------------------------------------------------------- headlines

def _norm(title):
    return re.sub(r"[^a-z0-9 ]", "", title.lower())[:60]


def headlines(limit=5):
    seen, sources, items = set(), set(), []
    for window in ("1d", "2d"):
        for q in NEWS_QUERIES:
            url = ("https://news.google.com/rss/search?"
                   + urllib.parse.urlencode({"q": f"{q} when:{window}", "hl": "en-US",
                                             "gl": "US", "ceid": "US:en"}))
            try:
                root = ET.fromstring(_get(url))
            except Exception:
                continue
            for it in root.iter("item"):
                full = (it.findtext("title") or "").strip()
                link = (it.findtext("link") or "").strip()
                src = (it.findtext("source") or "").strip()
                title = full
                if src and full.endswith(" - " + src):
                    title = full[: -len(src) - 3]
                if not NEWS_KEEP.search(title) or NEWS_SKIP.search(title):
                    continue
                key = _norm(title)
                if key in seen or src in sources:  # at most one headline per source
                    continue
                seen.add(key)
                sources.add(src)
                items.append({"title": title, "source": src, "link": link})
        if len(items) >= limit:
            break
    return items[:limit]


# ---------------------------------------------------------------- assemble

def build(today=None):
    """Return (plain_text, html_text, short_text_for_whatsapp)."""
    p = prices()
    w = weather(today)
    c = positioning(today)
    news = headlines()

    text = ["", "📈 MARKET", *p, *c, "", "🌦 WEATHER ALERTS (next 7 days)"]
    text += w or ["No unusual weather in the main growing regions."]
    text += ["", "📰 HEADLINES"]
    if news:
        for n in news:
            text.append(f"• {n['title']} – {n['source']}")
    else:
        text.append("No coffee headlines found today.")

    e = html.escape
    h = ["<h3>📈 Market</h3>", "<p>" + "<br>".join(e(x) for x in p + c) + "</p>",
         "<h3>🌦 Weather alerts (next 7 days)</h3>",
         "<p>" + "<br>".join(e(x) for x in (w or ["No unusual weather in the main growing regions."])) + "</p>",
         "<h3>📰 Headlines</h3>"]
    if news:
        h.append("<ul>" + "".join(
            f'<li><a href="{e(n["link"])}">{e(n["title"])}</a> – {e(n["source"])}</li>'
            for n in news) + "</ul>")
    else:
        h.append("<p>No coffee headlines found today.</p>")

    short = ["", *p, *c]
    if w:
        short += ["", *w]
    if news:
        short += ["", "📰 " + news[0]["title"]]
    return "\n".join(text), "\n".join(h), "\n".join(short)


if __name__ == "__main__":
    t, _, _ = build()
    print(t)
