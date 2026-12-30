"""Super Admin TLD rate-card drafts. No registrar quote, payment or renewal execution.

Reuses the existing TLDPricing.metadata JSON column: no Production migration.
The public legacy TLD pricing endpoint only sees rows marked 'active'; this
writer preserves active public rates while recording the replacement draft.
"""
import re
from decimal import Decimal, ROUND_UP
from providers.registrar_execution import ADAPTERS as ASYNC_REGISTRARS
from django.core import signing
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.exceptions import ValidationError, PermissionDenied
from rest_framework.response import Response
from catalog.permissions import InternalSupplierAuthority
from providers.connection_stepup import assert_admin, check_mutation
from providers.connection_models import IntegrationConnection
from providers.connection_registrar_views import TLD_SUPPLIER_QUOTE_SALT
from providers.connection_views import VaultMutationThrottle
from audit.models import AuditLog
from .models import TLDPricing

TERMS = ("1", "2", "3", "5", "10")
TLD_RE = re.compile(r"^\.(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?){0,2}$")
MONEY_RE = re.compile(r"^(?:0|[1-9][0-9]{0,7})\.[0-9]{2}$")
PUBLICATION_NUMBER_RE = re.compile(r"(?:[0-9]{1,8}|[0-9]{1,3}(?:,[0-9]{3}){1,2})(?:\.[0-9]{1,2})?")


def _publication_number(value, label, *, allow_zero=False):
    if not isinstance(value, str) or not PUBLICATION_NUMBER_RE.fullmatch(value.strip()):
        raise ValidationError(f"Enter a valid {label}, with up to two decimal places.")
    result = Decimal(value.strip().replace(",", ""))
    if result > Decimal("99999999.99") or (result == 0 and not allow_zero):
        raise ValidationError(f"The {label} is outside the allowed range.")
    return result


def _money(value, *, optional=False):
    if value is None and optional:
        return None
    if not isinstance(value, str) or not MONEY_RE.fullmatch(value):
        raise ValidationError({"prices": "Use NGN prices with exactly two decimal places."})
    result = Decimal(value)
    if result <= 0 or result > Decimal("99999999.99"):
        raise ValidationError({"prices": "Prices must be positive and within supported limits."})
    return result


def _matrix(value):
    if not isinstance(value, dict) or set(value) not in (set(TERMS), set(TERMS) - {"3"}):
        raise ValidationError({"prices": "Supply 1, 2, 3, 5 and 10-year amounts. Use null for unsupported terms."})
    parsed = {term: _money(value.get(term), optional=term != "1") for term in TERMS}
    prior = Decimal("0.00")
    for term in TERMS:
        amount = parsed[term]
        if amount is not None:
            if amount < prior:
                raise ValidationError({"prices": "A longer term cannot cost less in total than a shorter available term."})
            prior = amount
    return parsed


def published_registration_terms(row):
    """Public retail amounts only, bound to the exact published route revision."""
    if row is None or row.status != "active":
        return {}
    metadata = row.metadata or {}
    route = metadata.get("published_registrar") or {}
    cost = metadata.get("published_registrar_cost_v1") or {}
    saved = metadata.get("published_registration_terms_v1") or {}
    if not isinstance(saved,dict) or saved.get("revision")!=route.get("revision") or cost.get("revision")!=route.get("revision"):
        return {}
    terms = saved.get("prices")
    return {term: value for term,value in terms.items() if term in TERMS and term!="1" and isinstance(value,str) and MONEY_RE.fullmatch(value) and Decimal(value)>0} if isinstance(terms,dict) else {}


def rate_card_draft(row):
    metadata = row.metadata if isinstance(row.metadata, dict) else {}
    saved = metadata.get("period_pricing_v1")
    saved = saved if isinstance(saved, dict) else {}
    def full(operation, yearly):
        raw = saved.get(operation)
        raw = raw if isinstance(raw, dict) else {}
        return {term: str(raw[term]) if isinstance(raw.get(term), str) else
                str(yearly) if term == "1" else None for term in TERMS}
    return {
        "tld": row.tld, "description": saved.get("description", row.description) or "",
        "currency": "NGN",
        "registration": full("registration", row.register_price),
        "renewal": full("renewal", row.renewal_price),
        "transfer_price": str(saved.get("transfer_price", row.transfer_price)),
        "revision": saved.get("revision", 0) if type(saved.get("revision", 0)) is int else 0,
        "updated_at": row.updated_at.isoformat(),
        "publication": "inactive_draft",
        "published_status": row.status,
        "published_prices": {"registration": str(row.register_price), "renewal": str(row.renewal_price), "transfer": str(row.transfer_price)} if row.status == "active" else None,
        "published_registrar": metadata.get("published_registrar") if row.status == "active" else None,
        "supplier_import": metadata.get("supplier_import_v1"),
        "markup_rule": saved.get("markup_rule"),
        "published_supplier_cost": metadata.get("published_registrar_cost_v1") if row.status == "active" else None,
        "published_registration_terms": published_registration_terms(row),
        "registrar_quote_verified": False,
        "checkout_enabled": False,
    }


