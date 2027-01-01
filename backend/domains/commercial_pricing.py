"""Private, versioned merchant markup and bounded supplier quote import.

Imports are drafts; the existing publication and checkout authority is unchanged.
No supplier purchase, automatic exchange-rate assumption or bulk price overwrite.
"""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, ROUND_UP
from uuid import UUID

from providers.registrar_execution import ADAPTERS as ASYNC_REGISTRARS
from django.core import signing
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from audit.models import AuditLog
from catalog.permissions import InternalSupplierAuthority
from providers.cloudflare_int01 import CloudflareINT01Denied, CloudflareINT01, FixedCloudflareTransport
from providers.connection_models import IntegrationConnection, IntegrationCredentialVersion
from providers.connection_stepup import assert_admin, check_mutation
from providers.connection_views import VaultMutationThrottle
from providers.connection_vault import VaultUnavailable, unseal_version
from providers.connection_audit import verify_chain
from providers.extra_registrar_readback import namecheap_price_inventory, opensrs_price_inventory
from providers.connection_verification import ProviderReadbackFailed
from providers.modern_registrar_inventory import ADAPTERS as MODERN_ADAPTERS, price_inventory as modern_inventory
from providers.registrar_live_policy import identity, ready, token
from providers.registrar_names import standard_pricing_candidate, STANDARD_TLDS
from providers.resellerclub_live import ResellerClubUnavailable
from settings_registry.models import Setting, SettingGroup
from .models import TLDPricing
from .public_registrar import LIVE_AVAILABILITY_ADAPTERS
from .tld_pricing_admin import _money, _publication_number, rate_card_draft, TLD_RE
from providers.connection_registrar_views import TLD_SUPPLIER_QUOTE_SALT

PREFIX = "commercial_markup_v1_"
HEADERS = {"Cache-Control": "private, no-store"}
SCOPES = ("domains", "hosting")
IMPORT_SALT = "domains.supplier-price-import.v1"
CATALOGUE_LIMIT = 500
INVENTORY_ONLY_ADAPTERS = ("namecheap", "opensrs", *sorted(MODERN_ADAPTERS))
IMPORT_ADAPTERS = tuple(dict.fromkeys((*LIVE_AVAILABILITY_ADAPTERS, *INVENTORY_ONLY_ADAPTERS)))


def read_rule(scope, *, lock=False):
    rows = Setting.objects.filter(group__key="providers", key=PREFIX + scope)
    row = (rows.select_for_update() if lock else rows).first()
    if row is None:
        return {"revision": 0, "mode": "percent", "amount": "0.00", "currency": "NGN"}
    result = row.get_value()
    if not isinstance(result, dict) or set(result) != {"revision", "mode", "amount", "currency"}:
        raise ValidationError("Saved pricing policy is invalid.")
    return result


def retail_price(cost, rule):
    amount = _publication_number(rule["amount"], "markup", allow_zero=True)
    if rule["mode"] == "percent":
        retail = cost * (1 + amount / 100)
    elif rule["mode"] == "fixed":
        retail = cost + amount
    else:
        raise ValidationError("Unknown markup method.")
    return _money(str(retail.quantize(Decimal(".01"), rounding=ROUND_UP)))


@api_view(["GET", "POST"])
@permission_classes([InternalSupplierAuthority])
@throttle_classes([VaultMutationThrottle])
def markup_policy(request, scope):
    assert_admin(request.user)
    if scope not in SCOPES:
        raise ValidationError("Unknown pricing scope.")
    if request.method == "GET":
        return Response(read_rule(scope), headers=HEADERS)
    data = request.data
    if not isinstance(data, dict) or set(data) != {"mode", "amount", "currency", "expected_revision", "confirm_password", "totp_code"}:
        raise ValidationError("Use the pricing policy fields.")
    currency = data["currency"]
    if (data["mode"] not in ("percent", "fixed") or type(data["expected_revision"]) is not int
        or not isinstance(currency, str) or len(currency) != 3 or not currency.isascii()
        or not currency.isalpha() or currency != currency.upper() or (scope == "domains" and currency != "NGN")):
        raise ValidationError("Invalid markup mode, currency or revision.")
    amount = _publication_number(data["amount"], "markup", allow_zero=True)
    try:
        with transaction.atomic():
            # A lock on the group also serializes first-time policy creation.
            group, _ = SettingGroup.objects.get_or_create(key="providers", defaults={"name": "Providers"})
            SettingGroup.objects.select_for_update().get(pk=group.pk)
            current = read_rule(scope, lock=True)
            if current["revision"] != data["expected_revision"]:
                return Response({"detail": "Pricing policy changed. Refresh."}, status=409, headers=HEADERS)
            check_mutation(request.user, data["confirm_password"], data["totp_code"])
            rule = {"revision": current["revision"] + 1, "mode": data["mode"], "amount": str(amount), "currency": currency}
            row, _ = Setting.objects.get_or_create(group=group, key=PREFIX + scope, defaults={
                "name": "Internal commercial pricing policy", "data_type": "json", "is_public": False, "is_deprecated": True})
            row.set_value(rule)
            AuditLog.objects.create(actor=request.user, action="settings_updated", entity_type="CommercialMarkup",
                entity_id=scope, entity_name=scope, details=rule)
    except IntegrityError:
        return Response({"detail": "Pricing policy changed. Refresh."}, status=409, headers=HEADERS)
    return Response(rule, headers=HEADERS)


