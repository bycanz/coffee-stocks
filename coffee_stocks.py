"""Fetch ICE Coffee "C" certified warehouse stock report and send a WhatsApp summary.

Usage:
  python coffee_stocks.py              # print latest report
  python coffee_stocks.py --send       # wait for today's report, send via CallMeBot
  python coffee_stocks.py --send --now # send the latest available report right away
  python coffee_stocks.py 20261204     # print report for a given day

Recipients: recipients.txt next to this script, one phone:apikey per line
(or env var COFFEE_RECIPIENTS="+49151...:123456,+49172...:654321")
Needs:  pip install xlrd
"""
import datetime as dt
import os
import sys
import time
import urllib.parse
import urllib.request

import xlrd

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
    return "\n".join([
        f"☕ *ICE Coffee \"C\" Stocks – {d:%d.%m.%Y}*",
        "",
        f"📦 Certified (in storage): {fmt(rep['certified'])}{delta(rep['certified'], p.get('certified'))}",
        f"✅ Passed grading today: {fmt(rep['passed'])}",
        f"❌ Failed grading today: {fmt(rep['failed'])}",
        f"⏳ Pending grading: {fmt(rep['pending'])}{delta(rep['pending'], p.get('pending'))}",
    ])


def send_whatsapp(text):
    pairs = [p.strip() for p in os.environ.get("COFFEE_RECIPIENTS", "").split(",") if p.strip()]
    rfile = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recipients.txt")
    if os.path.exists(rfile):
        pairs += [l.strip() for l in open(rfile) if l.strip() and not l.strip().startswith("#")]
    if not pairs:
        print("No recipients configured (add phone:apikey lines to recipients.txt). Nothing sent.")
        return True
    ok = True
    for pair in pairs:
        phone, key = pair.rsplit(":", 1)
        url = "https://api.callmebot.com/whatsapp.php?" + urllib.parse.urlencode(
            {"phone": phone, "text": text, "apikey": key})
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                body = r.read().decode(errors="replace")
            print(f"sent to ...{phone[-4:]}: HTTP {r.status}")
            if "ERROR" in body.upper():
                ok = False
                print(body[:300])
        except Exception as e:
            ok = False
            print(f"failed for ...{phone[-4:]}: {e}")
        time.sleep(5)
    return ok


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    send = "--send" in sys.argv
    now = "--now" in sys.argv

    if send and not now:
        # Wait for today's report: retry every 5 min for up to 2 h.
        today = dt.date.today()
        rep = None
        for _ in range(25):
            rep = fetch(today)
            if rep:
                break
            print("Report not published yet, retrying in 5 min...")
            time.sleep(300)
        if not rep:
            sys.exit(f"No report for {today} (holiday?). Nothing sent.")
        d = today
    else:
        day = dt.datetime.strptime(args[0], "%Y%m%d").date() if args else dt.date.today()
        d, rep = latest(day)
        if not rep:
            sys.exit("No coffee stock report found.")

    _, prev = latest(d - dt.timedelta(days=1))
    msg = build_message(d, rep, prev)
    print(msg)
    if send and not send_whatsapp(msg):
        sys.exit(1)


if __name__ == "__main__":
    main()
