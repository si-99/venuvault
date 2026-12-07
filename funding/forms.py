from django import forms

from .models import CardRequest, FundingRequest


class CardRequestForm(forms.ModelForm):
    class Meta:
        model = CardRequest
        fields = ["cardholder_name", "card_limit", "purpose"]
        widgets = {"purpose": forms.TextInput(attrs={"placeholder": "e.g. buying for the Six Nations"})}


class FundingRequestForm(forms.ModelForm):
    class Meta:
        model = FundingRequest
        fields = ["event_name", "event_date", "venue", "platform", "on_sale_date", "accounts", "tickets_per_account",
                  "ticket_type", "face_value", "quantity", "amount", "expected_sales", "notes"]
        widgets = {"event_date": forms.DateInput(attrs={"type": "date"}), "on_sale_date": forms.DateInput(attrs={"type": "date"}),
                   "notes": forms.Textarea(attrs={"rows": 3})}