def _import_input(data):
    samples = data["samples"]
    if not isinstance(samples, list) or not 1 <= len(samples) <= 3:
        raise ValidationError("Import one to three standard extensions per request.")
    try:
        row = IntegrationConnection.objects.get(pk=UUID(data["connection_id"]), environment="live", state="draft",
                                                  adapter_key__in=IMPORT_ADAPTERS)
        domains = {}
        for item in samples:
            if not isinstance(item, dict) or set(item) != {"domain", "expected_revision"} or type(item["expected_revision"]) is not int or item["expected_revision"] < 0:
                raise ValidationError("Invalid sample or revision.")
            if row.adapter_key in ("namecheap", *MODERN_ADAPTERS) and isinstance(item["domain"], str) and item["domain"].startswith("."):
                tld = item["domain"]
                if len(tld)>50 or not TLD_RE.fullmatch(tld):
                    raise ValidationError("Unsupported standard extension.")
            else:
                domain = standard_pricing_candidate(item["domain"], row.adapter_key)
                item = {**item, "domain": domain}
                tld = "." + domain.rsplit(".", 1)[1]
            if tld in domains:
                raise ValidationError("Use one sample per extension.")
            domains[tld] = item
    except (IntegrationConnection.DoesNotExist, ValueError, TypeError, AttributeError, CloudflareINT01Denied):
        raise ValidationError("Use a supported live registrar and standard sample names.") from None
    return row, domains


@sensitive_variables("connection", "version")
def pricing_token(connection):
    if connection.adapter_key not in INVENTORY_ONLY_ADAPTERS:
        return token(connection)
    if connection.state != "draft" or connection.environment != "live":
        raise VaultUnavailable()
    verify_chain(connection)
    version = IntegrationCredentialVersion.objects.get(connection=connection, version=connection.current_version, revoked_at__isnull=True)
    values = unseal_version(version)
    return values if connection.adapter_key in MODERN_ADAPTERS else values["api_key"]


