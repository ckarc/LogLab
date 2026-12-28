# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The Engine's own certificates, and http:// and https:// on one port."""

from __future__ import annotations

import http.client
import socket
import ssl
import threading
import time
from contextlib import contextmanager, suppress
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import NameOID
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from loglab_engine import one_port
from loglab_engine.api import create_app
from loglab_engine.cli import engine
from loglab_engine.one_port import http_and_https
from loglab_engine.secure_address import (
    AUTHORITY_FILE,
    CERTIFICATE_LASTS,
    RENEW_AFTER,
    STARTS_BEFORE,
    SecureAddress,
    SecureAddressError,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


@contextmanager
def _serving(secure: SecureAddress, host: str = "127.0.0.1") -> Iterator[int]:
    app = FastAPI()

    @app.get("/")
    def seen(request: Request) -> dict[str, str]:
        assert request.client is not None
        return {"scheme": request.url.scheme, "client": request.client.host}

    @app.post("/size")
    async def size(request: Request) -> int:
        return len(await request.body())

    with socket.create_server((host, 0)) as listener:
        port: int = listener.getsockname()[1]
        config = uvicorn.Config(app, log_level="warning", http=http_and_https(secure.context))
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]})
        thread.start()
        while not server.started:
            time.sleep(0.01)
        try:
            yield port
        finally:
            server.should_exit = True
            thread.join(timeout=10)
        assert not thread.is_alive(), "a connection kept the server from stopping"


def _trusting(secure: SecureAddress) -> ssl.SSLContext:
    return ssl.create_default_context(cadata=secure.authority)


def _get(connection: http.client.HTTPConnection) -> str:
    connection.request("GET", "/")
    return connection.getresponse().read().decode()


def test_http_and_https_answer_on_the_same_port_and_know_who_asks(tmp_path: Path) -> None:
    """The scheme and the client's address reach the Engine, over both."""
    secure = SecureAddress(tmp_path)
    with _serving(secure) as port:
        plain = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        assert _get(plain) == '{"scheme":"http","client":"127.0.0.1"}'
        assert _get(plain) == '{"scheme":"http","client":"127.0.0.1"}'  # kept open
        for host in ("127.0.0.1", "localhost"):
            safe = http.client.HTTPSConnection(host, port, timeout=5, context=_trusting(secure))
            assert _get(safe) == '{"scheme":"https","client":"127.0.0.1"}'
            assert _get(safe) == '{"scheme":"https","client":"127.0.0.1"}'
            safe.close()
        plain.close()


@pytest.mark.parametrize("tls", [False, True])
def test_a_large_body_arrives_whole(tmp_path: Path, *, tls: bool) -> None:
    """Nothing is lost between the first byte and uvicorn."""
    secure = SecureAddress(tmp_path)
    with _serving(secure) as port:
        connection = (
            http.client.HTTPSConnection("127.0.0.1", port, timeout=10, context=_trusting(secure))
            if tls
            else http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        )
        connection.request("POST", "/size", body=b"x" * 3_000_000)
        assert connection.getresponse().read() == b"3000000"
        connection.close()


def test_a_client_that_does_not_trust_it_is_refused_and_others_go_on(tmp_path: Path) -> None:
    """A failed TLS handshake ends that connection only."""
    with _serving(SecureAddress(tmp_path)) as port:
        stranger = http.client.HTTPSConnection("127.0.0.1", port, timeout=5)
        with pytest.raises(ssl.SSLCertVerificationError):
            stranger.request("GET", "/")
        with socket.create_connection(("127.0.0.1", port)) as broken:
            broken.sendall(b"\x16 not really TLS")
            broken.settimeout(5)
            while broken.recv(100):
                pass
        plain = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        assert "http" in _get(plain)
        plain.close()


