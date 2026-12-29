"""Approved event-specific communication design; no sample monetary figures in actual messages."""
from importlib import import_module

PRESETS = {'welcome': ('Welcome to Octalve Cloud, {{customer.first_name}}',
             'Welcome to Octalve Cloud',
             'Hi {{customer.first_name}},\n'
             '\n'
             'Thank you for joining Octalve Cloud. Your account is ready, and we’re excited to help you '
             'build, manage and grow online.\n'
             '\n'
             'Your Client Console is your home for domains, hosting, invoices and support. Start exploring '
             'whenever you’re ready.',
             'Open Client Console',
             [('Your next step', 'Explore your console and choose a service')],
             'blue',
             'Your account is ready. Let’s get your business online.'),
 'verify_email': ('Verify your Octalve Cloud email',
                  'Verify your email address',
                  'Hi {{customer.first_name}},\n'
                  '\n'
                  'Please confirm your email address to secure your Octalve Cloud account. Use the button '
                  'below to complete verification.\n'
                  '\n'
                  'If you did not create this account, you can ignore this email.',
                  'Verify email address',
                  [('Security',
                    'This link expires and can only be used as permitted by the account system.')],
                  'blue',
                  ''),
 'password_reset': ('Reset your Octalve Cloud password',
                    'Reset your password',
                    'Hi {{customer.first_name}},\n'
                    '\n'
                    'We received a request to reset your account password. If this was you, continue using '
                    'the secure link below. If not, you can ignore this email.',
                    'Reset password',
                    [('Security', 'Never share your password or reset link.')],
                    'blue',
                    ''),
 'security_alert': ('Review recent account activity',
                    'Important security notice',
                    'Hi {{customer.first_name}},\n'
                    '\n'
                    'A security-related change was recorded on your account. Review your account activity '
                    'and contact us immediately if you do not recognize it.',
                    'Review account security',
                    [],
                    'orange',
                    ''),
 'order_received': ('We received your order {{order.number}}',
                    'Your order has been received',
                    'Hi {{customer.first_name}},\n'
                    '\n'
                    'Thank you for choosing Octalve Cloud. We’ve received your order. You can follow its '
                    'progress in your Client Console.\n'
                    '\n'
                    'Service activation will follow confirmed payment and successful provisioning.',
                    'View order',
                    [('Order', '{{order.number}}')],
                    'blue',
                    'Your order is in. Follow payment and service activation in your console.'),
 'invoice_issued': ('Invoice {{invoice.number}} is ready',
                    'Your invoice is ready',
                    'Hi {{customer.first_name}},\n'
                    '\n'
                    'Your new invoice is available in your Client Console. Review the amount and due date '
                    'below, then pay through your secure account when ready.',
                    'View & pay invoice',
                    [('Invoice', '{{invoice.number}}'),
                     ('Due date', '{{invoice.due_date}}'),
                     ('Amount due', '{{invoice.amount_due}}')],
                    'blue',
                    ''),
 'payment_confirmed': ('Payment confirmed for {{invoice.number}}',
                       'Payment received',
                       'Hi {{customer.first_name}},\n'
                       '\n'
                       'Thank you. Your payment has been verified and applied to your invoice. We will '
                       'notify you when each purchased service is ready.\n'
                       '\n'
                       'You can access your payment details and receipt in your Client Console.',
                       'View payment details',
                       [('Invoice', '{{invoice.number}}'),
                        ('Invoice total', '{{invoice.total}}'),
                        ('Status', 'Paid')],
                       'green',
                       'We’ve confirmed your payment. Service delivery is being processed.'),
 'payment_failed': ('Your payment could not be completed',
                    'Payment unsuccessful',
                    'Hi {{customer.first_name}},\n'
                    '\n'
                    'Your recent payment attempt was not confirmed. Your invoice remains open if payment is '
                    'still due. Please visit your Client Console for current payment status and available '
                    'options.',
                    'Review invoice',
                    [('Invoice', '{{invoice.number}}'), ('Status', 'Payment not confirmed')],
                    'orange',
                    ''),
 'refund': ('Refund confirmed for your payment',
            'Your refund has been confirmed',
            'Hi {{customer.first_name}},\n'
            '\n'
            'Your refund has been confirmed. The time it takes to reach your original payment method may '
            'depend on your payment provider.',
            'View transaction',
            [('Refund amount', '{{refund.amount}}'), ('Reference', '{{refund.reference}}')],
            'green',
            ''),
 'invoice_due': ('Reminder: invoice {{invoice.number}} is due soon',
                 'An invoice is due soon',
                 'Hi {{customer.first_name}},\n'
                 '\n'
                 'This is a friendly reminder that your invoice is approaching its due date. Review your '
                 'invoice and complete payment in your Client Console.',
                 'View & pay invoice',
                 [('Invoice', '{{invoice.number}}'),
                  ('Due date', '{{invoice.due_date}}'),
                  ('Amount due', '{{invoice.amount_due}}')],
                 'orange',
                 ''),
 'invoice_overdue': ('Invoice {{invoice.number}} is overdue',
                     'Your invoice is overdue',
                     'Hi {{customer.first_name}},\n'
                     '\n'
                     'Your invoice is past its due date. Please review the outstanding balance and payment '
                     'options in your Client Console. If you have already paid, check the latest status '
                     'before attempting another payment.',
                     'Review invoice',
                     [('Invoice', '{{invoice.number}}'), ('Amount due', '{{invoice.amount_due}}')],
                     'orange',
                     ''),
 'domain_active': ('Your domain {{domain.name}} is active',
                   'Your domain is ready',
                   'Hi {{customer.first_name}},\n'
                   '\n'
                   'Your domain registration has been confirmed. Manage its nameservers, renewal preferences '
                   'and available DNS controls in your Client Console.',
                   'Manage domain',
                   [('Domain', '{{domain.name}}'),
                    ('Status', 'Active'),
                    ('Renewal date', '{{domain.renewal_date}}')],
                   'green',
                   ''),
 'domain_transfer_pending': ('Transfer underway: {{domain.name}}',
                             'Domain transfer in progress',
                             'Hi {{customer.first_name}},\n'
                             '\n'
                             'Your transfer request is in progress. Some registrars may require '
                             'authorization or other steps before completion. Check the transfer status in '
                             'your Client Console.',
                             'Track transfer',
                             [('Domain', '{{domain.name}}'), ('Status', 'Transfer pending')],
                             'blue',
                             ''),
 'domain_transfer_complete': ('Transfer complete: {{domain.name}}',
                              'Your domain transfer is complete',
                              'Hi {{customer.first_name}},\n'
                              '\n'
                              'Your domain transfer has been confirmed. You can now manage the domain and '
                              'its available features in your Client Console.',
                              'Manage domain',
                              [('Domain', '{{domain.name}}'), ('Status', 'Active')],
                              'green',
                              ''),
 'domain_renewed': ('{{domain.name}} has been renewed',
                    'Your domain has been renewed',
                    'Hi {{customer.first_name}},\n'
                    '\n'
                    'Your domain renewal was successfully completed. Review the updated expiration date and '
                    'renewal settings in your account.',
                    'Manage domain',
                    [('Domain', '{{domain.name}}'), ('New renewal date', '{{domain.renewal_date}}')],
                    'green',
                    ''),
 'domain_expiry_month': ('{{domain.name}} is due to renew soon',
                         'Your domain renewal is approaching',
                         'Hi {{customer.first_name}},\n'
                         '\n'
                         'Your domain is approaching its expiration date. Renew it in time to avoid '
                         'disruption to your website and email.',
                         'Renew domain',
                         [('Domain', '{{domain.name}}'), ('Renewal date', '{{domain.renewal_date}}')],
                         'orange',
                         ''),
 'domain_expiry_week': ('Action required: renew {{domain.name}}',
                        'Your domain expires soon',
                        'Hi {{customer.first_name}},\n'
                        '\n'
                        'Your domain is approaching expiry. Please review the renewal availability and '
                        'complete any required payment as soon as possible.',
                        'Renew domain',
                        [('Domain', '{{domain.name}}'), ('Renewal date', '{{domain.renewal_date}}')],
                        'orange',
                        ''),
 'domain_expired': ('{{domain.name}} has expired',
                    'Your domain has expired',
                    'Hi {{customer.first_name}},\n'
                    '\n'
                    'Your domain has expired. Availability of renewal or recovery depends on the registry '
                    'and registrar. Visit your console for current options.',
                    'Review domain',
                    [('Domain', '{{domain.name}}'), ('Status', 'Expired')],
                    'orange',
                    ''),
 'hosting_ready': ('Your hosting is ready',
                   'Your hosting is ready',
                   'Hi {{customer.first_name}},\n'
                   '\n'
                   'Your hosting service is active. Sign in to your Client Console to access your hosting '
                   'controls, connection details and support. No passwords are included in this email.',
                   'Manage hosting',
                   [('Service', '{{service.label}}'),
                    ('Domain', '{{domain.name}}'),
                    ('Status', 'Active'),
                    ('Next renewal', '{{service.renewal_date}}')],
                   'green',
                   ''),
 'vps_ready': ('Your cloud server is ready',
               'Your cloud server is ready',
               'Hi {{customer.first_name}},\n'
               '\n'
               'Your VPS has been provisioned successfully. Access your server details and available '
               'management controls securely through your Client Console.',
               'Manage cloud server',
               [('Service', '{{service.label}}'), ('Status', 'Active')],
               'green',
               ''),
 'ssl_ready': ('Your SSL certificate is active',
               'Your SSL certificate is ready',
               'Hi {{customer.first_name}},\n'
               '\n'
               'Your certificate has been issued. Review its installation status and expiry details in your '
               'Client Console.',
               'View SSL certificate',
               [('Domain', '{{domain.name}}'), ('Status', 'Issued')],
               'green',
               ''),
 'email_ready': ('Your business email is ready',
                 'Your business email is ready',
                 'Hi {{customer.first_name}},\n'
                 '\n'
                 'Your business email service is active. Open your Client Console to configure mailboxes and '
                 'view setup instructions.',
                 'Manage email',
                 [('Service', '{{service.label}}'), ('Status', 'Active')],
                 'green',
                 ''),
 'service_delayed': ('An update on your service activation',
                     'We’re working on your service',
                     'Hi {{customer.first_name}},\n'
                     '\n'
                     'Your order is still being processed and service activation has not yet been confirmed. '
                     'We are resolving the issue and will share an update once its status changes.',
                     'Track order',
                     [('Order', '{{order.number}}'), ('Status', 'Activation pending')],
                     'orange',
                     ''),
 'service_renewal': ('Your {{service.label}} renewal is approaching',
                     'Your service renewal is approaching',
                     'Hi {{customer.first_name}},\n'
                     '\n'
                     'Your service is approaching its next billing date. Review the renewal invoice and '
                     'payment options to help keep your service running without interruption.',
                     'Review renewal',
                     [('Service', '{{service.label}}'), ('Renewal date', '{{service.renewal_date}}')],
                     'orange',
                     ''),
 'service_suspended': ('Your service has been suspended',
                       'Your service has been suspended',
                       'Hi {{customer.first_name}},\n'
                       '\n'
                       'Your service is currently suspended. Review the reason and any available restoration '
                       'steps in your Client Console.',
                       'Review service',
                       [('Service', '{{service.label}}'), ('Status', 'Suspended')],
                       'orange',
                       ''),
 'service_restored': ('Your service is active again',
                      'Your service has been restored',
                      'Hi {{customer.first_name}},\n'
                      '\n'
                      'Your service has been restored successfully. You can now access the available '
                      'management controls through your Client Console.',
                      'Manage service',
                      [('Service', '{{service.label}}'), ('Status', 'Active')],
                      'green',
                      ''),
 'support_ticket_created': ('We received your support request',
                            'We’re here to help',
                            'Hi {{customer.first_name}},\n'
                            '\n'
                            'Your support request has been received. You can follow updates and securely '
                            'reply to your ticket in the Client Console.',
                            'View support ticket',
                            [('Ticket', '{{ticket.number}}'), ('Status', 'Open')],
                            'blue',
                            ''),
 'support_ticket': ('New reply to ticket {{ticket.number}}',
                    'You have a new support reply',
                    'Hi {{customer.first_name}},\n'
                    '\n'
                    'Our support team has responded to your request. Sign in to view the reply and continue '
                    'the conversation securely.',
                    'View support reply',
                    [('Ticket', '{{ticket.number}}')],
                    'blue',
                    ''),
 'seasonal_greeting': ('Warm wishes from Octalve Cloud',
                       'Wishing you a successful season',
                       'Hi {{customer.first_name}},\n'
                       '\n'
                       'Thank you for being a part of Octalve Cloud. We wish you and your business continued '
                       'growth and success.',
                       'Explore Octalve Cloud',
                       [],
                       'blue',
                       ''),
 'promotion': ('Explore new opportunities with Octalve Cloud',
               'Build more with Octalve Cloud',
               'Hi {{customer.first_name}},\n'
               '\n'
               'Discover our latest available services and offers. Explore the current catalogue to find the '
               'right solution for your business.',
               'Explore offers',
               [],
               'blue',
               '')}


def approved_default(template):
    """Recognize only exact shipped copy; never replace operator edits."""
    if not template.is_system or template.key not in PRESETS:
        return None
    from .mail_defaults import DEFAULTS
    originals = {key: (subject, body) for key, _, _, subject, body in
                 import_module("settings_registry.migrations.0004_seed_mail_templates").TEMPLATES}
    originals.update({key: (value[2], "Hello {{customer.first_name}},\n\n" + value[3])
                      for key, value in DEFAULTS.items()})
    if originals.get(template.key) != (template.subject, template.body_text):
        return None
    metadata = template.metadata if isinstance(template.metadata, dict) else {}
    # If presentation was customized, retain all operator-selected fields.
    from .mail_catalog import EVENTS
    old=EVENTS[template.key]
    if metadata.get("presentation_v1") not in (None, {}, {"heading":old[0],"preheader":"","cta_label":old[1]}):
        return None
    return PRESETS[template.key]


def effective_copy(template):
    design = approved_default(template)
    return (design[0], design[2]) if design else (template.subject, template.body_text)
