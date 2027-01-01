from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase,override_settings
from django.utils import timezone
from billing.models import Invoice
from orders.models import Order
from .models import PaymentGateway,PaymentIntent,Transaction,WebhookEvent
from .live_reconciliation import consume
from .readback import ConfirmedGatewayPayment

@override_settings(CLOUD_LIVE_PAYSTACK_RECONCILIATION_ENABLED=True,CLOUD_SIGNED_WEBHOOK_INGEST_ENABLED=True,
    CLOUD_GATEWAY_READBACK_ENABLED=True,CLOUD_SETTLEMENT_COMMIT_ENABLED=True)
class LiveReconciliationTests(TestCase):
    def setUp(self):
        user=get_user_model().objects.create_user(username="live-fixture",email="live-fixture@example.test",password="FixturePassword123!",role="client")
        order=Order.objects.create(client=user,status="pending_payment",currency="NGN",subtotal=100,total=100)
        self.invoice=Invoice.objects.create(client=user,order=order,currency="NGN",subtotal=100,total=100,due_date=timezone.now()+timedelta(days=7))
        gateway=PaymentGateway.objects.create(code="paystack",name="Synthetic",status="active",test_mode=False,config={"provider_vault_connection_id":"fixture","provider_vault_version":1})
        self.intent=PaymentIntent.objects.create(client=user,invoice=self.invoice,gateway=gateway,status="pending",amount=100,currency="NGN",reference="LIVE_FIXTURE_01",expires_at=timezone.now()+timedelta(minutes=10),metadata={"payment_mode":"live","gateway_binding":gateway.config})
        self.event=WebhookEvent.objects.create(gateway=gateway,event_id="live-fixture-1",event_type="charge.success",is_verified=True,is_processed=False,
            payload={"mode":"live","binding":gateway.config,"intent_id":self.intent.pk,"reference":self.intent.reference,"remote_id":"12345"})
    def test_exact_readback_and_idempotent_ledger(self):
        proof=ConfirmedGatewayPayment("paystack",self.intent.reference,"NGN",Decimal("100"),"12345")
        with patch("payments.live_reconciliation.resolve_live_key",return_value="fixture"),patch("payments.live_binding.resolve_live_key",return_value="fixture"),patch("payments.settlement.verify_gateway_intent",return_value=proof) as read:
            self.assertEqual(consume(self.event.pk),"processed")
            self.assertEqual(consume(self.event.pk),"processed")
            read.assert_called_once()
        self.invoice.refresh_from_db()
        self.event.refresh_from_db()
        self.assertEqual(self.invoice.status,"paid")
        self.assertTrue(self.event.is_processed)
        self.assertEqual(Transaction.objects.filter(invoice=self.invoice).count(),1)
    def test_payout_is_a_separate_verified_record(self):
        from .payouts import reconcile, eligible
        self.test_exact_readback_and_idempotent_ledger()
        paid = eligible(Transaction.objects.all()).get()
        batch = {"id": 32, "status": "success", "currency": "NGN", "domain": "live"}
        line = {"domain": "live", "status": "success", "id": 12345, "reference": paid.reference,
                "currency": "NGN", "amount": 10000, "fees": 150}
        with patch("payments.payouts.resolve_live_key",return_value="fixture"), patch("payments.payouts.packet",
            side_effect=[{"status":True, "data":[batch]}, {"status":True,"data":[line]}]) as read:
            self.assertTrue(reconcile(paid))
            self.assertEqual(read.call_count, 2)
        paid.refresh_from_db()
        self.assertEqual(paid.metadata["payout_state"], "provider_matched")
        self.assertEqual(paid.net_amount, Decimal("98.50"))
        self.assertFalse(eligible(Transaction.objects.all()).exists())
        self.assertEqual(Transaction.objects.count(), 1)
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.amount_paid, Decimal("100"))

    def test_remote_id_mismatch_never_settles(self):
        proof=ConfirmedGatewayPayment("paystack",self.intent.reference,"NGN",Decimal("100"),"99999")
        with patch("payments.live_reconciliation.resolve_live_key",return_value="fixture"),patch("payments.live_binding.resolve_live_key",return_value="fixture"),patch("payments.settlement.verify_gateway_intent",return_value=proof):
            self.assertEqual(consume(self.event.pk),"held")
        self.assertFalse(Transaction.objects.exists())
    def test_historical_mode_and_binding_are_denied(self):
        self.event.payload={**self.event.payload,"mode":"test"}
        self.event.save(update_fields=["payload"])
        with patch("payments.live_reconciliation.resolve_live_key",return_value="fixture"),patch("payments.settlement.verify_gateway_intent") as read:
            self.assertEqual(consume(self.event.pk),"held")
            read.assert_not_called()
        self.assertFalse(Transaction.objects.exists())

    def test_financial_exception_readback_is_separate_from_settlement(self):
        from .financial_exceptions import consume as consume_exception
        proof=ConfirmedGatewayPayment("paystack",self.intent.reference,"NGN",Decimal("100"),"12345")
        with patch("payments.live_reconciliation.resolve_live_key",return_value="fixture"),patch("payments.live_binding.resolve_live_key",return_value="fixture"),patch("payments.settlement.verify_gateway_intent",return_value=proof):
            self.assertEqual(consume(self.event.pk),"processed")
        refund=WebhookEvent.objects.create(gateway=self.intent.gateway,event_id="refund-fixture",event_type="refund.processed",is_verified=True,
            payload={"mode":"live","binding":self.intent.gateway.config,"case_id":"99","transaction_id":"12345"})
        data={"id":99,"transaction":12345,"domain":"live","status":"processed","amount":5000,"currency":"NGN"}
        with patch("payments.financial_exceptions.resolve_live_key",return_value="fixture"),patch("payments.financial_exceptions.fetch_case",return_value=data) as read:
            self.assertEqual(consume_exception(refund.pk),"processed")
            self.assertEqual(consume_exception(refund.pk),"processed")
            read.assert_called_once()
        original=Transaction.objects.get(invoice=self.invoice,transaction_type="payment")
        reversal=Transaction.objects.get(invoice=self.invoice,transaction_type="refund")
        self.assertEqual(reversal.amount,Decimal("50"))
        self.assertEqual(reversal.net_amount,Decimal("-50"))
        self.assertTrue(original.metadata["financial_exception_review_required"])
        self.assertEqual(original.amount,Decimal("100"))
        self.assertEqual(original.status,"successful")
        from provisioning.authority import evaluate_payment_to_provisioning
        self.invoice.refresh_from_db()
        self.assertFalse(evaluate_payment_to_provisioning(self.invoice,original).approved)

    def test_financial_exception_rejects_wrong_remote_identity(self):
        from .financial_exceptions import consume as consume_exception
        event=WebhookEvent.objects.create(gateway=self.intent.gateway,event_id="dispute-fixture",event_type="charge.dispute.create",is_verified=True,
            payload={"mode":"live","binding":self.intent.gateway.config,"case_id":"99","transaction_id":"12345"})
        data={"id":99,"transaction":{"id":99999},"domain":"live","status":"pending","refund_amount":None,"currency":None}
        with patch("payments.financial_exceptions.resolve_live_key",return_value="fixture"),patch("payments.financial_exceptions.fetch_case",return_value=data):
            self.assertEqual(consume_exception(event.pk),"held")
        event.refresh_from_db()
        self.assertFalse(event.is_processed)

    def test_signed_case_replay_after_readback_does_not_change_evidence(self):
        from .financial_exceptions import record_signed
        body={"domain":"live","id":99,"transaction":{"id":12345}}
        with patch("payments.financial_exceptions.resolve_live_key",return_value="fixture"):
            event,created=record_signed(self.intent.gateway,"charge.dispute.create",body)
            self.assertTrue(created)
            event.payload={**event.payload,"verified_case":{"state":"pending"}}
            event.is_processed=True
            event.save(update_fields=["payload","is_processed"])
            replay,created=record_signed(self.intent.gateway,"charge.dispute.create",body)
            self.assertFalse(created)
            self.assertEqual(replay.pk,event.pk)
            self.assertTrue(replay.is_processed)

    def test_documented_refund_webhook_without_numeric_id_is_preserved(self):
        from .financial_exceptions import record_signed
        body={"domain":"live","transaction_reference":self.intent.reference,"refund_reference":None,
            "amount":"5000","currency":"NGN","customer":{"email":"must-not-store@example.test"}}
        with patch("payments.financial_exceptions.resolve_live_key",return_value="fixture"):
            event,created=record_signed(self.intent.gateway,"refund.pending",body)
        self.assertTrue(created)
        self.assertEqual(event.payload["reference"],self.intent.reference)
        self.assertEqual(event.payload["amount_minor"],5000)
        self.assertNotIn("customer",event.payload)

    def test_refund_reference_reconciliation_uses_unique_provider_case(self):
        from .financial_exceptions import record_signed,consume as consume_exception
        proof=ConfirmedGatewayPayment("paystack",self.intent.reference,"NGN",Decimal("100"),"12345")
        with patch("payments.live_reconciliation.resolve_live_key",return_value="fixture"),patch("payments.live_binding.resolve_live_key",return_value="fixture"),patch("payments.settlement.verify_gateway_intent",return_value=proof):
            self.assertEqual(consume(self.event.pk),"processed")
        body={"domain":"live","transaction_reference":self.intent.reference,"amount":"5000","currency":"NGN"}
        data={"id":99,"transaction":12345,"domain":"live","status":"processed","amount":5000,"currency":"NGN"}
        with patch("payments.financial_exceptions.resolve_live_key",return_value="fixture"):
            event,_=record_signed(self.intent.gateway,"refund.processed",body)
            with patch("payments.financial_exceptions.fetch_refund_candidates",return_value=[data,{**data,"id":100}]),patch("payments.financial_exceptions.fetch_case") as read:
                self.assertEqual(consume_exception(event.pk),"held")
                read.assert_not_called()
            with patch("payments.financial_exceptions.fetch_refund_candidates",return_value=[data]),patch("payments.financial_exceptions.fetch_case",return_value=data) as read:
                self.assertEqual(consume_exception(event.pk),"processed")
                read.assert_called_once_with("refund","99","fixture")
        event.refresh_from_db()
        self.assertEqual(event.payload["verified_case"]["case_id"],"99")


    def test_late_payment_is_verified_without_settlement_and_not_retried(self):
        from audit.models import AuditLog
        from .live_reconciliation import attempt,run_due
        self.intent.expires_at=timezone.now()-timedelta(minutes=1)
        self.intent.save(update_fields=["expires_at"])
        data={"id":12345,"reference":self.intent.reference,"domain":"live","status":"success","amount":10000,"currency":"NGN"}
        with patch("payments.live_reconciliation.resolve_live_key",return_value="fixture"),patch("payments.financial_exceptions.resolve_live_key",return_value="fixture"),patch("payments.financial_exceptions._read",return_value=data) as read:
            self.assertEqual(attempt(self.event.pk),"held")
            self.assertEqual(run_due()["processed"],0)
            self.assertEqual(run_due()["held"],0)
            read.assert_called_once()
        self.event.refresh_from_db()
        self.invoice.refresh_from_db()
        self.assertTrue(self.event.payload["late_payment_review"])
        self.assertFalse(self.event.is_processed)
        self.assertEqual(self.invoice.status,"unpaid")
        self.assertFalse(Transaction.objects.exists())
        self.assertEqual(AuditLog.objects.filter(action="late_payment_verified").count(),1)


    def test_regular_pending_events_without_late_marker_are_still_polled(self):
        from .live_reconciliation import run_due
        with patch("payments.live_reconciliation.attempt",return_value="held") as attempt:
            self.assertEqual(run_due()["held"],1)
            attempt.assert_called_once_with(self.event.pk)

    def test_refund_request_reserves_before_post_and_never_reposts_unknown(self):
        from .refund_authority import request_refund,ExceptionRefused,KEY
        proof=ConfirmedGatewayPayment("paystack",self.intent.reference,"NGN",Decimal("100"),"12345")
        with patch("payments.live_reconciliation.resolve_live_key",return_value="fixture"),patch("payments.live_binding.resolve_live_key",return_value="fixture"),patch("payments.settlement.verify_gateway_intent",return_value=proof):
            self.assertEqual(consume(self.event.pk),"processed")
        original=Transaction.objects.get(invoice=self.invoice,transaction_type="payment")
        with patch("providers.connection_stepup.check_mutation"),patch("payments.refund_authority.resolve_live_key",return_value="fixture"),patch("payments.refund_authority.remote_refunds",return_value=[]),patch("payments.refund_authority.remote_disputes",return_value=[]),patch("payments.refund_authority.submit",side_effect=ExceptionRefused("uncertain")) as post:
            self.assertEqual(request_refund(original.client,original.public_id,5000,"fixture","123456")["state"],"uncertain")
            original.refresh_from_db()
            self.assertEqual(original.metadata[KEY]["amount_minor"],5000)
            with self.assertRaises(ExceptionRefused):
                request_refund(original.client,original.public_id,5000,"fixture","123456")
            post.assert_called_once()

    def test_dispute_resolution_uncertain_is_not_resubmitted(self):
        from .dispute_authority import resolve,ExceptionRefused,KEY
        proof=ConfirmedGatewayPayment("paystack",self.intent.reference,"NGN",Decimal("100"),"12345")
        with patch("payments.live_reconciliation.resolve_live_key",return_value="fixture"),patch("payments.live_binding.resolve_live_key",return_value="fixture"),patch("payments.settlement.verify_gateway_intent",return_value=proof):
            self.assertEqual(consume(self.event.pk),"processed")
        original=Transaction.objects.get(invoice=self.invoice,transaction_type="payment")
        event=WebhookEvent.objects.create(gateway=self.intent.gateway,event_id="dispute-resolve-fixture",event_type="charge.dispute.create",is_verified=True,is_processed=True,
            payload={"mode":"live","binding":self.intent.gateway.config,"verified_case":{"case_id":"99","transaction_id":"12345"}})
        data={"id":99,"transaction":{"id":12345},"domain":"live","currency":"NGN","status":"awaiting-merchant-feedback","refund_amount":5000}
        with patch("providers.connection_stepup.check_mutation"),patch("payments.dispute_authority.resolve_live_key",return_value="fixture"),patch("payments.dispute_authority.remote_refunds",return_value=[]),patch("payments.dispute_authority.fetch_case",return_value=data),patch("payments.dispute_authority.provider_write",side_effect=ExceptionRefused("uncertain")) as post:
            self.assertEqual(resolve(original.client,event.pk,"merchant-accepted",5000,"Fixture reason","fixture","123456")["state"],"uncertain")
            with self.assertRaises(ExceptionRefused):
                resolve(original.client,event.pk,"merchant-accepted",5000,"Fixture reason","fixture","123456")
            post.assert_called_once()
        original.refresh_from_db()
        self.assertEqual(original.metadata[KEY]["state"],"uncertain")
        self.assertFalse(Transaction.objects.filter(transaction_type="refund").exists())

    def test_accepted_dispute_closure_preserves_fulfillment_hold(self):
        from .exception_clearance import close
        proof=ConfirmedGatewayPayment("paystack",self.intent.reference,"NGN",Decimal("100"),"12345")
        with patch("payments.live_reconciliation.resolve_live_key",return_value="fixture"),patch("payments.live_binding.resolve_live_key",return_value="fixture"),patch("payments.settlement.verify_gateway_intent",return_value=proof):
            self.assertEqual(consume(self.event.pk),"processed")
        original=Transaction.objects.get(invoice=self.invoice,transaction_type="payment")
        original.metadata={**original.metadata,"financial_exception_review_required":True}
        original.save(update_fields=["metadata"])
        dispute={"id":99,"transaction":{"id":12345},"domain":"live","currency":"NGN","status":"resolved","refund_amount":5000,"resolution":"merchant-accepted"}
        with patch("payments.exception_clearance.check_mutation"),patch("payments.exception_clearance.resolve_live_key",return_value="fixture"),patch("payments.exception_clearance.remote_refunds",return_value=[]),patch("payments.exception_clearance.remote_disputes",return_value=[dispute]),patch("payments.exception_clearance.fetch_case",return_value=dispute):
            self.assertEqual(close(original.client,str(original.public_id),"fixture","123456"),{"state":"closed","fulfillment_hold_retained":True})
        original.refresh_from_db()
        self.assertEqual(original.metadata["financial_exception_closure_v1"]["dispute_liability_minor"],5000)
        self.assertTrue(original.metadata["financial_exception_review_required"])
        self.assertFalse(Transaction.objects.filter(transaction_type="refund").exists())

    def test_dispute_inventory_uses_documented_list_contract(self):
        from .refund_authority import remote_disputes
        from types import SimpleNamespace
        original=SimpleNamespace(provider_reference="12345")
        row={"id":99,"domain":"live","transaction":{"id":12345}}
        with patch("payments.refund_authority._read",return_value=[row]) as read:
            self.assertEqual(remote_disputes(original,"fixture"),[row])
            read.assert_called_once_with("dispute","fixture",{"transaction":"12345","perPage":50,"page":1})
        with patch("payments.refund_authority._read",return_value=[]):
            self.assertEqual(remote_disputes(original,"fixture"),[])

    def test_alternative_collection_uses_same_signed_idempotent_ledger(self):
        for code,event_type,remote_id in (("flutterwave","charge.completed","123456"),("monnify","SUCCESSFUL_TRANSACTION","MNFY|67|20240101|000001")):
            with self.subTest(code=code):
                self.intent.gateway.code=code
                self.intent.gateway.save(update_fields=["code"])
                self.event.event_type=event_type
                self.event.payload={**self.event.payload,"remote_id":remote_id}
                self.event.save(update_fields=["event_type","payload"])
                proof=ConfirmedGatewayPayment(code,self.intent.reference,"NGN",Decimal("100"),remote_id)
                # Deliberately return mismatched readback: the event must stay held.
                mismatched=ConfirmedGatewayPayment(code,self.intent.reference,"NGN",Decimal("101"),remote_id)
                with patch("payments.live_reconciliation.resolve_live_key",return_value="fixture"),patch("payments.live_binding.resolve_live_key",return_value="fixture"),patch("payments.settlement.verify_gateway_intent",return_value=mismatched):
                    self.assertEqual(consume(self.event.pk),"held")
                self.assertFalse(Transaction.objects.exists())
        with patch("payments.live_reconciliation.resolve_live_key",return_value="fixture"),patch("payments.live_binding.resolve_live_key",return_value="fixture"),patch("payments.settlement.verify_gateway_intent",return_value=proof) as read:
            self.assertEqual(consume(self.event.pk),"processed")
            self.assertEqual(consume(self.event.pk),"processed")
            read.assert_called_once()
        self.assertEqual(Transaction.objects.filter(invoice=self.invoice).count(),1)

    def test_verified_monnify_payout_is_redacted_and_replay_safe(self):
        import hashlib, hmac, json
        from .webhook_inbox import accept_signed_event, WebhookRejected
        from .payouts import eligible, reconcile
        self.test_alternative_collection_uses_same_signed_idempotent_ledger()
        t = eligible(Transaction.objects.all()).get()
        row = {"transactionReference": t.provider_reference, "paymentReference": t.reference,
               "paymentStatus": "PAID", "amountPaid": 100.0, "currency": "NGN", "customer": "not-for-storage"}
        body = {"eventType": "SETTLEMENT", "eventData": {"settlementReference": "batch123",
                "transactionsCount": 1, "transactions": [row]}}
        key = "monnify-webhook-fixture"
        def submit():
            raw = json.dumps(body).encode()
            sig = hmac.new(key.encode(), raw, hashlib.sha512).hexdigest()
            return accept_signed_event("monnify", raw, {"monnify-signature": sig})
        proof = ConfirmedGatewayPayment("monnify", t.reference, "NGN", t.amount, t.provider_reference, Decimal("1.25"))
        with patch.object(PaymentGateway, "get_webhook_secret", return_value=key), \
             patch("payments.payouts.resolve_live_key", return_value="fixture"), \
             patch("payments.payouts._read_gateway_payment", return_value=proof) as read:
            submit()
            submit()
            read.assert_not_called()
            self.assertNotIn("customer", WebhookEvent.objects.get(event_type="SETTLEMENT").payload)
            row["amountPaid"] = 99
            with self.assertRaises(WebhookRejected):
                submit()
            self.assertTrue(reconcile(t))
            read.assert_called_once()
        t.refresh_from_db()
        self.assertEqual(t.net_amount, Decimal("98.75"))
        self.assertEqual(t.metadata["payout_reference"], "batch123")
        self.assertEqual(Transaction.objects.count(), 1)

    def test_flutterwave_payout_requires_one_matching_charge(self):
        from types import SimpleNamespace
        from .payouts import match_line
        t = SimpleNamespace(amount=Decimal("100"), currency="NGN", reference="ref123", provider_reference="123")
        line = {"currency":"NGN", "id":123, "tx_ref":"ref123", "charged_amount":100, "status":"successful",
                "settlement_amount":Decimal("98.50"), "subaccount_settlement":0}
        self.assertEqual(match_line(t,[line],False), Decimal("1.50"))
        for change in ({"tx_ref":"other"}, {"currency":"USD"}, {"id":100}, {"charged_amount":101},
                       {"subaccount_settlement":1}, {"settlement_amount":101}):
            with self.assertRaises(ValueError):
                match_line(t,[{**line, **change}],False)
        with self.assertRaises(ValueError):
            match_line(t,[line,line],False)

    def test_refund_notice_before_collection_keeps_paid_order_on_financial_hold(self):
        WebhookEvent.objects.create(gateway=self.intent.gateway, event_id="refund-before-collection",
            event_type="refund.processed", is_verified=True, payload={"mode": "live",
            "binding": self.intent.gateway.config, "case_id": "441", "transaction_id": "12345"})
        proof = ConfirmedGatewayPayment("paystack", self.intent.reference, "NGN", Decimal("100"), "12345")
        with patch("payments.live_reconciliation.resolve_live_key", return_value="fixture"), \
             patch("payments.live_binding.resolve_live_key", return_value="fixture"), \
             patch("payments.settlement.verify_gateway_intent", return_value=proof):
            self.assertEqual(consume(self.event.pk), "processed")
        paid = Transaction.objects.get(transaction_type="payment")
        self.assertTrue(paid.metadata["financial_exception_review_required"])
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, "paid")
        self.assertFalse(Transaction.objects.filter(transaction_type="refund").exists())

    def test_signed_monnify_refund_requires_independent_matching_receipt(self):
        import hashlib, hmac, json
        from .webhook_inbox import accept_signed_event
        from .financial_exceptions import consume as reconcile_case
        from .refund_authority import total_refunded
        self.test_alternative_collection_uses_same_signed_idempotent_ledger()
        t = Transaction.objects.get(transaction_type="payment")
        body = {"transactionReference": t.provider_reference, "refundReference": "OCT-REF-001",
                "refundStatus": "COMPLETED", "refundAmount": 25}
        raw = json.dumps({"eventType": "SUCCESSFUL_REFUND", "eventData": body}).encode()
        key = "fixture"
        headers = {"monnify-signature": hmac.new(key.encode(), raw, hashlib.sha512).hexdigest()}
        with patch.object(PaymentGateway, "get_webhook_secret", return_value=key), \
             patch("payments.financial_exceptions.resolve_live_key", return_value=key), \
             patch("payments.alternative_cases.resolve_live_key", return_value=key), \
             patch("payments.alternative_cases.resolve_credentials", return_value=(None, {})), \
             patch("payments.alternative_cases.monnify_token", return_value="token"), \
             patch("payments.alternative_cases.packet") as read:
            event, created = accept_signed_event("monnify", raw, headers)
            self.assertTrue(created)
            self.assertFalse(accept_signed_event("monnify", raw, headers)[1])
            t.refresh_from_db()
            self.assertTrue(t.metadata["financial_exception_review_required"])
            self.assertEqual(total_refunded(t), 0)
            read.return_value = {"requestSuccessful": True, "responseCode": "0",
                                 "responseBody": {**body, "refundAmount": 26}}
            self.assertEqual(reconcile_case(event.pk), "held")
            self.assertEqual(total_refunded(t), 0)
            read.return_value["responseBody"] = body
            self.assertEqual(reconcile_case(event.pk), "processed")
            self.assertEqual(reconcile_case(event.pk), "processed")
            self.assertEqual(total_refunded(t), Decimal("25"))
            self.assertEqual(Transaction.objects.filter(transaction_type="refund").count(), 1)
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, "paid")

    def test_flutterwave_final_refund_status_and_idempotency(self):
        from .alternative_cases import flutterwave_evidence, apply_flutterwave, ExceptionRefused
        from .refund_authority import total_refunded
        gateway = self.intent.gateway
        gateway.code = "flutterwave"
        gateway.save(update_fields=["code"])
        self.event.event_type = "charge.completed"
        self.event.save(update_fields=["event_type"])
        proof = ConfirmedGatewayPayment("flutterwave", self.intent.reference, "NGN", Decimal("100"), "12345")
        with patch("payments.live_reconciliation.resolve_live_key", return_value="fixture"), \
             patch("payments.live_binding.resolve_live_key", return_value="fixture"), \
             patch("payments.settlement.verify_gateway_intent", return_value=proof):
            self.assertEqual(consume(self.event.pk), "processed")
        t = Transaction.objects.select_related("gateway").get(transaction_type="payment")
        charge = {"id": 12345, "tx_ref": t.reference, "currency": "NGN", "amount": 100, "flw_ref": "FLW-A"}
        refund = {"id": 333, "transaction_id": 12345, "flw_ref": "FLW-A",
                  "amount_refunded": 25, "status": "completed"}
        def get(path, key, params=None):
            if path == "transactions/12345/verify":
                return {"data": charge}
            rows = [refund] if path == "refunds" else []
            return {"data": rows, "meta": {"page_info": {"current_page": 1, "total_pages": 1, "total": len(rows)}}}
        with patch("payments.alternative_cases._get", side_effect=get), \
             patch("payments.alternative_cases.resolve_live_key", return_value="fixture"):
            refund["transaction_id"] = 12346
            with self.assertRaises(ExceptionRefused):
                flutterwave_evidence(t, "fixture")
            refund["transaction_id"] = 12345
            apply_flutterwave(t, flutterwave_evidence(t, "fixture"))
            self.assertEqual(total_refunded(t), 0)
            t.refresh_from_db()
            self.assertTrue(t.metadata["financial_exception_review_required"])
            refund["status"] = "completed-mpgs"
            apply_flutterwave(t, flutterwave_evidence(t, "fixture"))
            t.refresh_from_db()
            apply_flutterwave(t, flutterwave_evidence(t, "fixture"))
            self.assertEqual(total_refunded(t), Decimal("25"))
            self.assertEqual(Transaction.objects.filter(transaction_type="refund").count(), 1)

    def test_only_unpaid_expired_pilot_can_retire_at_live_binding(self):
        from .domain_pilot_scope import CART
        from .live_binding import (IntegrationConnection, SOURCE_KEY, VERSION_KEY,
                                   retire_expired_test_intents, AuditLog)
        row = IntegrationConnection.objects.create(adapter_key="paystack", environment="test", label="Pilot")
        gateway = self.intent.gateway
        gateway.test_mode, gateway.status = True, "test"
        gateway.config = {SOURCE_KEY: str(row.pk), VERSION_KEY: 1}
        gateway.save()
        self.invoice.metadata = {CART: True}
        self.invoice.save(update_fields=["metadata"])
        order = self.invoice.order
        order.metadata = {CART: {"public_payment_test": True}}
        order.save(update_fields=["metadata"])
        self.intent.metadata = {"checkout_state": "confirmed"}
        self.intent.expires_at = timezone.now() - timedelta(days=2)
        self.intent.save(update_fields=["metadata", "expires_at"])

        def attempt(expected):
            retire_expired_test_intents(gateway, self.invoice.client)
            self.intent.refresh_from_db()
            self.assertEqual(self.intent.status, expected)

        attempt("pending")  # Verified webhook evidence always wins.
        self.event.delete()
        gateway.test_mode = False
        attempt("pending")
        gateway.test_mode = True
        attempt("expired")
        attempt("expired")
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, "unpaid")
        self.assertFalse(Transaction.objects.exists())
        self.assertEqual(AuditLog.objects.filter(action="test_checkout_expired_at_live_binding").count(), 1)

    def test_monnify_signature_is_exact_body_hmac(self):
        import hashlib,hmac
        from .signatures import verify_webhook_signature
        body=b'{"eventType":"SUCCESSFUL_TRANSACTION"}'
        key="synthetic-signature-fixture"
        signature=hmac.new(key.encode(),body,hashlib.sha512).hexdigest()
        self.assertTrue(verify_webhook_signature("monnify",key,{"monnify-signature":signature},body))
        self.assertFalse(verify_webhook_signature("monnify",key,{"monnify-signature":signature},body+b" "))

    def test_alternative_late_payments_use_exact_readback_without_settling(self):
        from audit.models import AuditLog
        from .live_reconciliation import attempt
        from .alternative_transport import EVENTS
        for code,remote in (("flutterwave","12345"),("monnify","MNFY|fixture_123")):
            with self.subTest(gateway=code):
                gateway=self.intent.gateway
                gateway.code=code
                gateway.save(update_fields=["code"])
                self.intent.expires_at=timezone.now()-timedelta(minutes=1)
                self.intent.save(update_fields=["expires_at"])
                self.event.event_type=EVENTS[code]
                self.event.payload={**self.event.payload,"remote_id":remote}
                self.event.save(update_fields=["event_type","payload"])
                proof=ConfirmedGatewayPayment(code,self.intent.reference,"NGN",Decimal("100"),remote)
                wrong=ConfirmedGatewayPayment(code,self.intent.reference,"NGN",Decimal("99"),remote)
                with patch("payments.live_reconciliation.resolve_live_key",return_value="fixture"),patch("payments.financial_exceptions.resolve_live_key",return_value="fixture"),patch("payments.readback.verify_late_gateway_payment",return_value=wrong):
                    self.assertEqual(attempt(self.event.pk),"held")
                    self.event.refresh_from_db()
                    self.assertNotIn("late_payment_review",self.event.payload)
                with patch("payments.live_reconciliation.resolve_live_key",return_value="fixture"),patch("payments.financial_exceptions.resolve_live_key",return_value="fixture"),patch("payments.readback.verify_late_gateway_payment",return_value=proof) as read:
                    self.assertEqual(attempt(self.event.pk),"held")
                    self.assertEqual(attempt(self.event.pk),"held")
                    read.assert_called_once()
                self.event.refresh_from_db()
                self.assertTrue(self.event.payload["late_payment_review"])
                self.assertEqual(self.event.payload["verified_case"]["case_id"],remote)
                self.assertEqual(self.event.payload["verified_case"]["amount_minor"],10000)
                self.assertFalse(self.event.is_processed)
                self.assertFalse(Transaction.objects.exists())
                self.invoice.refresh_from_db()
                self.assertEqual(self.invoice.status,"unpaid")
                self.event.payload={k:v for k,v in self.event.payload.items() if k not in ("late_payment_review","verified_case")}
                self.event.save(update_fields=["payload"])
        self.assertEqual(AuditLog.objects.filter(action="late_payment_verified").count(),2)
