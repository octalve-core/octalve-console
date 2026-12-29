"""SET-04: safe event templates, explicit consent and auditable durable outbox."""
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from settings_registry.models import EmailTemplate,EmailTemplateRevision,ConsoleMailOutbox
from settings_registry.mail_authority import render,queue_templated_message,queue_invoice_issued
from billing.models import Invoice

class ConsoleMailPolicyTests(TestCase):
 def setUp(self):
  U=get_user_model()
  self.admin=U.objects.create_superuser(email="mail-owner@example.invalid",username="mail_owner",password="Unused-test-only!")
  self.customer=U.objects.create_user(email="mail-customer@example.invalid",username="mail_customer",password="Unused-test-only!")
  self.staff=U.objects.create_user(email="mail-staff@example.invalid",username="mail_staff",password="Unused-test-only!",role="staff",is_staff=True)
  self.api=APIClient()
 def test_template_routes_refuse_unauthorized_mutations(self):
  for actor in (None,self.customer,self.staff):
   self.api.force_authenticate(user=actor)
   for url in ("/api/settings/console-mail/templates/","/api/settings/console-mail/outbox/"):
    self.assertIn(self.api.get(url).status_code,(401,403))
   self.assertIn(self.api.post("/api/settings/console-mail/templates/",{},format="json").status_code,(401,403))
 def test_create_edit_duplicate_preview_and_stale_revision(self):
  self.api.force_authenticate(user=self.admin)
  list_endpoint="/api/settings/console-mail/templates/"
  created=self.api.post(list_endpoint,{"name":"New invoice alert","category":"billing",
    "subject":"Invoice {{invoice.number}}","body_text":"Hi {{customer.first_name}}, your invoice {{invoice.number}} is ready.",
    "is_active":False},format="json")
  self.assertEqual(created.status_code,201,created.data)
  pk=created.data["id"]
  self.assertFalse(created.data["is_active"])
  endpoint=f"{list_endpoint}{pk}/"
  updated=self.api.patch(endpoint,{"revision":created.data["revision"],"subject":"Your invoice {{invoice.number}}"},format="json")
  self.assertEqual(updated.status_code,200,updated.data)
  self.assertEqual(EmailTemplateRevision.objects.filter(template_id=pk).count(),2)
  latest=EmailTemplateRevision.objects.filter(template_id=pk).order_by("-revision").first()
  self.assertEqual(latest.snapshot["subject"],"Your invoice {{invoice.number}}")
  history=self.api.get(endpoint+"history/")
  self.assertEqual(history.status_code,200,history.data)
  self.assertEqual(history.data["revisions"][0]["snapshot"]["subject"],latest.snapshot["subject"])
  self.api.force_authenticate(user=self.customer)
  self.assertEqual(self.api.get(endpoint+"history/").status_code,403)
  self.api.force_authenticate(user=self.admin)
  stale=self.api.patch(endpoint,{"revision":created.data["revision"],"is_active":True},format="json")
  self.assertEqual(stale.status_code,409)
  sample=self.api.post(endpoint+"preview/",{},format="json")
  self.assertEqual(sample.status_code,200,sample.data)
  self.assertIn("INV-2026-00001",sample.data["subject"])
  clone=self.api.post(endpoint+"duplicate/",{},format="json")
  self.assertEqual(clone.status_code,201,clone.data)
  self.assertFalse(clone.data["is_active"])
  self.assertNotEqual(clone.data["key"],created.data["key"])
 def test_rejects_header_injection_unknown_fields_and_script_templates(self):
  self.api.force_authenticate(user=self.admin)
  endpoint="/api/settings/console-mail/templates/"
  good={"name":"Valid notice","category":"billing","subject":"Hello {{customer.first_name}}",
      "body_text":"Hi {{customer.first_name}}"}
  for attempted in (
    {**good,"subject":"Subject\r\nBcc: dangerous@example.invalid"},
    {**good,"subject":"Hello {{unknown.key}}"},
    {**good,"is_superuser":True},
  ):
   self.assertEqual(self.api.post(endpoint,attempted,format="json").status_code,400)
  item=EmailTemplate.objects.create(key="safe_escape",name="Safe escape",category="billing",
      subject="Hello {{customer.first_name}}",body_text="Hi {{customer.first_name}}",
      body_html="<script>alert(1)</script>",is_active=True)
  result=render(item,{"customer.first_name":"<img src=x onerror=alert(1)>"})
  self.assertNotIn("<img src=x",result["body_html"])
  self.assertNotIn("<script",result["body_html"])
  self.assertIn("&lt;img",result["body_html"])
 def test_queue_is_idempotent_and_requires_explicit_marketing_consent(self):
  template=EmailTemplate.objects.create(key="receipt_notice",name="Receipt",category="billing",
      subject="Invoice {{invoice.number}}",body_text="Hello {{customer.first_name}}",
      body_html="",is_active=True)
  data={"invoice.number":"INV-123","customer.first_name":"Amina"}
  first,created=queue_templated_message(event_key="invoice:123:issued",template_key="receipt_notice",
      recipient="recipient@example.invalid",context=data)
  self.assertTrue(created)
  second,created=queue_templated_message(event_key="invoice:123:issued",template_key="receipt_notice",
      recipient="recipient@example.invalid",context=data)
  self.assertFalse(created)
  self.assertEqual(first.pk,second.pk)
  self.assertEqual(ConsoleMailOutbox.objects.count(),1)
  self.assertEqual(first.status,"queued")
  promo=EmailTemplate.objects.create(key="promo_notice",name="Promotion",category="marketing",
      subject="Hello {{customer.first_name}}",body_text="Offer for {{customer.first_name}}",
      body_html="",is_active=True)
  with self.assertRaises(ValueError):
   queue_templated_message(event_key="promotion:01:recipient",template_key=promo.key,
       recipient="recipient@example.invalid",context={"customer.first_name":"Amina"})
  self.assertEqual(ConsoleMailOutbox.objects.count(),1)
 def test_issued_invoice_number_stays_fixed_after_prefix_change(self):
  from settings_registry.models import Setting,SettingGroup
  group,_=SettingGroup.objects.get_or_create(key="invoices",defaults={"name":"Invoices"})
  record,_=Setting.objects.get_or_create(group=group,key="invoice_prefix",
      defaults={"name":"Prefix","value":"INV","default_value":"INV","data_type":"string"})
  first=Invoice.objects.create(client=self.customer,subtotal=Decimal("10.00"),
       total=Decimal("10.00"),due_date=timezone.now())
  old=first.invoice_number
  record.set_value("OCT")
  second=Invoice.objects.create(client=self.customer,subtotal=Decimal("10.00"),
       total=Decimal("10.00"),due_date=timezone.now())
  self.assertTrue(old.startswith("INV-"))
  self.assertTrue(second.invoice_number.startswith("OCT-"))
  first.refresh_from_db()
  self.assertEqual(first.invoice_number,old)

 def test_invoice_issued_event_is_opt_in_idempotent_and_never_sends(self):
  template=EmailTemplate.objects.get(key="invoice_issued")
  self.assertFalse(template.is_active)
  invoice=Invoice.objects.create(client=self.customer,subtotal=Decimal("10.00"),
       total=Decimal("10.00"),due_date=timezone.now())
  self.assertFalse(queue_invoice_issued(invoice))
  self.assertFalse(ConsoleMailOutbox.objects.exists())
  template.is_active=True
  template.save(update_fields=["is_active"])
  self.assertTrue(queue_invoice_issued(invoice))
  self.assertFalse(queue_invoice_issued(invoice))
  self.assertEqual(ConsoleMailOutbox.objects.count(),1)
  row=ConsoleMailOutbox.objects.get()
  self.assertEqual(row.status,"queued")
  self.assertEqual(row.idempotency_key,f"invoice:{invoice.pk}:issued")
  self.assertFalse(row.provider_receipt)
  template.subject="Header {{unknown.token}}"
  template.save(update_fields=["subject"])
  second=Invoice.objects.create(client=self.customer,subtotal=Decimal("10.00"),
      total=Decimal("10.00"),due_date=timezone.now())
  self.assertFalse(queue_invoice_issued(second))
  self.assertEqual(ConsoleMailOutbox.objects.count(),1)

 def test_catalogue_initialization_is_owner_only_idempotent_and_preserves_content(self):
  path="/api/settings/console-mail/templates/bootstrap/"
  original=EmailTemplate.objects.get(key="welcome")
  original.subject="Our approved welcome subject"
  original.is_active=True
  original.save()
  self.api.force_authenticate(user=self.customer)
  self.assertEqual(self.api.post(path,{},format="json").status_code,403)
  self.api.force_authenticate(user=self.admin)
  result=self.api.post(path,{},format="json")
  self.assertEqual(result.status_code,200,result.data)
  self.assertEqual(result.data["created"],22)
  original.refresh_from_db()
  self.assertEqual(original.subject,"Our approved welcome subject")
  self.assertTrue(original.is_active)
  self.assertFalse(EmailTemplate.objects.get(key="domain_active").is_active)
  self.assertEqual(self.api.post(path,{},format="json").data["created"],0)
  self.assertEqual(EmailTemplate.objects.count(),34)
  self.assertFalse(ConsoleMailOutbox.objects.exists())

 def test_visual_draft_preview_uses_safe_brand_and_does_not_persist(self):
  self.api.force_authenticate(user=self.admin)
  template=EmailTemplate.objects.get(key="welcome")
  endpoint=f"/api/settings/console-mail/templates/{template.pk}/"
  payload={"heading":"Welcome {{customer.first_name}}","preheader":"Your cloud account","cta_label":"Open your account"}
  response=self.api.post(endpoint+"preview/",payload,format="json")
  self.assertEqual(response.status_code,200,response.data)
  from .communication_brand import COLOURS,TAGLINE
  html=response.data["body_html"]
  for colour in COLOURS:self.assertIn(colour,html)
  self.assertIn(TAGLINE,html)
  self.assertIn("Welcome Customer",html)
  self.assertIn('href="#"',html)
  template.refresh_from_db()
  self.assertNotIn("presentation_v1",template.metadata)
  self.assertFalse(ConsoleMailOutbox.objects.exists())
  detail=self.api.get(endpoint).data
  saved=self.api.patch(endpoint,{"revision":detail["revision"],**payload},format="json")
  self.assertEqual(saved.status_code,200,saved.data)
  self.assertEqual(saved.data["heading"],payload["heading"])
  self.assertEqual(self.api.get(endpoint+"history/").data["revisions"][0]["snapshot"]["heading"],payload["heading"])

 def test_welcome_revalidates_recipient_and_event_id(self):
  from .mail_events import queue_welcome
  from .mail_runtime import current_message
  EmailTemplate.objects.filter(key="welcome").update(is_active=True)
  self.assertTrue(queue_welcome(self.customer))
  self.assertFalse(queue_welcome(self.customer))
  message=ConsoleMailOutbox.objects.get()
  self.assertTrue(current_message(message))
  message.recipient="wrong@example.invalid"
  self.assertFalse(current_message(message))
  message.recipient=self.customer.email
  message.idempotency_key="customer:9999999:welcome"
  self.assertFalse(current_message(message))


 def test_bulk_activation_only_enables_connected_events_and_never_sends(self):
  self.api.force_authenticate(user=self.admin)
  base="/api/settings/console-mail/templates/"
  self.api.post(base+"bootstrap/",{},format="json")
  self.assertEqual(self.api.post(base+"activate-connected/",{},format="json").status_code,400)
  self.api.force_authenticate(user=self.customer)
  self.assertEqual(self.api.post(base+"activate-connected/",{"confirm":True},format="json").status_code,403)
  self.api.force_authenticate(user=self.admin)
  result=self.api.post(base+"activate-connected/",{"confirm":True},format="json")
  self.assertEqual(result.status_code,200,result.data)
  self.assertFalse(result.data["skipped"])
  self.assertTrue(EmailTemplate.objects.get(key="welcome").is_active)
  self.assertFalse(EmailTemplate.objects.get(key="promotion").is_active)
  self.assertFalse(EmailTemplate.objects.get(key="vps_ready").is_active)
  self.assertFalse(ConsoleMailOutbox.objects.exists())
  self.assertFalse(self.api.post(base+"activate-connected/",{"confirm":True},format="json").data["activated"])

 def test_approved_design_uses_actual_invoice_amount_and_preserves_custom_copy(self):
  template=EmailTemplate.objects.get(key="invoice_issued")
  data={"customer.first_name":"Amara","invoice.number":"INV-123","invoice.due_date":"01 Jan 2027","invoice.amount_due":"NGN 7,321.98"}
  rendered=render(template,data)
  self.assertIn("NGN 7,321.98",rendered["body_html"])
  self.assertNotIn("NGN 20,000.00",rendered["body_html"])
  self.assertIn("Your invoice is ready",rendered["body_html"])
  template.body_text="Our custom payment instructions."
  self.assertIn("Our custom payment instructions.",render(template,data)["body_html"])

 def test_self_test_is_bound_to_verified_owner_and_signed_message(self):
  from .mail_test_send import queue_self_test,current_test
  from unittest.mock import patch
  template=EmailTemplate.objects.get(key="welcome")
  with self.assertRaises(ValueError):queue_self_test(self.admin,template)
  self.admin.email_verified_at=timezone.now()
  self.admin.save(update_fields=["email_verified_at"])
  with patch("services.commercial_scheduler.wake"):
   msg=queue_self_test(self.admin,template)
  self.assertTrue(current_test(msg))
  self.assertEqual(msg.recipient,self.admin.email)
  self.assertTrue(msg.subject.startswith("[Test]"))
  msg.body_html+="modified"
  self.assertFalse(current_test(msg))

 def test_qualified_notice_does_not_accept_invented_payment_or_service(self):
  from types import SimpleNamespace
  from .mail_events import current
  for key,event in (("payment_failed","payment:999999:failed"),("service_delayed","order:999999:service_delayed"),
                    ("domain_transfer_pending","domain:999999:transfer_pending"),("refund","refund:999999:confirmed")):
   msg=SimpleNamespace(template=SimpleNamespace(key=key),idempotency_key=event,recipient=self.customer.email)
   self.assertFalse(current(msg))

 def test_self_test_attempt_never_drains_customer_queue(self):
  from .mail_test_send import queue_self_test,attempt_self_test
  from unittest.mock import patch
  self.admin.email_verified_at=timezone.now()
  self.admin.save(update_fields=["email_verified_at"])
  template=EmailTemplate.objects.get(key="welcome")
  with patch("services.commercial_scheduler.wake"):
   msg=queue_self_test(self.admin,template)
  with patch("settings_registry.mail_runtime._known_suppressed",return_value=False),patch("settings_registry.mail_runtime._suppression_readback",return_value=False),patch("settings_registry.mail_dispatch.deliver_queued_once") as deliver:
   sender=object()
   attempt_self_test(msg,sender)
   deliver.assert_called_once_with(msg.pk,senders=[sender])

 def test_first_sender_activates_untouched_defaults_only(self):
  from .mail_views import activate_new_sender_defaults
  from .mail_defaults import ensure_templates
  ensure_templates()
  EmailTemplate.objects.filter(key="welcome").update(body_text="Operator-customized message.")
  self.assertGreater(activate_new_sender_defaults(self.admin),0)
  self.assertFalse(EmailTemplate.objects.get(key="welcome").is_active)
  self.assertFalse(EmailTemplate.objects.get(key="promotion").is_active)
  self.assertTrue(EmailTemplate.objects.get(key="invoice_issued").is_active)
  self.assertFalse(activate_new_sender_defaults(self.admin))
