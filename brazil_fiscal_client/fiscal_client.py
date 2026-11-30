# Copyright (c) 2024-TODAY Akretion - Raphaël Valyi <raphael.valyi@akretion.com>
# MIT License

from __future__ import annotations  # Python 3.8 compat

import base64
import binascii
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from importlib import import_module
from importlib.util import find_spec
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter, Retry
from requests.exceptions import RequestException
from requests_pkcs12 import Pkcs12Adapter

XSDATA_AVAILABLE = find_spec("xsdata") is not None

if TYPE_CHECKING:
    # Import types for type checking only
    from xsdata.exceptions import ParserError
    from xsdata.formats.dataclass.client import Client, ClientValueError, Config
    from xsdata.formats.dataclass.parsers import DictDecoder
elif XSDATA_AVAILABLE:
    _xsdata_exceptions = import_module("xsdata.exceptions")
    ParserError = _xsdata_exceptions.ParserError
    _client_mod = import_module("xsdata.formats.dataclass.client")
    _parser_mod = import_module("xsdata.formats.dataclass.parsers")
    Client = _client_mod.Client
    ClientValueError = _client_mod.ClientValueError
    Config = _client_mod.Config
    DictDecoder = _parser_mod.DictDecoder
else:

    class ParserError(Exception):  # type: ignore[no-redef]
        """Raised when parsing a SOAP response fails."""

    class ClientValueError(ValueError):  # type: ignore[no-redef]
        """Raised when a payload does not match client expectations."""

    class Client:  # type: ignore[no-redef]
        """Fallback base class used when xsdata isn't installed."""


_logger = logging.getLogger(__name__)

RETRIES = 3
BACKOFF_FACTOR = 0.1
RETRY_ERRORS = (500, 502, 503, 504)
TIMEOUT = 20.0


class Tamb(Enum):
    """Tipo Ambiente."""

    PROD = "1"
    DEV = "2"


class TcodUfIbge(Enum):
    """Tipo Código da UF da tabela do IBGE."""

    AC = "12"  # Acre
    AL = "27"  # Alagoas
    AP = "16"  # Amapá
    AM = "13"  # Amazonas
    BA = "29"  # Bahia
    CE = "23"  # Ceará
    DF = "53"  # Distrito Federal
    ES = "32"  # Espírito Santo
    GO = "52"  # Goiás
    MA = "21"  # Maranhão
    MT = "51"  # Mato Grosso
    MS = "50"  # Mato Grosso do Sul
    MG = "31"  # Minas Gerais
    PA = "15"  # Pará
    PB = "25"  # Paraíba
    PR = "41"  # Paraná
    PE = "26"  # Pernambuco
    PI = "22"  # Piauí
    RJ = "33"  # Rio de Janeiro
    RN = "24"  # Rio Grande do Norte
    RS = "43"  # Rio Grande do Sul
    RO = "11"  # Rondônia
    RR = "14"  # Roraima
    SC = "42"  # Santa Catarina
    SP = "35"  # São Paulo
    SE = "28"  # Sergipe
    TO = "17"  # Tocantins
    AN = "91"  # Ambiente Nacional


SOAP11_ENV_NS = "http://schemas.xmlsoap.org/soap/envelope/"
SOAP12_ENV_NS = "http://www.w3.org/2003/05/soap-envelope"


@dataclass()
class WrappedHTTPResponse:
    """Wrapper to better simulate the erpbrasil.edoc legacy API."""

    content: bytes  # TODO str
    status_code: int

    @property
    def text(self) -> str:
        """Mirror requests.Response.text for easier migration."""
        return self.content.decode(errors="replace")


@dataclass()
class WrappedResponse:
    """Compatibility wrapper around SOAP response metadata."""

    webservice: str
    request_obj: Any
    request_xml: bytes
    response_obj: Any
    response: WrappedHTTPResponse

    @property
    def envio_raiz(self) -> Any:
        """Backward compatibility alias for legacy API."""
        return self.request_obj

    @envio_raiz.setter
    def envio_raiz(self, value: Any) -> None:
        self.request_obj = value

    @property
    def envio_xml(self) -> bytes:
        """Backward compatibility alias for legacy API."""
        return self.request_xml

    @envio_xml.setter
    def envio_xml(self, value: bytes) -> None:
        self.request_xml = value

    @property
    def resposta(self) -> Any:
        """Backward compatibility alias for legacy API."""
        return self.response_obj

    @resposta.setter
    def resposta(self, value: Any) -> None:
        self.response_obj = value

    @property
    def retorno(self) -> WrappedHTTPResponse:
        """Backward compatibility alias for legacy API."""
        return self.response

    @retorno.setter
    def retorno(self, value: WrappedHTTPResponse) -> None:
        self.response = value


