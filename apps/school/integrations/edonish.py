"""eDonish connection management. Uses only an officially configured client (see base.py)."""
from django.utils import timezone

from ..models import SchoolIntegration, SchoolSyncHistory
from . import crypto
from .base import AuthorizationExpired, OfficialAPIUnavailable, TokenSet, get_official_client, official_available  # noqa: F401


def integration_for(user):
    obj, _ = SchoolIntegration.objects.get_or_create(user=user, provider=SchoolIntegration.Provider.EDONISH)
    return obj


def store_tokens(integration, tokens: TokenSet):
    integration.access_token_enc = crypto.encrypt(tokens.access_token)
    integration.refresh_token_enc = crypto.encrypt(tokens.refresh_token)
    integration.token_expires_at = tokens.expires_at
    integration.status = SchoolIntegration.Status.CONNECTED
    integration.mode = SchoolIntegration.Mode.OFFICIAL_API
    integration.last_error = ""
    integration.save()


def tokens_of(integration):
    return TokenSet(crypto.decrypt(integration.access_token_enc), crypto.decrypt(integration.refresh_token_enc), integration.token_expires_at)


def disconnect(integration):
    if integration.mode == SchoolIntegration.Mode.OFFICIAL_API and integration.access_token_enc:
        try:
            get_official_client().revoke(tokens_of(integration))
        except Exception:  # noqa: BLE001 — revocation is best-effort
            pass
    integration.access_token_enc = None
    integration.refresh_token_enc = None
    integration.token_expires_at = None
    integration.status = SchoolIntegration.Status.DISCONNECTED
    integration.save()


def sync_now(integration):
    """Synchronise through the official client. Raises OfficialAPIUnavailable when none is configured."""
    from apps.school.models import SchoolStudentProfile

    from .apply import apply_payload

    client = get_official_client()
    history = SchoolSyncHistory.objects.create(integration=integration, user=integration.user, mode=SchoolIntegration.Mode.OFFICIAL_API, dataset="all")
    try:
        payload = client.fetch(tokens_of(integration))
    except AuthorizationExpired:
        integration.status = SchoolIntegration.Status.EXPIRED
        integration.last_error = "authorization expired"
        integration.save()
        history.status, history.finished_at = SchoolSyncHistory.Status.FAILED, timezone.now()
        history.errors = ["authorization expired"]
        history.save()
        raise
    except Exception as exc:  # noqa: BLE001
        integration.status, integration.last_error = SchoolIntegration.Status.ERROR, str(exc)[:500]
        integration.save()
        history.status, history.finished_at, history.errors = SchoolSyncHistory.Status.FAILED, timezone.now(), [str(exc)[:500]]
        history.save()
        raise
    profile = SchoolStudentProfile.objects.filter(user=integration.user).select_related("school", "school_class").first()
    apply_payload(payload, integration.user, profile, history)
    integration.external_student_id = payload.student.external_id
    integration.external_school_name = payload.student.school_name[:200]
    integration.external_class_name = payload.student.class_name[:40]
    integration.last_sync_at = timezone.now()
    integration.status = SchoolIntegration.Status.CONNECTED
    integration.save()
    return history
