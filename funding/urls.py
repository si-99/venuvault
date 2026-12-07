from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("brokers/<int:pk>/", views.broker_detail, name="broker_detail"),
    path("purchases/", views.purchases, name="purchases"),
    path("sales/", views.sales, name="sales"),
    path("payments/", views.payments, name="payments"),
    path("fund/", views.fund, name="fund"),
    path("requests/", views.requests_view, name="requests"),
]
