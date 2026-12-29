"""Idempotent application-data defaults; never overwrites existing operator content."""
TEMPLATES = [
 ("verify_email","Verify email address","auth","Verify your Octalve Cloud email","Confirm your email address to secure your account."),
 ("password_reset","Password reset","auth","Reset your Octalve Cloud password","We received a request to reset your account password."),
 ("security_alert","Security alert","auth","Review recent account activity","Review recent security changes in your account."),
 ("payment_failed","Payment unsuccessful","billing","Your payment could not be completed","Your payment was not confirmed. Review the latest invoice status before trying again."),
 ("refund","Refund confirmed","billing","Your refund has been confirmed","Your refund was confirmed. Review the transaction in your account."),
 ("domain_active","Domain registered","domains","Your domain {{domain.name}} is active","Your domain registration has been confirmed. Manage your domain in the Client Console."),
 ("domain_transfer_pending","Domain transfer started","domains","Transfer underway: {{domain.name}}","Follow your domain transfer progress in the Client Console."),
 ("domain_transfer_complete","Domain transfer complete","domains","Transfer complete: {{domain.name}}","Your registrar has confirmed the transfer. Manage your domain in the Client Console."),
 ("domain_renewed","Domain renewal confirmed","domains","{{domain.name}} has been renewed","Your registrar has confirmed renewal. Your new expiry date is {{domain.renewal_date}}."),
 ("domain_expired","Domain expired","domains","{{domain.name}} has expired","Review current renewal or recovery options in your account."),
 ("vps_ready","VPS activation","provisioning","Your cloud server is ready","Access your active cloud server and management controls securely through your Client Console."),
 ("ssl_ready","SSL activation","provisioning","Your SSL certificate is ready","Review your certificate and expiry information in the Client Console."),
 ("email_ready","Business email activation","provisioning","Your business email is ready","Configure mailboxes and view setup instructions in your Client Console."),
 ("service_delayed","Provisioning delayed","provisioning","An update on your service activation","Your activation is still being processed. Review the latest order status in your account."),
 ("service_renewal","Service renewal reminder","provisioning","Your service renewal is approaching","Review renewal options in your Client Console."),
 ("service_suspended","Service suspended","provisioning","Your service has been suspended","Your service is suspended. Review the reason and restoration options in your account."),
 ("service_restored","Service restored","provisioning","Your service is active again","Your service has been restored. Review your available controls in the Client Console."),
 ("support_ticket_created","Support ticket opened","support","We received your support request","We received your support request {{ticket.number}}. Follow updates in the Client Console."),
]

HOSTING_TEMPLATES = [
 ("hosting_suspended","Hosting suspension","provisioning","Hosting suspended: {{service.label}}","Your hosting service was suspended after its unpaid renewal grace period. Sign in to your account to review your invoice."),
 ("hosting_restored","Hosting restoration","provisioning","Hosting restored: {{service.label}}","Your hosting supplier has confirmed restoration after renewal payment."),
 ("hosting_cancellation_notice","Hosting cancellation notice","provisioning","Scheduled cancellation of {{service.label}}","Your hosting cancellation is scheduled for {{service.renewal_date}}. Save your data and contact support if this is incorrect."),
 ("hosting_termination_notice","Hosting termination notice","provisioning","Permanent removal review for {{service.label}}","Your cancelled hosting is in retention. Permanent removal may occur only after the approved retention and backup review. Contact support promptly if you need your data."),
]
DEFAULTS={key:(name,category,subject,copy) for key,name,category,subject,copy in TEMPLATES+HOSTING_TEMPLATES}

def ensure_templates(keys=None):
    from .models import EmailTemplate
    created=[]
    for key,(name,category,subject,copy) in DEFAULTS.items():
        if keys is not None and key not in keys:continue
        obj,new=EmailTemplate.objects.get_or_create(key=key,defaults={"name":name,"category":category,
            "subject":subject,"body_text":"Hello {{customer.first_name}},\n\n"+copy,"body_html":"",
            "is_active":False,"is_system":True})
        if new:created.append(obj)
    return created
