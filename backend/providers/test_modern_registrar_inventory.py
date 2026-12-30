from unittest.mock import patch
from django.test import SimpleTestCase

from providers.connection_verification import ProviderReadbackFailed
from providers.modern_registrar_inventory import (
    _spaceship_price, _dynadot_inventory, dynadot_balances, price_inventory, verify_access,
)


def term(regular, final="1.00", currency="USD"):
    return {"period": {"value": 1, "unit": "y"}, "priceInDefaultCurrency": {
        "regularPrice": {"amount": regular, "currency": currency},
        "finalPrice": {"amount": final, "currency": currency},
    }}


def spaceship(tld):
    return {"tld": tld, "prices": {"register":[term("9.98")], "renew":[term("10.98")],
                                  "transfer":[term("0.00")]}}


class ModernRegistrarInventoryTests(SimpleTestCase):
    def test_regular_not_promotional_and_zero_transfer_not_invented(self):
        self.assertEqual(_spaceship_price(spaceship("com")), {
            "currency":"USD", "registration_cost":"9.98", "renewal_cost":"10.98"})
        invalid = spaceship("com")
        invalid["prices"]["renew"] = [term("10.98", currency="GBP")]
        with self.assertRaises(ProviderReadbackFailed):
            _spaceship_price(invalid)

    def test_catalogue_import_across_120_extensions(self):
        items = [spaceship("tld"+str(i)) for i in range(126)]
        def page(adapter, credentials, path, params=None, **kwargs):
            return {"items":items[params["skip"]:params["skip"]+25], "total":len(items)}
        with patch("providers.modern_registrar_inventory._get", side_effect=page) as get:
            result = price_inventory("spaceship", {}, exclude={".tld0"})
        self.assertEqual(len(result),125)
        self.assertEqual(get.call_count,6)
        self.assertNotIn(".tld0",result)

    def test_dynadot_sale_and_term_safeguards(self):
        item = {"Tld":"com","OnSale":"No","minDuration":1,"maxDuration":10,
                "Price":{"Unit":"(Price/1 year)","Register":"10.00","Renew":"11.00","Transfer":"0.00"}}
        data = {"TldPriceResponse":{"ResponseCode":0,"Status":"success","Currency":"USD",
            "TldPrice":[item,{**item,"Tld":"net","OnSale":"Yes"},{**item,"Tld":"ai","minDuration":2}]}}
        self.assertEqual(_dynadot_inventory(data), {".com":{"currency":"USD",
            "registration_cost":"10.00","renewal_cost":"11.00"}})

    def test_balance_exact_and_unknown_not_zero(self):
        data = {"GetAccountBalanceResponse":{"ResponseCode":0,"Status":"success",
                    "BalanceList":[{"Currency":"USD","Amount":"0.00"},{"Currency":"EUR","Amount":"12.34"}]}}
        with patch("providers.modern_registrar_inventory._get",return_value=data):
            self.assertEqual(dynadot_balances({}),{"USD":"0.00","EUR":"12.34"})
        with self.assertRaises(ProviderReadbackFailed):
            verify_access("spaceship",{},"test")
        with patch("providers.modern_registrar_inventory.price_inventory"):
            self.assertFalse(verify_access("spaceship",{},"live")["balance_supported"])

    def test_fixed_origin_tls_and_no_redirects(self):
        import json
        from unittest.mock import MagicMock
        from providers.modern_registrar_inventory import _get
        session = MagicMock()
        response = session.get.return_value.__enter__.return_value
        response.status_code = 200
        response.headers = {}
        response.iter_content.return_value = [json.dumps(spaceship("com")).encode()]
        credentials = {"api_key":"fixture-key-only","api_secret":"fixture-secret-only"}
        self.assertEqual(_get("spaceship",credentials,"/tlds/com/pricing",
                              session_factory=lambda:session)["tld"],"com")
        session.get.assert_called_once_with("https://spaceship.dev/api/v1/tlds/com/pricing",params=None,
            headers={"X-API-Key":"fixture-key-only","X-API-Secret":"fixture-secret-only","Accept":"application/json"},
            timeout=(3,8),verify=True,allow_redirects=False,stream=True)
        self.assertFalse(session.trust_env)
        response.status_code = 302
        with self.assertRaises(ProviderReadbackFailed):
            _get("spaceship",credentials,"/tlds/com/pricing",session_factory=lambda:session)
        with self.assertRaises(ProviderReadbackFailed):
            _get("dynadot",credentials,"register",session_factory=lambda:session)


class CommercialRegistrarTests(SimpleTestCase):
    def test_orders_must_match_the_exact_domain_and_action(self):
        from providers.opensrs_execution import OpenSRS
        from providers.registrar_execution import Dynadot, Spaceship
        registrar = OpenSRS({}, {})
        order = {"domain": "example.com", "id": "7", "reg_type": "transfer", "status": "pending"}
        with patch.object(registrar, "call", return_value={"field_hash": order}):
            self.assertFalse(registrar.complete("example.com", {"id": "7"}, "transfer"))
            order["status"] = "completed"
            self.assertTrue(registrar.complete("example.com", {"id": "7"}, "transfer"))
            for name, action in (("other.net", "transfer"), ("example.com", "register")):
                with self.assertRaises(ProviderReadbackFailed):
                    registrar.complete(name, {"id": "7"}, action)
        api = Spaceship({}, {})
        with patch.object(api, "call", return_value={"status": "pending"}) as call:
            self.assertFalse(api.complete("example.net", {"id": "7"}, "register"))
            call.assert_called_once_with("/async-operations/7")
            with self.assertRaises(ProviderReadbackFailed):
                api.complete("example.net", {"id": "/other"}, "register")
        api = Dynadot({}, {})
        item = {"ItemName": "example.com", "ItemTypeName": "Transfer Away", "ItemStatus": "Completed"}
        with patch.object(api, "call", return_value={"OrderStatus": {"OrderId": 7, "OrderStatus": "Completed", "ItemList": [item]}}):
            self.assertFalse(api.complete("example.com", {"id": "7"}, "transfer"))
            item["ItemTypeName"] = "Domain Transfer"
            self.assertTrue(api.complete("example.com", {"id": "7"}, "transfer"))
