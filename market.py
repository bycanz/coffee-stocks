"""Coffee market context, kept compact: prices, currencies, macro, climate,
weather alerts, fund positioning, upcoming reports and headlines.

Every source is fetched independently; a failing source is skipped, never fatal.
All sources are free and need no API key.
"""
import datetime as dt
import html as _html
import json
import os
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

UA = {"User-Agent": "Mozilla/5.0 (coffee-stocks report)"}
HERE = os.path.dirname(os.path.abspath(__file__))

# Growing regions: name, lat, lon, heat threshold °C, check flowering drought (Brazil, Sep–Nov)
REGIONS = [
    ("Sul de Minas",      -21.55, -45.43, 33, True),
    ("Cerrado Mineiro",   -18.94, -46.99, 33, True),
    ("Espírito Santo",    -18.71, -40.40, 36, True),
    ("Vietnam Highlands",  12.67, 108.04, 36, False),
    ("Huila (CO)",          1.85, -76.05, 33, False),
    ("Copán (HN)",         14.77, -88.78, 33, False),
    ("Uganda",             -0.33,  31.73, 36, False),
]

# Specific price drivers first (max 2 headlines each), then general coffee-market news.
NEWS_QUERIES = [
    "Conab coffee OR USDA coffee forecast",
    "coffee EUDR OR coffee tariff Brazil",
    "coffee leaf rust OR coffee frost OR coffee drought",
    "coffee exports Cecafe OR Vietnam coffee exports OR Colombia coffee production",
    "arabica OR robusta coffee prices",
    "coffee futures",
]
NEWS_SKIP = re.compile(r"market (size|to 20|report|research|outlook)|CAGR|forecast to 20|"
                       r"industry analysis|press release|recipe|starbucks|caf[eé] near|"
                       r"prices today|product prices|shares|stock price|valuation|fair value|"
                       r"\((?:NASDAQ|NYSE|OTC\w*):|hub\b|brand|launch|opens|caf[eé] chain", re.I)
NEWS_KEEP = re.compile(r"coffee|arabica|robusta|caf[eé]", re.I)


def _get(url, timeout=30, tries=3):
    req = urllib.request.Request(url, headers=UA)
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception:
            if attempt == tries - 1:
                raise
            time.sleep(5 * (attempt + 1))


def _de(x, digits=2):
    """German number format: 5,70 / 3.499,79"""
    s = f"{x:,.{digits}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _pc(x):
    return f"{'+' if x >= 0 else '−'}{_de(abs(x), 1)}%"


# ---------------------------------------------------------------- prices / FX / macro

def _quote(symbol):
    """Return (last, day %, week %) from Yahoo Finance daily closes."""
    data = json.loads(_get(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}"
        "?range=1mo&interval=1d"))
    res = data["chart"]["result"][0]
    closes = [c for c in res["indicators"]["quote"][0]["close"] if c is not None]
    price = res["meta"].get("regularMarketPrice") or closes[-1]
    if abs(closes[-1] - price) > 1e-9:
        closes.append(price)
    last = closes[-1]
    day = (last / closes[-2] - 1) * 100
    week = (last / closes[max(0, len(closes) - 6)] - 1) * 100
    return last, day, week


