"""Fetch ICE Coffee "C" certified warehouse stock report and send it by email / WhatsApp.

Usage:
  python coffee_stocks.py                      # print latest report
  python coffee_stocks.py 20261204             # print report for a given day
  python coffee_stocks.py --target             # print the report day a scheduled run should send
  python coffee_stocks.py --send --date 20261204   # send that day's report if it is published
  python coffee_stocks.py --send --now         # send the latest available report right away

Scheduled runs never wait: if the report is not out yet they exit quietly and a
later run retries. With GITHUB_OUTPUT set, "sent=true|false" is written there.

Recipients: recipients.txt next to this script, one phone:apikey per line
(or env var COFFEE_RECIPIENTS="+49151...:123456,+49172...:654321")
Email (optional): EMAIL_TO, SMTP_HOST, SMTP_USER, SMTP_PASSWORD
  [, SMTP_PORT=587, EMAIL_FROM]
Needs:  pip install xlrd
"""
import datetime as dt
import html
import os
import smtplib
import re
import sys
import time
import urllib.parse
import urllib.request

import xlrd
from email.message import EmailMessage

URL = "https://www.ice.com/publicdocs/futures_us_reports/coffee/coffee_cert_stock_{}.xls"
SECTIONS = {
    "TOTAL BAGS CERTIFIED": "certified",
    "BAGS PASSED GRADING": "passed",
    "BAGS FAILED GRADING": "failed",
    "Pending Grading Report": "pending",
}


def fetch(day: dt.date):
    req = urllib.request.Request(URL.format(day.strftime("%Y%m%d")),
                                 headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read()
    except Exception:
        return None
    if not data.startswith(b"\xd0\xcf\x11\xe0"):  # not an .xls file
        return None
    return parse(data)


def parse(data: bytes) -> dict:
    sh = xlrd.open_workbook(file_contents=data).sheet_by_index(0)
    out, current = {}, None
    for r in range(sh.nrows):
        cells = [str(c.value).strip() for c in sh.row(r) if str(c.value).strip()]
        if not cells:
            continue
        if cells[0] in SECTIONS:
            current = SECTIONS[cells[0]]
            out.setdefault(current, 0)
        elif cells[0] == "TRANSITION BAGS CERTIFIED":
            current = None
        elif current and cells[0] == "Total in Bags":
            out[current] = int(float(cells[-1]))
            current = None
    for k in SECTIONS.values():
        out.setdefault(k, 0)
    return out


def latest(before: dt.date, max_back=10):
    for i in range(max_back):
        d = before - dt.timedelta(days=i)
        rep = fetch(d)
        if rep:
            return d, rep
    return None, None


def fmt(n):
    return f"{n:,}".replace(",", ".")


def delta(a, b):
    if b is None:
        return ""
    d = a - b
    return f" ({'+' if d >= 0 else '−'}{fmt(abs(d))})"


def build_message(d, rep, prev):
    p = prev or {}
    return (f"📦 ICE stocks: {fmt(rep['certified'])} certified{delta(rep['certified'], p.get('certified'))}"
            f" · graded ✅ {fmt(rep['passed'])} ❌ {fmt(rep['failed'])}"
            f" · ⏳ {fmt(rep['pending'])} pending{delta(rep['pending'], p.get('pending'))}")


def parse_recipients(raw):
    """Accept 'phone:key' entries separated by commas, semicolons or new lines.
    Between phone and key, ':' '=' or whitespace all work."""
    out, bad = [], []
    for entry in re.split(r"[,;\n]+", raw):
        entry = entry.strip().strip('"').strip("'").strip()
        if not entry or entry.startswith("#"):
            continue
        m = re.fullmatch(r"(\+?[\d ()\-/]{6,})\s*[:=\s]\s*(\S+)", entry)
        if m:
            phone = "+" + re.sub(r"\D", "", m.group(1))
            out.append((phone, m.group(2)))
        else:
            bad.append(entry)
    return out, bad


def send_whatsapp(text):
    raw = os.environ.get("COFFEE_RECIPIENTS", "")
    rfile = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recipients.txt")
    if os.path.exists(rfile):
        raw += "\n" + open(rfile).read()
    pairs, bad = parse_recipients(raw)
    for b in bad:
        print(f"Skipping malformed recipient entry ({len(b)} chars, ends with '...{b[-2:]}'): "
              "expected +<countrycode><number>:<apikey>")
    if not pairs:
        if bad:
            print("WhatsApp: no valid recipients.")
            return False
        return None  # WhatsApp not configured
    ok = True
    for phone, key in pairs:
        url = "https://api.callmebot.com/whatsapp.php?" + urllib.parse.urlencode(
            {"phone": phone, "text": text, "apikey": key})
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                body = r.read().decode(errors="replace")
            reply = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body)).strip()
            reply = reply.replace(key, "***").replace(phone, "..." + phone[-4:])
            print(f"CallMeBot reply for ...{phone[-4:]} (HTTP {r.status}): {reply[:400]}")
            if not re.search(r"queued|sent", reply, re.I) or re.search(r"error|invalid|not", reply, re.I):
                ok = False
        except Exception as e:
            ok = False
            print(f"failed for ...{phone[-4:]}: {e}")
        time.sleep(5)
    return ok


