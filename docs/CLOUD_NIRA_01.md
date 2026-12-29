# CLOUD-NIRA-01 — registry connectivity and domain website service

## Scope and authority

The existing Integration Centre owns supplier credential storage, MFA,
versioned audit, verification and rotation. NiRA is a distinct supplier
identity, not a new registrar/pricing database. The connection implements
EPP 1.0 session authentication over TLS (RFC 5730/5734). Its positive receipt
means the configured registry accepted login and correlated the transaction;
it is not accreditation, balance or a purchase entitlement. No prices,
supplier transactions or registrant policies are inferred from a greeting.

NiRA's registrar accreditation and published domain names policy:
- https://nira.org.ng/become-a-registrar/
- https://nira.org.ng/registrar/
- https://nira.org.ng/wp-content/uploads/2022/06/NIRA-Domain-Names-Policy.pdf
- https://nira.org.ng/a-guide-to-the-different-ng-domain-extensions-for-registrars-and-registrants/

Obtain the registry-approved endpoint(s), client TLS requirements and CA chain,
IP allowlist, object and extension profile, current tariff and balance/reconciliation
specification, term constraints, registrant data/eligibility requirements, and
transaction/poll/recovery rules from NiRA. Confirm the current policies; there
are restricted categories (including educational and government domains).
Do not publish these as ordinary unrestricted products. Do not infer wholesale
prices from retail sites or treat a successful EPP login as a funded balance.

The operator pins the official registry hostname separately for each environment:
`CLOUD_NIRA_EPP_LIVE_HOST` / `CLOUD_NIRA_EPP_TEST_HOST`. For a client certificate
approved by the registry, mount the certificate/key as protected files on the
runtime and set the corresponding `_CLIENT_CERT` and `_CLIENT_KEY` paths. Do not
store the client private key in Git, Vercel logs or a chat. Use a port-700-capable
runtime with the registry-approved static outbound IP. Do not tunnel around
registry IP restrictions. Use Integration Centre → Domains → NiRA Registry for
the registrar identifier/password, verify access, and rotate credentials through
the existing vault. Host changes require a new authenticated connection. The
TLS session only accepts the independently pinned public host and verifies its
certificate. It does not expose XML or credentials.

**Registry-specific commercial authorization is not implemented by this
release.** After the approved profile is available, extend the existing
central rate cards, paid fulfillment/reconciliation, renewal and transfer
workflow and version-bound provider policy. Registry poll acknowledgements,
contact creation and transaction uncertainty must be handled before enabling
sales. Do not create a second cart, invoice, DNS resource directory or registry
balance authority. No NiRA product is published automatically.

## Domain website service

Client Console → Domain → Overview offers parking/forwarding only when the
separate edge is configured and the domain belongs to an active verified
client. Settings are bound to the existing Domain identity and signed; configure
a fresh DNS TXT proof, the exact configured A/AAAA records and then verify.
Both fixed public recursive resolvers must agree. A fresh proof permits the
dedicated edge to serve the domain, not to alter its registration or DNS.
Changes require account password; the existing account authentication remains
in place. Proof is rechecked by the existing commercial usage lane, due every
12 hours, and expires after 48 hours if the worker cannot refresh it.
Disable, ownership change, inactivity, expiry, changed edge addresses, invalid
proof or an invalid signature prevents serving/issuance. Revalidation capacity
must be monitored; adjust the worker throughput to the actual number of domains.

Forwarding is a fixed HTTPS destination without path/query interpolation, no
server-side retrieval, and no redirects on the Console or API host. The
parking page contains no ads or user-controlled HTML. This handles the apex
record only; do not point www or other subdomains to the edge unless separately
supported. DNS verification is not proof a certificate has been issued. The
Caddy edge requests certificates during the first TLS connection and renews
managed certificates according to its ACME lifecycle, subject to continued
control, network reachability and CA limits.

## Linux deployment (not a resource purchase or installation)

Use a separate domain edge server with a public routable IP and TCP 80/443.
Install current supported Caddy and the existing checked-out Django application,
with the existing database/vault settings and protected environment files.
Set the same `CLOUD_DOMAIN_EDGE_ENABLED=1`, `CLOUD_DOMAIN_EDGE_IPV4` and optional
`CLOUD_DOMAIN_EDGE_IPV6` on API, worker and edge only after the addresses belong
to the actual edge. Configure `OCTALVE_ACME_EMAIL` for ACME, preserve certificate
storage with restricted permissions and backup, enable the domain-edge systemd
unit, and validate the provided Caddyfile using `caddy validate` before starting.
The WSGI edge origin must listen only on loopback port 9123; do not mount its
application on the API origin or expose it to the internet. Public Caddy
requests are rewritten to a fixed service path, and the TLS permission check is
a separate loopback endpoint. No arbitrary host receives a certificate.
Do not enable the flag on Vercel just to make the controls look live.

Use the existing worker scheduler on the actual Linux worker and inspect its
edge_checked/edge_unverified metrics. Monitor public port health, Caddy ACME
issuance/renewal errors, certificate expiry for onboarded domains, rate limits,
TLS storage permissions, backup/restore and DNS proof expiry. An issued
certificate may remain cached after revocation; the edge still refuses content
for a revoked domain. Confirm a controlled owned domain before advertising
the feature. No live certificate is requested by CI.

## Branded authoritative DNS and DNSSEC

Nameserver hostnames are dns1.octalve.cloud and dns2.octalve.cloud; these are not
authoritative services until actual independent nodes and parent delegation
exist. DNS requires publicly reachable UDP and TCP port 53 (not Vercel
functions), authoritative-only operation (no recursive resolver), independent
failure domains, monitored secondary synchronization, and backups. A
PowerDNS Authoritative primary/secondary deployment with TSIG-authenticated
AXFR, restricted management origin and DNSSEC is an appropriate portable
choice: https://doc.powerdns.com/authoritative/tsig.html and
https://doc.powerdns.com/authoritative/dnssec/index.html.
Do not open the administrative API to the internet. Do not publish glue or
delegate a domain until both nodes answer its SOA/NS/DNSSEC queries correctly;
DNSSEC DS insertion/rollover must be confirmed against actual registry
capabilities and validation before changes. No invented IPs/glue/DS records.
Preserve the existing Cloudflare-bound customer DNS authority and controls
until an actual branded authoritative DNS backend is connected and qualified;
do not create duplicate zone or ownership records. A TLS edge is not an
authoritative DNS server.

## Release evidence

No database schema migration, live payment, domain purchase, supplier balance
deduction, DNS modification, registry transaction or paid resource is part
of the source rollout. Existing published provider routes remain unchanged.
