"""Fixed-origin Flutterwave v3 and Monnify collection transport.

No raw provider payload or credentials are persisted. No disbursement, refunds,
card data, or recurring debit mandates are supported here.
"""
import base64
import json
import re
from decimal import Decimal
import requests
from django.views.decorators.debug import sensitive_variables

ALTERNATIVES = ("flutterwave", "monnify")
EVENTS = {"paystack": "charge.success", "flutterwave": "charge.completed",
          "monnify": "SUCCESSFUL_TRANSACTION"}
MONNIFY_HOST = "https://api.monnify.com"


class AlternativeUnavailable(ValueError):
    pass


@sensitive_variables()
def packet(method, url, *, headers, body=None, params=None, max_bytes=65536):
    response = None
    try:
        response = requests.request(method, url, headers={**headers, "Accept": "application/json"},
                                    json=body, params=params, timeout=(3, 8), stream=True,
                                    allow_redirects=False, verify=True)
        if response.status_code not in (200, 201):
            raise AlternativeUnavailable()
        raw = response.raw.read(max_bytes+1, decode_content=True)
        if len(raw) > max_bytes:
            raise AlternativeUnavailable()
        value = json.loads(raw.decode("utf-8"), parse_float=Decimal)
        if not isinstance(value, dict):
            raise AlternativeUnavailable()
        return value
    except (requests.RequestException, ValueError, TypeError, OSError):
        raise AlternativeUnavailable("Payment provider unavailable.") from None
    finally:
        if response is not None:
            response.close()


def monnify_body(value):
    if value.get("requestSuccessful") is not True or value.get("responseCode") != "0":
        raise AlternativeUnavailable()
    data = value.get("responseBody")
    if not isinstance(data, dict):
        raise AlternativeUnavailable()
    return data


@sensitive_variables()
def monnify_token(secrets, environment="live"):
    host = MONNIFY_HOST if environment == "live" else "https://sandbox.monnify.com"
    key, secret = secrets["api_key"], secrets["api_secret"]
    if not (isinstance(key, str) and isinstance(secret, str) and
            (key.startswith("MK_TEST_") if environment == "test" else key.startswith("MK_PROD_")) and len(secret) >= 16):
        raise AlternativeUnavailable()
    basic = base64.b64encode((key + ":" + secret).encode()).decode()
    data = monnify_body(packet("POST", host + "/api/v1/auth/login",
                              headers={"Authorization": "Basic " + basic}))
    token = data.get("accessToken")
    if not isinstance(token, str) or not 20 <= len(token) <= 8192 or not token.isascii() or any(c.isspace() for c in token):
        raise AlternativeUnavailable()
    return token


@sensitive_variables()
def verify_access(code, secrets, environment):
    if code == "monnify":
        monnify_token(secrets, environment)
    elif code == "flutterwave":
        secret = secrets["secret_key"]
        if not (isinstance(secret, str) and
                (secret.startswith("FLWSECK_TEST") if environment == "test" else
                 secret.startswith("FLWSECK-") and not secret.startswith("FLWSECK_TEST"))):
            raise AlternativeUnavailable()
        data = packet("GET", "https://api.flutterwave.com/v3/balances/NGN",
                      headers={"Authorization": "Bearer " + secret})
        if data.get("status") != "success" or not isinstance(data.get("data"), dict) or data["data"].get("currency") != "NGN":
            raise AlternativeUnavailable()
    else:
        raise AlternativeUnavailable()
    return {"authenticated": True, "environment": environment, "read_only": True,
            "payment_collection_enabled": False}


def remote_id_valid(code, value):
    if type(value) not in (str, int):
        return False
    value = str(value)
    return bool(re.fullmatch(r"MNFY\|[A-Za-z0-9|_-]{1,110}", value) if code == "monnify"
                else re.fullmatch(r"[0-9]{1,35}", value))


@sensitive_variables()
def initialize_monnify(intent, callback):
    from .live_binding import resolve_credentials
    row, secrets = resolve_credentials(intent.gateway)
    token = monnify_token(secrets)
    # The invoice amount is a quantized Decimal in NGN, NOT kobo.
    data = monnify_body(packet("POST", MONNIFY_HOST + "/api/v1/merchant/transactions/init-transaction",
        headers={"Authorization": "Bearer " + token},
        body={"amount": float(intent.amount), "currencyCode": "NGN",
              "paymentReference": intent.reference, "paymentDescription": "Octalve Cloud invoice",
              "customerEmail": intent.invoice.client.email, "contractCode": row.public_settings["contract_code"],
              "redirectUrl": callback, "paymentMethods": ["CARD", "ACCOUNT_TRANSFER"]}))
    if data.get("paymentReference") != intent.reference or not remote_id_valid("monnify", data.get("transactionReference")):
        raise AlternativeUnavailable()
    return data.get("checkoutUrl")


@sensitive_variables()
def read_monnify(intent):
    from .live_binding import resolve_credentials
    row, secrets = resolve_credentials(intent.gateway)
    token = monnify_token(secrets)
    return monnify_body(packet("GET", MONNIFY_HOST + "/api/v2/merchant/transactions/query",
        headers={"Authorization": "Bearer " + token}, params={"paymentReference": intent.reference}))
