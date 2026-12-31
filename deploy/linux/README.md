# Independent Linux deployment profile

Templates, not an installed server. Use a supported Linux distribution, Python 3.12+, the repository's pinned Node/pnpm versions and PostgreSQL. Create a non-login octalve service account; install the reviewed checkout at /srv/octalve, virtualenv at /srv/octalve/.venv, install locked dependencies, build frontend with the intended production environment. Run the existing migration and deployment checks before starting services. Store environment files in /etc/octalve, root-owned mode 0600. Preserve existing application secrets, encryption keys, environment gates and MFA policies; never copy credentials into source. Configure HTTPS reverse proxy for the existing API and Console domains, validate host, CORS, CSRF and cookie settings and backups. No new supplier-specific keys are introduced.

The worker uses the existing CLOUD_COMMERCIAL_SCHEDULER_ENABLED setting. OCTALVE_WORKER_LISTEN_DSN is optional. When provided it must be a direct (not transaction-pooled) PostgreSQL connection to the same application database, over TLS where remote. If omitted, bounded periodic recovery polling runs without the listener. The systemd unit runs a read-only database and configuration preflight before startup; this never contacts suppliers or gateways. The application writes durable business records before best-effort lane-only PostgreSQL NOTIFY; notification loss is recovered by periodic scans. The listener never interprets customer or supplier inputs. Maximum two children; subprocess timeout 240s; six-minute lease for Linux children; HTTP lease 35 minutes to exceed the documented Vercel maximum of 30 minutes. Do not enable external HTTP scheduling concurrently with the Linux scheduler. Keep platform runtime duration under its lease, and verify it before activation. Existing provider, payment and destructive operation policies still apply.

Recovery intervals: payments/staging/provisioning/mail 5 min; renewals/cancellation hourly; lifecycle 30 min. Verified payment staging already runs after commit; new staged work wakes provisioning, new transactional outbox rows wake mail, applied renewals wake lifecycle. Linux workers restart on disconnect, and initial scans recover missed work. Backpressure limits remain; tune only after measured queue age and capacity. Vercel commercial profile retains polling because it has no persistent listener; daily temporary Vercel profile is unchanged.

Install units only after adapting paths, confirming binary locations and environment configuration. Use systemd-analyze verify on target, then daemon-reload and start the API, Console and worker. Inspect journal and Admin Cron jobs, measure queue age and exercise synthetic and then controlled real-provider acceptance. Verify backup/restore and reverse-proxy health before changing DNS. For migration, stop old scheduler, wait for in-flight workers/leases, preserve DB and vault, start new scheduler, verify heartbeat and reconcile uncertain operations before DNS cutover.

Each Linux child drains productive batches for at most eight iterations and checks a 90-second soft budget between batches; the supervisor still enforces the 240-second hard child timeout. Held lane executions retry after sixty seconds. A newly created domain challenge also wakes provisioning; DNS propagation may still require recovery polling.

Usage synchronization is a separate 30-minute recovery lane; it retains the existing per-account 24-hour refresh period and scoped supplier readback. The Linux runner drains bounded batches. The legacy daily usage endpoint defers when the commercial scheduler is active. Capacity testing is still required; a healthy heartbeat must not be interpreted as real supplier acceptance.

## Portable worker

Run one scheduler against the same production database as the API. The container profile needs no Vercel account or public port. Use a clean checkout of the deployed API commit. Keep the root-owned production environment file outside the build directory at `/etc/octalve/backend.env`. Use the same database, application keys, vault, currency and execution policies as the API. Enable `CLOUD_COMMERCIAL_SCHEDULER_ENABLED` for the worker. Supply any required client certificate files as read-only mounts accessible to uid 10001. Run these commands from the repository root.

```sh
export OCTALVE_RELEASE="$(git rev-parse HEAD)"
docker compose -f deploy/linux/compose.worker.yml build --pull
docker compose -f deploy/linux/compose.worker.yml run --rm commercial-worker --preflight
```

Preflight checks only configuration and database identity. Before starting, stop any other scheduler and inspect pending paid orders. Starting the worker may execute previously approved live work.

```sh
docker compose -f deploy/linux/compose.worker.yml up -d --no-build
docker compose -f deploy/linux/compose.worker.yml exec commercial-worker python scripts/commercial_worker.py --health
```

Health reads the eight durable lane heartbeats. A disabled, missing, failed or stale lane returns a nonzero exit. Monitor container health externally and investigate each named lane. A restart policy restarts exited processes only. For systemd the same check is available under the service account with its environment loaded. To roll back, stop the current worker, drain leases and select the previous image revision. Keep the database and all dispatch records intact. Reconcile uncertain orders from supplier evidence before considering manual action.

### Running the API separately

On the worker set `CLOUD_COMMERCIAL_SCHEDULER_ENABLED=true`. On a separate web API keep this switch off during rollout to preserve existing scheduled endpoints. Use the same database, vault keys, payment and provisioning configuration on both. The API requires `CLOUD_PROVISIONING_WORKER_ENABLED`, `CLOUD_CREATE_ATTEMPT_RESERVATION_ENABLED` and `CLOUD_SETTLEMENT_COMMIT_ENABLED` for compute. It checks the latest successful payment and compute runs before allowing VPS checkout. Stale or missing evidence stops new sales. Confirm all eight lanes with `--health` before retiring old scheduled endpoints. Run only one production worker schedule. A powered-off VPS may still incur supplier charges.
