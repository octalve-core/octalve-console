"""Approved event identities and CTA destinations; unused events never send."""
# The final field means that a trusted producer and dispatch authorization exist.
# Auth uses its existing immediate, security-token-specific transport.
EVENTS = {
 "welcome": ("Welcome to Octalve Cloud", "Open Client Console", "/client", True),
 "verify_email": ("Verify your email address", "Verify email address", "", True),
 "password_reset": ("Reset your password", "Reset password", "", True),
 "security_alert": ("Important security notice", "Review account security", "/client", True),
 "order_received": ("Your order has been received", "View orders", "/client/orders", True),
 "invoice_issued": ("Your invoice is ready", "View invoices", "/client/invoices", True),
 "payment_confirmed": ("Payment received", "View invoices", "/client/invoices", True),
 "payment_failed": ("Payment unsuccessful", "Review invoices", "/client/invoices", True),
 "refund": ("Your refund has been confirmed", "View transactions", "/client", True),
 "invoice_due": ("An invoice is due soon", "View invoices", "/client/invoices", True),
 "invoice_overdue": ("Your invoice is overdue", "Review invoices", "/client/invoices", True),
 "domain_active": ("Your domain is ready", "Manage domains", "/client/domains", True),
 "domain_transfer_pending": ("Domain transfer in progress", "Track transfer", "/client/domains", True),
 "domain_transfer_complete": ("Your domain transfer is complete", "Manage domains", "/client/domains", True),
 "domain_renewed": ("Your domain has been renewed", "Manage domains", "/client/domains", True),
 "domain_expiry_month": ("Your domain renewal is approaching", "Renew domain", "/client/domains", True),
 "domain_expiry_week": ("Your domain expires soon", "Renew domain", "/client/domains", True),
 "domain_expired": ("Your domain has expired", "Review domain", "/client/domains", True),
 "hosting_ready": ("Your hosting is ready", "Manage hosting", "/client/services", True),
 "vps_ready": ("Your cloud server is ready", "Manage services", "/client/services", False),
 "ssl_ready": ("Your SSL certificate is ready", "View services", "/client/services", False),
 "email_ready": ("Your business email is ready", "Manage services", "/client/services", False),
 "service_delayed": ("We’re working on your service", "Track order", "/client/orders", True),
 "service_renewal": ("Your service renewal is approaching", "Review invoices", "/client/invoices", True),
 "service_suspended": ("Your service has been suspended", "Manage services", "/client/services", True),
 "service_restored": ("Your service has been restored", "Manage services", "/client/services", True),
 "support_ticket_created": ("We’re here to help", "View support", "/client/support", True),
 "support_ticket": ("You have a new support reply", "View support", "/client/support", True),
 "seasonal_greeting": ("Wishing you continued success", "Open Client Console", "/client", False),
 "promotion": ("Build more with Octalve Cloud", "Explore services", "/client", False),
 "hosting_suspended": ("Your hosting has been suspended", "Review hosting", "/client/services", True),
 "hosting_restored": ("Your hosting has been restored", "Manage hosting", "/client/services", True),
 "hosting_cancellation_notice": ("Hosting cancellation update", "Manage services", "/client/services", True),
 "hosting_termination_notice": ("Hosting service ended", "Review services", "/client/services", True),
}
# Bind tokens to contexts that the real producer supplies. A custom template
# has no event producer and cannot be dispatched by the worker.
COMMON = {"customer.first_name", "customer.full_name", "company.name", "year"}
INVOICE = {"invoice.number", "invoice.due_date", "invoice.amount_due", "invoice.total", "invoice.currency"}
ORDER = {"order.number"}
DOMAIN = {"domain.name", "domain.renewal_date"}
SERVICE = {"service.label", "service.url", "service.renewal_date", "domain.name"}
TICKET = {"ticket.number"}
def allowed_fields(key):
    if key not in EVENTS:
        return None
    if key == "refund":
        return COMMON | {"refund.amount","refund.reference"}
    if key == "payment_confirmed":
        return COMMON | INVOICE | ORDER
    if key=="invoice_due":
        return COMMON | INVOICE
    if key in ("invoice_issued","invoice_overdue","payment_failed"):
        return COMMON | INVOICE
    if key in ("order_received","service_delayed"):
        return COMMON | ORDER
    if key=="domain_transfer_pending":
        return COMMON | {"domain.name"}
    if key.startswith("domain_"):
        return COMMON | DOMAIN
    if key=="hosting_ready":
        return COMMON | SERVICE
    if key in ("hosting_suspended","hosting_restored","service_suspended","service_restored"):
        return COMMON | {"service.label","invoice.number"}
    if key in ("hosting_cancellation_notice","hosting_termination_notice"):
        return COMMON | {"service.label","service.renewal_date"}
    if key=="service_renewal":
        return COMMON | INVOICE | {"service.label","service.renewal_date"}
    if key.startswith(("hosting_", "service_", "vps_", "ssl_", "email_ready")):
        return COMMON | SERVICE | {"invoice.number"}
    if key.startswith("support_"):
        return COMMON | TICKET
    return COMMON
