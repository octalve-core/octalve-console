from decimal import Decimal
from unittest.mock import MagicMock, patch
from django.test import SimpleTestCase
from .connection_verification import ProviderReadbackFailed
from .namecheap_live import Namecheap, validate_contact


class NamecheapLiveTests(SimpleTestCase):
    def setUp(self):
        self.session = MagicMock()
        self.adapter = Namecheap({"api_username":"merchant","client_ip":"8.8.8.8"},
                                 "fixture-not-real-key", session_factory=lambda:self.session)
        self.contact = {"email":"client@example.test","phone":"+234.8012345678",
            "postal_info":{"name":"Example Registrant","address":{"street":"Fixture Road","city":"Abuja",
            "state":"FCT","country_code":"NG","postal_code":"900001"}}}
        self.ns = ["dns1.example.test","dns2.example.test"]

    def response(self, command, body):
        r=self.session.post.return_value.__enter__.return_value
        r.status_code=200;r.headers={}
        r.iter_content.return_value=[('<ApiResponse Status="OK"><Errors/><CommandResponse Type="'+command+'">'+body+'</CommandResponse></ApiResponse>').encode()]

    def test_registration_form_and_exact_receipt(self):
        self.response("namecheap.domains.create", '<DomainCreateResult Domain="alpha.com" Registered="true" NonRealTimeDomain="false" ChargedAmount="10.20" DomainID="1" OrderID="2" TransactionID="3"/>')
        result=self.adapter.register("alpha.com",self.contact,self.ns,"10.20")
        self.assertEqual(result["domain_id"],"1")
        args=self.session.post.call_args
        self.assertEqual(args.args,("https://api.namecheap.com/xml.response",))
        self.assertFalse(args.kwargs["allow_redirects"])
        self.assertTrue(args.kwargs["verify"])
        self.assertNotIn("params",args.kwargs)
        self.assertEqual(args.kwargs["data"]["Years"],"1")
        self.assertEqual(args.kwargs["data"]["RegistrantEmailAddress"],self.contact["email"])
        self.assertEqual(args.kwargs["data"]["Nameservers"],",".join(self.ns))
        self.assertEqual(args.kwargs["data"]["WGEnabled"],"yes")
        with self.assertRaises(ProviderReadbackFailed):
            self.adapter.register("alpha.com",self.contact,self.ns,"10.00")
        with self.assertRaises(ProviderReadbackFailed):
            self.adapter.register("other.com",self.contact,self.ns,"10.20")

    def test_quote_excludes_premium_and_includes_fee(self):
        self.response("namecheap.domains.check",'<DomainCheckResult Domain="alpha.com" Available="true" ErrorNo="0" IsPremiumName="false" EapFee="0" IcannFee="0"/>')
        with patch("providers.namecheap_live.namecheap_price_inventory",return_value={"currency":"USD","registration_cost":"10.00","renewal_cost":"12.00"}) as price:
            result=self.adapter.live_domain_check("alpha.com")
            self.assertEqual(result["registration_cost"],"10.20")
            self.assertEqual(result["renewal_cost"],"12.20")
            self.response("namecheap.domains.check",'<DomainCheckResult Domain="alpha.com" Available="true" ErrorNo="0" IsPremiumName="true" EapFee="0" IcannFee="0"/>')
            self.assertFalse(self.adapter.live_domain_check("alpha.com")["registrable"])
            price.assert_called_once()

    def test_partial_resource_identity_and_invalid_contact_are_refused(self):
        self.response("namecheap.domains.getList",'<DomainGetListResult><Domain ID="1" Name="alpha.com" User="merchant" Created="12/29/2026" Expires="12/29/2027" IsExpired="false" AutoRenew="true" IsPremium="false"/></DomainGetListResult><Paging><TotalItems>1</TotalItems><CurrentPage>1</CurrentPage></Paging>')
        with self.assertRaises(ProviderReadbackFailed):
            self.adapter.domain_details("alpha.com","1",self.contact)
        self.assertEqual(self.session.post.call_count,1)
        with self.assertRaises(ProviderReadbackFailed):
            validate_contact({**self.contact,"postal_info":{**self.contact["postal_info"],"name":"Single"}})

    def test_renewal_receipt_requires_exact_id_and_charge(self):
        self.response("namecheap.domains.renew",'<DomainRenewResult DomainName="alpha.com" DomainID="1" Renew="true" ChargedAmount="12.20" OrderID="2" TransactionID="3"/>')
        self.assertEqual(self.adapter.renew("alpha.com","1",Decimal("12.20"))["transaction_id"],"3")
        with self.assertRaises(ProviderReadbackFailed):
            self.adapter.renew("alpha.com","2",Decimal("12.20"))
