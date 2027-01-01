"""No-money, no-network verification tests for provider APIs."""
import io
import json
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock
from django.test import SimpleTestCase, override_settings
from payments.readback import PaymentReadbackRejected, verify_gateway_intent


def response(body, status=200, headers=None):
    raw = json.dumps(body).encode()
    wire = Mock()
    wire.read.return_value = raw
    return SimpleNamespace(status_code=status, raw=wire,
                           headers=headers or {}, close=lambda: None)


@override_settings(CLOUD_GATEWAY_READBACK_ENABLED=True)
class GatewayReadbackTests(SimpleTestCase):
    def setup_intent(self, code="paystack"):
        gateway = SimpleNamespace(code=code, status="active", test_mode=False,
                                  get_secret_key=lambda: "sk_live_test-fixture-never-deploy-0123456789")
        order = SimpleNamespace(client_id=7, status="pending_payment", currency="NGN", total=Decimal("200.00"))
        invoice = SimpleNamespace(order=order, client_id=7, currency="NGN",
                                  status="unpaid", total=Decimal("200.00"),
                                  amount_paid=Decimal("0.00"))
        intent = SimpleNamespace(gateway=gateway, invoice=invoice,
                                 client_id=7, currency="NGN", status="pending",
                                 amount=Decimal("200.00"), reference="OLPAY_123456",
                                 is_expired=lambda: False)
        return intent

    def paystack(self, **data):
        item = {"id": 1234567, "domain": "live", "status": "success",
                "reference": "OLPAY_123456", "currency": "NGN", "amount": 20000}
        item.update(data)
        return response({"status": True, "data": item})

    def flutterwave(self, **data):
        item = {"id": 1234567, "status": "successful",
                "tx_ref": "OLPAY_123456", "currency": "NGN", "amount": 200}
        item.update(data)
        return response({"status": "success", "data": item})

    def test_paystack_minor_units_and_exact_id(self):
        getter = Mock(return_value=self.paystack())
        value = verify_gateway_intent(self.setup_intent(), getter=getter)
        self.assertEqual(value.amount, Decimal("200.00"))
        self.assertEqual(value.reference, "OLPAY_123456")
        self.assertEqual(value.remote_id, "1234567")
        self.assertEqual(getter.call_args.args[0],
                         "https://api.paystack.co/transaction/verify/OLPAY_123456")
        self.assertFalse(getter.call_args.kwargs["allow_redirects"])
        self.assertTrue(getter.call_args.kwargs["verify"])
        self.assertTrue(getter.call_args.kwargs["stream"])

    def test_flutterwave_verification_by_reference(self):
        get = Mock(return_value=self.flutterwave())
        value = verify_gateway_intent(self.setup_intent("flutterwave"), getter=get)
        self.assertEqual(value.gateway, "flutterwave")
        self.assertEqual(get.call_args.args[0],
                         "https://api.flutterwave.com/v3/transactions/verify_by_reference")
        self.assertEqual(get.call_args.kwargs["params"], {"tx_ref": "OLPAY_123456"})

    def test_bad_gateway_results_are_not_payment(self):
        cases = [
            self.paystack(status="failed"),
            self.paystack(reference="another_ref"),
            self.paystack(currency="USD"),
            self.paystack(amount=19999),
            self.paystack(amount=20001),
            self.paystack(domain="test"),
            self.paystack(domain=None),
            self.paystack(domain="unexpected"),
            self.paystack(id="١٢٣"),
            self.paystack(id="other-account"),
            response({"status": False, "data": {"status": "success"}}),
            response({"status": True}, headers={"Content-Length": "1000000"}),
            self.paystack(),
        ]
        for ix, res in enumerate(cases):
            with self.subTest(case=ix):
                if ix == len(cases)-1:
                    res.status_code = 302
                with self.assertRaises(PaymentReadbackRejected):
                    verify_gateway_intent(self.setup_intent(), getter=Mock(return_value=res))

    def test_flutterwave_forged_success_and_amount_fail(self):
        for reply in (self.flutterwave(tx_ref="foreign-ref"),
                      self.flutterwave(status="failed"),
                      self.flutterwave(currency="USD"),
                      self.flutterwave(amount=199),
                      self.flutterwave(amount=201),
                      response({"status": "success", "data": {}})):
            with self.assertRaises(PaymentReadbackRejected):
                verify_gateway_intent(self.setup_intent("flutterwave"),
                                      getter=Mock(return_value=reply))

    def test_preflight_rejects_non_authorised_intents_without_get(self):
        order_changed = self.setup_intent()
        order_changed.invoice.order.total = Decimal("199")
        get = Mock()
        with self.assertRaises(PaymentReadbackRejected):
            verify_gateway_intent(order_changed, getter=get)
        get.assert_not_called()
        changes = [
            ("client_id", 45), ("amount", Decimal("199")), ("currency", "USD"),
            ("status", "completed"), ("reference", "bad/ref"),
        ]
        for field, value in changes:
            obj = self.setup_intent()
            setattr(obj, field, value)
            get = Mock()
            with self.subTest(field=field), self.assertRaises(PaymentReadbackRejected):
                verify_gateway_intent(obj, getter=get)
            get.assert_not_called()

    def test_test_mode_and_gateway_disabled(self):
        intent = self.setup_intent()
        intent.gateway.test_mode = True
        with self.assertRaises(PaymentReadbackRejected):
            verify_gateway_intent(intent, getter=Mock())
        with override_settings(CLOUD_GATEWAY_READBACK_ENABLED=False):
            with self.assertRaises(PaymentReadbackRejected):
                verify_gateway_intent(self.setup_intent(), getter=Mock())

    @override_settings(CLOUD_GATEWAY_SANDBOX_READBACK_ENABLED=True,
                       CLOUD_ISOLATED_REVIEW_CONFIRMED=True, DEBUG=True)
    def test_isolated_test_key_can_verify_without_authorizing_settlement(self):
        import os
        from unittest.mock import patch
        intent = self.setup_intent()
        intent.gateway.test_mode = True
        intent.gateway.status = "test"
        intent.gateway.get_secret_key = lambda: "sk_test_fixture_only_0123456789abcdef"
        sample = self.paystack(domain="test")
        read = Mock(return_value=sample)
        with patch.dict(os.environ, {"VERCEL_ENV": "preview"}):
            payment = verify_gateway_intent(intent, getter=read)
        self.assertEqual(payment.amount, Decimal("200"))
        self.assertEqual(read.call_count, 1)

    @override_settings(CLOUD_GATEWAY_SANDBOX_READBACK_ENABLED=True,
                       CLOUD_ISOLATED_REVIEW_CONFIRMED=True, DEBUG=True)
    def test_production_environment_cannot_use_test_gateway(self):
        import os
        from unittest.mock import patch
        intent = self.setup_intent()
        intent.gateway.test_mode = True
        intent.gateway.status = "test"
        intent.gateway.get_secret_key = lambda: "sk_test_fixture_only_0123456789abcdef"
        read = Mock()
        with patch.dict(os.environ, {"VERCEL_ENV": "production"}):
            with self.assertRaises(PaymentReadbackRejected):
                verify_gateway_intent(intent, getter=read)
        read.assert_not_called()

    def test_test_gateway_is_disabled_without_both_review_flags(self):
        intent = self.setup_intent()
        intent.gateway.test_mode = True
        intent.gateway.status = "test"
        intent.gateway.get_secret_key = lambda: "sk_test_fixture_only_0123456789abcdef"
        with self.assertRaises(PaymentReadbackRejected):
            verify_gateway_intent(intent, getter=Mock())


