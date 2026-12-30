"""TLD term-rate draft authority: synthetic Django data, no vendor writes."""
from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core import signing
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from audit.models import AuditLog
from providers.connection_models import IntegrationConnection, IntegrationCredentialVersion
from providers.connection_registrar_views import TLD_SUPPLIER_QUOTE_SALT
from .models import TLDPricing

URL="/api/domains/admin/tld-price-cards/"
PASSWORD="synthetic-super-admin-only-2026"

def payload(**changes):
    row={
        "tld":".com.ng", "description":"Synthetic rates, not a registrar quote",
        "registration":{"1":"15000.00","2":"28500.00","5":"69000.00","10":"129000.00"},
        "renewal":{"1":"17000.00","2":"33000.00","5":"81000.00","10":"159000.00"},
        "transfer_price":"18000.00",
        "expected_revision":0,"confirm_password":PASSWORD,"totp_code":"123456",
    }
    row.update(changes)
    return row

class TLDPriceSettingsTests(TestCase):
    def setUp(self):
        User=get_user_model()
        self.owner=User.objects.create_superuser(
            username="rate_super",email="rate-super@example.invalid",
            password=PASSWORD,email_verified_at=timezone.now())
        self.client_user=User.objects.create_user(
            username="rate_client",email="rate-client@example.invalid",
            password=PASSWORD,role="client")
        self.staff=User.objects.create_user(
            username="rate_staff",email="rate-staff@example.invalid",
            password=PASSWORD,role="staff",is_staff=True)
        self.client=APIClient()
        self.client.force_authenticate(user=self.owner)
        self.mfa_patch=patch("domains.tld_pricing_admin.check_mutation",return_value=None)
        self.mfa_patch.start()
        self.addCleanup(self.mfa_patch.stop)

    def test_publish_markup_and_unpublish_one_route(self):
        self.assertEqual(self.client.post(URL, payload(tld=".com"), format="json").status_code, 200)
        connection = IntegrationConnection.objects.create(
            adapter_key="cloudflare-registrar-live", label="Supplier", environment="live",
            state="draft", current_version=1, created_by=self.owner,
        )
        IntegrationCredentialVersion.objects.create(connection=connection, version=1, key_id="v1", ciphertext="synthetic")
        quote = signing.dumps({
            "actor_id": str(self.owner.pk), "connection_id": str(connection.pk), "credential_version": 1,
            "tld": ".com", "currency": "USD", "registration_cost": "10.00", "renewal_cost": "12.00",
        }, salt=TLD_SUPPLIER_QUOTE_SALT)
        body = {"action": "publish", "tld": ".com", "expected_revision": 1,
                "confirm_password": PASSWORD, "totp_code": "123456", "supplier_quote": quote,
                "ngn_per_supplier_unit": "1,450", "pricing_mode": "markup",
                "registration": "15", "renewal": "25"}
        response = self.client.post(URL + "publication/", body, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        row = TLDPricing.objects.get(tld=".com")
        self.assertEqual((row.status, row.register_price, row.renewal_price),
                         ("active", Decimal("16675.00"), Decimal("21750.00")))
        self.assertEqual(row.metadata["published_registrar"]["connection_id"], str(connection.pk))
        self.assertEqual(self.client.post(URL + "publication/", body, format="json").status_code, 409)
        response = self.client.post(URL + "publication/", {
            "action": "unpublish", "tld": ".com", "expected_revision": 2,
            "confirm_password": PASSWORD, "totp_code": "123456",
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        row.refresh_from_db()
        self.assertEqual(row.status, "inactive")
        self.assertNotIn("published_registrar", row.metadata)

    def test_fixed_markup_includes_transfer_and_rejects_unquoted_transfer(self):
        self.assertEqual(self.client.post(URL, payload(tld=".org"), format="json").status_code, 200)
        connection = IntegrationConnection.objects.create(
            adapter_key="resellerclub", label="Supplier", environment="live",
            state="draft", current_version=1, created_by=self.owner,
        )
        IntegrationCredentialVersion.objects.create(connection=connection, version=1, key_id="v1", ciphertext="synthetic")
        details = {"actor_id": str(self.owner.pk), "connection_id": str(connection.pk),
                   "credential_version": 1, "tld": ".org", "currency": "USD",
                   "registration_cost": "10.00", "renewal_cost": "12.00"}
        body = {"action": "publish", "tld": ".org", "expected_revision": 1,
                "confirm_password": PASSWORD, "totp_code": "123456",
                "ngn_per_supplier_unit": "1500", "pricing_mode": "fixed_markup",
                "registration": "1000", "renewal": "1200", "transfer": "500"}
        body["supplier_quote"] = signing.dumps(details, salt=TLD_SUPPLIER_QUOTE_SALT)
        self.assertEqual(self.client.post(URL + "publication/", body, format="json").status_code, 400)
        self.assertEqual(TLDPricing.objects.get(tld=".org").status, "inactive")
        body["supplier_quote"] = signing.dumps({**details, "transfer_cost": "11.00"}, salt=TLD_SUPPLIER_QUOTE_SALT)
        response = self.client.post(URL + "publication/", body, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        row = TLDPricing.objects.get(tld=".org")
        self.assertEqual((row.register_price, row.renewal_price, row.transfer_price),
                         (Decimal("16000.00"), Decimal("19200.00"), Decimal("17000.00")))
        self.assertEqual(row.metadata["published_registrar_cost_v1"]["transfer_cost"], "11.00")

    def test_super_admin_may_save_valid_versioned_prices_without_publication(self):
        res=self.client.post(URL,payload(),format="json")
        self.assertEqual(res.status_code,200,res.data)
        self.assertEqual(res.data["revision"],1)
        self.assertFalse(res.data["checkout_enabled"])
        self.assertFalse(res.data["registrar_quote_verified"])
        row=TLDPricing.objects.get(tld=".com.ng")
        self.assertEqual(row.status,"inactive")
        self.assertEqual(row.register_price,Decimal("15000.00"))
        self.assertEqual(row.renewal_price,Decimal("17000.00"))
        self.assertEqual(row.metadata["period_pricing_v1"]["registration"]["5"],"69000.00")
        self.assertEqual(row.metadata["period_pricing_v1"]["renewal"]["10"],"159000.00")
        self.assertFalse(TLDPricing.objects.filter(status="active").exists())
        public=self.client.get("/api/domains/tld-pricing/")
        self.assertEqual(public.status_code,200)
        self.assertEqual(len(public.data),0)
        self.assertEqual(AuditLog.objects.filter(entity_type="TLDPricing").count(),2)
        edited=self.client.post(URL,payload(expected_revision=1,
            registration={"1":"15500.00","2":"30000.00","5":"70000.00","10":"135000.00"}),format="json")
        self.assertEqual(edited.status_code,200,edited.data)
        self.assertEqual(edited.data["revision"],2)
        self.assertEqual(TLDPricing.objects.count(),1)

    def test_stale_revision_and_invalid_periods_do_not_mutate_or_audit(self):
        self.assertEqual(self.client.post(URL,payload(),format="json").status_code,200)
        before=TLDPricing.objects.get(tld=".com.ng").metadata
        stale=self.client.post(URL,payload(expected_revision=0),format="json")
        self.assertEqual(stale.status_code,409)
        for sample in (
            payload(tld=".COM"),
            payload(tld=".co..uk"),
            payload(registration={"1":"15000.00","5":"69000.00"}),
            payload(registration={"1":"15000.00","2":"10000.00","5":"69000.00","10":"129000.00"}),
            payload(renewal={"1":"0.00","2":None,"5":None,"10":None}),
            payload(renewal={"1":"17000.00","2":None,"5":None,"10":None},transfer_price="-10.00"),
            payload(confirm_password="incorrect-password"),
            payload(extra_field=True),
        ):
            with self.subTest(sample=str(sample)[:80]):
                result=self.client.post(URL,sample,format="json")
                self.assertIn(result.status_code,(400,403),result.data)
        row=TLDPricing.objects.get(tld=".com.ng")
        self.assertEqual(row.metadata,before)
        self.assertEqual(AuditLog.objects.filter(entity_type="TLDPricing").count(),2)

    def test_no_client_staff_ordinary_admin_or_unverified_super_admin_can_read_or_edit(self):
        ordinary=get_user_model().objects.create_user(
            username="rate_ordinary",email="rate-ordinary@example.invalid",
            role="admin",password=PASSWORD,is_staff=True)
        unverified=get_user_model().objects.create_superuser(
            username="rate_unverified",email="rate-unverified@example.invalid",password=PASSWORD)
        for actor in (self.client_user,self.staff,ordinary,unverified):
            self.client.force_authenticate(user=actor)
            with self.subTest(role=actor.role):
                self.assertEqual(self.client.get(URL).status_code,403)
                self.assertEqual(self.client.post(URL,payload(),format="json").status_code,403)
        self.client.force_authenticate(user=None)
        self.assertIn(self.client.get(URL).status_code,(401,403))
        self.assertFalse(TLDPricing.objects.exists())

    def test_explicit_absent_10year_term_stays_unavailable_and_nothing_is_charged(self):
        optional={"1":"23000.00","2":None,"5":None,"10":None}
        res=self.client.post(URL,payload(tld=".org",
            registration=optional,renewal=optional),format="json")
        self.assertEqual(res.status_code,200,res.data)
        self.assertIsNone(res.data["registration"]["10"])
        from payments.models import PaymentIntent
        from orders.models import Order
        self.assertEqual(PaymentIntent.objects.count(),0)
        self.assertEqual(Order.objects.count(),0)


    def test_draft_does_not_replace_public_rates(self):
        TLDPricing.objects.create(tld=".com.ng", status="active", description="Published",
                                  register_price=10000, renewal_price=11000, transfer_price=12000)
        saved = self.client.post(URL, payload(), format="json")
        self.assertEqual(saved.status_code, 200, saved.data)
        self.assertEqual(saved.data["registration"]["1"], "15000.00")
        self.assertEqual(saved.data["transfer_price"], "18000.00")
        row = TLDPricing.objects.get(tld=".com.ng")
        self.assertEqual(row.status, "active")
        self.assertEqual(row.description, "Published")
        self.assertEqual(row.register_price, Decimal("10000"))
        self.assertEqual(row.renewal_price, Decimal("11000"))
        self.assertEqual(row.transfer_price, Decimal("12000"))

    def test_persistent_global_markup_and_bulk_draft_import(self):
        from domains.commercial_pricing import LIVE_AVAILABILITY_ADAPTERS
        rule_url = "/api/domains/admin/markup/domains/"
        body = {"mode": "percent", "amount": "20", "currency": "NGN", "expected_revision": 0,
                "confirm_password": PASSWORD, "totp_code": "123456"}
        with patch("domains.commercial_pricing.check_mutation"):
            saved = self.client.post(rule_url, body, format="json")
            self.assertEqual(saved.status_code, 200, saved.data)
            self.assertEqual(self.client.get(rule_url).data["revision"], 1)
            self.assertEqual(self.client.post(rule_url, body, format="json").status_code, 409)
            row = IntegrationConnection.objects.create(adapter_key="resellerclub", label="Synthetic registrar",
                environment="live", state="draft", current_version=1, created_by=self.owner)
            existing = TLDPricing.objects.create(tld=".com", status="active", register_price="10000.00",
                renewal_price="11000.00", transfer_price="12000.00")
            def quote(connection, credentials, domain):
                self.assertRegex(domain, r"^octalve-price-[a-f0-9]{24}\.(com|org)$")
                return {"name": domain, "registrable": True, "tier": "standard", "currency": "USD",
                        "registration_cost": "10.00", "renewal_cost": "12.00", "transfer_cost": "11.00"}
            request = {"connection_id": str(row.pk), "samples": [{"domain": ".com", "expected_revision": 0},
                {"domain": ".org", "expected_revision": 0}], "policy_revision": 1, "supplier_currency": "USD",
                "ngn_per_supplier_unit": "1500", "confirm_password": PASSWORD, "totp_code": "123456"}
            with patch("domains.commercial_pricing.ready", return_value=True), patch("domains.commercial_pricing.token", return_value="synthetic"), patch.dict(LIVE_AVAILABILITY_ADAPTERS, {"resellerclub": quote}):
                result = self.client.post(URL + "import/", request, format="json")
                self.assertEqual(result.status_code, 200, result.data)
                self.assertEqual(self.client.post(URL + "import/", request, format="json").status_code, 409)
            existing.refresh_from_db()
            self.assertEqual(existing.register_price, Decimal("10000.00"))
            self.assertEqual(existing.metadata["period_pricing_v1"]["registration"]["1"], "18000.00")
            new = TLDPricing.objects.get(tld=".org")
            self.assertEqual(new.status, "inactive")
            self.assertEqual(new.renewal_price, Decimal("21600.00"))
        self.client.force_authenticate(user=self.client_user)
        self.assertEqual(self.client.get(rule_url).status_code, 403)

    def test_three_year_draft_and_individual_markup_stay_private(self):
        values = payload()
        values["registration"]["3"] = "42000.00"
        values["renewal"]["3"] = "49000.00"
        values["markup_rule"] = {"mode": "fixed", "amount": "1000.00"}
        values["transfer_price"] = None
        result = self.client.post(URL, values, format="json")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["registration"]["3"], "42000.00")
        self.assertEqual(result.data["markup_rule"], values["markup_rule"])
        self.assertEqual(result.data["transfer_price"], "0.00")
        self.assertEqual(TLDPricing.objects.get(tld=".com.ng").status, "inactive")

    def test_namecheap_import_never_publishes_or_charges(self):
        row = IntegrationConnection.objects.create(adapter_key="namecheap", label="Pricing inventory",
            environment="live", state="draft", current_version=1, created_by=self.owner)
        IntegrationCredentialVersion.objects.create(connection=row, version=1, key_id="v1", ciphertext="synthetic")
        request = {"connection_id": str(row.pk), "samples": [{"domain": ".com", "expected_revision": 0}],
            "policy_revision": 0, "supplier_currency": "USD", "ngn_per_supplier_unit": "1500",
            "confirm_password": PASSWORD, "totp_code": "123456"}
        with patch("domains.commercial_pricing.ready", return_value=True), patch("domains.commercial_pricing.check_mutation"), patch("domains.commercial_pricing.verify_chain"), patch("domains.commercial_pricing.unseal_version", return_value={"api_key": "synthetic"}), patch("domains.commercial_pricing.namecheap_price_inventory", return_value={"currency": "USD", "registration_cost": "10.00", "renewal_cost": "12.00"}):
            result = self.client.post(URL + "import/", request, format="json")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertFalse(result.data["published"])
        saved = TLDPricing.objects.get(tld=".com")
        self.assertEqual(saved.status, "inactive")
        self.assertEqual(saved.register_price, Decimal("15000.00"))
        self.assertIsNone(saved.metadata["period_pricing_v1"]["registration"]["3"])
        self.assertNotIn("published_registrar", saved.metadata)


    def test_detected_currency_preview_and_commit_are_revision_bound(self):
        from domains.commercial_pricing import LIVE_AVAILABILITY_ADAPTERS
        row = IntegrationConnection.objects.create(adapter_key="resellerclub", label="GBP inventory",
            environment="live", state="draft", current_version=1, created_by=self.owner)
        auth = {"confirm_password": PASSWORD, "totp_code": "123456"}
        rule = {"mode": "percent", "amount": "20", "currency": "NGN", "expected_revision": 0, **auth}
        with patch("domains.commercial_pricing.check_mutation"), patch("domains.commercial_pricing.ready", return_value=True), patch("domains.commercial_pricing.token", return_value="synthetic"):
            self.assertEqual(self.client.post("/api/domains/admin/markup/domains/", rule, format="json").status_code, 200)
            with patch.dict(LIVE_AVAILABILITY_ADAPTERS, {"resellerclub": lambda *args: {
                "registrable": True, "currency": "GBP", "registration_cost": "10.00",
                "renewal_cost": "12.00", "transfer_cost": "11.00"}}):
                response = self.client.post(URL+"import/", {"action": "preview", "connection_id": str(row.pk),
                    "samples": [{"domain": ".com", "expected_revision": 0}], "policy_revision": 1, **auth}, format="json")
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data["supplier_currency"], "GBP")
            self.assertFalse(TLDPricing.objects.exists())
            body = {"action":"commit", "quote":response.data["quote"], "ngn_per_supplier_unit":"2000", **auth}
            invalid = self.client.post(URL+"import/", {**body, "quote":body["quote"]+"x"}, format="json")
            self.assertEqual(invalid.status_code, 400)
            result = self.client.post(URL+"import/", body, format="json")
            self.assertEqual(result.status_code, 200, result.data)
            self.assertFalse(result.data["published"])
            card = TLDPricing.objects.get(tld=".com")
            self.assertEqual(card.status, "inactive")
            self.assertEqual(card.register_price, Decimal("24000.00"))
            self.assertEqual(card.metadata["period_pricing_v1"]["registration"]["2"], "52800.00")
            self.assertEqual(card.metadata["period_pricing_v1"]["renewal"]["3"], "86400.00")
            self.assertEqual(self.client.post(URL+"import/", body, format="json").status_code, 409)

    def test_supplier_refresh_preserves_saved_prices_and_publishes_same_matrix(self):
        from domains.commercial_pricing import LIVE_AVAILABILITY_ADAPTERS
        initial=self.client.post(URL,payload(tld=".com"),format="json")
        self.assertEqual(initial.status_code,200,initial.data)
        row=IntegrationConnection.objects.create(adapter_key="resellerclub",label="Synthetic quote",
            environment="live",state="draft",current_version=1,created_by=self.owner)
        IntegrationCredentialVersion.objects.create(connection=row,version=1,key_id="v1",ciphertext="synthetic")
        auth={"confirm_password":PASSWORD,"totp_code":"123456"}
        with patch("domains.commercial_pricing.ready",return_value=True),patch("domains.commercial_pricing.check_mutation"),patch("domains.commercial_pricing.token",return_value="synthetic"),patch.dict(LIVE_AVAILABILITY_ADAPTERS,{"resellerclub":lambda *a:{"registrable":True,"currency":"USD","registration_cost":"10.00","renewal_cost":"11.00","transfer_cost":"10.00"}}):
            preview=self.client.post(URL+"import/",{"action":"preview","connection_id":str(row.pk),
                "samples":[{"domain":".com","expected_revision":1}],"policy_revision":0,"preserve_prices":True,**auth},format="json")
            self.assertEqual(preview.status_code,200,preview.data)
            imported=self.client.post(URL+"import/",{"action":"commit","quote":preview.data["quote"],"ngn_per_supplier_unit":"1500",**auth},format="json")
            self.assertEqual(imported.status_code,200,imported.data)
        self.assertEqual(imported.data["results"][0]["registration"]["2"],"28500.00")
        self.assertEqual(imported.data["results"][0]["registration"]["1"],"15000.00")
        self.assertTrue(imported.data["publication_quote"])
        edits={"registration":{"1":"18430.50","2":"36861.00","3":None,"5":None,"10":None},
               "renewal":{"1":"18430.50","2":"36861.00","3":None,"5":None,"10":None},
               "transfer_price":"16000.00","description":"Updated","markup_rule":{"mode":"percent","amount":"10"}}
        publish={"action":"publish","tld":".com","expected_revision":2,"supplier_quote":imported.data["publication_quote"],
                 "pricing_mode":"fixed","ngn_per_supplier_unit":"1500","draft_prices":edits,**auth}
        res=self.client.post(URL+"publication/",publish,format="json")
        self.assertEqual(res.status_code,200,res.data)
        self.assertEqual(res.data["published_prices"]["registration"],"18430.50")
        self.assertEqual(res.data["registration"]["2"],"36861.00")
        self.assertEqual(res.data["published_prices"]["renewal"],"18430.50")
        self.assertEqual(self.client.post(URL+"publication/",publish,format="json").status_code,409)

    def test_namecheap_full_inventory_import_preserves_existing_and_is_not_public(self):
        row=IntegrationConnection.objects.create(adapter_key="namecheap",label="Synthetic inventory",
            environment="live",state="draft",current_version=1,created_by=self.owner)
        auth={"confirm_password":PASSWORD,"totp_code":"123456"}
        TLDPricing.objects.create(tld=".com",status="active",register_price="19000.00",renewal_price="20000.00",transfer_price="21000.00")
        costs={"currency":"USD","registration_cost":"10.00","renewal_cost":"12.00"}
        inventory={".com":costs,**{f".fixture{i}":costs for i in range(125)}}
        with patch("domains.commercial_pricing.ready",return_value=True),patch("domains.commercial_pricing.check_mutation"),patch("domains.commercial_pricing.pricing_token",return_value="synthetic"),patch("domains.commercial_pricing.namecheap_price_inventory",return_value=inventory) as vendor:
            preview=self.client.post(URL+"import/",{"action":"catalogue","connection_id":str(row.pk),"policy_revision":0,**auth},format="json")
            self.assertEqual(preview.status_code,200,preview.data)
            self.assertEqual(preview.data["existing_skipped"],1)
            self.assertEqual(len(preview.data["results"]),125)
            commit={"action":"commit","quote":preview.data["quote"],"ngn_per_supplier_unit":"1500",**auth}
            result=self.client.post(URL+"import/",commit,format="json")
            self.assertEqual(result.status_code,200,result.data)
            self.assertEqual(len(result.data["results"]),125)
            self.assertEqual(self.client.post(URL+"import/",commit,format="json").status_code,409)
            vendor.assert_called_once()
        self.assertEqual(TLDPricing.objects.filter(status="inactive").count(),125)
        self.assertEqual(TLDPricing.objects.get(tld=".com").register_price,Decimal("19000.00"))
        self.assertEqual(AuditLog.objects.filter(entity_type="TLDPricing",action="settings_updated").count(),125)
        self.assertEqual(TLDPricing.objects.get(tld=".fixture0").metadata["period_pricing_v1"]["registration"]["2"],"33000.00")


    def test_saved_draft_publish_without_browser_quote_and_supported_terms(self):
        self.assertEqual(self.client.post(URL,payload(tld=".com"),format="json").status_code,200)
        row=IntegrationConnection.objects.create(adapter_key="cloudflare-registrar-live",label="Live fixture",environment="live",state="draft",current_version=1,created_by=self.owner)
        IntegrationCredentialVersion.objects.create(connection=row,version=1,key_id="v1",ciphertext="synthetic")
        proof={"actor_id":str(self.owner.pk),"connection_id":str(row.pk),"credential_version":1,"connection_updated_at":row.updated_at.isoformat(),"tld":".com",
               "currency":"USD","registration_cost":"10.00","renewal_cost":"12.00","registration_terms":[1,2,3,5]}
        draft={"registration":{"1":"18430.50","2":"36861.00","3":"37000.00","5":"90000.00","10":"200000.00"},
               "renewal":{"1":"19000.00","2":"38000.00","3":None,"5":None,"10":None},
               "transfer_price":None,"description":"Commercial fixture","markup_rule":None}
        body={"action":"publish","tld":".com","expected_revision":1,"confirm_password":PASSWORD,"totp_code":"123456",
              "supplier_connection_id":str(row.pk),"supplier_currency":"USD","ngn_per_supplier_unit":"1500","pricing_mode":"fixed","draft_prices":draft}
        with patch("domains.commercial_pricing.fresh_publication_quote",return_value=proof) as vendor:
            res=self.client.post(URL+"publication/",body,format="json")
            self.assertEqual(res.status_code,200,res.data)
            self.assertEqual(res.data["published_prices"]["registration"],"18430.50")
            self.assertEqual(res.data["published_registration_terms"],{"2":"36861.00","5":"90000.00"})
            self.assertEqual(res.data["registration"]["3"],"37000.00")
            public = self.client.get("/api/storefront/domains/prices/")
            self.assertEqual(public.status_code, 200)
            self.assertEqual(public["Cache-Control"], "no-store")
            published = next(item for item in public.data["tlds"] if item["tld"] == ".com")
            self.assertEqual(published["registration_price"], "18430.50")
            self.assertEqual(published["renewal_price"], "19000.00")
            self.assertEqual(published["registration_terms"], {"2": "36861.00", "5": "90000.00"})
            self.assertIsNone(published["transfer_price"])
            self.assertNotIn("supplier", str(public.data))
            self.assertEqual(self.client.post(URL+"publication/",body,format="json").status_code,409)
            vendor.assert_called_once()

    def test_namecheap_publication_uses_exact_term_cost_ceiling(self):
        self.assertEqual(self.client.post(URL,payload(tld=".com"),format="json").status_code,200)
        row=IntegrationConnection.objects.create(adapter_key="namecheap",label="Live fixture",environment="live",state="draft",current_version=1,created_by=self.owner)
        IntegrationCredentialVersion.objects.create(connection=row,version=1,key_id="v1",ciphertext="synthetic")
        proof={"actor_id":str(self.owner.pk),"connection_id":str(row.pk),"credential_version":1,"connection_updated_at":row.updated_at.isoformat(),"tld":".com",
               "currency":"USD","registration_cost":"10.00","renewal_cost":"12.00","registration_terms":[1,2,3],
               "registration_term_costs":{"2":"25.00","3":"35.00"},"transfer_cost":"11.00"}
        draft={"registration":{"1":"18430.50","2":"36861.00","3":"55000.00","5":"90000.00","10":None},
               "renewal":{"1":"19000.00","2":None,"3":None,"5":None,"10":None},
               "transfer_price":"18000.00","description":"Commercial fixture","markup_rule":None}
        body={"action":"publish","tld":".com","expected_revision":1,"confirm_password":PASSWORD,"totp_code":"123456",
              "supplier_connection_id":str(row.pk),"supplier_currency":"USD","ngn_per_supplier_unit":"1500","pricing_mode":"fixed","draft_prices":draft}
        with patch("domains.commercial_pricing.fresh_publication_quote",return_value=proof):
            res=self.client.post(URL+"publication/",body,format="json")
        self.assertEqual(res.status_code,200,res.data)
        self.assertEqual(res.data["published_registration_terms"],{"3":"55000.00"})
        rate=TLDPricing.objects.get(tld=".com")
        self.assertEqual(rate.metadata["published_registrar_cost_v1"]["registration_term_costs"],{"3":"35.00"})
        self.assertEqual(rate.transfer_price,Decimal("18000.00"))

    def test_reviewed_registrar_bulk_import_preserves_existing(self):
        from .public_registrar import LIVE_AVAILABILITY_ADAPTERS
        connection=IntegrationConnection.objects.create(adapter_key="cloudflare-registrar-live",label="Cloudflare fixture",
            environment="live",state="draft",current_version=1,created_by=self.owner)
        TLDPricing.objects.create(tld=".com",status="active",register_price="19000.00",renewal_price="20000.00",transfer_price="21000.00")
        auth={"confirm_password":PASSWORD,"totp_code":"123456"}
        def query(row,credentials,name):
            self.assertTrue(name.endswith(".net"))
            return {"name":name,"registrable":True,"currency":"USD","registration_cost":"10.00","renewal_cost":"12.00"}
        with patch("domains.commercial_pricing.ready",return_value=True),patch("domains.commercial_pricing.check_mutation"),patch("domains.commercial_pricing.pricing_token",return_value="synthetic"),patch.dict(LIVE_AVAILABILITY_ADAPTERS,{"cloudflare-registrar-live":query}):
            preview=self.client.post(URL+"import/",{"action":"catalogue","connection_id":str(connection.pk),"policy_revision":0,**auth},format="json")
            self.assertEqual(preview.status_code,200,preview.data)
            self.assertEqual(preview.data["existing_skipped"],1)
            self.assertEqual([x["tld"] for x in preview.data["results"]],[".net"])
            committed=self.client.post(URL+"import/",{"action":"commit","quote":preview.data["quote"],"ngn_per_supplier_unit":"1500",**auth},format="json")
            self.assertEqual(committed.status_code,200,committed.data)
        self.assertEqual(TLDPricing.objects.get(tld=".net").status,"inactive")
        self.assertEqual(TLDPricing.objects.get(tld=".com").register_price,Decimal("19000.00"))



    def test_opensrs_bulk_import_only_creates_new_drafts(self):
        row=IntegrationConnection.objects.create(adapter_key="opensrs",label="OpenSRS fixture",
            environment="live",state="draft",current_version=1,created_by=self.owner)
        TLDPricing.objects.create(tld=".com",status="active",register_price="19000.00",renewal_price="20000.00",transfer_price="21000.00")
        auth={"confirm_password":PASSWORD,"totp_code":"123456"}
        costs={"currency":"USD","registration_cost":"10.00","renewal_cost":"12.00","transfer_cost":"11.00"}
        def read(public,secret,name):
            self.assertNotEqual(name.rsplit(".",1)[-1],"com")
            return costs
        with patch("domains.commercial_pricing.ready",return_value=True),patch("domains.commercial_pricing.check_mutation"),patch("domains.commercial_pricing.pricing_token",return_value="synthetic"),patch("domains.commercial_pricing.opensrs_price_inventory",side_effect=read) as vendor:
            preview=self.client.post(URL+"import/",{"action":"catalogue","connection_id":str(row.pk),"policy_revision":0,**auth},format="json")
            self.assertEqual(preview.status_code,200,preview.data)
            self.assertEqual(preview.data["supplier_currency"],"USD")
            self.assertGreater(len(preview.data["results"]),1)
            count=len(preview.data["results"])
            committed=self.client.post(URL+"import/",{"action":"commit","quote":preview.data["quote"],"ngn_per_supplier_unit":"1500",**auth},format="json")
            self.assertEqual(committed.status_code,200,committed.data)
            self.assertEqual(vendor.call_count,count)
        self.assertEqual(TLDPricing.objects.filter(status="inactive").count(),count)
        self.assertEqual(TLDPricing.objects.get(tld=".com").register_price,Decimal("19000.00"))
