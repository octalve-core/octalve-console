"""Bind a reviewed compute SKU and individual resources to the encrypted connection."""
from decimal import Decimal, ROUND_CEILING
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from audit.models import AuditLog
from catalog.permissions import InternalSupplierAuthority
from services.renewals import MONTHS, seal, unseal
from .compute_api import Compute, ROOT, require, money
from .connection_audit import verify_chain
from .connection_models import IntegrationConnection, IntegrationCredentialVersion
from .connection_stepup import assert_admin, check_mutation
from .connection_views import VaultMutationThrottle
from .connection_vault import VaultUnavailable, unseal_version
from .hosting_runtime import qualified_vault
from .models import Provider, ProviderPackage

INVENTORY = "compute_inventory_v1"
ERRORS = (ValueError, KeyError, TypeError, ArithmeticError, VaultUnavailable,
          IntegrationConnection.DoesNotExist, IntegrationCredentialVersion.DoesNotExist,
          ProviderPackage.DoesNotExist, Provider.DoesNotExist)


def enabled():
    if not qualified_vault() or not all(getattr(settings, key, False) for key in (
            "CLOUD_PROVISIONING_WORKER_ENABLED", "CLOUD_CREATE_ATTEMPT_RESERVATION_ENABLED",
            "CLOUD_SETTLEMENT_COMMIT_ENABLED")):
        return False
    if getattr(settings, "CLOUD_COMMERCIAL_SCHEDULER_ENABLED", False):
        return True
    # A separate API can use the Linux worker without taking over its schedule.
    # Only the worker can supply fresh, successful payment and compute heartbeats.
    from services.commercial_scheduler import status
    rows = {r["lane"]: r["metrics"] for r in status(include_remote=True) if r["healthy"]}
    return (rows.get("payments", {}).get("enabled") is True
            and rows.get("provisioning", {}).get("compute_enabled") is True)


def connection(pk, lock=False):
    query = IntegrationConnection.objects.select_for_update() if lock else IntegrationConnection.objects
    return query.get(pk=pk, adapter_key__in=list(ROOT), state="draft", environment="live")


@sensitive_variables()
def client(row):
    require(qualified_vault())
    verify_chain(row)
    version = IntegrationCredentialVersion.objects.select_related("connection").get(
        connection=row, version=row.current_version, revoked_at__isnull=True)
    token = unseal_version(version)["api_key" if row.adapter_key == "vultr" else "api_token"]
    return Compute(row.adapter_key, token)


def pricing(spec, fx):
    rate = money(fx)
    require(rate.as_tuple().exponent >= -6 and (spec["currency"] != "NGN" or rate == 1))
    monthly = money(spec["monthly"]) * rate
    return {"currency": "NGN", "cycles": {cycle: str((monthly * n).quantize(Decimal(".01"), rounding=ROUND_CEILING))
                                         for cycle, n in MONTHS.items()}}


def approved(package, *, require_worker=True):
    provider = package.provider
    policy = unseal(package.raw_data[INVENTORY], INVENTORY)
    row = connection(policy["connection"])
    require((enabled() if require_worker else qualified_vault()) and provider.status == "active"
            and provider.health_status == "healthy" and not provider.test_mode and package.is_active
            and provider.adapter_type == "CustomProviderAdapter" and provider.base_url == ROOT[row.adapter_key]
            and provider.config.get("compute_connection_id") == str(row.pk)
            and provider.config.get("fulfillment_model") == "partner_reseller"
            and policy["version"] == row.current_version and policy["vendor"] == row.adapter_key
            and policy["provider"] == provider.pk and policy["inventory"] == package.pk
            and policy["package"] == package.provider_package_id and policy["spec"]["specs"] == package.specs
            and pricing(policy["spec"], policy["fx"]) == package.pricing)
    return policy, row


def validate_offer(package, offer):
    try:
        approved(package, require_worker=False)
        expected = {"vcpu": str(package.specs["vcpu"]), "memory": str(package.specs["ram_mb"]) + " MB",
                    "disk": str(package.specs["disk_gb"]) + " GB", "image": "Ubuntu 24.04"}
        # Use supplier values, never turn arbitrary panel claims into server features.
        require(all(expected.get(x["label"].strip().lower()) == x["value"] for x in offer["features"]))
    except ERRORS:
        raise ValidationError("Refresh the verified VPS package. Features must match vCPU, Memory (MB), Disk (GB) and Image.") from None


@transaction.atomic
def save_package(row, spec, fx, actor):
    current = connection(row.pk, lock=True)
    require(current.current_version == row.current_version and current.adapter_key == row.adapter_key)
    verify_chain(current)
    provider = Provider.objects.select_for_update().filter(config__compute_connection_id=str(row.pk)).first()
    if provider is None:
        provider = Provider.objects.create(name=f"{row.adapter_key} · {str(row.pk)[:8]}",
            base_url=ROOT[row.adapter_key], adapter_type="CustomProviderAdapter", status="active",
            test_mode=False, health_status="healthy", last_health_check=timezone.now(),
            config={"compute_connection_id": str(row.pk), "fulfillment_model": "partner_reseller"})
    require(provider.status == "active" and not provider.test_mode)
    code = f'{row.adapter_key}:{spec["region"]}:{spec["sku"]}:ubuntu2404'
    package, created = ProviderPackage.objects.select_for_update().get_or_create(
        provider=provider, provider_package_id=code, defaults={"name": code})
    require(created or package.is_active)
    policy = {"connection": str(row.pk), "version": row.current_version, "vendor": row.adapter_key,
              "provider": provider.pk, "inventory": package.pk, "package": code, "spec": spec, "fx": str(fx)}
    package.specs = spec["specs"]
    package.pricing = pricing(spec, fx)
    package.raw_data = {"origin": "adapter_verified", "available": True, INVENTORY: seal(policy, INVENTORY)}
    package.save()
    approved(package, require_worker=False)
    AuditLog.objects.create(actor=actor, action="compute_inventory_approved", entity_type="ProviderPackage",
                            entity_id=str(package.pk), entity_name=code, details=policy)
    return {**spec, "package": code, "id": package.pk, "costs": package.pricing["cycles"]}


@api_view(["POST"])
@permission_classes([InternalSupplierAuthority])
@throttle_classes([VaultMutationThrottle])
@sensitive_variables()
def configure(request, connection_id):
    assert_admin(request.user)
    if not (qualified_vault() and getattr(settings, "CLOUD_PROVIDER_CONNECTION_WRITES_ENABLED", False)):
        raise VaultUnavailable()
    data = request.data
    if not isinstance(data, dict) or set(data) - {"confirm_password", "totp_code"} not in (
            {"sku", "region"}, {"sku", "region", "fx", "currency"}, {"service"}):
        raise ValidationError("Choose a VPS package or existing server.")
    check_mutation(request.user, data.get("confirm_password", ""), data.get("totp_code", ""))
    try:
        row = connection(connection_id)
        api = client(row)
        if "service" in data:
            from provisioning.compute import reauthorize
            return Response(reauthorize(row, api, data["service"], request.user))
        spec = api.quote(data["sku"], data["region"])
        if "fx" not in data:
            return Response(spec)
        require(spec["currency"] == data["currency"])
        return Response(save_package(row, spec, data["fx"], request.user))
    except ERRORS:
        raise ValidationError("Check the live credential, plan, region, currency or existing server binding.") from None
