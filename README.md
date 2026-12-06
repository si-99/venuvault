# VenuVault

Funding ledger for the brokers we back. We front the capital, brokers buy tickets on our Slash cards,
the stock sells on Tixstock, and VenuVault shows what was bought, what sold, the profit, each side's
share, and what each broker is owed. It is not an accounting system.

Data comes from **Zulu** (our POS), the single API source for card purchases and Tixstock sales.

## Money rules

- Each sale repays the card cost of the tickets it used; the rest is profit.
- Profit is split by the broker's own percentage (set per broker in Admin).
- Tixstock pays us; we pay brokers. Payments are recorded in **Payments**.
- No fee or interest on the capital.
- Brokers cover losses in full: a sale below cost, or unsold stock written off, comes off their share.
- **Still owed to broker** = broker share + adjustments − payments. Negative means the broker owes us.
- Amounts display in whole pounds (£22,000) and are stored to the penny.

## Who sees what

- **God admin** (any staff user): all brokers, combined totals, a row per broker, and Admin for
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

## Run locally with Docker (like Alpha)

With Docker Desktop running:

```bash
docker compose -f docker-compose.local.yml up --build
docker compose -f docker-compose.local.yml exec web python manage.py seed_demo   # first time only
```

Open http://127.0.0.1:8001 (port 8001 so it doesn't clash with Alpha). Data lives in PostgreSQL in the
`venuvault_pgdata` volume.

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
