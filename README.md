# VenuVault

Funding ledger for the brokers we back. We front the capital, brokers buy tickets on our Slash cards,
the stock sells on Tixstock, and VenuVault shows what was bought, what sold, the profit, each side's
share, and what each broker is owed. It is not an accounting system.

Data comes from **Zulu** (our POS), the single API source for card purchases and Tixstock sales.

## Money rules (fund documents, 20-23 Nov 2026)

- Investors subscribe through two feeders (US partnership; Cayman company) into the Cayman master fund,
  which finances the ticket purchases. VenuVault is the manager and approves each deal.
- Tixstock distributes the tickets; TXpay settles the sales to the fund.
- Each sale repays the fund's capital first. What is left is **revenue**, net of losses.
- **Broker partner fee**: 50% of revenue (set per partner in Admin, default 50%). Losses are netted into
  revenue, so they are shared at the same %. We pay partners; payments are recorded in **Payments**.
- **Fund waterfall** (the Fund page, annual): revenue − partner fees − fund admin charges (2% p.a. of
  committed capital) − one-off setup costs (first year only) = net distributable profit. Then, against
  committed capital per year: first 22% to investors; next 22% to management; 50/50 until investors have 44%;
  the rest to management. No fixed management fee. Terms are editable in Admin → Fund settings.
- Investors share their return pro rata to commitment.
- Amounts display in whole pounds (£22,000) and are stored to the penny. The fund documents are in US$.

## Brand

The look follows the VenuVault Capital deck "Behind the ticket": DM Sans, night ink `#10101B`, lavender `#B8B0FF`,
violet `#5941E7` and floodlight lime `#D7FF43`, with the double-V mark (`templates/_logo.html`). The overview is the
deck's "deal desk" screen: available to deploy, a stadium seat chart of capital in use (`funding/templatetags/brand.py`),
and the four headline figures. The "Sample data" chip shows when `DJANGO_DEBUG=1`.

## Who sees what

- **God admin** (any staff user): all brokers, combined totals, a row per broker, the Fund waterfall page, and Admin for
  setup, payments, adjustments, write-offs and matching sales to purchases.
- **Broker**: their own dashboard, purchases, sales and payments only.

## Run locally

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
export DJANGO_DEBUG=1
python manage.py migrate
python manage.py createsuperuser          # the god admin
python manage.py create_broker alice "Alice Ltd" 50 --zulu-ref Z-ALICE
python manage.py seed_demo                # optional: sample brokers and data (empty DB only)
python manage.py runserver
python manage.py test funding
```

## Zulu sync

`python manage.py sync_zulu --days 3` pulls purchases and sales and upserts them by Zulu id. Run it on a
schedule (e.g. cron every 15 minutes). Records are tied to a broker by `Broker.zulu_ref`. A sale is matched
to its purchase automatically when Zulu gives the purchase id, or when exactly one purchase by that broker
for that event has enough tickets left; anything else waits under **Sales → needing a match**.

The Zulu endpoint paths and field names in `funding/zulu.py` are placeholders until we have Zulu's API
docs. Only `ZuluClient` and the two `parse_*` functions need changing.

## Deploy (separate server from Alpha)

Copy `.env.example` to `.env`, fill it in, then:

```bash
python manage.py migrate
python manage.py collectstatic --noinput
gunicorn config.wsgi --bind 127.0.0.1:8000
```

Put it behind nginx (or similar) with HTTPS. Back up the PostgreSQL database daily.
