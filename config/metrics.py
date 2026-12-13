"""Operational metrics only; never label requests with user or financial data."""

import os
from secrets import compare_digest
from time import perf_counter

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe
from prometheus_client import CONTENT_TYPE_LATEST, REGISTRY, CollectorRegistry, Counter, Histogram, generate_latest, multiprocess


REQUESTS = Counter(
    "card_wallet_http_requests_total", "Completed HTTP requests.",
    ["method", "view", "status"],
)
DURATION = Histogram(
    "card_wallet_http_request_duration_seconds", "HTTP request duration in seconds.",
    ["method", "view"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)


class MetricsMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path_info in {"/metrics", "/metrics/"}:
            return self.get_response(request)
        started = perf_counter()
        response = self.get_response(request)
        match = getattr(request, "resolver_match", None)
        # Named views are bounded and contain no URL parameters or query values.
        view = match.view_name if match and match.url_name else "unmatched"
        method = request.method if request.method in {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"} else "OTHER"
        REQUESTS.labels(method, view, str(response.status_code)).inc()
        DURATION.labels(method, view).observe(perf_counter() - started)
        return response


@login_not_required
@never_cache
@require_safe
def metrics(request):
    token = settings.METRICS_BEARER_TOKEN
    if token and not compare_digest(
        request.headers.get("Authorization", "").encode(), f"Bearer {token}".encode(),
    ):
        return HttpResponse(status=401, headers={"WWW-Authenticate": "Bearer"})
    registry = REGISTRY
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
    return HttpResponse(generate_latest(registry), content_type=CONTENT_TYPE_LATEST)
