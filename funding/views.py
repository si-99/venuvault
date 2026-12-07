from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, render

from .ledger import book_summary, brokers_with_data, capital_position, fund_year, summarise
from .models import Broker, FundSettings, Payment, Purchase, Sale
from .waterfall import projection


def is_god_admin(user):
    return user.is_staff


def own_broker(user):
    broker = getattr(user, "broker", None)
    if broker is None or not broker.is_active:
        raise PermissionDenied("No broker account is linked to this login.")
    return broker


def scoped(request, qs):
    """God admin sees everything (optionally filtered by ?broker=); a broker sees only their own rows."""
    if is_god_admin(request.user):
        broker_id = request.GET.get("broker")
        return qs.filter(broker_id=broker_id) if broker_id else qs
    return qs.filter(broker=own_broker(request.user))


@login_required
def dashboard(request):
    if is_god_admin(request.user):
        rows, total = book_summary(brokers_with_data(Broker.objects.filter(is_active=True)))
        return render(request, "funding/admin_dashboard.html", {"rows": rows, "total": total, "capital": capital_position(rows)})
    broker = own_broker(request.user)
    return _broker_page(request, brokers_with_data(Broker.objects.filter(pk=broker.pk)).get())


@login_required
def broker_detail(request, pk):
    if not is_god_admin(request.user):
        raise PermissionDenied
    broker = get_object_or_404(brokers_with_data(), pk=pk)
    return _broker_page(request, broker)


def _broker_page(request, broker):
    return render(request, "funding/broker_dashboard.html", {
        "broker": broker,
        "s": summarise(broker),
        "recent_sales": broker.sales.all()[:10],
        "recent_payments": broker.payments.all()[:10],
    })


@login_required
def purchases(request):
    qs = scoped(request, Purchase.objects.select_related("broker").prefetch_related("sales"))
    return render(request, "funding/purchases.html", {"purchases": qs[:500], "brokers": _brokers(request)})


@login_required
def sales(request):
    qs = scoped(request, Sale.objects.select_related("broker", "purchase"))
    if request.GET.get("unmatched"):
        qs = qs.filter(purchase__isnull=True)
    return render(request, "funding/sales.html", {"sales": qs[:500], "brokers": _brokers(request)})


@login_required
def payments(request):
    qs = scoped(request, Payment.objects.select_related("broker"))
    return render(request, "funding/payments.html", {"payments": qs[:500], "brokers": _brokers(request)})


def _brokers(request):
    return Broker.objects.all() if is_god_admin(request.user) else None


@login_required
def fund(request):
    if not is_god_admin(request.user):
        raise PermissionDenied
    from django.utils import timezone
    try:
        year = int(request.GET.get("year", timezone.localdate().year))
    except ValueError:
        year = timezone.localdate().year
    ctx = fund_year(year)
    fs = ctx["settings"]
    ctx["projection"] = [(n, projection(fs.terms(), fs.roi_per_flip_pct, fs.flips_per_year, n)) for n in (1, 3, 5)]
    ctx["fraction_pct"] = ctx["fraction"] * 100
    return render(request, "funding/fund.html", ctx)
