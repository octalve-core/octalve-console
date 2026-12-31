"""Informational supplier balances; never a payment or purchase authority."""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.debug import sensitive_variables

from settings_registry.models import Setting, SettingGroup
from .connection_models import IntegrationConnection, IntegrationCredentialVersion
from .connection_audit import verify_chain
from .connection_status import verification_receipts
from .connection_vault import VaultUnavailable, unseal_version

PREFIX = "registrar_balance_v1_"
FRESHNESS = timedelta(hours=2)
CADENCE = timedelta(minutes=30)


def _stored(row):
    record = Setting.objects.filter(group__key="providers", key=PREFIX+str(row.pk)).first()
    try:
        value = record.get_value() if record else None
    except (ValueError, TypeError):
        return {}
    if isinstance(value, dict) and value.get("credential_version") == row.current_version:
        return value
    return {}


def snapshot(row):
    if row.state != "draft" or row.adapter_key not in ("spaceship", "dynadot", "nira", "opensrs", "namecheap"):
        return None
    if row.adapter_key in ("spaceship", "nira"):
        return {"state": "unsupported"}
    value = _stored(row)
    if not value:
        return {"state": "not_checked"}
    try:
        checked = parse_datetime(value["checked_at"])
        if not checked or timezone.is_naive(checked):
            raise ValueError()
    except (KeyError, TypeError, ValueError):
        return {"state": "not_checked"}
    state = value.get("state")
    if state != "available":
        return {"state": "unavailable", "checked_at": checked.isoformat()}
    return {"state": "stale" if checked < timezone.now()-FRESHNESS else "available",
            "checked_at": checked.isoformat(), "balances": value.get("balances", {})}


def record_locked(row, balances):
    """Caller holds current connection lock; do not record credentials."""
    group, _ = SettingGroup.objects.get_or_create(key="providers", defaults={"name": "Providers"})
    record, _ = Setting.objects.get_or_create(group=group, key=PREFIX+str(row.pk),
        defaults={"name": "Private registrar balance", "data_type": "json",
                  "is_public": False, "is_deprecated": True})
    record.set_value({"credential_version": row.current_version,
        "checked_at": timezone.now().isoformat(),
        "state": "available" if balances is not None else "unavailable",
        "balances": balances or {}})


@sensitive_variables("version", "balances")
def run_due(limit=2):
    from django.conf import settings
    from .hosting_runtime import qualified_vault
    from .connection_verification import ProviderReadbackFailed
    from .modern_registrar_inventory import dynadot_balances
    if not (qualified_vault() and settings.CLOUD_PROVIDER_CONNECTION_WRITES_ENABLED):
        return {"registrar_balance_checked": 0, "registrar_balance_unavailable": 0}
    candidates = list(IntegrationConnection.objects.filter(adapter_key__in=("dynadot", "opensrs", "namecheap"),
        environment="live", state="draft").order_by("pk")[:50])
    receipts = verification_receipts(candidates)
    due = []
    now = timezone.now()
    for row in candidates:
        if str(row.pk) not in receipts:
            continue
        value = _stored(row)
        try:
            checked = parse_datetime(value.get("checked_at", ""))
        except (TypeError, ValueError):
            checked = None
        if not checked or timezone.is_naive(checked):
            checked = row.created_at-CADENCE
        if checked <= now-CADENCE:
            due.append((checked, row))
    counts = {"registrar_balance_checked": 0, "registrar_balance_unavailable": 0}
    for _, row in sorted(due, key=lambda pair: pair[0])[:max(0, min(limit, 2))]:
        try:
            verify_chain(row)
            version = IntegrationCredentialVersion.objects.select_related("connection").get(
                connection=row, version=row.current_version, revoked_at__isnull=True)
            keys = unseal_version(version)
            if row.adapter_key == "opensrs":
                from .opensrs_execution import OpenSRS
                balances = {"USD": str(OpenSRS(row.public_settings, keys).balance("USD"))}
            elif row.adapter_key == "namecheap":
                from .namecheap_live import Namecheap
                balances = {"USD": str(Namecheap(row.public_settings, keys["api_key"]).balance("USD"))}
            else:
                balances = dynadot_balances(keys)
        except (VaultUnavailable, ProviderReadbackFailed, KeyError, ValueError, TypeError, ArithmeticError, IntegrationCredentialVersion.DoesNotExist):
            balances = None
        with transaction.atomic():
            current = IntegrationConnection.objects.select_for_update().filter(pk=row.pk,
                state="draft", current_version=row.current_version, updated_at=row.updated_at,
                audit_head=row.audit_head).first()
            if current is None:
                continue
            record_locked(current, balances)
        counts["registrar_balance_checked"] += 1
        counts["registrar_balance_unavailable"] += int(balances is None)
    return counts
