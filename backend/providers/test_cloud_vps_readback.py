import json
from unittest.mock import MagicMock
from django.test import SimpleTestCase
from providers.connection_specs import READBACK_ADAPTERS, public_catalog
from providers.connection_verification import ProviderReadbackFailed
from providers.cloud_vps_readback import verify_cloud_access


class CloudVpsReadbackTests(SimpleTestCase):
    def fixture(self, body, status=200, headers=None, raw=None):
        session = MagicMock()
        response = session.get.return_value.__enter__.return_value
        response.status_code = status
        response.headers = headers or {}
        response.iter_content.return_value = [
            raw if raw is not None else json.dumps(body).encode()
        ]
        return session

    def test_fixed_origins_and_redacted_readonly_proof(self):
        cases = (
            ("digitalocean", "https://api.digitalocean.com/v2/account",
             {"account": {"uuid": "account-1", "email": "private@example.invalid"}}),
            ("hetzner", "https://api.hetzner.cloud/v1/servers?per_page=1",
             {"servers": [], "meta": {"pagination": {}}}),
            ("vultr", "https://api.vultr.com/v2/account",
             {"account": {"email": "private@example.invalid", "balance": 250}}),
        )
        for adapter, url, body in cases:
            with self.subTest(adapter=adapter):
                session = self.fixture(body)
                result = verify_cloud_access(adapter, "fixture-token-1234",
                                             session_factory=lambda: session)
                self.assertEqual(result, {"authenticated": True, "read_only": True,
                                          "provisioning_enabled": False})
                session.get.assert_called_once_with(
                    url, headers={"Authorization": "Bearer fixture-token-1234",
                                  "Accept": "application/json"},
                    timeout=(3, 8), verify=True, allow_redirects=False, stream=True)
                self.assertFalse(session.trust_env)
                session.close.assert_called_once()
                self.assertIn(adapter, READBACK_ADAPTERS)
                item = next(row for row in public_catalog() if row["key"] == adapter)
                self.assertTrue(item["supports_verification"])
                self.assertFalse(item["enabled_for_execution"])

    def test_invalid_or_unbounded_response_is_refused(self):
        for options in (
            {"body": {}, "status": 401},
            {"body": {}, "status": 302},
            {"body": {"account": {}}},
            {"body": {}, "headers": {"Content-Length": "65537"}},
            {"body": {}, "raw": b"x" * 65537},
            {"body": {}, "raw": b"not-json"},
        ):
            with self.subTest(options=list(options)):
                session = self.fixture(**options)
                with self.assertRaises(ProviderReadbackFailed):
                    verify_cloud_access("digitalocean", "fixture-token-1234",
                                        session_factory=lambda: session)
                session.close.assert_called_once()

    def test_unknown_origin_and_header_injection_refused_before_network(self):
        factory = MagicMock()
        for adapter, token in (("unknown", "fixture-token-1234"),
                               ("vultr", "fixture-token\r\n1234")):
            with self.assertRaises(ProviderReadbackFailed):
                verify_cloud_access(adapter, token, session_factory=factory)
        factory.assert_not_called()


