import base64
from os import environ
from unittest import TestCase, mock

from nfelib.nfe.bindings.v4_0.cons_stat_serv_v4_00 import ConsStatServ
from nfelib.nfe.bindings.v4_0.leiaute_cons_stat_serv_v4_00 import TconsStatServXServ
from nfelib.nfe.bindings.v4_0.leiaute_nfe_v4_00 import Tamb as NFeTamb
from nfelib.nfe.bindings.v4_0.leiaute_nfe_v4_00 import TcodUfIbge as NFeTcodUfIbge
from nfelib.nfe.bindings.v4_0.ret_cons_stat_serv_v4_00 import RetConsStatServ
from requests.exceptions import RequestException
from xsdata.exceptions import ParserError
from xsdata.formats.dataclass.transports import DefaultTransport

from brazil_fiscal_client.fiscal_client import (
    ClientValueError,
    FiscalClient,
    Tamb,
    TcodUfIbge,
)
from tests.fixtures.nfestatusservico4 import NfeStatusServico4SoapNfeStatusServicoNf

response = """<?xml version="1.0" encoding="utf-8"?>
<soap:Envelope
    xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"
    xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
    xmlns:xsd="http://www.w3.org/2001/XMLSchema">
    <soap:Body>
        <nfeResultMsg xmlns="http://www.portalfiscal.inf.br/nfe/wsdl/NFeStatusServico4">
            <retConsStatServ versao="4.00" xmlns="http://www.portalfiscal.inf.br/nfe">
                <tpAmb>2</tpAmb>
                <verAplic>SVRS202401251654</verAplic>
                <cStat>107</cStat>
                <xMotivo>Servico SVC em Operacao</xMotivo>
                <cUF>42</cUF>
                <dhRecbto>2024-03-31T00:19:52-03:00</dhRecbto><tMed>1</tMed>
           </retConsStatServ>
        </nfeResultMsg>
    </soap:Body>
</soap:Envelope>
"""

# Mock SOAP 1.2 response with the same inner content as the SOAP 1.1 'response'
response_soap12 = """<?xml version="1.0" encoding="utf-8"?>
<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope"
    xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
    xmlns:xsd="http://www.w3.org/2001/XMLSchema">
    <soap:Body>
        <nfeResultMsg xmlns="http://www.portalfiscal.inf.br/nfe/wsdl/NFeStatusServico4">
            <retConsStatServ versao="4.00" xmlns="http://www.portalfiscal.inf.br/nfe">
                <tpAmb>2</tpAmb>
                <verAplic>SVRS202401251654</verAplic>
                <cStat>107</cStat>
                <xMotivo>Servico SVC em Operacao</xMotivo>
                <cUF>42</cUF>
                <dhRecbto>2024-03-31T00:19:52-03:00</dhRecbto>
                <tMed>1</tMed>
           </retConsStatServ>
        </nfeResultMsg>
    </soap:Body>
</soap:Envelope>
"""

# Define namespaces as bytes for checking request data
SOAP11_ENV_NS = "http://schemas.xmlsoap.org/soap/envelope/"
SOAP12_ENV_NS = "http://www.w3.org/2003/05/soap-envelope"