def market_lines():
    """Compact price lines + list of short signal notes."""
    lines, signals = [], []

    try:
        p, d, w = _quote("KC=F")
        lines.append(f"📈 Arabica {_de(p)} ¢/lb ({_pc(d)} d, {_pc(w)} w)")
        if abs(d) >= 3 or abs(w) >= 7:
            signals.append(f"big arabica move ({_pc(d)} d, {_pc(w)} w)")
    except Exception:
        lines.append("📈 Arabica: n/a")

    fx = []
    for sym, label, digits, big_d, big_w, name in [
        ("BRL=X", "BRL", 2, 1.0, 3.0, "real"),
        ("COP=X", "COP", 0, 1.5, 4.0, "peso"),
    ]:
        try:
            p, d, w = _quote(sym)
            fx.append(f"{label} {_de(p, digits)} ({_pc(d)} d, {_pc(w)} w)")
            if abs(d) >= big_d or abs(w) >= big_w:
                move = d if abs(d) >= big_d else w
                signals.append(f"{name} weaker → more selling, bearish" if move > 0
                               else f"{name} stronger → less selling, bullish")
        except Exception:
            fx.append(f"{label} n/a")

    macro = []
    for sym, label, digits, unit, big_d, why_up, why_down in [
        ("DX-Y.NYB", "USD idx", 1, "", 0.8, "strong dollar, bearish", "weak dollar, bullish"),
        ("CL=F", "Oil", 2, " $", 3.0, "oil up, costs/funds bullish", "oil down, bearish"),
    ]:
        try:
            p, d, w = _quote(sym)
            macro.append(f"{label} {_de(p, digits)}{unit} ({_pc(d)} d)")
            if abs(d) >= big_d:
                signals.append(why_up if d > 0 else why_down)
        except Exception:
            macro.append(f"{label} n/a")

    lines.append("💱 USD/" + " · ".join(fx) + " · " + " · ".join(macro))
    return lines, signals


# ---------------------------------------------------------------- climate (ENSO)

def enso():
    """NOAA ENSO status, e.g. 'El Niño Advisory – strong El Niño likely through JFM 2027'."""
    try:
        raw = _get("https://www.cpc.ncep.noaa.gov/products/analysis_monitoring/"
                   "enso_advisory/ensodisc.shtml").decode("utf-8", "replace")
        t = _html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw)))
        status = re.search(r"ENSO Alert System Status:\s*(.+?)\s+Synopsis:", t)
        syn = re.search(r"Synopsis:\s*(.+?\.)\s", t)
        status = status.group(1).strip() if status else "n/a"
        hint = ""
        if "El Niño" in status and "Not Active" not in status:
            hint = " (drought risk Vietnam/Indonesia)"
        elif "La Niña" in status:
            hint = " (dry risk southern Brazil)"
        out = f"🌍 {status}"
        if syn:  # first clause of NOAA's synopsis, e.g. "El Niño continues to strengthen"
            out += ": " + re.split(r"[,;.]", syn.group(1))[0].strip()
        return out + hint
    except Exception:
        return None


# ---------------------------------------------------------------- weather alerts

def weather(today):
    lat = ",".join(str(r[1]) for r in REGIONS)
    lon = ",".join(str(r[2]) for r in REGIONS)
    url = ("https://api.open-meteo.com/v1/forecast?"
           f"latitude={lat}&longitude={lon}"
           "&daily=temperature_2m_min,temperature_2m_max,precipitation_sum"
           "&past_days=14&forecast_days=7&timezone=auto")
    try:
        data = json.loads(_get(url))
    except Exception:
        return ["n/a"]
    if isinstance(data, dict):
        data = [data]

    alerts = []
    for (name, _, _, heat, dry_check), d in zip(REGIONS, data):
        days = d["daily"]
        dates = [dt.date.fromisoformat(x) for x in days["time"]]
        fut = [i for i, x in enumerate(dates) if x >= today]
        past = [i for i, x in enumerate(dates) if x < today]
        tmin, tmax, rain = (days["temperature_2m_min"], days["temperature_2m_max"],
                            days["precipitation_sum"])
        parts = []
        cold = [(tmin[i], dates[i]) for i in fut if tmin[i] is not None and tmin[i] <= 3]
        if cold:
            t, day = min(cold)
            parts.append(f"{'🥶 FROST' if t <= 0 else '🥶 frost risk'} {_de(t, 1)}°C {day:%d.%m.}")
        hot = [(tmax[i], dates[i]) for i in fut if tmax[i] is not None and tmax[i] >= heat]
        if hot:
            t, day = max(hot)
            parts.append(f"🔥 {_de(t, 0)}°C {day:%d.%m.}")
        wet = [(rain[i], dates[i]) for i in fut if rain[i] is not None and rain[i] >= 50]
        week_rain = sum(rain[i] or 0 for i in fut)
        if wet:
            r, day = max(wet)
            parts.append(f"🌧 {r:.0f} mm {day:%d.%m.} ({week_rain:.0f} mm/7d)")
        elif week_rain >= 150:
            parts.append(f"🌧 {week_rain:.0f} mm/7d")
        if dry_check and today.month in (9, 10, 11):
            total = sum(rain[i] or 0 for i in past + fut)
            if total < 15:
                parts.append(f"🏜 dry in flowering ({total:.0f} mm/21d)")
        if parts:
            alerts.append(f"{name}: " + ", ".join(parts))
    return alerts


