from django.conf import settings


def venuvault(request):
    """Nav badge (pending requests), the role shown in the top bar and the sample-data chip."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    from .models import CardRequest, FundingRequest, RequestStatus

    broker = getattr(user, "broker", None)
    cards = CardRequest.objects.filter(status=RequestStatus.PENDING)
    deals = FundingRequest.objects.filter(status=RequestStatus.PENDING)
    if not user.is_staff:
        if broker is None:
            return {"vv_role": user.get_full_name() or user.username}
        cards, deals = cards.filter(broker=broker), deals.filter(broker=broker)
    return {
        "vv_pending": cards.count() + deals.count(),
        "vv_role": "Fund admin" if user.is_staff else broker.name,
        "vv_sample": getattr(settings, "VENUVAULT_SAMPLE_DATA", settings.DEBUG),
    }