class FiscalClient(Client):
    """A Brazilian fiscal client extending the xsdata SOAP wsdl client.

    It differs a bit from the xsdata client because the SOAP action
    (action_class or action URL) will not be passed in the constructor
    but when calling send to post a payload for a specific SOAP action.

    Attributes:
        pkcs12_data: Bytes of the PKCS12/PFX certificate.
        pkcs12_password: Password of the certificate.
        fake_certificate: True if you use a fake certificate (for tests).
        ambiente: "1" for production, "2" for tests.
        uf: Federal state IBGE code.
        service: "nfe"|"cte"|"mdfe"|"bpe".
        verify_ssl: Should OpenSSL verify SSL certificates?
    """

    def __init__(
        self,
        ambiente: str | Tamb,
        versao: str,
        pkcs12_data: bytes,
        pkcs12_password: str,
        uf: str | TcodUfIbge | None = None,
        service: str = "nfe",
        verify_ssl: bool = False,
        timeout: float = TIMEOUT,
        fake_certificate: bool = False,
        soap12_envelope: bool = False,
        wrap_response: bool = False,
        contingencia: bool = False,
        **kwargs: Any,
    ):
        self.uf: str | None = None

        if isinstance(ambiente, str):
            if ambiente not in [t.value for t in Tamb]:
                raise ValueError(
                    f"Invalid ambiente value: {ambiente}, should be '1' or 2'"
                )
            self.ambiente = ambiente
        else:
            self.ambiente = ambiente.value
        if isinstance(uf, str):
            if uf not in [t.value for t in TcodUfIbge]:
                raise ValueError(f"Invalid uf value: {uf}")
            self.uf = uf
        elif uf:
            self.uf = uf.value

        self._xsdata_available = XSDATA_AVAILABLE
        if self._xsdata_available:
            super().__init__(config=kwargs.get("config", {}), **kwargs)
        else:
            self.session = requests.Session()
        self.versao = versao
        # Keep the value as given (nfelib's CommonMixin.sign_xml expects the
        # base64 form, like erpbrasil.assinatura's Certificado did); expose the
        # normalized raw PKCS12 bytes separately for the transport.
        self.pkcs12_data = pkcs12_data
        self.pkcs12_bytes = self._normalize_pkcs12(pkcs12_data)
        self.pkcs12_password = pkcs12_password
        self.verify_ssl = verify_ssl
        self.service = service
        if self._xsdata_available:
            self.transport.timeout = timeout
            self.transport.session.verify = self.verify_ssl
        else:
            self.timeout = timeout
            self.session.verify = self.verify_ssl
        self.fake_certificate = fake_certificate
        self.soap12_envelope = soap12_envelope
        self.wrap_response = wrap_response
        self.contingencia = contingencia

    def __repr__(self):
        """Return the instance string representation."""
        return (
            f"<FiscalClient(ambiente={self.ambiente}, uf={self.uf}, "
            f"service={self.service}, versao={self.versao})>"
        )

    @classmethod
    def _timestamp(cls):
        FORMAT = "%Y-%m-%dT%H:%M:%S"
        return (
            datetime.strftime(datetime.now(tz=timezone(timedelta(hours=-3))), FORMAT)
            + str(timezone(timedelta(hours=-3)))[3:]
        )

    def send(
        self,
        action_class: Any,
        location: str,
        wrapped_obj: Any,
        placeholder_exp: str = "",
        placeholder_content: str = "",
        headers: dict | None = None,
        raise_on_soap_mismatch: bool = False,
    ) -> Any:
        """Build and send a request for the input object.

        Args:
            action_class: type generated with xsdata for the SOAP wsdl
            location: the URL for the SOAP action
            wrapped_obj: The request model instance or a pure dictionary
            placeholder_exp: placeholder where to inject placeholder_content
            placeholder_content: a string content to be injected in the
            payload. Used for signed content to avoid signature issues.
            headers: Additional headers to pass to the transport
            raise_on_soap_mismatch: Raise an exception if SOAP version mismatches

        Returns:
            The response model instance.
        """
        server = "https://" + location.split("/")[2]
        if self._xsdata_available:
            self.config = Config.from_service(action_class, location=location)

        self._mount_adapters(server)
        data = self.prepare_payload(
            wrapped_obj,
            placeholder_exp,
            placeholder_content,
        )
        headers = self.prepare_headers(headers or {})
        try:
            _logger.debug(f"Sending SOAP request to {location} with headers: {headers}")
            _logger.debug(f"SOAP request payload: {data}")
            original_response = self._post(location, data=data, headers=headers)
            response = original_response.decode()
            _logger.debug(f"SOAP response: {response}")

            if (
                "nfeRecepcaoEventoNFResult" in response
            ):  # TODO can this not be in mde.py?
                _logger.warning(
                    "Detected 'nfeRecepcaoEventoNFResult' in response. "
                    "Replacing with 'nfeResultMsg' for parsing compatibility."
                )
                response = response.replace("nfeRecepcaoEventoNFResult", "nfeResultMsg")

            # Check if the response uses the SOAP 1.2 namespace and replace it
            # example NFe with Parana (UF 41) server
            # tests/nfe/test_client.py::SoapTest::test_0_status
            if self.soap12_envelope or (
                not raise_on_soap_mismatch
                and SOAP12_ENV_NS in response
                and SOAP11_ENV_NS not in response
            ):
                _logger.warning(
                    f"Detected SOAP 1.2 namespace in response from {location}. "
                    "Attempting to replace with SOAP 1.1 for parsing."
                )
                response = response.replace(SOAP12_ENV_NS, SOAP11_ENV_NS)

            if self._xsdata_available:
                res = self.parser.from_string(response, action_class.output)
            else:
                res = response
            if not self.wrap_response:
                return res

            return WrappedResponse(
                webservice=self._webservice_name(action_class),
                request_obj=placeholder_content,
                request_xml=data.encode(),
                response_obj=res,
                response=WrappedHTTPResponse(
                    content=original_response, status_code=200
                ),
            )
        except RequestException as e:
            _logger.error(f"Failed to send SOAP request to {location}: {e}")
            raise
        except ParserError as e:
            if not self._xsdata_available:
                raise
            _logger.error(
                f"Failed to parse SOAP response as {action_class.output}\n"
                f"SOAP response:\n{response}"
            )
            _logger.error(f"Error: {e}")
            raise

    def _mount_adapters(self, location: str, session: Any = None) -> Any:
        """Mount the retry and (unless fake) PKCS#12 adapters for a host.

        ``location`` may be a full URL or a ``scheme://host`` pair. Returns the
        session it mounted on, so a caller without an xsdata config (see
        ``send_raw``) can pass its own.
        """
        session = session if session is not None else self._session
        parts = urlsplit(location if "://" in location else f"https://{location}")
        server = f"{parts.scheme}://{parts.netloc}"
        retries = Retry(  # retry in case of errors
            total=RETRIES,
            backoff_factor=BACKOFF_FACTOR,
            status_forcelist=RETRY_ERRORS,
        )
        session.mount(server, HTTPAdapter(max_retries=retries))
        if not self.fake_certificate:
            session.mount(
                server,
                Pkcs12Adapter(
                    pkcs12_data=self.pkcs12_bytes,
                    pkcs12_password=self.pkcs12_password,
                ),
            )
        return session

    def send_raw(
        self,
        location: str,
        payload: str | bytes,
        action: str | None = None,
        headers: dict | None = None,
    ) -> bytes:
        """POST an already serialized SOAP envelope and return the raw response.

        Use it when the SOAP body must NOT be re-serialized: a signed document
        (re-rendering it invalidates the signature), a batch envelope built
        outside xsdata, or a service whose WSDL declares ``xs:any`` for the
        payload — eSocial is all three. ``send()`` remains the way to go when
        there is an xsdata request object.

        It does not need an ``action_class``: the session and the PKCS#12
        adapter are mounted here instead of in ``Config.from_service``.

        Args:
            location: full URL of the SOAP endpoint.
            payload: the SOAP envelope, ``str`` or ``bytes`` (sent as UTF-8).
            action: the SOAPAction of the operation, when the service needs that
                header (the WSDLs of the Brazilian authorities do).
            headers: extra headers; the content type is always set.

        Returns:
            The raw response body, to be parsed by the caller.

        Raises:
            requests.exceptions.RequestException: transport or HTTP error.
        """
        if isinstance(payload, bytes):
            payload = payload.decode("utf-8")
        session = requests.Session()
        session.verify = self.verify_ssl
        self._mount_adapters(location, session=session)
        # prepare_headers() goes through the xsdata Client, which needs a
        # Config: send_raw has none, so build the headers here.
        prepared = {"Content-Type": "text/xml; charset=utf-8", **(headers or {})}
        if action:
            prepared["SOAPAction"] = action
        _logger.debug("Sending raw SOAP request to %s (action=%s)", location, action)
        response = session.post(
            location,
            data=payload.encode("utf-8"),
            headers=prepared,
            # self.timeout only exists in the lightweight (no xsdata) mode, where
            # the timeout lives on the transport instead
            timeout=getattr(self, "timeout", TIMEOUT),
        )
        response.raise_for_status()
        return response.content

    def prepare_headers(self, headers: dict) -> dict:
        """Prepare request headers.

        Keep xsdata behavior when available and default to plain HTTP headers
        when running in lightweight mode without xsdata. Either way the
        content type declares the UTF-8 charset the payload is encoded with
        (see _post).
        """
        if self._xsdata_available:
            result = super().prepare_headers(headers)
            content_type = result.get("content-type", "text/xml")
            if "charset" not in content_type.lower():
                result["content-type"] = f"{content_type}; charset=utf-8"
            return result

        return {
            "Content-Type": "text/xml; charset=utf-8",
            **headers,
        }

    @property
    def _session(self):
        return self.transport.session if self._xsdata_available else self.session

    def _post(self, location: str, data: str, headers: dict) -> bytes:
        # http.client would encode a str body as ISO-8859-1 while the XML
        # declares UTF-8: SEFAZ then reads accented characters wrongly and
        # rejects signed documents with cStat 297.
        body = data.encode("utf-8")
        if self._xsdata_available:
            return self.transport.post(location, data=body, headers=headers)

        response = self.session.post(
            location,
            data=body,
            headers=headers,
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.content

    @staticmethod
    def _normalize_pkcs12(value: Any) -> bytes:
        """Normalize the certificate input to raw PKCS12 bytes.

        Accepts raw bytes, a base64 encoded string/bytes (as stored in Odoo
        Binary fields and expected by erpbrasil.assinatura) or a file path,
        mirroring the flexibility of the legacy erpbrasil
        ``Certificado`` class.
        """
        if isinstance(value, bytes):
            # Heuristic: a valid PKCS12 blob starts with 0x30 (ASN.1 SEQUENCE);
            # a base64 encoded one would not (unless it decodes to itself,
            # which is not possible for a well-formed PFX).
            try:
                raw = base64.b64decode(value, validate=True)
                if raw[:1] == b"\x30" and value[:1] != b"\x30":
                    return raw
            except (binascii.Error, ValueError):
                pass
            return value
        if isinstance(value, str):
            if os.path.exists(value):
                with open(value, "rb") as f:
                    return f.read()
            try:
                return base64.b64decode(value, validate=True)
            except (binascii.Error, ValueError) as e:
                raise ClientValueError(
                    "pkcs12_data should be raw bytes, base64 encoded "
                    "certificate or a file path."
                ) from e
        raise ClientValueError(
            "pkcs12_data should be raw bytes, base64 encoded certificate "
            "or a file path."
        )

    @staticmethod
    def _webservice_name(action_class: Any) -> str:
        soap_action = getattr(action_class, "soapAction", "")
        return soap_action.split("/")[-1] if soap_action else "unknown"

    def prepare_payload(
        self,
        obj: Any,
        placeholder_exp: str = "",
        placeholder_content: str = "",
    ) -> Any:
        """Prepare and serialize payload to be sent.

        It differs from xsdata _prepare_payload: it skips namespaces
        to please the Fazenda and it allows to insert string
        placeholders to avoid useless parsing/serialization and
        signature issues.

        Args:
            obj: The request model instance or a pure dictionary
            placeholder_exp: placeholder where to inject placeholder_content
            placeholder_content: a string content to be injected in the
            payload. Used for signed content to avoid signature issues.

        Returns:
            The serialized request body content as string or bytes.

        Raises:
            ClientValueError: If the config input type doesn't match the given object.
        """
        if not self._xsdata_available:
            if isinstance(obj, bytes):
                return obj.decode()
            if isinstance(obj, str):
                return obj
            if isinstance(obj, dict) and "raw_xml" in obj:
                return str(obj["raw_xml"])
            raise ClientValueError(
                "xsdata is not installed: pass the SOAP payload as `str`, `bytes` "
                "or a dict containing a `raw_xml` key."
            )

        if isinstance(obj, dict):
            decoder = DictDecoder(context=self.serializer.context)
            obj = decoder.decode(obj, self.config.input)

        if not isinstance(obj, self.config.input):
            raise ClientValueError(
                f"Invalid input service type, "
                f"expected `{self.config.input.__name__}` "
                f"got `{type(obj).__name__}`"
            )

        data = self.serializer.render(
            obj=obj, ns_map={None: f"http://www.portalfiscal.inf.br/{self.service}"}
        )
        if self.soap12_envelope:
            data = data.replace(
                f'xmlns:soapenv="{SOAP11_ENV_NS}"',
                f'xmlns:soapenv="{SOAP12_ENV_NS}"',
            )

        if placeholder_exp and placeholder_content:
            # used to match "<NFe/>" in the payload for instance
            # this allows injecting the signed XML in the payload without
            # having to serialize the XML again and possibly screw the signature
            exp = re.compile(placeholder_exp)
            matches = exp.search(data)
            if matches:
                data = (
                    data.replace(matches[0], placeholder_content)
                    .replace("\n", "")
                    .replace("\r", "")
                )

        return data