# ---------------------------------------------------------------- fund positioning

def positioning(today):
    """Managed-money net position in Coffee C (CFTC). Shown in the Friday email."""
    if today.weekday() != 4:
        return None
    url = ("https://publicreporting.cftc.gov/resource/72hh-3qpy.json?"
           + urllib.parse.urlencode({
               "$where": "cftc_contract_market_code='083731'",
               "$order": "report_date_as_yyyy_mm_dd DESC",
               "$limit": "2"}))
    try:
        cur, prev = json.loads(_get(url))[:2]
        net = int(cur["m_money_positions_long_all"]) - int(cur["m_money_positions_short_all"])
        pnet = int(prev["m_money_positions_long_all"]) - int(prev["m_money_positions_short_all"])
        chg = net - pnet
        out = (f"🏦 Funds net {'long' if net >= 0 else 'short'} {_de(abs(net), 0)} contracts "
               f"({'+' if chg >= 0 else '−'}{_de(abs(chg), 0)} w/w)")
        if (net >= 0) != (pnet >= 0):
            out += " ⚠️ switched sides"
        return out
    except Exception:
        return None


# ---------------------------------------------------------------- report calendar

def upcoming_events(today, days=14):
    try:
        with open(os.path.join(HERE, "events.json")) as f:
            events = json.load(f)
    except Exception:
        return None
    soon = []
    for ev in events:
        d = dt.date.fromisoformat(ev["date"])
        delta = (d - today).days
        if 0 <= delta <= days:
            when = "TODAY" if delta == 0 else ("tomorrow" if delta == 1 else f"in {delta} d")
            soon.append(f"{ev['name']} {d:%d.%m.} ({when})")
    return "📅 " + " · ".join(soon) if soon else None


# ---------------------------------------------------------------- headlines

def headlines(limit=5, per_query=2):
    seen, sources, items = set(), set(), []
    for q in NEWS_QUERIES:
        url = ("https://news.google.com/rss/search?"
               + urllib.parse.urlencode({"q": f"{q} when:1d", "hl": "en-US",
                                         "gl": "US", "ceid": "US:en"}))
        try:
            root = ET.fromstring(_get(url))
        except Exception:
            continue
        taken = 0
        for it in root.iter("item"):
            if taken >= per_query or len(items) >= limit:
                break
            full = (it.findtext("title") or "").strip()
            src = (it.findtext("source") or "").strip()
            title = full[: -len(src) - 3] if src and full.endswith(" - " + src) else full
            key = re.sub(r"[^a-z0-9 ]", "", title.lower())[:60]
            if (not NEWS_KEEP.search(title) or NEWS_SKIP.search(title)
                    or key in seen or src in sources):
                continue
            seen.add(key)
            sources.add(src)
            items.append({"title": title, "source": src,
                          "link": (it.findtext("link") or "").strip()})
            taken += 1
        if len(items) >= limit:
            break
    return items


# ---------------------------------------------------------------- assemble

def build(today=None):
    """Return (plain_lines, headlines, signals) — formatting is done by the caller."""
    today = today or dt.date.today()
    lines, signals = market_lines()
    for extra in (positioning(today), enso(), upcoming_events(today)):
        if extra:
            lines.append(extra)
    w = weather(today)
    lines.append("🌦 " + ("; ".join(w) if w else "no weather alerts in main regions"))
    if signals:
        lines.append("⚠️ " + "; ".join(signals))
    return lines, headlines(), signals


if __name__ == "__main__":
    ls, news, _ = build()
    print("\n".join(ls))
    for n in news:
        print(f"• {n['title']} – {n['source']}")