@api_view(["GET", "POST"])
@permission_classes([InternalSupplierAuthority])
@throttle_classes([VaultMutationThrottle])
def admin_tld_price_cards(request):
    """No secrets, no automatic checkout: the merchant's controlled rate drafts."""
    assert_admin(request.user)
    if request.method == "GET":
        rows = list(TLDPricing.objects.order_by("sort_order", "tld")[:1001])
        return Response(
            {"results": [rate_card_draft(row) for row in rows[:1000]],
             "truncated": len(rows) > 1000, "currency": "NGN",
             "checkout_enabled": False},
            headers={"Cache-Control": "private, no-store"},
        )
    payload = request.data
    expected = {"tld", "description", "registration", "renewal",
                "transfer_price", "expected_revision", "confirm_password", "totp_code"}
    if not isinstance(payload, dict) or not expected <= payload.keys() or payload.keys() - (expected | {"markup_rule"}):
        raise ValidationError({"detail": "Use the exact approved TLD price fields."})
    tld = payload["tld"]
    if not isinstance(tld, str) or len(tld) > 50 or not TLD_RE.fullmatch(tld):
        raise ValidationError({"tld": "Use a lowercase TLD such as .com or .com.ng."})
    description = payload["description"]
    if not isinstance(description, str) or len(description) > 500:
        raise ValidationError({"description": "Description must be at most 500 characters."})
    revision = payload["expected_revision"]
    if type(revision) is not int or revision < 0:
        raise ValidationError({"expected_revision": "A non-negative revision is required."})
    password = payload["confirm_password"]
    if not isinstance(password, str) or not (1 <= len(password) <= 512) or not request.user.check_password(password):
        raise PermissionDenied("Account password could not be verified.")
    registration = _matrix(payload["registration"])
    renewal = _matrix(payload["renewal"])
    transfer = Decimal("0.00") if payload["transfer_price"] is None else _money(payload["transfer_price"])
    markup = payload.get("markup_rule")
    if markup is not None:
        if not isinstance(markup, dict) or set(markup) != {"mode", "amount"} or markup["mode"] not in ("percent", "fixed"):
            raise ValidationError("Invalid individual markup rule.")
        markup = {"mode": markup["mode"], "amount": str(_publication_number(markup["amount"], "markup", allow_zero=True))}
    # Keep sensitive financial updates atomic with their audit receipt.
    try:
        with transaction.atomic():
            row = TLDPricing.objects.select_for_update().filter(tld=tld).first()
            if row is None:
                if revision != 0:
                    return Response({"detail": "Price card changed. Refresh before saving."}, status=409)
                row = TLDPricing(tld=tld, register_price=registration["1"],
                    renewal_price=renewal["1"], transfer_price=transfer, status="inactive")
                current = 0
            else:
                saved = row.metadata.get("period_pricing_v1", {}) if isinstance(row.metadata, dict) else {}
                current = saved.get("revision", 0) if isinstance(saved, dict) else 0
                if type(current) is not int or current != revision:
                    return Response({"detail": "Price card changed. Refresh before saving."}, status=409)
            # Only consume an MFA code AFTER schema, money and optimistic
            # revision validation; the OTP update rolls back with this write.
            check_mutation(request.user, password, payload["totp_code"])
            if row.status != "active":
                row.description = description
                row.register_price = registration["1"]
                row.renewal_price = renewal["1"]
                row.transfer_price = transfer
                row.status = "inactive"
            metadata = dict(row.metadata) if isinstance(row.metadata, dict) else {}
            metadata["period_pricing_v1"] = {
                "registration": {k: str(v) if v is not None else None for k, v in registration.items()},
                "renewal": {k: str(v) if v is not None else None for k, v in renewal.items()},
                "revision": current + 1, "currency": "NGN",
                "description": description, "transfer_price": str(transfer),
                "markup_rule": markup,
            }
            row.metadata = metadata
            row.save()
            AuditLog.objects.create(
                actor=request.user, action="settings_updated",
                entity_type="TLDPricing", entity_id=str(row.pk), entity_name=tld,
                details={"pricing_revision": current + 1, "currency": "NGN",
                         "status": "inactive_draft", "years": [1,2,3,5,10],
                         "registrar_execution_enabled": False},
            )
            output = rate_card_draft(row)
    except IntegrityError:
        return Response({"detail": "Price card changed. Refresh before saving."}, status=409)
    return Response(output, headers={"Cache-Control": "private, no-store"})


