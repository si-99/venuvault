from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, render

from .ledger import book_summary, brokers_with_data, capital_position, fund_year, summarise
from django.contrib import messages
from django.shortcuts import redirect

from .forms import CardRequestForm, FundingRequestForm
from .models import Broker, CardRequest, FundingRequest, FundSettings, Payment, Purchase, RequestStatus, Sale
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


@login_required
def requests_view(request):
    admin = is_god_admin(request.user)
    broker = None if admin else own_broker(request.user)
    card_form, funding_form = CardRequestForm(prefix="card"), FundingRequestForm(prefix="fund")

    if request.method == "POST":
        action = request.POST.get("action")
        if action in ("approve", "decline"):
            if not admin:
                raise PermissionDenied
            model = CardRequest if request.POST.get("kind") == "card" else FundingRequest
            obj = get_object_or_404(model, pk=request.POST.get("id"), status=RequestStatus.PENDING)
            obj.decide(request.user, action == "approve", request.POST.get("note", "")[:255])
            messages.success(request, f"{'Approved' if action == 'approve' else 'Declined'}: {obj}")
            return redirect("requests")
        if broker is None:
            raise PermissionDenied  # god admin reviews requests; brokers submit them
        if action == "card":
            card_form = CardRequestForm(request.POST, prefix="card")
            if card_form.is_valid():
                card_form.instance.broker = broker
                card_form.save()
                messages.success(request, "Card request sent. You'll see the decision here.")
                return redirect("requests")
        elif action == "funding":
            funding_form = FundingRequestForm(request.POST, prefix="fund")
            if funding_form.is_valid():
                funding_form.instance.broker = broker
                funding_form.save()
                messages.success(request, "Funding request sent. You'll see the decision here.")
                return redirect("requests")

    cards = CardRequest.objects.select_related("broker", "decided_by")
    deals = FundingRequest.objects.select_related("broker", "decided_by")
    if broker:
        cards, deals = cards.filter(broker=broker), deals.filter(broker=broker)
    ctx = {"card_form": card_form, "funding_form": funding_form, "cards": cards[:200], "deals": deals[:200],
           "pending_cards": sum(1 for c in cards if c.status == RequestStatus.PENDING),
           "pending_deals": sum(1 for d in deals if d.status == RequestStatus.PENDING)}
    if admin:
        rows, _ = book_summary(brokers_with_data(Broker.objects.filter(is_active=True)))
        ctx["capital"] = capital_position(rows)
    return render(request, "funding/requests.html", ctx)
