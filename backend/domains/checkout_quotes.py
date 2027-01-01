"""Short-lived opaque customer quotes. Keep the durable internal order grants unchanged."""
import base64

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.core import signing
from django.utils.crypto import salted_hmac

LIFETIME = 300
PREFIX = "q2."


def _cipher(salt):
    # Use dedicated keys separate from the vault, login cookies and signing grants.
    return MultiFernet([
        Fernet(base64.urlsafe_b64encode(salted_hmac(
            "octalve.checkout.encryption.v2", salt, secret=secret, algorithm="sha256"
        ).digest()))
        for secret in (settings.SECRET_KEY, *settings.SECRET_KEY_FALLBACKS)
    ])


def encode_quote(payload, *, salt):
    signed = signing.dumps(payload, salt=salt, compress=True).encode("ascii")
    return PREFIX + _cipher(salt).encrypt(signed).decode("ascii")


def decode_quote(token, *, salt):
    if not isinstance(token, str):
        raise signing.BadSignature("Invalid quote.")
    if token.startswith(PREFIX):
        try:
            token = _cipher(salt).decrypt(token[len(PREFIX):].encode("ascii"), ttl=LIFETIME).decode("ascii")
        except (InvalidToken, UnicodeError, ValueError):
            raise signing.BadSignature("Invalid or expired quote.") from None
    # A quote issued before deployment may finish within its original five minutes.
    return signing.loads(token, salt=salt, max_age=LIFETIME)
