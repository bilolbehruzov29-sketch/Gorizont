import base64
import hashlib
import hmac

from django.test import TestCase, override_settings

from apps.core.testing import make_user
from apps.live.ice import ice_servers_for


class TurnCredentialTests(TestCase):
    @override_settings(TURN_HOST="example.org", TURN_SECRET="s3cret", TURN_TTL=60, WEBRTC_ICE_SERVERS=[])
    def test_short_lived_credentials(self):
        u = make_user("icer")
        servers = ice_servers_for(u)
        turn = servers[-1]
        self.assertIn("turn:example.org:3478?transport=udp", turn["urls"])
        expected = base64.b64encode(hmac.new(b"s3cret", turn["username"].encode(), hashlib.sha1).digest()).decode()
        self.assertEqual(turn["credential"], expected)
        self.assertTrue(turn["username"].endswith(f":{u.pk}"))
        self.assertNotIn("s3cret", str(servers))

    @override_settings(TURN_HOST="", TURN_SECRET="")
    def test_no_turn_without_config(self):
        self.assertFalse(any("turn:" in str(s) for s in ice_servers_for(make_user("icer2"))))
