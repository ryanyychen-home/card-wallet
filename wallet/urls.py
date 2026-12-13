from django.urls import path

from . import views
from . import statement_views
from . import benefit_views
from . import what_if_views

app_name = "wallet"
urlpatterns = [
    path("what-if/", what_if_views.what_if, name="what_if"),
    path("preview/what-if/", what_if_views.what_if_preview, name="what_if_preview"),
    path("cards/<int:pk>/choice-category/", benefit_views.choice_category, name="choice_category"),
    path("benefits/", benefit_views.benefits, name="benefits"),
    path("cards/<int:pk>/credits/<slug:credit_key>/", benefit_views.credit_balance, name="credit_balance"),
    path("transactions/", views.transactions, name="transactions"),
    path("transactions/<int:pk>/category/", views.transaction_category, name="transaction_category"),
    path("cards/<int:pk>/transactions/", views.transactions, name="card_transactions"),
    path("statements/", statement_views.statements, name="statements"),
    path("statements/upload/", statement_views.upload, name="statement_upload"),
    path("statements/confirm-all/", statement_views.confirm_all, name="statement_confirm_all"),
    path("statements/review/<uuid:pk>/", statement_views.review, name="statement_review"),
    path("statements/review/<uuid:pk>/cancel/", statement_views.cancel, name="statement_cancel"),
    path("statements/<int:pk>/", statement_views.detail, name="statement_detail"),
    path("preview/", views.preview, name="preview"),
    path("", views.dashboard, name="dashboard"),
    path("cards/new/", views.card_form, name="card_add"),
    path("cards/<int:pk>/edit/", views.card_form, name="card_edit"),
]