class FiscalClientTests(TestCase):
    def test__init__(self):
        client = FiscalClient(
            ambiente=Tamb.DEV,
            uf=TcodUfIbge.SC,
            versao="4.00",
            pkcs12_data=b"fake_cert",
            pkcs12_password="123456",
            fake_certificate=True,
        )
        self.assertEqual(client.uf, "42")
        self.assertEqual(client.ambiente, "2")
        self.assertEqual(client.pkcs12_data, b"fake_cert")
        self.assertEqual(client.pkcs12_password, "123456")
        self.assertIs(client.parser.context, client.serializer.context)

    @mock.patch.object(DefaultTransport, "post")
    def test_send_with_instance_object(self, mock_post):
        mock_post.return_value = response.encode()

        client = FiscalClient(
            ambiente=Tamb.DEV,
            uf=TcodUfIbge.SC,
            versao="4.00",
            pkcs12_data=b"fake_cert",
            pkcs12_password="123456",
            fake_certificate=True,
            service="nfe",
        )

        result = client.send(
            NfeStatusServico4SoapNfeStatusServicoNf,
            "https://nfe-homologacao.svrs.rs.gov.br/ws/NfeStatusServico/NfeStatusServico4.asmx",
            {
                "Body": {
                    "nfeDadosMsg": {
                        "content": [
                            ConsStatServ(
                                tpAmb=NFeTamb.VALUE_2,
                                cUF=NFeTcodUfIbge.VALUE_42,
                                xServ=TconsStatServXServ.STATUS,
                                versao="4.00",
                            ),
                        ]
                    }
                }
            },
        )

        self.assertIsInstance(result.body.nfeResultMsg.content[0], RetConsStatServ)
        self.assertEqual(result.body.nfeResultMsg.content[0].cStat, "107")

    def test_send_with_real_certificate(self):
        if not environ.get("CERT_FILE"):
            return
        with open(environ["CERT_FILE"], "rb") as buffer:
            pkcs12_data = buffer.read()

        client = FiscalClient(
            ambiente=Tamb.DEV,
            uf=TcodUfIbge.SC,
            versao="4.00",
            pkcs12_data=pkcs12_data,
            pkcs12_password=environ["CERT_PASSWORD"],
            service="nfe",
        )

        result = client.send(
            NfeStatusServico4SoapNfeStatusServicoNf,
            "https://nfe-homologacao.svrs.rs.gov.br/ws/NfeStatusServico/NfeStatusServico4.asmx",
            {
                "Body": {
                    "nfeDadosMsg": {
                        "content": [
                            ConsStatServ(
                                tpAmb=NFeTamb.VALUE_2,
                                cUF=NFeTcodUfIbge.VALUE_42,
                                xServ=TconsStatServXServ.STATUS,
                                versao="4.00",
                            ),
                        ]
                    }
                }
            },
        )

        self.assertIsInstance(result.body.nfeResultMsg.content[0], RetConsStatServ)
        self.assertEqual(result.body.nfeResultMsg.content[0].cStat, "107")

    def test_invalid_ambiente(self):
        with self.assertRaises(ValueError):
            FiscalClient(
                ambiente="3",  # Invalid ambiente
                uf="42",
                versao="4.00",
                pkcs12_data=b"fake_cert",
                pkcs12_password="123456",
                fake_certificate=True,
            )

    def test_network_error(self):
        client = FiscalClient(
            ambiente=Tamb.DEV,
            uf=TcodUfIbge.SC,
            versao="4.00",
            pkcs12_data=b"fake_cert",
            pkcs12_password="123456",
            fake_certificate=True,
        )
        with self.assertRaises(RequestException):
            client.send(
                NfeStatusServico4SoapNfeStatusServicoNf,
                "https://invalid-url",  # Invalid URL
                {
                    "Body": {
                        "nfeDadosMsg": {
                            "content": [
                                ConsStatServ(
                                    tpAmb=NFeTamb.VALUE_2,
                                    cUF=NFeTcodUfIbge.VALUE_42,
                                    xServ=TconsStatServXServ.STATUS,
                                    versao="4.00",
                                )
                            ]
                        }
                    }
                },
            )

    def test_wrapped_response_aliases(self):
        client = FiscalClient(
            ambiente=Tamb.DEV,
            versao="4.00",
            pkcs12_data=b"fake_cert",
            pkcs12_password="123456",
            fake_certificate=True,
            wrap_response=True,
        )

        with mock.patch.object(
            DefaultTransport, "post", return_value=response.encode()
        ):
            payload_obj = ConsStatServ(
                tpAmb=NFeTamb.VALUE_2,
                cUF=NFeTcodUfIbge.VALUE_42,
                xServ=TconsStatServXServ.STATUS,
                versao="4.00",
            )
            wrapped_payload = {"Body": {"nfeDadosMsg": {"content": [payload_obj]}}}
            result = client.send(
                action_class=NfeStatusServico4SoapNfeStatusServicoNf,
                location="http://fake.location.com/service",
                wrapped_obj=wrapped_payload,
            )

        self.assertIs(result.envio_raiz, result.request_obj)
        self.assertIs(result.envio_xml, result.request_xml)
        self.assertIs(result.resposta, result.response_obj)
        self.assertIs(result.retorno, result.response)
        self.assertEqual(
            result.retorno.text.splitlines()[0],
            '<?xml version="1.0" encoding="utf-8"?>',
        )

    def test_repr_with_no_uf(self):
        client = FiscalClient(
            ambiente=Tamb.DEV,
            versao="4.00",
            pkcs12_data=b"fake_cert",
            pkcs12_password="123456",
            fake_certificate=True,
        )

        self.assertIn("uf=None", repr(client))

    @mock.patch.object(DefaultTransport, "post")
    def test_send_force_soap12_request(self, mock_post):
        """Verify request uses SOAP 1.2 when soap12_envelope=True."""
        mock_post.return_value = response_soap12.encode()  # Return SOAP 1.2 response

        client = FiscalClient(
            ambiente=Tamb.DEV,
            uf=TcodUfIbge.SC,
            versao="4.00",
            pkcs12_data=b"fake_cert",
            pkcs12_password="123456",
            fake_certificate=True,
            service="nfe",
            soap12_envelope=True,  # Force SOAP 1.2 request
        )
        payload_obj = ConsStatServ(  # Use the inner content object
            tpAmb=NFeTamb.VALUE_2,
            cUF=NFeTcodUfIbge.VALUE_42,
            xServ=TconsStatServXServ.STATUS,
            versao="4.00",
        )
        wrapped_payload = {"Body": {"nfeDadosMsg": {"content": [payload_obj]}}}

        result = client.send(
            action_class=NfeStatusServico4SoapNfeStatusServicoNf,
            location="http://fake.location.com/service",
            wrapped_obj=wrapped_payload,
        )

        # Check that the *request* sent used SOAP 1.2 namespace
        mock_post.assert_called_once()
        sent_data = mock_post.call_args.kwargs.get("data", b"").decode()
        self.assertIn(
            SOAP12_ENV_NS, sent_data, "SOAP 1.2 Namespace not found in request"
        )
        self.assertNotIn(
            SOAP11_ENV_NS, sent_data, "SOAP 1.1 Namespace unexpectedly found in request"
        )

        # Check that the result (from a SOAP 1.2 response fixed during parsing) is correct
        self.assertIsInstance(result.body.nfeResultMsg.content[0], RetConsStatServ)
        self.assertEqual(result.body.nfeResultMsg.content[0].cStat, "107")

    @mock.patch.object(DefaultTransport, "post")
    def test_send_default_soap11_request(self, mock_post):
        """Verify request uses SOAP 1.1 by default."""
        mock_post.return_value = response.encode()  # Return SOAP 1.1 response

        client = FiscalClient(
            ambiente=Tamb.DEV,
            uf=TcodUfIbge.SC,
            versao="4.00",
            pkcs12_data=b"fake_cert",
            pkcs12_password="123456",
            fake_certificate=True,
            service="nfe",
        )
        payload_obj = ConsStatServ(
            tpAmb=NFeTamb.VALUE_2,
            cUF=NFeTcodUfIbge.VALUE_42,
            xServ=TconsStatServXServ.STATUS,
            versao="4.00",
        )
        wrapped_payload = {"Body": {"nfeDadosMsg": {"content": [payload_obj]}}}

        result = client.send(
            action_class=NfeStatusServico4SoapNfeStatusServicoNf,
            location="http://fake.location.com/service",
            wrapped_obj=wrapped_payload,
        )

        # Check that the *request* sent used SOAP 1.1 namespace
        mock_post.assert_called_once()
        sent_data = mock_post.call_args.kwargs.get("data", b"").decode()
        # Check based on prefix and namespace presence
        self.assertIn(
            'xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"', sent_data
        )
        self.assertIn("<soapenv:Envelope", sent_data)
        self.assertNotIn(SOAP12_ENV_NS, sent_data)

        # Check result
        self.assertIsInstance(result.body.nfeResultMsg.content[0], RetConsStatServ)
        self.assertEqual(result.body.nfeResultMsg.content[0].cStat, "107")

    @mock.patch.object(DefaultTransport, "post")
    def test_send_handles_soap12_response_by_default(self, mock_post):
        """Verify client handles SOAP 1.2 response when request was SOAP 1.1 (default)."""
        mock_post.return_value = response_soap12.encode()  # Return SOAP 1.2

        client = FiscalClient(
            ambiente=Tamb.DEV,
            uf=TcodUfIbge.SC,
            versao="4.00",
            pkcs12_data=b"fake_cert",
            pkcs12_password="123456",
            fake_certificate=True,
            service="nfe",
        )
        payload_obj = ConsStatServ(
            tpAmb=NFeTamb.VALUE_2,
            cUF=NFeTcodUfIbge.VALUE_42,
            xServ=TconsStatServXServ.STATUS,
            versao="4.00",
        )
        wrapped_payload = {"Body": {"nfeDadosMsg": {"content": [payload_obj]}}}

        # Send default (SOAP 1.1 request)
        result = client.send(
            action_class=NfeStatusServico4SoapNfeStatusServicoNf,
            location="http://fake.location.com/service",
            wrapped_obj=wrapped_payload,
        )

        # Check result - parsing should succeed due to response replacement
        self.assertIsInstance(result.body.nfeResultMsg.content[0], RetConsStatServ)
        self.assertEqual(result.body.nfeResultMsg.content[0].cStat, "107")

    @mock.patch.object(DefaultTransport, "post")
    def test_send_raise_on_soap_mismatch(self, mock_post):
        """Verify ParserError is raised when raise_on_soap_mismatch=True and response NS differs."""
        mock_post.return_value = response_soap12.encode()  # Return SOAP 1.2

        client = FiscalClient(
            ambiente=Tamb.DEV,
            uf=TcodUfIbge.SC,
            versao="4.00",
            pkcs12_data=b"fake_cert",
            pkcs12_password="123456",
            fake_certificate=True,
            service="nfe",
        )
        payload_obj = ConsStatServ(
            tpAmb=NFeTamb.VALUE_2,
            cUF=NFeTcodUfIbge.VALUE_42,
            xServ=TconsStatServXServ.STATUS,
            versao="4.00",
        )
        wrapped_payload = {"Body": {"nfeDadosMsg": {"content": [payload_obj]}}}

        # Expect ParserError because response is 1.2 but client expects 1.1 and raise=True
        with self.assertRaises(ParserError) as cm:
            client.send(
                action_class=NfeStatusServico4SoapNfeStatusServicoNf,
                location="http://fake.location.com/service",
                wrapped_obj=wrapped_payload,
                raise_on_soap_mismatch=True,  # Activate the flag
            )
        # Optionally check the error message content
        self.assertIn("Unknown property", str(cm.exception))
        self.assertIn(
            SOAP12_ENV_NS, str(cm.exception)
        )  # Check if error mentions the unexpected NS

    @mock.patch("brazil_fiscal_client.fiscal_client.XSDATA_AVAILABLE", False)
    @mock.patch("requests.Session.post")
    def test_send_without_xsdata_returns_raw_xml(self, mock_post):
        mock_post.return_value = mock.Mock(
            content=response.encode(),
            raise_for_status=mock.Mock(),
        )

        client = FiscalClient(
            ambiente=Tamb.DEV,
            uf=TcodUfIbge.SC,
            versao="4.00",
            pkcs12_data=b"fake_cert",
            pkcs12_password="123456",
            fake_certificate=True,
            service="nfe",
        )

        raw_payload = "<soapenv:Envelope xmlns:soapenv='http://schemas.xmlsoap.org/soap/envelope/'></soapenv:Envelope>"
        result = client.send(
            action_class=None,
            location="https://nfe-homologacao.svrs.rs.gov.br/ws/NfeStatusServico/NfeStatusServico4.asmx",
            wrapped_obj=raw_payload,
        )

        self.assertIn("<soap:Envelope", result)
        self.assertTrue(mock_post.called)

    @mock.patch("brazil_fiscal_client.fiscal_client.XSDATA_AVAILABLE", False)
    def test_prepare_payload_without_xsdata_requires_raw_xml(self):
        client = FiscalClient(
            ambiente=Tamb.DEV,
            uf=TcodUfIbge.SC,
            versao="4.00",
            pkcs12_data=b"fake_cert",
            pkcs12_password="123456",
            fake_certificate=True,
            service="nfe",
        )

        with self.assertRaisesRegex(ClientValueError, "xsdata is not installed"):
            client.prepare_payload({"Body": {}})

    @mock.patch.object(DefaultTransport, "post")
    def test_send_encodes_request_as_utf8(self, mock_post):
        """The request goes on the wire as UTF-8 bytes declared as such.

        A str body is encoded as ISO-8859-1 by http.client while the XML
        declares UTF-8, so SEFAZ reads accented characters wrongly and
        rejects signed documents with cStat 297 (Assinatura difere do
        calculado).
        """
        mock_post.return_value = response.encode()

        client = FiscalClient(
            ambiente=Tamb.DEV,
            uf=TcodUfIbge.SC,
            versao="4.00",
            pkcs12_data=b"fake_cert",
            pkcs12_password="123456",
            fake_certificate=True,
            service="nfe",
        )
        payload_obj = ConsStatServ(
            tpAmb=NFeTamb.VALUE_2,
            cUF=NFeTcodUfIbge.VALUE_42,
            xServ=TconsStatServXServ.STATUS,
            versao="4.00",
        )
        wrapped_payload = {"Body": {"nfeDadosMsg": {"content": [payload_obj]}}}
        # signed content injected verbatim, as nfelib does with an NF-e
        signed_content = "<NFe><xNome>Indústria e Comércio Ltda</xNome></NFe>"

        client.send(
            action_class=NfeStatusServico4SoapNfeStatusServicoNf,
            location="http://fake.location.com/service",
            wrapped_obj=wrapped_payload,
            placeholder_exp=r"<consStatServ.*?</consStatServ>",
            placeholder_content=signed_content,
        )

        sent_data = mock_post.call_args.kwargs["data"]
        self.assertIsInstance(sent_data, bytes)
        self.assertIn(signed_content.encode("utf-8"), sent_data)
        sent_headers = {
            key.lower(): value
            for key, value in mock_post.call_args.kwargs["headers"].items()
        }
        self.assertIn("charset=utf-8", sent_headers["content-type"])

    @mock.patch("brazil_fiscal_client.fiscal_client.XSDATA_AVAILABLE", False)
    @mock.patch("requests.Session.post")
    def test_send_without_xsdata_encodes_request_as_utf8(self, mock_post):
        mock_post.return_value = mock.Mock(
            content=response.encode(),
            raise_for_status=mock.Mock(),
        )

        client = FiscalClient(
            ambiente=Tamb.DEV,
            uf=TcodUfIbge.SC,
            versao="4.00",
            pkcs12_data=b"fake_cert",
            pkcs12_password="123456",
            fake_certificate=True,
            service="nfe",
        )

        raw_payload = (
            "<soapenv:Envelope xmlns:soapenv='http://schemas.xmlsoap.org/soap/envelope/'>"
            "<soapenv:Body><xNome>Indústria e Comércio Ltda</xNome></soapenv:Body>"
            "</soapenv:Envelope>"
        )
        client.send(
            action_class=None,
            location="https://nfe-homologacao.svrs.rs.gov.br/ws/NfeStatusServico/NfeStatusServico4.asmx",
            wrapped_obj=raw_payload,
        )

        sent_data = mock_post.call_args.kwargs["data"]
        self.assertEqual(sent_data, raw_payload.encode("utf-8"))
        self.assertIn(
            "charset=utf-8", mock_post.call_args.kwargs["headers"]["Content-Type"]
        )