class CollectionFeeTests(SimpleTestCase):
    def test_net_evidence_uses_gateway_units_and_rejects_ambiguous_data(self):
        from payments.readback import collection_fee
        gross = Decimal("15000.00")
        for gateway, field, value in (("paystack", "fees", 32500), ("monnify", "settlementAmount", "14675.00"),
                                      ("flutterwave", "amount_settled", Decimal("14675.0"))):
            self.assertEqual(collection_fee(gateway, gross, {field: value}), Decimal("325.00"))
            for invalid in (None, True, "-1", -1, "NaN", 99999999, "124.001"):
                self.assertIsNone(collection_fee(gateway, gross, {field: invalid}))

    def test_payout_rejects_another_reference_and_duplicate_or_partial_transaction(self):
        from payments.payouts import match_line
        t = SimpleNamespace(provider_reference="120", reference="fixture", amount=Decimal("100"), currency="NGN")
        row = {"tx_ref":"fixture", "id":120, "currency":"NGN", "charged_amount":100, "settlement_amount":"98.25",
               "status":"successful"}
        self.assertEqual(match_line(t, [row], False), Decimal("1.75"))
        for rows in ([row,row], [{**row,"id":121}], [{**row,"tx_ref":"another"}],
                     [{**row,"status":"pending"}], [{**row,"charged_amount":99}], [{**row,"currency":"USD"}]):
            with self.assertRaises(ValueError):
                match_line(t, rows, False)
