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