def test_a_connection_that_says_nothing_is_dropped_and_never_holds_up_a_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Browsers open spare connections they may never use."""
    with _serving(SecureAddress(tmp_path)) as port:
        silent = socket.create_connection(("127.0.0.1", port))
        time.sleep(0.1)
    silent.close()
    monkeypatch.setattr(one_port, "FIRST_BYTE_SECONDS", 0.1)
    with (
        _serving(SecureAddress(tmp_path)) as port,
        socket.create_connection(("127.0.0.1", port), timeout=5) as silent,
    ):
        assert silent.recv(1) == b""


def test_the_authority_is_made_once_and_kept_private(tmp_path: Path) -> None:
    """Computers trust one authority for good, so a restart must not change it."""
    folder = tmp_path / "https"
    first = SecureAddress(folder)
    assert (folder / AUTHORITY_FILE).stat().st_mode & 0o777 == 0o600
    first.context("10.73.10.10")
    assert [p.name for p in folder.iterdir()] == [AUTHORITY_FILE]  # no key left lying about
    again = SecureAddress(folder)
    assert again.fingerprint == first.fingerprint
    certificate = x509.load_der_x509_certificate(first.authority)
    assert certificate.fingerprint(hashes.SHA256()).hex(":").upper() == first.fingerprint


def test_a_damaged_authority_is_said_and_left_alone(tmp_path: Path) -> None:
    """Replacing it silently would break every computer that trusts it."""
    (tmp_path / AUTHORITY_FILE).write_bytes(b"half a fi")
    with pytest.raises(SecureAddressError, match="damaged"):
        SecureAddress(tmp_path)
    assert (tmp_path / AUTHORITY_FILE).read_bytes() == b"half a fi"


def _served(secure: SecureAddress, address: str) -> x509.Certificate:
    """The certificate a client is shown at ``address``."""
    client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client.check_hostname = False
    client.verify_mode = ssl.CERT_NONE
    to_client, to_server = ssl.MemoryBIO(), ssl.MemoryBIO()
    near = client.wrap_bio(to_client, to_server)
    far = secure.context(address).wrap_bio(to_server, to_client, server_side=True)
    for _ in range(3):
        for side in (near, far):
            with suppress(ssl.SSLWantReadError):
                side.do_handshake()
    shown = near.getpeercert(binary_form=True)
    assert shown is not None
    return x509.load_der_x509_certificate(shown)


def _addresses(certificate: x509.Certificate) -> list[str]:
    names = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    return [str(ip) for ip in names.get_values_for_type(x509.IPAddress)]


def test_the_certificate_names_the_address_the_browser_used(tmp_path: Path) -> None:
    """Any private address this computer has works, with nothing to set up."""
    secure = SecureAddress(tmp_path)
    assert _addresses(_served(secure, "10.73.10.10")) == ["10.73.10.10"]
    assert _addresses(_served(secure, "::ffff:192.168.1.5")) == ["192.168.1.5"]
    assert _addresses(_served(secure, "fe80::1%eth0")) == ["fe80::1"]
    assert _addresses(_served(secure, "8.8.8.8")) == []  # never a public address


def test_the_certificate_is_renewed_long_before_it_runs_out(tmp_path: Path) -> None:
    """An Engine left running never serves one that has run out."""
    clock = [datetime(2026, 12, 28, tzinfo=UTC)]
    secure = SecureAddress(tmp_path, now=lambda: clock[0])
    first = _served(secure, "10.73.10.10")
    assert _served(secure, "10.73.10.10") == first
    assert first.not_valid_after_utc - first.not_valid_before_utc < timedelta(days=825)
    assert first.not_valid_before_utc == clock[0] - STARTS_BEFORE
    clock[0] += RENEW_AFTER
    second = _served(secure, "10.73.10.10")
    assert second.not_valid_after_utc == clock[0] + CERTIFICATE_LASTS


def test_the_authority_can_never_vouch_for_an_internet_site(tmp_path: Path) -> None:
    """Even someone holding its key gets nothing a computer would accept."""
    secure = SecureAddress(tmp_path)
    kept = (tmp_path / AUTHORITY_FILE).read_bytes()
    key = serialization.load_pem_private_key(kept, password=None)
    authority = x509.load_pem_x509_certificate(kept)
    now = datetime.now(UTC)
    forged = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "example.com")]))
        .issuer_name(authority.subject)
        .public_key(authority.public_key())
        .serial_number(1)
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("example.com")]), critical=False)
        .sign(key, hashes.SHA256())  # type: ignore[arg-type]
    )
    pem = tmp_path / "forged.pem"
    pem.write_bytes(kept.partition(b"-----BEGIN CERTIFICATE")[0])
    with pem.open("ab") as file:
        file.write(forged.public_bytes(serialization.Encoding.PEM))
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(pem)
    to_client, to_server = ssl.MemoryBIO(), ssl.MemoryBIO()
    near = _trusting(secure).wrap_bio(to_client, to_server, server_hostname="example.com")
    far = server.wrap_bio(to_server, to_client, server_side=True)
    with pytest.raises(ssl.SSLWantReadError):
        near.do_handshake()
    with pytest.raises(ssl.SSLWantReadError):
        far.do_handshake()
    with pytest.raises(ssl.SSLCertVerificationError, match="permitted subtree violation"):
        near.do_handshake()


def test_the_api_offers_the_certificate_without_signing_in(tmp_path: Path) -> None:
    """It is needed before anyone can sign in at the secure address."""
    secure = SecureAddress(tmp_path)
    client = TestClient(create_app("", secure=secure))
    assert client.get("/api/v1/secure-address").json() == {
        "available": True,
        "url": None,
        "name": secure.name,
        "fingerprint": secure.fingerprint,
    }
    given = client.get("/api/v1/secure-address/certificate")
    assert given.content == secure.authority
    assert given.headers["content-type"] == "application/x-x509-ca-cert"
    assert b"PRIVATE" not in given.content


def test_an_engine_without_it_says_so() -> None:
    """The page then offers nothing."""
    client = TestClient(create_app(""))
    assert client.get("/api/v1/secure-address").json()["available"] is False
    assert client.get("/api/v1/secure-address/certificate").status_code == 404


def test_an_engine_behind_a_proxy_names_its_address() -> None:
    """The page points there, with no certificate to install."""
    client = TestClient(create_app("", secure_url="https://log.example.org"))
    assert client.get("/api/v1/secure-address").json() == {
        "available": True,
        "url": "https://log.example.org",
        "name": None,
        "fingerprint": None,
    }
    assert client.get("/api/v1/secure-address/certificate").status_code == 404


@pytest.mark.parametrize("url", ["http://log.example.org", "https://a.example/x", "javascript:1"])
def test_only_a_bare_https_address_is_taken(url: str) -> None:
    """The page sends people to it, so nothing else gets through."""
    with pytest.raises(SystemExit):
        engine.main(["serve", "--https-url", url])
