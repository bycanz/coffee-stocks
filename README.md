# Coffee stocks → WhatsApp

Fetches ICE's Coffee "C" certified warehouse stock report
(`https://www.ice.com/publicdocs/futures_us_reports/coffee/coffee_cert_stock_YYYYMMDD.xls`)
and sends certified (in storage) / passed / failed / pending bag counts by email (and WhatsApp via CallMeBot),
plus a market section (`market.py`): arabica price, USD/BRL and USD/COP, weather alerts for major
growing regions, weekly CFTC hedge-fund positioning (Fridays) and coffee headlines.

```
pip install xlrd
python coffee_stocks.py            # print latest report
python coffee_stocks.py --send     # wait for today's report, then send
```

Recipients: `recipients.txt` next to the script (one `+49151...:APIKEY` per line, not committed),
or env var `COFFEE_RECIPIENTS="+49151...:KEY,+49172...:KEY"`.

Email (optional): repo secrets `EMAIL_TO`, `SMTP_HOST`, `SMTP_PORT` (default 587),
`SMTP_USER`, `SMTP_PASSWORD`.

Runs daily on GitHub Actions (Mon–Fri, 17:20 UTC, see `.github/workflows/coffee.yml`).
Recipients come from the repo secret `COFFEE_RECIPIENTS`.
