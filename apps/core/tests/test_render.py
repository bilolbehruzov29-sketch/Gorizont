from unittest import mock

from django.db import OperationalError
from django.test import TestCase, override_settings

from apps.core.testing import make_user


class HealthCheckTests(TestCase):
    def test_ok_without_valid_host(self):
        r = self.client.get("/healthz/", HTTP_HOST="10.0.0.5:10000")
        self.assertEqual((r.status_code, r.json()), (200, {"status": "ok"}))

    def test_db_failure_returns_503(self):
        with mock.patch("apps.core.health.connection.cursor", side_effect=OperationalError("down")):
            r = self.client.get("/healthz/")
        self.assertEqual(r.status_code, 503)
        self.assertNotIn("down", r.content.decode())  # no internal details leaked


class ProxyRedirectTests(TestCase):
    @override_settings(PROXY_HTTPS_REDIRECT=True)
    def test_redirect_only_for_explicit_http(self):
        r = self.client.get("/accounts/login/", HTTP_X_FORWARDED_PROTO="http")
        self.assertEqual(r.status_code, 301)
        self.assertTrue(r["Location"].startswith("https://"))
        self.assertEqual(self.client.get("/accounts/login/").status_code, 200)  # no header → no loop
        self.assertEqual(self.client.get("/accounts/login/", HTTP_X_FORWARDED_PROTO="https").status_code, 200)


class TestModeBannerTests(TestCase):
    @override_settings(MEDIA_PERSISTENT=False, TEST_MODE_NOTICE="Тестовый режим")
    def test_warns_about_ephemeral_files(self):
        self.client.force_login(make_user("bannercheck"))
        html = self.client.get("/hub/").content.decode() + self.client.get("/accounts/profile/").content.decode()
        self.assertIn("data-media-ephemeral", html)
        self.assertIn("testrezhim", self.client.get("/accounts/profile/").content.decode())

    def test_no_banner_by_default(self):
        self.client.force_login(make_user("bannercheck2"))
        self.assertNotIn("testrezhim", self.client.get("/accounts/profile/").content.decode())


class FernetKeyFormatTests(TestCase):
    @override_settings(FIELD_ENCRYPTION_KEY="B0jrphAPOY7pg92AN0c9MN4yecczLMdwnx4OkA1KFUk=")
    def test_standard_base64_key_accepted(self):
        from apps.school.integrations import crypto

        self.assertEqual(crypto.decrypt(crypto.encrypt("token")), "token")
