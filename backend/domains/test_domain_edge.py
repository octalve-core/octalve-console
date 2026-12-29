from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from . import domain_edge as edge
from .models import Domain


class EdgeContractTests(SimpleTestCase):
    def test_destination_is_fixed_https_not_open_redirect_or_private_literal(self):
        self.assertEqual(edge.destination("https://good.example.com/path?x=1","my.example.net"),
                         "https://good.example.com/path?x=1")
        for value in ("http://good.example.com","https://127.0.0.1/","https://localhost/",
                      "https://octalve.cloud/login","https://good.example.com@evil.example.net/",
                      "https://my.example.net","https://good.example.com:8443/",
                      "https://good.example.com/\r\nLocation:evil"):
            with self.assertRaises(ValueError):edge.destination(value,"my.example.net")

    def test_two_resolvers_exact_addresses(self):
        token="octalve-edge="+"a"*48
        def query(server,name,kind):
            return ['"'+token+'"'] if kind==16 else ["8.8.8.8"] if kind==1 else []
        with patch.object(edge,"_query",side_effect=query):
            self.assertTrue(edge.verify_dns("my.example.net",token,{1:"8.8.8.8"}))
            self.assertFalse(edge.verify_dns("my.example.net",token,{1:"1.1.1.1"}))


@patch.dict("os.environ",{"CLOUD_DOMAIN_EDGE_ENABLED":"1","CLOUD_DOMAIN_EDGE_IPV4":"8.8.8.8","CLOUD_DOMAIN_EDGE_IPV6":""})
class EdgeOwnerTests(TestCase):
    def setUp(self):
        users=get_user_model()
        self.user=users.objects.create_user(email="edge-owner@example.test",username="edge-owner",role="client",password="SyntheticPassword123!",email_verified_at=timezone.now())
        self.other=users.objects.create_user(email="edge-other@example.test",username="edge-other",role="client",password="SyntheticPassword123!",email_verified_at=timezone.now())
        self.domain=Domain.objects.create(client=self.user,domain_name="my.example.net",tld=".net",status="active",expiry_date=timezone.now()+timedelta(days=30))
        self.path=f"/api/domains/domains/{self.domain.pk}/website/"
        self.api=APIClient()

    def test_owner_proof_password_and_revocation(self):
        configure={"action":"configure","mode":"forwarding","destination":"https://good.example.com","password":"SyntheticPassword123!"}
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.post(self.path,configure,format="json").status_code,404)
        self.api.force_authenticate(self.user)
        with patch.object(edge,"_spend",return_value=0):
            self.assertEqual(self.api.post(self.path,{**configure,"password":"wrong"},format="json").status_code,403)
            result=self.api.post(self.path,configure,format="json")
            self.assertEqual(result.status_code,200,result.data)
            self.assertFalse(result.data["active"])
            with patch.object(edge,"verify_dns",return_value=True):
                result=self.api.post(self.path,{"action":"verify","password":"SyntheticPassword123!"},format="json")
            self.assertEqual(result.status_code,200,result.data)
            self.assertTrue(result.data["active"])
            self.domain.refresh_from_db()
            self.assertTrue(edge.active(self.domain))
            self.domain.client=self.other
            self.domain.save(update_fields=["client"])
            self.assertFalse(edge.active(self.domain))