@sensitive_variables("secret", "credentials")
def _supplier_costs(row, domains):
    try:
        secret = pricing_token(row)
    except (IntegrationCredentialVersion.DoesNotExist, KeyError):
        raise VaultUnavailable() from None
    credentials = {"api_key" if row.adapter_key in ("resellerclub", "namecheap") else "api_token": secret}
    try:
        # The adapters are fixed-origin, read-only and bounded. No database work
        # happens inside the threads; each supplier request owns its own session.
        with ThreadPoolExecutor(max_workers=3) as executor:
            if row.adapter_key == "dynadot":
                inventory = modern_inventory(row.adapter_key, secret)
                quotes = [inventory.get(tld, {}) for tld in domains]
            elif row.adapter_key in MODERN_ADAPTERS:
                quotes = [modern_inventory(row.adapter_key, secret, tld) for tld in domains]
            elif row.adapter_key == "namecheap":
                quotes = list(executor.map(lambda tld: namecheap_price_inventory(row.public_settings, secret, tld), domains))
            elif row.adapter_key == "opensrs":
                quotes = list(executor.map(lambda item: opensrs_price_inventory(row.public_settings, secret, item["domain"]), domains.values()))
            else:
                query = LIVE_AVAILABILITY_ADAPTERS[row.adapter_key]
                quotes = list(executor.map(lambda item: query(row, credentials, item["domain"]), domains.values()))
    except (CloudflareINT01Denied, ResellerClubUnavailable, VaultUnavailable, ProviderReadbackFailed):
        raise ValidationError("Supplier quote could not be verified. No drafts were changed.") from None
    prepared = []
    currencies = set()
    for (tld, item), quote in zip(domains.items(), quotes):
        currency = quote.get("currency")
        if ((row.adapter_key not in INVENTORY_ONLY_ADAPTERS and quote.get("registrable") is not True)
                or not isinstance(currency, str) or len(currency) != 3 or not currency.isascii()
                or not currency.isalpha() or currency != currency.upper()):
            raise ValidationError(f"{tld}: current standard supplier pricing is unavailable.")
        currencies.add(currency)
        costs = {operation: _publication_number(quote[operation+"_cost"], "supplier cost")
                 for operation in ("registration", "renewal", "transfer") if operation+"_cost" in quote}
        if not {"registration", "renewal"} <= costs.keys():
            raise ValidationError("Supplier registration or renewal cost missing.")
        prepared.append((tld, item, costs))
    if len(currencies) != 1:
        raise ValidationError("Import extensions with different supplier currencies separately.")
    return currencies.pop(), prepared


def fresh_publication_quote(actor, connection_id, tld):
    """Authenticated caller only; obtain current prices, never execute a purchase."""
    try:
        row = IntegrationConnection.objects.get(pk=UUID(connection_id), environment="live", state="draft",
                                                 adapter_key__in=tuple(LIVE_AVAILABILITY_ADAPTERS))
        if not ready():
            raise VaultUnavailable()
        domain = standard_pricing_candidate(tld, row.adapter_key)
        if row.adapter_key=="namecheap" or row.adapter_key in ASYNC_REGISTRARS:
            secret = pricing_token(row)
            proof = LIVE_AVAILABILITY_ADAPTERS[row.adapter_key](row,secret if isinstance(secret,dict) else {"api_key":secret},domain)
            if proof.get("registrable") is not True:
                raise ProviderReadbackFailed()
            currency=proof["currency"]
            costs={op: _publication_number(proof[op+"_cost"],"supplier cost") for op in ("registration","renewal","transfer") if op+"_cost" in proof}
        else:
            currency, prepared = _supplier_costs(row, {tld: {"domain":domain, "expected_revision":0}})
            _, _, costs = prepared[0]
        terms = [1]
        term_costs = {}
        if row.adapter_key == "namecheap":
            term_costs = {
                term: str(_publication_number(value, "supplier term cost"))
                for term, value in proof.get("registration_term_costs", {}).items()
                if term in ("2", "3", "5", "10")
            }
            terms += [int(term) for term in term_costs]
        if row.adapter_key == "cloudflare-registrar-live":
            try:
                supported = CloudflareINT01(row.public_settings["account_id"], FixedCloudflareTransport(pricing_token(row))).supported_registration_terms(tld[1:], live=True)
                if 1 in supported:
                    terms = supported
            except (CloudflareINT01Denied, KeyError, VaultUnavailable):
                # A one-year quote remains valid; missing schema proves no extra term.
                pass
        return {"actor_id":str(actor.pk), "connection_id":str(row.pk), "credential_version":row.current_version,
                "connection_updated_at":row.updated_at.isoformat(), "tld":tld, "currency":currency,
                "registration_terms":terms,
                **({"registration_term_costs":term_costs} if term_costs else {}),
                **{op+"_cost":str(value) for op,value in costs.items() if op!="transfer" or row.adapter_key in ("resellerclub","namecheap",*ASYNC_REGISTRARS)}}
    except (ValueError, TypeError, AttributeError, CloudflareINT01Denied, IntegrationConnection.DoesNotExist,
            IntegrationCredentialVersion.DoesNotExist, VaultUnavailable, ResellerClubUnavailable, ProviderReadbackFailed):
        raise ValidationError("Current supplier prices are unavailable. Check the selected registrar connection.") from None


