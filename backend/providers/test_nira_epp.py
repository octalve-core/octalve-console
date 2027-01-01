import struct
from unittest.mock import patch
from xml.etree import ElementTree as ET

from django.test import SimpleTestCase
from . import nira_epp as epp


class RegistrySocket:
    def __init__(self, *, success=True, tx_match=True):
        self.success=success
        self.tx_match=tx_match
        self.sent=[]
        self.data=self.frame('<greeting><svcMenu><version>1.0</version><lang>en</lang><objURI>'+epp.DOMAIN+'</objURI></svcMenu></greeting>')

    @staticmethod
    def frame(body):
        xml=('<epp xmlns="'+epp.EPP+'">'+body+'</epp>').encode()
        return struct.pack("!I",len(xml)+4)+xml

    def __enter__(self):return self
    def __exit__(self,*args):pass
    def settimeout(self,value):pass
    def recv(self,n):
        chunk,self.data=self.data[:min(n,7)],self.data[min(n,7):]
        return chunk
    def sendall(self,frame):
        command=ET.fromstring(frame[4:]).find(epp._tag("command"))
        op=list(command)[0].tag
        tx=command.findtext(epp._tag("clTRID"))
        self.sent.append(op)
        code="1500" if op==epp._tag("logout") else "1000"
        result = ""
        if op == epp._tag("check"):
            result = ('<resData><chkData xmlns="'+epp.DOMAIN+'"><cd><name avail="1">'+
                      getattr(self, "checked", "example.com.ng")+'</name></cd></chkData></resData>')
        if not self.success: code="2200"
        self.data=self.frame('<response><result code="'+code+'"><msg>test</msg></result>'+result+'<trID><clTRID>'+
            (tx if self.tx_match else "wrong")+'</clTRID><svTRID>registry-test</svTRID></trID></response>')


class EPPTests(SimpleTestCase):
    settings={"registry_host":"registry.example.net","registrar_id":"approved-account"}
    secrets={"registry_password":"synthetic-password"}

    @patch.dict("os.environ",{"CLOUD_NIRA_EPP_LIVE_HOST":"registry.example.net"})
    def test_exact_environment_and_session(self):
        sock=RegistrySocket()
        with patch.object(epp,"_connect",return_value=sock):
            result=epp.verify_access(self.settings,self.secrets,"live")
        self.assertEqual(sock.sent,[epp._tag("login"),epp._tag("logout")])
        self.assertTrue(result["authenticated"])
        self.assertFalse(result["execution_enabled"])
        with patch.object(epp,"_connect") as connect:
            with self.assertRaises(epp.EPPUnavailable):epp.verify_access(self.settings,self.secrets,"test")
            connect.assert_not_called()

    @patch.dict("os.environ",{"CLOUD_NIRA_EPP_LIVE_HOST":"registry.example.net"})
    def test_bad_response_or_wrong_transaction_never_verified(self):
        for sock in (RegistrySocket(success=False),RegistrySocket(tx_match=False)):
            with patch.object(epp,"_connect",return_value=sock),self.assertRaises(epp.EPPUnavailable):
                epp.verify_access(self.settings,self.secrets,"live")

    @patch.dict("os.environ",{"CLOUD_NIRA_EPP_LIVE_HOST":"registry.example.net"})
    def test_host_rebinding_is_denied(self):
        with patch.object(epp.socket,"getaddrinfo",return_value=[(2,1,6,"",("127.0.0.1",700))]),self.assertRaises(epp.EPPUnavailable):
            epp.verify_access(self.settings,self.secrets,"live")
        with patch.object(epp,"_connect") as connect:
            with self.assertRaises(epp.EPPUnavailable):
                epp.verify_access({**self.settings,"registry_host":"other.example.net"},self.secrets,"live")
            connect.assert_not_called()

    @patch.dict("os.environ",{"CLOUD_NIRA_EPP_LIVE_HOST":"registry.example.net"})
    def test_read_only_domain_check_is_scoped_and_correlated(self):
        sock = RegistrySocket()
        with patch.object(epp, "_connect", return_value=sock):
            reply=epp.verify_access(self.settings, self.secrets, "live", domain="example.com.ng")
        self.assertTrue(reply["available"])
        self.assertFalse(reply["execution_enabled"])
        self.assertEqual(sock.sent,[epp._tag(x) for x in ("login","check","logout")])
        with patch.object(epp,"_connect",return_value=RegistrySocket()),self.assertRaises(epp.EPPUnavailable):
            epp.verify_access(self.settings, self.secrets, "live", domain="other.ng")
        with patch.object(epp,"_connect") as conn,self.assertRaises(epp.EPPUnavailable):
            epp.verify_access(self.settings, self.secrets, "live", domain="outside.example")
        conn.assert_not_called()
