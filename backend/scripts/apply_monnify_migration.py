"""One-off, deployment-scoped Django migration for the Monnify choice.

Run only after the release's PostgreSQL CI passes. No HTTP endpoint, no
automatic migration on application start, no credentials or DSN in output.
"""
import argparse
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

TARGET = ("payments", "0003_monnify_gateway")


def direct_url(raw, host, database):
    parsed = urlsplit(raw)
    if (parsed.scheme not in ("postgres", "postgresql") or not host.endswith(".neon.tech")
            or parsed.path != "/"+database or parsed.port not in (None, 5432)
            or not parsed.hostname or not parsed.username):
        raise ValueError("Database identity mismatch")
    pooled = host.replace(".", "-pooler.", 1)
    if parsed.hostname not in (host, pooled):
        raise ValueError("Database identity mismatch")
    return urlunsplit(parsed._replace(netloc=parsed.netloc.replace(pooled, host)))


def apply(host, database):
    if os.environ.get("VERCEL") == "1" and os.environ.get("VERCEL_ENV") != "production":
        raise RuntimeError("Production deployment required")
    os.environ["DATABASE_URL"] = direct_url(os.environ["DATABASE_URL"], host, database)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "octalve_backend.settings")
    import django
    django.setup()
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor
    from django.db.migrations.operations.fields import AlterField
    if connection.vendor != "postgresql" or connection.settings_dict["HOST"] != host or connection.settings_dict["NAME"] != database:
        raise RuntimeError("Database identity mismatch")
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), pg_try_advisory_lock(812635913720154)")
        if cursor.fetchone() != (database, True):
            raise RuntimeError("Database identity or migration lock mismatch")
    try:
        executor = MigrationExecutor(connection)
        executor.loader.check_consistent_history(connection)
        applied = executor.loader.applied_migrations
        if TARGET in applied:
            print("Monnify migration already applied.")
            return
        plan = executor.migration_plan([TARGET])
        if len(plan) != 1 or plan[0][1] or (plan[0][0].app_label, plan[0][0].name) != TARGET:
            raise RuntimeError("Unexpected migration plan")
        operations = plan[0][0].operations
        if len(operations) != 1 or not isinstance(operations[0], AlterField):
            raise RuntimeError("Unexpected migration operation")
        operation = operations[0]
        if operation.model_name != "paymentgateway" or operation.name != "code":
            raise RuntimeError("Unexpected migration field")
        old_state = executor.loader.project_state([("payments","0002_resource_identity")])
        old = old_state.apps.get_model("payments","PaymentGateway")._meta.get_field("code")
        _, old_type, old_args, old_kwargs = old.deconstruct()
        _, new_type, new_args, new_kwargs = operation.field.deconstruct()
        old_kwargs.pop("choices", None)
        new_kwargs.pop("choices", None)
        if (old_type, old_args, old_kwargs) != (new_type, new_args, new_kwargs):
            raise RuntimeError("Migration is not choice-only")
        executor.migrate([TARGET], plan=plan)
        if TARGET not in MigrationExecutor(connection).loader.applied_migrations:
            raise RuntimeError("Migration record missing")
        print("Monnify migration applied and verified by Django.")
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(812635913720154)")
        connection.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--expected-host", required=True)
    parser.add_argument("--expected-database", required=True)
    parser.add_argument("--apply", action="store_true", required=True)
    args = parser.parse_args()
    try:
        apply(args.expected_host, args.expected_database)
    except Exception:
        # Never emit connection strings, credentials or database exception details.
        raise SystemExit("Monnify migration refused or failed. Inspect target and migration plan securely.") from None