class ExtraRegistrarReadbackTests(SimpleTestCase):
    def session(self, method, raw, status=200):
        session = MagicMock()
        response = getattr(session, method).return_value.__enter__.return_value
        response.status_code = status
        response.headers = {}
        response.iter_content.return_value = [raw]
        return session

    def test_namecheap_account_readback(self):
        from providers.extra_registrar_readback import verify_registrar_access
        session = self.session("get", b'<ApiResponse Status="OK"><CommandResponse Type="namecheap.users.getBalances"><UserGetBalancesResult Currency="USD" AvailableBalance="12.50"/></CommandResponse></ApiResponse>')
        proof = verify_registrar_access("namecheap", {"api_username": "merchant", "client_ip": "8.8.8.8"}, "fixture-token-1234", "live", session_factory=lambda: session)
        self.assertEqual(proof, {"authenticated": True, "read_only": True, "positive_available_balance": True, "registration_enabled": False})
        self.assertEqual(session.get.call_args.args[0], "https://api.namecheap.com/xml.response")
        self.assertFalse(session.get.call_args.kwargs["allow_redirects"])
        self.assertEqual(session.get.call_args.kwargs["params"]["Command"], "namecheap.users.getBalances")
        session.close.assert_called_once()

    def test_opensrs_signed_balance_readback(self):
        from providers.extra_registrar_readback import verify_registrar_access
        raw = b'<OPS_envelope><body><data_block><dt_assoc><item key="object">DOMAIN</item><item key="action">REPLY</item><item key="is_success">1</item><item key="response_code">200</item><item key="attributes"><dt_assoc><item key="balance">10</item><item key="hold_balance">10</item></dt_assoc></item></dt_assoc></data_block></body></OPS_envelope>'
        session = self.session("post", raw)
        proof = verify_registrar_access("opensrs", {"reseller_username": "merchant"}, "fixture-token-1234", "test", session_factory=lambda: session)
        self.assertFalse(proof["positive_available_balance"])
        self.assertFalse(proof["registration_enabled"])
        self.assertEqual(session.post.call_args.args[0], "https://horizon.opensrs.net:55443/")
        self.assertRegex(session.post.call_args.kwargs["headers"]["X-Signature"], r"^[a-f0-9]{32}$")
        self.assertIn(b'<item key="object">DOMAIN</item>', session.post.call_args.kwargs["data"])
        self.assertIn(b'GET_BALANCE', session.post.call_args.kwargs["data"])
        session.close.assert_called_once()

    def test_xml_entities_and_redirects_refused(self):
        from providers.extra_registrar_readback import verify_registrar_access
        for raw, status in ((b'<!DOCTYPE x [<!ENTITY y "secret">]><x>&y;</x>', 200), (b"", 302), (b"x" * 65537, 200)):
            session = self.session("get", raw, status)
            with self.assertRaises(ProviderReadbackFailed):
                verify_registrar_access("namecheap", {"api_username": "merchant", "client_ip": "8.8.8.8"}, "fixture-token-1234", "live", session_factory=lambda: session)
            session.close.assert_called_once()

    def test_namecheap_price_inventory_only_reads_requested_one_year_rates(self):
        from providers.extra_registrar_readback import namecheap_price_inventory
        raw = b'''<ApiResponse Status="OK"><CommandResponse Type="namecheap.users.getPricing"><UserGetPricingResult><ProductType Name="DOMAIN"><ProductCategory Name="REGISTER"><Product Name="com"><Price Duration="1" DurationType="YEAR" Price="10.00" Currency="USD"/><Price Duration="2" DurationType="YEAR" Price="9.00" Currency="USD"/></Product></ProductCategory><ProductCategory Name="RENEW"><Product Name="com"><Price Duration="1" DurationType="YEAR" Price="12.00" Currency="USD"/></Product></ProductCategory></ProductType></UserGetPricingResult></CommandResponse></ApiResponse>'''
        session = self.session("get", raw)
        result = namecheap_price_inventory({"api_username": "merchant", "client_ip": "8.8.8.8"}, "fixture-token-1234", ".com", session_factory=lambda: session)
        self.assertEqual(result, {"currency": "USD", "registration_cost": "10.00", "renewal_cost": "12.00"})
        self.assertEqual(session.get.call_args.kwargs["params"]["Command"], "namecheap.users.getPricing")
        self.assertEqual(session.get.call_args.kwargs["params"]["ProductName"], "COM")
        self.assertFalse(session.get.call_args.kwargs["allow_redirects"])
        with self.assertRaises(ProviderReadbackFailed):
            namecheap_price_inventory({"api_username": "merchant", "client_ip": "8.8.8.8"}, "fixture-token-1234", ".net", session_factory=lambda: self.session("get", raw))

    def test_namecheap_native_catalogue_reads_125_extensions_in_one_request(self):
        from providers.extra_registrar_readback import namecheap_price_inventory
        products="".join(f'<Product Name="fixture{i}"><Price Duration="1" DurationType="YEAR" Price="10.00" Currency="USD"/></Product>' for i in range(125))
        raw=('<ApiResponse Status="OK"><CommandResponse Type="namecheap.users.getPricing"><UserGetPricingResult><ProductType Name="DOMAIN"><ProductCategory Name="REGISTER">'+products+'</ProductCategory><ProductCategory Name="RENEW">'+products+'</ProductCategory></ProductType></UserGetPricingResult></CommandResponse></ApiResponse>').encode()
        session=self.session("get",raw)
        result=namecheap_price_inventory({"api_username":"merchant","client_ip":"8.8.8.8"},"fixture-token-1234",session_factory=lambda:session)
        self.assertEqual(len(result),125)
        self.assertEqual(result[".fixture124"]["renewal_cost"],"10.00")
        self.assertNotIn("ProductName",session.get.call_args.kwargs["params"])
        session.get.assert_called_once()



    def test_opensrs_prices_are_signed_readonly_and_use_documented_billing_currency(self):
        import hashlib
        from providers.extra_registrar_readback import opensrs_price_inventory
        raw = b'<OPS_envelope><body><data_block><dt_assoc><item key="object">DOMAIN</item><item key="action">REPLY</item><item key="is_success">1</item><item key="response_code">200</item><item key="attributes"><dt_assoc><item key="price">10.25</item></dt_assoc></item></dt_assoc></data_block></body></OPS_envelope>'
        session = self.session("post", raw)
        secret = "fixture-token-1234"
        result = opensrs_price_inventory({"reseller_username": "merchant"}, secret, "octalve-fixture.com", session_factory=lambda: session)
        self.assertEqual(result, {"currency": "USD", "registration_cost": "10.25", "renewal_cost": "10.25", "transfer_cost": "10.25"})
        self.assertEqual(session.post.call_count, 3)
        for call, operation in zip(session.post.call_args_list, ("new", "renewal", "transfer")):
            self.assertEqual(call.args[0], "https://rr-n1-tor.opensrs.net:55443/")
            self.assertFalse(call.kwargs["allow_redirects"])
            payload = call.kwargs["data"]
            self.assertIn(b'GET_PRICE', payload)
            self.assertIn(f'<item key="reg_type">{operation}</item>'.encode(), payload)
            key = secret.encode()
            self.assertEqual(call.kwargs["headers"]["X-Signature"], hashlib.md5(hashlib.md5(payload + key).hexdigest().encode() + key).hexdigest())
        session.close.assert_called_once()

    def test_opensrs_rejects_premium_price_and_non_successful_balance(self):
        from providers.extra_registrar_readback import opensrs_price_inventory
        raw = b'<OPS_envelope><body><data_block><dt_assoc><item key="object">DOMAIN</item><item key="action">REPLY</item><item key="is_success">1</item><item key="response_code">200</item><item key="attributes"><dt_assoc><item key="price">100</item><item key="is_registry_premium">1</item></dt_assoc></item></dt_assoc></data_block></body></OPS_envelope>'
        session = self.session("post", raw)
        with self.assertRaises(ProviderReadbackFailed):
            opensrs_price_inventory({"reseller_username": "merchant"}, "fixture-token-1234", "octalve-fixture.com", session_factory=lambda: session)
        session.post.assert_called_once()


