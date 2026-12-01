"""Encryption of third-party tokens at rest (Fernet / AES-128-CBC + HMAC). Passwords are never stored."""
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


def _fernet():
    key = settings.FIELD_ENCRYPTION_KEY
    if not key:
        raise ImproperlyConfigured("FIELD_ENCRYPTION_KEY is not set")
    if isinstance(key, bytes):
        key = key.decode()
    # Accept standard base64 too (e.g. Render "generateValue"): Fernet needs the URL-safe alphabet.
    return Fernet(key.strip().replace("+", "-").replace("/", "_").encode())


def encrypt(value: str) -> bytes | None:
    return _fernet().encrypt(value.encode()) if value else None


def decrypt(token) -> str:
    if not token:
        return ""
    try:
        return _fernet().decrypt(bytes(token)).decode()
    except InvalidToken:
        return ""