@api_view(["POST"])
@permission_classes([InternalSupplierAuthority])
@throttle_classes([VaultMutationThrottle])
def publish_tld_price_card(request):
    assert_admin(request.user)
    payload = request.data
    required = {"tld", "expected_revision", "confirm_password", "totp_code", "action"}
    optional = {"supplier_connection_id", "supplier_currency", "supplier_quote", "ngn_per_supplier_unit", "pricing_mode", "registration", "renewal", "transfer", "draft_prices"}
    if not isinstance(payload, dict) or not required <= payload.keys() or payload.keys() - (required | optional):
        raise ValidationError("Supply the publication fields.")
    action = payload["action"]
    if action not in ("publish", "unpublish") or type(payload["expected_revision"]) is not int:
        raise ValidationError("Choose a publication action and current revision.")
    if not isinstance(payload["tld"], str) or len(payload["tld"]) > 50 or not TLD_RE.fullmatch(payload["tld"]):
        raise ValidationError("Enter a valid lowercase extension.")
    quote = None
    authenticated = False
    changes = None
    if "draft_prices" in payload:
        values = payload["draft_prices"]
        if action != "publish" or payload.get("pricing_mode") != "fixed" or not isinstance(values, dict) or set(values) != {"registration", "renewal", "transfer_price", "description", "markup_rule"}:
            raise ValidationError("Supply the fixed price draft for publication.")
        registration, renewal = _matrix(values["registration"]), _matrix(values["renewal"])
        transfer = Decimal("0.00") if values["transfer_price"] is None else _money(values["transfer_price"])
        description = values["description"]
        if not isinstance(description, str) or len(description) > 500:
            raise ValidationError("Invalid description.")
        markup = values["markup_rule"]
        if markup is not None:
            if not isinstance(markup, dict) or set(markup) != {"mode", "amount"} or markup["mode"] not in ("percent", "fixed"):
                raise ValidationError("Invalid markup rule.")
            markup = {"mode": markup["mode"], "amount": str(_publication_number(markup["amount"], "markup", allow_zero=True))}
        changes = {"registration": {k:str(v) if v is not None else None for k,v in registration.items()},
            "renewal": {k:str(v) if v is not None else None for k,v in renewal.items()},
            "transfer_price": str(transfer), "description": description, "markup_rule": markup, "currency": "NGN"}
    if action == "publish":
        token = payload.get("supplier_quote")
        if "supplier_connection_id" in payload:
            # The editor can be reopened or a draft saved at any time. Obtain a
            # fresh authenticated supplier quote on Save & publish, not from
            # browser memory. Never hold database locks over supplier I/O.
            if token is not None or changes is None:
                raise ValidationError("Use the fixed draft with its selected registrar.")
            from .commercial_pricing import fresh_publication_quote
            current = TLDPricing.objects.filter(tld=payload["tld"]).first()
            if current is None or rate_card_draft(current)["revision"] != payload["expected_revision"]:
                return Response({"detail":"Price card changed. Refresh before publishing."},status=409)
            check_mutation(request.user, payload["confirm_password"], payload["totp_code"])
            authenticated = True
            quote = fresh_publication_quote(request.user, payload["supplier_connection_id"], payload["tld"])
            if quote["currency"] != payload.get("supplier_currency"):
                raise ValidationError("Supplier currency changed. Refresh supplier costs before publishing.")
        else:
            if not isinstance(token, str) or len(token) > 2048:
                raise ValidationError("Check live supplier pricing before publishing.")
            try:
                quote = signing.loads(token, salt=TLD_SUPPLIER_QUOTE_SALT, max_age=300)
            except signing.BadSignature:
                raise ValidationError("Supplier quote expired. Check live pricing again.") from None
        if quote["actor_id"] != str(request.user.pk) or quote["tld"] != payload["tld"]:
            raise ValidationError("The supplier quote does not match this price card.")
        fx = (Decimal(1) if quote["currency"] == "NGN"
              else _publication_number(payload.get("ngn_per_supplier_unit"), "exchange rate"))
        retail = {}
        operations = ["registration", "renewal"]
        if "transfer" in payload or (changes is not None and "transfer_cost" in quote and Decimal(changes["transfer_price"]) > 0):
            if "transfer_cost" not in quote:
                raise ValidationError("The supplier did not quote a transfer cost.")
            operations.append("transfer")
        for operation in operations:
            cost = Decimal(quote[f"{operation}_cost"]) * fx
            if payload.get("pricing_mode") == "fixed":
                raw = (changes["transfer_price"] if operation == "transfer" else changes[operation]["1"]) if changes is not None else payload.get(operation)
                retail[operation] = _publication_number(raw, f"{operation} price").quantize(Decimal(".01"))
            elif payload.get("pricing_mode") == "markup":
                markup = _publication_number(payload.get(operation), f"{operation} markup", allow_zero=True)
                retail[operation] = _money(str((cost * (1 + markup / 100)).quantize(Decimal(".01"), rounding=ROUND_UP)))
            elif payload.get("pricing_mode") == "fixed_markup":
                markup = _publication_number(payload.get(operation), f"{operation} markup", allow_zero=True)
                retail[operation] = _money(str((cost + markup).quantize(Decimal(".01"), rounding=ROUND_UP)))
            else:
                raise ValidationError("Choose fixed retail amounts, fixed markup or percentage markup.")
            if retail[operation] < cost:
                raise ValidationError("Retail price cannot be lower than the converted supplier cost.")

    with transaction.atomic():
        row = TLDPricing.objects.select_for_update().filter(tld=payload["tld"]).first()
        if row is None:
            return Response({"detail": "Save a TLD draft first."}, status=404)
        metadata = dict(row.metadata or {})
        draft = dict(metadata.get("period_pricing_v1", {}))
        if draft.get("revision", 0) != payload["expected_revision"]:
            return Response({"detail": "Price card changed. Refresh before publishing."}, status=409)
        if quote and not IntegrationConnection.objects.select_for_update().filter(
            pk=quote["connection_id"], environment="live", state="draft",
            adapter_key__in=("cloudflare-registrar-live","resellerclub","namecheap",*ASYNC_REGISTRARS), current_version=quote["credential_version"],
            credential_versions__version=quote["credential_version"], credential_versions__revoked_at__isnull=True,
        ).exists():
            raise ValidationError("The quoted registrar credential changed. Check live pricing again.")
        if quote and quote.get("connection_updated_at") and not IntegrationConnection.objects.filter(
            pk=quote["connection_id"], updated_at=quote["connection_updated_at"],
        ).exists():
            raise ValidationError("Registrar connection changed. Check supplier pricing again.")
        if not authenticated:
            check_mutation(request.user, payload["confirm_password"], payload["totp_code"])
        if changes is not None:
            draft.update(changes)
            row.description = changes["description"]
        draft["revision"] = payload["expected_revision"] + 1
        metadata["period_pricing_v1"] = draft
        if quote:
            # A generated retail estimate is not supplier evidence. Publish only
            # explicitly supported live registration terms above current cost.
            supported = quote.get("registration_terms", [])
            term_prices = {}
            term_costs = quote.get("registration_term_costs", {})
            if changes is not None and isinstance(supported,list):
                for term in TERMS[1:]:
                    value = changes["registration"].get(term)
                    if int(term) in supported and value is not None:
                        floor = (Decimal(term_costs[term]) if term in term_costs else
                                 Decimal(quote["registration_cost"]) + (int(term)-1)*Decimal(quote["renewal_cost"])) * fx
                        if Decimal(value)>=floor:
                            term_prices[term]=value
            metadata["published_registration_terms_v1"] = {"revision":draft["revision"],"prices":term_prices}
            metadata["published_registrar"] = {
                "connection_id": quote["connection_id"], "credential_version": quote["credential_version"],
                "revision": draft["revision"],
            }
            metadata["published_registrar_cost_v1"]={"revision":draft["revision"],"currency":quote["currency"],
                "registration_cost":quote["registration_cost"],"renewal_cost":quote["renewal_cost"],"ngn_per_unit":str(fx),
                **({"registration_term_costs":{term:term_costs[term] for term in term_prices if term in term_costs}} if term_costs else {})}
            if "transfer_cost" in quote and (changes is None or "transfer" in retail):
                transfer=retail["transfer"] if "transfer" in retail else _money(draft.get("transfer_price"))
                if transfer<Decimal(quote["transfer_cost"])*fx:
                    raise ValidationError("Transfer price cannot be lower than supplier cost.")
                metadata["published_registrar_cost_v1"]["transfer_cost"]=quote["transfer_cost"]
                row.transfer_price=transfer
            elif changes is not None:
                row.transfer_price=Decimal("0.00")
            if changes is not None:
                draft["registration"]["1"] = str(retail["registration"])
                draft["renewal"]["1"] = str(retail["renewal"])
            row.register_price = retail["registration"]
            row.renewal_price = retail["renewal"]
            row.status = "active"
        else:
            metadata.pop("published_registrar", None)
            metadata.pop("published_registrar_cost_v1",None)
            metadata.pop("published_registration_terms_v1",None)
            row.status = "inactive"
        row.metadata = metadata
        row.save()
        AuditLog.objects.create(
            actor=request.user, action="settings_updated", entity_type="TLDPricing",
            entity_id=str(row.pk), entity_name=row.tld,
            details={"publication": action, "revision": draft["revision"], "supplier_quote": quote,
                     "ngn_per_supplier_unit": str(fx) if quote else None,
                     "retail_registration": str(row.register_price), "retail_renewal": str(row.renewal_price)},
        )
    return Response(rate_card_draft(row), headers={"Cache-Control": "private, no-store"})
