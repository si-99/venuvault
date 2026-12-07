from django.contrib import admin

from .models import Adjustment, Broker, CardRequest, FundingRequest, FundSettings, Investor, Payment, Purchase, Sale


class RecordedByMixin:
    def save_model(self, request, obj, form, change):
        if not obj.recorded_by_id:
            obj.recorded_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(Broker)
class BrokerAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "profit_share_pct", "zulu_ref", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "user__username", "zulu_ref")
    autocomplete_fields = ("user",)


@admin.register(Purchase)
class PurchaseAdmin(admin.ModelAdmin):
    list_display = ("purchased_at", "broker", "card_name", "card_last4", "event_name", "event_date", "quantity", "cost", "status")
    list_filter = ("status", "broker")
    search_fields = ("event_name", "zulu_id", "merchant", "card_name", "card_last4")
    date_hierarchy = "purchased_at"


@admin.register(Sale)
class SaleAdmin(admin.ModelAdmin):
    list_display = ("sold_at", "broker", "event_name", "quantity", "gross", "fees", "purchase", "payout_received")
    list_filter = ("broker", "payout_received", ("purchase", admin.EmptyFieldListFilter))
    search_fields = ("event_name", "zulu_id")
    autocomplete_fields = ("purchase",)
    date_hierarchy = "sold_at"


@admin.register(Payment)
class PaymentAdmin(RecordedByMixin, admin.ModelAdmin):
    list_display = ("paid_on", "broker", "amount", "reference", "note", "recorded_by")
    list_filter = ("broker",)
    date_hierarchy = "paid_on"


@admin.register(Adjustment)
class AdjustmentAdmin(RecordedByMixin, admin.ModelAdmin):
    list_display = ("made_on", "broker", "amount", "reason", "recorded_by")
    list_filter = ("broker",)


@admin.register(FundSettings)
class FundSettingsAdmin(admin.ModelAdmin):
    fieldsets = (
        (None, {"fields": ("name", "committed_capital", "first_year")}),
        ("Costs", {"fields": ("admin_charge_pct", "setup_costs", "partner_fee_pct")}),
        ("Profit waterfall", {"fields": ("investor_target_pct", "catch_up_pct", "investor_share_above_band_pct", "investor_cap_pct")}),
        ("Projection", {"fields": ("roi_per_flip_pct", "flips_per_year")}),
    )

    def has_add_permission(self, request):
        return not FundSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Investor)
class InvestorAdmin(admin.ModelAdmin):
    list_display = ("name", "feeder", "commitment", "subscribed_on")
    list_filter = ("feeder",)


@admin.register(CardRequest)
class CardRequestAdmin(admin.ModelAdmin):
    list_display = ("requested_at", "broker", "cardholder_name", "card_limit", "status", "issued_card_last4")
    list_filter = ("status", "broker")


@admin.register(FundingRequest)
class FundingRequestAdmin(admin.ModelAdmin):
    list_display = ("requested_at", "broker", "event_name", "event_date", "platform", "accounts", "quantity", "amount", "expected_sales", "status")
    list_filter = ("status", "broker")
