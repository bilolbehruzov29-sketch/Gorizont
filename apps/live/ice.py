"""ICE servers for WebRTC with short-lived TURN credentials.

coturn runs with --use-auth-secret: the browser receives a username "<expiry>:<user id>" and an
HMAC-SHA1 password derived from TURN_SECRET. The secret itself never leaves the server, and leaked
credentials stop working after TURN_TTL seconds.
"""
import base64
import hashlib
import hmac
import time

from django.conf import settings


def ice_servers_for(user):
    servers = [dict(s) for s in settings.WEBRTC_ICE_SERVERS]
    host, secret = settings.TURN_HOST, settings.TURN_SECRET
    if host and secret:
        username = f"{int(time.time()) + settings.TURN_TTL}:{user.pk}"
        credential = base64.b64encode(hmac.new(secret.encode(), username.encode(), hashlib.sha1).digest()).decode()
        servers.append({"urls": [f"stun:{host}:3478"]})
        servers.append({"urls": [f"turn:{host}:3478?transport=udp", f"turn:{host}:3478?transport=tcp"],
                        "username": username, "credential": credential})
    return servers