class PKCS12NormalizationTests(TestCase):
    """pkcs12_data accepts raw bytes, base64 or a file path (erpbrasil
    Certificado compatibility) while pkcs12_bytes is always the raw PFX."""

    def _make_client(self, pkcs12_data):
        return FiscalClient(
            ambiente=Tamb.DEV,
            uf=TcodUfIbge.SC,
            versao="4.00",
            pkcs12_data=pkcs12_data,
            pkcs12_password="123456",
            fake_certificate=True,
            service="nfe",
        )

    def test_raw_bytes_kept_as_is(self):
        pfx = b"\x30" + b"\x00" * 10  # ASN.1 SEQUENCE first byte
        client = self._make_client(pfx)
        self.assertEqual(client.pkcs12_data, pfx)
        self.assertEqual(client.pkcs12_bytes, pfx)

    def test_base64_bytes_decoded(self):
        pfx = b"\x30" + b"\x00" * 10
        b64 = base64.b64encode(pfx)
        client = self._make_client(b64)
        self.assertEqual(client.pkcs12_data, b64)
        self.assertEqual(client.pkcs12_bytes, pfx)

    def test_base64_str_decoded(self):
        pfx = b"\x30" + b"\x00" * 10
        b64 = base64.b64encode(pfx).decode("utf-8")
        client = self._make_client(b64)
        self.assertEqual(client.pkcs12_data, b64)
        self.assertEqual(client.pkcs12_bytes, pfx)

    def test_file_path_read(self):
        import tempfile

        pfx = b"\x30" + b"\x00" * 10
        with tempfile.NamedTemporaryFile(suffix=".pfx", delete=False) as f:
            f.write(pfx)
            path = f.name
        try:
            client = self._make_client(path)
            self.assertEqual(client.pkcs12_data, path)
            self.assertEqual(client.pkcs12_bytes, pfx)
        finally:
            import os

            os.unlink(path)

    def test_invalid_value_raises(self):
        with self.assertRaises(ClientValueError):
            self._make_client(None)