from decimal import Decimal
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.test import TransactionTestCase
from django.contrib.auth import get_user_model
from django.utils import timezone
from billing.models import Invoice
from orders.models import Order, OrderItem
from payments.models import PaymentGateway, Transaction
from services.models import Service
from providers.connection_models import IntegrationConnection
from providers.compute_api import Compute, Unavailable, public_key
from providers.compute_inventory import approved, save_package
from providers.models import ProviderPackage
from provisioning import compute


class ComputeProtocolTests(SimpleTestCase):
    @patch("services.commercial_scheduler.status")
    @patch("providers.compute_inventory.qualified_vault", return_value=True)
    def test_remote_worker_requires_both_fresh_lanes(self, vault, status):
        from providers.compute_inventory import enabled
        with self.settings(CLOUD_PROVISIONING_WORKER_ENABLED=True,
                           CLOUD_CREATE_ATTEMPT_RESERVATION_ENABLED=True,
                           CLOUD_SETTLEMENT_COMMIT_ENABLED=True,
                           CLOUD_COMMERCIAL_SCHEDULER_ENABLED=False):
            status.return_value = []
            self.assertFalse(enabled())
            status.return_value = [
                {"lane": "payments", "healthy": True, "metrics": {"enabled": True}},
                {"lane": "provisioning", "healthy": True, "metrics": {"enabled": True}},
            ]
            self.assertFalse(enabled())
            status.return_value[1]["metrics"]["compute_enabled"] = True
            self.assertTrue(enabled())
            status.return_value[0]["healthy"] = False
            self.assertFalse(enabled())
            status.assert_called_with(include_remote=True)

    def test_power_actions_are_reversible_and_resource_bound(self):
        for supplier, off, on in (
            ("digitalocean", ("/droplets/17/actions", {"type": "power_off"}), ("/droplets/17/actions", {"type": "power_on"})),
            ("hetzner", ("/servers/17/actions/poweroff", {}), ("/servers/17/actions/poweron", {})),
            ("vultr", ("/instances/17/halt", {}), ("/instances/17/start", {})),
        ):
            api = Compute(supplier, "synthetic-access-only")
            api.call = MagicMock()
            for op, target in (("suspend", off), ("restore", on)):
                api.power("17", op)
                api.call.assert_called_with(*target)
            with self.assertRaises(Unavailable):
                api.power("../17", "restore")
            self.assertEqual(api.call.call_count, 2)

    def test_hetzner_location_and_price_include_ipv4(self):
        api = Compute("hetzner", "synthetic-access-only")
        site = {"name":"fsn1", "available":True, "deprecation":None}
        def rates(gross):
            return [{"location": "fsn1", "price_monthly":{"gross":gross}}]
        plan = {"name":"cx23", "architecture":"x86", "locations":[site], "cores":2, "memory":4,
                "disk":40,"prices":rates("4.99")}
        plans = {"server_types":[plan]}
        pricing = {"pricing":{"currency":"EUR", "primary_ips":[{"type":"ipv4", "prices":rates("0.60")}]}}
        server = {"id":17, "name":"our-instance", "labels":{"octalve":"our-instance"},
                  "image":{"name":"ubuntu-24.04"}, "location":{"name":"fsn1"}, "server_type":{"name":"cx23"},
                  "public_net":{"ipv4":{"ip":"1.1.1.1"}},"status":"running"}
        api.call = MagicMock(side_effect=[plans,pricing,{"server":server},{"server":server},plans])
        spec = api.quote("cx23","fsn1")
        self.assertEqual((spec["currency"],spec["monthly"]),("EUR","5.59"))
        self.assertEqual(api.inspect(spec,"our-instance","17"),("active","1.1.1.1"))
        server["location"]["name"] = "hel1"
        with self.assertRaises(Unavailable):
            api.inspect(spec,"our-instance","17")
        site["available"] = False
        with self.assertRaises(Unavailable):
            api.quote("cx23","fsn1")

    def test_invalid_keys_fail_before_dispatch(self):
        for invalid in ("", "private key", "ssh-rsa AAAA", "ssh-ed25519 aaaa\nother"):
            with self.assertRaises(Unavailable):
                public_key(invalid)


