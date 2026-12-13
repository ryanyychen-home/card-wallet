from django.test import SimpleTestCase, override_settings
from prometheus_client.parser import text_string_to_metric_families


@override_settings(METRICS_BEARER_TOKEN="")
class MetricsTests(SimpleTestCase):
    def test_scrape_without_login_and_without_database_queries(self):
        for path in ["/metrics", "/metrics/"]:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.headers["Content-Type"].startswith("text/plain"))
            self.assertIn("no-store", response.headers["Cache-Control"])
            families = {family.name for family in text_string_to_metric_families(response.content.decode())}
            self.assertIn("card_wallet_http_requests", families)
            self.assertIn("card_wallet_http_request_duration_seconds", families)

    def test_metrics_use_view_names_and_do_not_disclose_parameters(self):
        self.client.get("/cards/987654321/transactions/?merchant=private-merchant&card=123456789")
        self.client.get("/missing-private-path/?secret=private-token")
        content = self.client.get("/metrics").content.decode()
        self.assertIn('view="wallet:card_transactions"', content)
        self.assertIn('view="unmatched"', content)
        for value in ["987654321", "123456789", "private-merchant", "missing-private-path", "private-token"]:
            self.assertNotIn(value, content)

    @override_settings(METRICS_BEARER_TOKEN="scrape-test-secret")
    def test_optional_token_does_not_accept_query_or_session_auth(self):
        self.assertEqual(self.client.get("/metrics?token=scrape-test-secret").status_code, 401)
        self.assertEqual(self.client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code, 401)
        response = self.client.get("/metrics", headers={"Authorization": "Bearer scrape-test-secret"})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b"scrape-test-secret", response.content)

    def test_scrapes_are_not_counted_and_posts_are_rejected(self):
        before = self.client.get("/metrics").content.decode()
        self.assertEqual(self.client.post("/metrics").status_code, 405)
        after = self.client.get("/metrics").content.decode()
        # Runtime collectors vary, so compare just the application request counter.
        lines = lambda content: [line for line in content.splitlines() if line.startswith("card_wallet_http_requests_total{")]
        self.assertEqual(lines(before), lines(after))