def send_email(text, d, rep, html_body=None, subject=None):
    """Send via SMTP if EMAIL_TO, SMTP_HOST, SMTP_USER, SMTP_PASSWORD are set.
    Returns None when email is not configured."""
    to = os.environ.get("EMAIL_TO", "").strip()
    host = os.environ.get("SMTP_HOST", "").strip()
    user = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASSWORD", "")
    if not (to and host and user and password):
        return None
    port = int(os.environ.get("SMTP_PORT", "587") or 587)
    msg = EmailMessage()
    msg["Subject"] = subject or (f"☕ Coffee {d:%d.%m.%Y}: {fmt(rep['certified'])} certified, "
                                 f"{fmt(rep['pending'])} pending")
    msg["From"] = os.environ.get("EMAIL_FROM", "").strip() or user
    msg["To"] = to
    msg.set_content(text.replace("*", ""))
    if html_body:
        msg.add_alternative(html_body, subtype="html")
    try:
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=60)
        else:
            server = smtplib.SMTP(host, port, timeout=60)
            server.starttls()
        with server:
            server.login(user, password)
            server.send_message(msg)
        print(f"Email sent ({len(to.split(','))} recipient(s)).")
        return True
    except Exception as e:
        print(f"Email failed: {type(e).__name__}: {e}")
        return False


def target_day(now=None):
    """Report day a scheduled run should send, in UTC. ICE publishes ~17:20-18:30 UTC.
    Evening runs send today's report; runs before noon UTC (a delayed or catch-up run)
    send the previous weekday's report."""
    now = now or dt.datetime.now(dt.timezone.utc)
    d = now.date()
    if now.hour < 12:
        d -= dt.timedelta(days=1)
    while d.weekday() >= 5:  # skip Sat/Sun
        d -= dt.timedelta(days=1)
    return d


def set_output(**kv):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as f:
            for k, v in kv.items():
                f.write(f"{k}={v}\n")


def main():
    args = [a for i, a in enumerate(sys.argv[1:], 1)
            if not a.startswith("--") and sys.argv[i - 1] != "--date"]
    send = "--send" in sys.argv
    now = "--now" in sys.argv

    if "--target" in sys.argv:
        print(target_day().strftime("%Y%m%d"))
        return

    set_output(sent="false")
    if send and not now:
        if "--date" not in sys.argv:
            sys.exit("--send needs --date YYYYMMDD or --now")
        d = dt.datetime.strptime(sys.argv[sys.argv.index("--date") + 1], "%Y%m%d").date()
        rep = fetch(d)
        if not rep:
            print(f"Report for {d:%d.%m.%Y} not published yet (or exchange holiday). "
                  "Nothing sent; a later run will check again.")
            return
    else:
        day = dt.datetime.strptime(args[0], "%Y%m%d").date() if args else dt.date.today()
        d, rep = latest(day)
        if not rep:
            sys.exit("No coffee stock report found.")

    _, prev = latest(d - dt.timedelta(days=1))
    msg = build_message(d, rep, prev)
    stock = msg
    try:
        import market
        m_lines, news, _ = market.build()
    except Exception as e:  # market context is a bonus; never block the stock report
        print(f"Market section failed: {type(e).__name__}: {e}")
        m_lines, news = [], []

    title = f"☕ Coffee {d:%d.%m.%Y}"
    body = [stock, *m_lines]
    text = "\n".join([title, "", *body, "", "📰 News"] + [f"• {n['title']} – {n['source']}" for n in news])
    print(text)
    if not send:
        return

    subject = f"☕ {d:%d.%m.}: {fmt(rep['certified'])} certified{delta(rep['certified'], (prev or {}).get('certified'))}"
    if m_lines and m_lines[0].startswith("📈 "):
        subject += " · " + m_lines[0][2:].strip()
    e = html.escape
    news_html = "".join(f'<li><a href="{e(n["link"])}">{e(n["title"])}</a> '
                        f'<span style="color:#888">– {e(n["source"])}</span></li>' for n in news)
    email_html = ('<div style="font-family:-apple-system,Segoe UI,Arial,sans-serif;font-size:14px;line-height:1.6">'
                  + "<br>".join(e(l) for l in body)
                  + (f'<ul style="margin:8px 0 0;padding-left:18px">{news_html}</ul>' if news else "")
                  + '<p style="color:#999;font-size:11px">ICE report 293 · Yahoo Finance · Open-Meteo · '
                  "NOAA · CFTC · Google News · d = day, w = week</p></div>")
    wa_text = "\n".join([f"*{title}*", *body] + [f"📰 {n['title']}" for n in news[:3]])
    results = [r for r in (send_whatsapp(wa_text),
                           send_email(text, d, rep, email_html, subject))
               if r is not None]
    if not results:
        print("Nothing configured to send to (no WhatsApp recipients, no email settings).")
    elif not any(results):
        sys.exit(1)
    else:
        set_output(sent="true")


if __name__ == "__main__":
    main()