class WrappedResponseCompatTests(TestCase):
    def test_legacy_aliases_are_writable(self):
        from brazil_fiscal_client.fiscal_client import (
            WrappedHTTPResponse,
            WrappedResponse,
        )

        wr = WrappedResponse(
            webservice="nfeStatusServicoNF",
            request_obj=None,
            request_xml=b"",
            response_obj=None,
            response=WrappedHTTPResponse(content=b"", status_code=200),
        )
        wr.resposta = "parsed"
        wr.envio_xml = b"<xml/>"
        wr.envio_raiz = "root"
        self.assertEqual(wr.response_obj, "parsed")
        self.assertEqual(wr.request_xml, b"<xml/>")
        self.assertEqual(wr.request_obj, "root")


class TestSendRaw(TestCase):
    """send_raw: POST an envelope we must not re-serialize.

    eSocial needs it (the SOAP body is a signed batch), and so does any service
    whose WSDL declares xs:any for the payload.
    """

    def _client(self, **kwargs):
        values = {
            "ambiente": Tamb.DEV,
            "versao": "1.1.0",
            "pkcs12_data": b"fake_cert",
            "pkcs12_password": "123456",
            "fake_certificate": True,
        }
        values.update(kwargs)
        return FiscalClient(**values)

    def test_send_raw_posts_the_payload_untouched(self):
        client = self._client()
        envelope = (
            '<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/">'
            "<soapenv:Body><eSocial><assinatura>ção</assinatura></eSocial>"
            "</soapenv:Body></soapenv:Envelope>"
        )
        response = mock.Mock(content=b"<resposta/>", status_code=200)
        with mock.patch(
            "brazil_fiscal_client.fiscal_client.requests.Session"
        ) as session_class:
            session_class.return_value.post.return_value = response
            result = client.send_raw(
                "https://webservices.producaorestrita.esocial.gov.br/servicos/x",
                envelope,
                action="http://example/action",
            )
        self.assertEqual(result, b"<resposta/>")
        _location, kwargs = (
            session_class.return_value.post.call_args[0][0],
            session_class.return_value.post.call_args[1],
        )
        # not re-serialized: the accented content survives byte for byte
        self.assertEqual(kwargs["data"], envelope.encode("utf-8"))
        self.assertEqual(kwargs["headers"]["SOAPAction"], "http://example/action")
        self.assertEqual(kwargs["headers"]["Content-Type"], "text/xml; charset=utf-8")

    def test_send_raw_accepts_bytes(self):
        client = self._client()
        payload = '<eSocial>ção</eSocial>'.encode()
        response = mock.Mock(content=b"ok", status_code=200)
        with mock.patch(
            "brazil_fiscal_client.fiscal_client.requests.Session"
        ) as session_class:
            session_class.return_value.post.return_value = response
            client.send_raw("https://example.gov.br/svc", payload)
        kwargs = session_class.return_value.post.call_args[1]
        self.assertEqual(kwargs["data"], payload)
        self.assertNotIn("SOAPAction", kwargs["headers"])

    def test_send_raw_mounts_the_pkcs12_adapter(self):
        client = self._client(fake_certificate=False)
        with mock.patch(
            "brazil_fiscal_client.fiscal_client.FiscalClient._session",
            new_callable=mock.PropertyMock,
        ) as session_prop, mock.patch(
            "brazil_fiscal_client.fiscal_client.Pkcs12Adapter"
        ) as adapter:
            session = session_prop.return_value
            client._mount_adapters("https://example.gov.br/svc")
            mounted = [call[0][0] for call in session.mount.call_args_list]
        self.assertEqual(mounted, ["https://example.gov.br", "https://example.gov.br"])
        adapter.assert_called_once()

    def test_fake_certificate_mounts_only_the_retry_adapter(self):
        client = self._client(fake_certificate=True)
        with mock.patch(
            "brazil_fiscal_client.fiscal_client.FiscalClient._session",
            new_callable=mock.PropertyMock,
        ) as session_prop, mock.patch(
            "brazil_fiscal_client.fiscal_client.Pkcs12Adapter"
        ) as adapter:
            session = session_prop.return_value
            client._mount_adapters("https://example.gov.br/svc")
            self.assertEqual(len(session.mount.call_args_list), 1)
        adapter.assert_not_called()