class ComputeDispatchTests(TransactionTestCase):
    def setUp(self):
        for target, value in (("services.renewals.audit_keyring", ("ci", {"ci": b"synthetic-test-only"})),
                              ("providers.compute_inventory.qualified_vault", True),
                              ("providers.compute_inventory.enabled", True),
                              ("providers.compute_inventory.verify_chain", None)):
            p = patch(target, return_value=value)
            p.start()
            self.addCleanup(p.stop)
        user = get_user_model().objects.create_user(username="compute-fixture", email="compute@example.test", role="client")
        row = IntegrationConnection.objects.create(adapter_key="digitalocean", label="Isolated account", environment="live")
        self.connection = row
        self.spec = dict(sku="s-1vcpu-1gb", region="fra1", image="ubuntu-24-04-x64", monthly="5", currency="USD",
                         specs={"vcpu": 1, "ram_mb": 1024, "disk_gb": 25})
        package = ProviderPackage.objects.get(pk=save_package(row, self.spec, "1000", user)["id"])
        policy, _ = approved(package)
        key = Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.OpenSSH, PublicFormat.OpenSSH).decode()
        now = timezone.now()
        self.order = Order.objects.create(client=user, status="paid", currency="NGN", paid_at=now)
        self.item = OrderItem.objects.create(order=self.order, product_id=1, plan_id=1, billing_cycle_id=1, item_type="vps",
            description="Ubuntu", unit_price=Decimal("6000.00"), quantity=1, cycle_key="1mo", months=1,
            config={"ssh_public_key": key, "catalog_offer_snapshot": {"price": "6000.00",
                    "technical_package_id": package.provider_package_id, "supplier_provider_id": package.provider_id}})
        invoice = Invoice.objects.create(client=user, order=self.order, status="paid", currency="NGN", subtotal=6000,
            total=6000, amount_paid=6000, due_date=now, paid_at=now)
        compute.bind_order(invoice, self.item, policy)
        gateway = PaymentGateway.objects.create(code="paystack", name="Fixture", status="active", test_mode=False)
        self.payment = Transaction.objects.create(client=user, invoice=invoice, gateway=gateway, reference="COMPUTE_FIXTURE",
            provider_reference="12345", transaction_type="payment", status="successful", currency="NGN", amount=6000,
            net_amount=6000, paid_at=now, webhook_verified=True, metadata={"payment_mode": "live",
                "verification_source": "provider_api_verified", "provider_api_verified": True, "verified_remote_id": "12345"})

    @patch("provisioning.compute.client")
    def test_uncertain_create_is_read_back_only(self, factory):
        api = factory.return_value
        api.quote.return_value = self.spec
        from providers.connection_views import supplier_in_flight
        api.create.side_effect = Unavailable()
        with self.assertRaises(Unavailable):
            compute.advance(self.item.pk)
        self.assertTrue(supplier_in_flight(self.connection))
        api.lookup.return_value = "121"
        api.inspect.return_value = ("active", "1.1.1.1")
        self.assertTrue(compute.advance(self.item.pk))
        api.create.assert_called_once()
        api.lookup.assert_called_once()
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "provisioned")
        self.assertFalse(supplier_in_flight(self.connection))
        self.assertEqual(Service.objects.get(order=self.order).provider_identifier, "121")
        with self.assertRaises(ValueError):
            compute.advance(self.item.pk)
        api.create.assert_called_once()

    @patch("provisioning.compute.client")
    def test_use_only_the_paid_configuration(self, factory):
        Transaction.objects.filter(pk=self.payment.pk).update(webhook_verified=False)
        with self.assertRaises(ValueError):
            compute.advance(self.item.pk)
        Transaction.objects.filter(pk=self.payment.pk).update(webhook_verified=True)
        OrderItem.objects.filter(pk=self.item.pk).update(unit_price=1)
        with self.assertRaises(ValueError):
            compute.advance(self.item.pk)
        factory.assert_not_called()
