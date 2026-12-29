# CLOUD-COMMS-01 — communications studio and branded invoice

## Operator workflow
Use Operations → Communications (existing /admin/settings/notifications). On the first authenticated owner visit, the app initializes missing event defaults using an idempotent POST. Existing template content, active state and issued invoices are unchanged. No new schema or database migration is required. Editing saves a revision; preview uses only synthetic values and never sends a message. The Invoice Studio previews the exact server PDF renderer for the current or historical design.

The studio offers 30 core event templates and four existing hosting lifecycle templates. Connected events can be enabled individually or together through Enable connected templates; the latter is explicit, revisioned and sends no message by itself. Existing templates remain opt-in, and the delivery worker still requires the configured verified sender, runtime policy, current event evidence and deduplication. Account verification and password reset continue to use immediate SMTP and their one-time tokens; these are never retained in the outbox.

## Connected events
Welcome, order received, invoice issued, verified payment confirmation, due/overdue invoice, verified domain registration/transfer/renewal, expiry reminders, verified hosting activation, existing hosting suspension/restoration/cancellation/termination, support ticket opened/reply, and immediate verification/password reset.

Other catalogue entries are editable but have no automatically dispatched event; they are explicitly labelled as such. Marketing consent remains mandatory. No synthetic payment or supplier operation is performed.

## Deployment and operations
Retain prior production mail configuration and credentials. Review connected templates and enable the ones intended for automated sending. Verify the sender at the existing Integration Centre; activate the existing delivery worker on the supported commercial scheduler. Accepted transport responses are not evidence of actual delivery. Historical unpinned and template_01 invoices retain their original layout. New issued invoices pin template_02 with the equal four-colour stripe and new tagline, retaining the same financial and status authority.
