# Coffee stocks → WhatsApp

Fetches ICE's Coffee "C" certified warehouse stock report
(`https://www.ice.com/publicdocs/futures_us_reports/coffee/coffee_cert_stock_YYYYMMDD.xls`)
and sends certified (in storage) / passed / failed / pending bag counts by email (and WhatsApp via CallMeBot),
plus a compact market section (`market.py`): arabica price, USD/BRL, USD/COP, US dollar index,
crude oil, NOAA El Niño/La Niña status, weather alerts for major growing regions, weekly CFTC
hedge-fund positioning (Fridays), upcoming crop reports (`events.json`, edit to add dates) and
coffee headlines.

```
pip install xlrd
python coffee_stocks.py            # print latest report
python coffee_stocks.py --send     # wait for today's report, then send
```

Recipients: `recipients.txt` next to the script (one `+49151...:APIKEY` per line, not committed),
or env var `COFFEE_RECIPIENTS="+49151...:KEY,+49172...:KEY"`.

Email (optional): repo secrets `EMAIL_TO`, `SMTP_HOST`, `SMTP_PORT` (default 587),
`SMTP_USER`, `SMTP_PASSWORD`.

Runs on GitHub Actions: every 20 min 17–21 UTC on weekdays plus a 06:15 UTC catch-up;
each report is sent once (remembered via the Actions cache).
Recipients come from the repo secret `COFFEE_RECIPIENTS`.