@api_view(["POST"])
@permission_classes([InternalSupplierAuthority])
@throttle_classes([VaultMutationThrottle])
@sensitive_variables("data")
def bulk_tld_import(request):
    assert_admin(request.user)
    data = request.data
    if not isinstance(data, dict):
        raise ValidationError("Use the bulk import fields.")
    action = data.get("action")
    preserve_prices = False
    publication_quote = None
    new_only = False
    base = {"confirm_password", "totp_code"}
    if action == "commit":
        if set(data) != base | {"action", "quote", "ngn_per_supplier_unit"}:
            raise ValidationError("Use the signed import fields.")
        try:
            if not isinstance(data["quote"], str) or len(data["quote"]) > 250000:
                raise signing.BadSignature()
            proof = signing.loads(data["quote"], salt=IMPORT_SALT, max_age=300)
            if proof["actor"] != str(request.user.pk):
                raise signing.BadSignature()
            row = IntegrationConnection.objects.get(pk=proof["connection_id"], state="draft", environment="live")
            snapshot, rule, currency, checked_at = proof["identity"], proof["rule"], proof["currency"], proof["checked_at"]
            prepared = [(tld, item, {k: Decimal(v) for k,v in costs.items()}) for tld,item,costs in proof["prices"]]
            domains = {tld: item for tld,item,_ in prepared}
            preserve_prices = proof.get("preserve_prices", False)
            new_only = proof.get("new_only", False)
            publication_quote = proof.get("publication_quote")
        except (signing.BadSignature, KeyError, TypeError, ValueError, IntegrationConnection.DoesNotExist):
            raise ValidationError("Supplier pricing preview expired or changed. Retrieve prices again.") from None
        if identity(row) != snapshot or read_rule("domains") != rule:
            return Response({"detail": "Registrar credentials or markup changed. Retrieve prices again."}, status=409, headers=HEADERS)
        if not ready():
            raise VaultUnavailable()
        fx = Decimal(1) if currency == "NGN" else _publication_number(data["ngn_per_supplier_unit"], "exchange rate")
        check_mutation(request.user, data["confirm_password"], data["totp_code"])
    elif action == "catalogue":
        if set(data) != base | {"action", "connection_id", "policy_revision"}:
            raise ValidationError("Use the supplier catalogue fields.")
        try:
            row = IntegrationConnection.objects.get(pk=UUID(data["connection_id"]), environment="live", state="draft", adapter_key__in=IMPORT_ADAPTERS)
        except (ValueError, TypeError, AttributeError, IntegrationConnection.DoesNotExist):
            raise ValidationError("Choose a supported live registrar connection.") from None
        rule = read_rule("domains")
        if type(data["policy_revision"]) is not int or rule["revision"] != data["policy_revision"]:
            return Response({"detail":"Pricing policy changed. Refresh."}, status=409, headers=HEADERS)
        if not ready():
            raise VaultUnavailable()
        check_mutation(request.user, data["confirm_password"], data["totp_code"])
        snapshot = identity(row)
        try:
            if row.adapter_key in MODERN_ADAPTERS:
                inventory = modern_inventory(row.adapter_key, pricing_token(row))
            elif row.adapter_key == "namecheap":
                inventory = namecheap_price_inventory(row.public_settings, pricing_token(row))
            else:
                secret = pricing_token(row)
                credentials = {"api_key" if row.adapter_key=="resellerclub" else "api_token": secret}
                extensions = ("com","net") if row.adapter_key=="cloudflare-registrar-live" else STANDARD_TLDS
                saved = set(TLDPricing.objects.filter(tld__in=["."+t for t in extensions]).values_list("tld",flat=True))
                def read(tld):
                    if tld in saved:
                        return tld, None
                    try:
                        sample = standard_pricing_candidate(tld, row.adapter_key)
                        if row.adapter_key == "opensrs":
                            return tld, opensrs_price_inventory(row.public_settings, secret, sample)
                        quote = LIVE_AVAILABILITY_ADAPTERS[row.adapter_key](row, credentials, sample)
                        return tld, quote if quote.get("registrable") is True and quote.get("name")==sample else None
                    except (CloudflareINT01Denied,ResellerClubUnavailable,VaultUnavailable,ProviderReadbackFailed):
                        return tld, None
                with ThreadPoolExecutor(max_workers=5) as executor:
                    inventory = dict(executor.map(read, ["."+t for t in extensions]))
        except (ProviderReadbackFailed, VaultUnavailable, IntegrationCredentialVersion.DoesNotExist, KeyError):
            raise ValidationError("Supplier inventory could not be retrieved.") from None
        existing = set(TLDPricing.objects.filter(tld__in=inventory).values_list("tld", flat=True))
        priced = []
        currencies = set()
        for tld, quote in inventory.items():
            if tld in existing or not isinstance(quote,dict):
                continue
            if not isinstance(quote.get("currency"),str) or not quote["currency"].isascii() or not quote["currency"].isalpha() or len(quote["currency"])!=3 or quote["currency"]!=quote["currency"].upper():
                continue
            try:
                costs = {op: str(_publication_number(quote[op+"_cost"], "supplier cost")) for op in ("registration","renewal","transfer") if op+"_cost" in quote}
                if not {"registration","renewal"} <= costs.keys():
                    continue
            except ValidationError:
                continue
            currencies.add(quote["currency"])
            priced.append([tld, {"domain":tld, "expected_revision":0}, costs])
        if len(currencies)>1:
            raise ValidationError("Supplier returned multiple currencies. Import them separately.")
        if not priced:
            raise ValidationError("No new priced extensions found.")
        total = len(priced)
        result = priced[:CATALOGUE_LIMIT]
        checked_at = timezone.now().isoformat()
        currency = currencies.pop()
        proof = {"actor":str(request.user.pk),"connection_id":str(row.pk),"identity":snapshot,"rule":rule,
                 "currency":currency,"checked_at":checked_at,"prices":result,"new_only":True}
        return Response({"supplier_currency":currency,"retail_currency":"NGN","checked_at":checked_at,
                         "results":[{"tld":tld,"costs":costs} for tld,_,costs in result],
                         "catalogue_remaining":total-len(result), "existing_skipped":len(existing),
                         "quote":signing.dumps(proof,salt=IMPORT_SALT,compress=True),"published":False},headers=HEADERS)
    else:
        common = base | {"connection_id", "samples", "policy_revision"}
        if (action == "preview" and set(data) not in (common | {"action"}, common | {"action", "preserve_prices"})) or (action is None and set(data) != common | {"supplier_currency", "ngn_per_supplier_unit"}) or action not in (None,"preview"):
            raise ValidationError("Use the bulk import fields.")
        row, domains = _import_input(data)
        preserve_prices = data.get("preserve_prices", False)
        if type(preserve_prices) is not bool or (preserve_prices and (len(domains) != 1 or not next(iter(domains.values()))["expected_revision"])):
            raise ValidationError("Preserve prices is available for an existing price card only.")
        rule = read_rule("domains")
        if type(data["policy_revision"]) is not int or rule["revision"] != data["policy_revision"]:
            return Response({"detail": "Pricing policy changed. Refresh."}, status=409, headers=HEADERS)
        if not ready():
            raise VaultUnavailable()
        check_mutation(request.user, data["confirm_password"], data["totp_code"])
        snapshot = identity(row)
        currency, prepared = _supplier_costs(row, domains)
        checked_at = timezone.now().isoformat()
        if action == "preview":
            result = [[tld,item,{k:str(v) for k,v in costs.items()}] for tld,item,costs in prepared]
            if len(prepared) == 1 and row.adapter_key in LIVE_AVAILABILITY_ADAPTERS and row.adapter_key not in INVENTORY_ONLY_ADAPTERS:
                tld, _, costs = prepared[0]
                publication_quote = signing.dumps({
                    "actor_id": str(request.user.pk), "connection_id": str(row.pk),
                    "credential_version": row.current_version, "tld": tld, "currency": currency, "connection_updated_at": row.updated_at.isoformat(),
                    **{op+"_cost": str(value) for op,value in costs.items() if op!="transfer" or row.adapter_key=="resellerclub"},
                }, salt=TLD_SUPPLIER_QUOTE_SALT)
            proof = {"preserve_prices":preserve_prices, "publication_quote":publication_quote, "actor":str(request.user.pk),"connection_id":str(row.pk),"identity":snapshot,"rule":rule,
                     "currency":currency,"checked_at":checked_at,"prices":result}
            return Response({"supplier_currency":currency,"retail_currency":"NGN","checked_at":checked_at,
                             "results":[{"tld":tld,"costs":costs} for tld,_,costs in result],
                             "quote":signing.dumps(proof,salt=IMPORT_SALT),"published":False},headers=HEADERS)
        if data["supplier_currency"] != currency:
            raise ValidationError("Supplier pricing currency did not match. No drafts were changed.")
        fx = Decimal(1) if currency == "NGN" else _publication_number(data["ngn_per_supplier_unit"], "exchange rate")
    try:
        with transaction.atomic():
            current = IntegrationConnection.objects.select_for_update().get(pk=row.pk)
            if identity(current) != snapshot or read_rule("domains", lock=True) != rule:
                return Response({"detail": "Registrar credentials or markup changed. Refresh."}, status=409, headers=HEADERS)
            pricing_token(current)
            locked = {r.tld: r for r in TLDPricing.objects.select_for_update().filter(tld__in=domains).order_by("tld")}
            for tld, item, _ in prepared:
                if (preserve_prices and tld not in locked) or (new_only and tld in locked) or (rate_card_draft(locked[tld])["revision"] if tld in locked else 0) != item["expected_revision"]:
                    return Response({"detail": "An extension changed. Refresh before importing."}, status=409, headers=HEADERS)
            results = []
            new_cards = []
            for tld, item, costs in prepared:
                card = locked.get(tld) or TLDPricing(tld=tld, status="inactive")
                metadata = dict(card.metadata or {})
                previous = metadata.get("period_pricing_v1") or {}
                individual = previous.get("markup_rule")
                effective_rule = {**rule, **individual} if isinstance(individual, dict) else rule
                prices = {key: retail_price(value * fx, effective_rule) for key, value in costs.items()}
                transfer = prices.get("transfer", Decimal("0.00"))
                if card.status != "active" and not preserve_prices:
                    card.register_price, card.renewal_price, card.transfer_price = prices["registration"], prices["renewal"], transfer
                revision = item["expected_revision"] + 1
                evidence = {"supplier_currency": currency, "ngn_per_unit": str(fx), "costs": {k: str(v) for k,v in costs.items()},
                            "policy": effective_rule, "connection_id": str(row.pk), "credential_version": row.current_version,
                            "sample": item["domain"], "checked_at": checked_at}
                prior_evidence = metadata.get("supplier_import_v1") or {}
                same_supplier = prior_evidence.get("connection_id") == str(row.pk) and prior_evidence.get("credential_version") == row.current_version
                metadata["period_pricing_v1"] = {"revision": revision, "currency": "NGN", "description": previous.get("description", card.description) or "",
                    **{op: {"1": str(prices[op]), **{term: (
                        previous.get(op, {}).get(term) if same_supplier and previous.get(op, {}).get("1") == str(prices[op]) and previous.get(op, {}).get(term) is not None
                        else str(prices[op] + prices["renewal"] * (int(term)-1)) if current.adapter_key not in MODERN_ADAPTERS and action == "commit" and prices[op] + prices["renewal"] * (int(term)-1) <= Decimal("99999999.99")
                        else None) for term in ("2", "3", "5", "10")}} for op in ("registration", "renewal")},
                    "transfer_price": str(transfer), "markup_rule": individual}
                if preserve_prices:
                    metadata["period_pricing_v1"] = {**previous, "revision": revision}
                metadata["supplier_import_v1"] = evidence
                card.metadata = metadata
                if new_only:
                    new_cards.append(card)
                    continue
                card.save()
                AuditLog.objects.create(actor=request.user, action="settings_updated", entity_type="TLDPricing",
                    entity_id=str(card.pk), entity_name=tld, details={"import_revision": revision, "supplier_evidence": evidence, "published": False})
                results.append({**rate_card_draft(card), "supplier_import": evidence})
            if new_cards:
                TLDPricing.objects.bulk_create(new_cards, batch_size=100)
                AuditLog.objects.bulk_create([AuditLog(actor=request.user, actor_email=request.user.email, actor_role=request.user.role,
                    action="settings_updated", entity_type="TLDPricing", entity_id=str(card.pk), entity_name=card.tld,
                    details={"import_revision":1, "supplier_evidence":card.metadata["supplier_import_v1"], "published":False})
                    for card in new_cards],batch_size=100)
                results.extend(rate_card_draft(card) for card in new_cards)
    except (IntegrityError, IntegrationConnection.DoesNotExist, IntegrationCredentialVersion.DoesNotExist):
        return Response({"detail": "A price or connection changed. Refresh."}, status=409, headers=HEADERS)
    return Response({"results": results, "published": False, "publication_quote":publication_quote}, headers=HEADERS)

