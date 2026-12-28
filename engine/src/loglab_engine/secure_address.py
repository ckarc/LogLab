# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The Engine's own certificates, for ``https://`` on a local network.

Browsers let a page open while its server is out of reach only when it came
from an ``https://`` address they trust. Public certificates need the internet
to get and to renew, every few weeks, so a trailer that has been parked for a
season would have none (Principle V). Instead the Engine makes an authority of
its own, once, and signs its own certificates with it. Each computer is told
once to trust that authority.

Trusting an authority is a lot to ask of a computer, so this one is limited,
in the certificate itself, to private network addresses, names that exist only
on local networks, and this computer's own name. Even with its key, nobody
could use it to pass for a site on the internet.
"""

from __future__ import annotations

import ipaddress
import os
import re
import socket
import ssl
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Final

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

if TYPE_CHECKING:
    from collections.abc import Callable

    Address = ipaddress.IPv4Address | ipaddress.IPv6Address

AUTHORITY_FILE: Final = "authority.pem"
NETWORKS: Final = (
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "169.254.0.0/16",
    "127.0.0.0/8",
    "::1/128",
    "fc00::/7",
    "fe80::/10",
)
LOCAL_NAMES: Final = ("localhost", "local", "lan", "home.arpa")
AUTHORITY_LASTS: Final = timedelta(days=20 * 365)
# Apple refuses certificates that last over 825 days, whoever signed them.
CERTIFICATE_LASTS: Final = timedelta(days=700)
# Certificates start in the past, for a computer whose clock is behind.
STARTS_BEFORE: Final = timedelta(days=30)
RENEW_AFTER: Final = timedelta(days=30)
_HOST_NAME: Final = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")


class SecureAddressError(Exception):
    """The kept authority can't be read, or a new one can't be kept."""


@dataclass(frozen=True, slots=True)
class _Ready:
    context: ssl.SSLContext
    made: datetime


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def _name(common_name: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name[:64])])


def _key_usage(*, authority: bool) -> x509.KeyUsage:
    return x509.KeyUsage(
        digital_signature=not authority,
        key_cert_sign=authority,
        crl_sign=authority,
        content_commitment=False,
        key_encipherment=False,
        data_encipherment=False,
        key_agreement=False,
        encipher_only=False,
        decipher_only=False,
    )


def _host_name() -> str | None:
    """This computer's own name, without any domain, if it can go in a certificate."""
    name = socket.gethostname().partition(".")[0].lower()
    return name if _HOST_NAME.fullmatch(name) else None


def _pem(key: ec.EllipticCurvePrivateKey, *certificates: x509.Certificate) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ) + b"".join(c.public_bytes(serialization.Encoding.PEM) for c in certificates)


def _make_authority(host: str | None, now: datetime) -> bytes:
    key = ec.generate_private_key(ec.SECP256R1())
    name = _name(f"LabLog on {host}" if host else "LabLog")
    names = (*LOCAL_NAMES, *((host,) if host else ()))
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - STARTS_BEFORE)
        .not_valid_after(now + AUTHORITY_LASTS)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(_key_usage(authority=True), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.NameConstraints(
                permitted_subtrees=[
                    *(x509.IPAddress(ipaddress.ip_network(n)) for n in NETWORKS),
                    *(x509.DNSName(n) for n in names),
                ],
                excluded_subtrees=None,
            ),
            critical=True,
        )
        .sign(key, hashes.SHA256())
    )
    return _pem(key, certificate)


def _write_whole(path: Path, content: bytes) -> None:
    """Write ``path`` in full, readable only by its owner, then rename it into place."""
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        Path(temporary).replace(path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


class SecureAddress:
    """The Engine's authority, and the certificates it signs for this Engine."""

    def __init__(self, folder: Path, now: Callable[[], datetime] = _now) -> None:
        """Read the authority kept in ``folder``, or make and keep one if there is none.

        Raises:
            SecureAddressError: It can't be read, or can't be kept. A damaged
                file is left alone: replacing it would leave every computer
                trusting an authority that no longer exists.
        """
        self._folder = folder
        self._now = now
        self._ready: dict[Address | None, _Ready] = {}
        path = folder / AUTHORITY_FILE
        try:
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            if not path.exists():
                _write_whole(path, _make_authority(_host_name(), now()))
            kept = path.read_bytes()
        except OSError as error:
            raise SecureAddressError(f"{path}: {error.strerror or error}") from error
        try:
            key = serialization.load_pem_private_key(kept, password=None)
            self._authority = x509.load_pem_x509_certificate(kept)
            limits = self._authority.extensions.get_extension_for_class(x509.NameConstraints)
        except (ValueError, TypeError, x509.ExtensionNotFound) as error:
            raise SecureAddressError(f"{path} is damaged: {error}") from error
        if not isinstance(key, ec.EllipticCurvePrivateKey):
            raise SecureAddressError(f"{path} is damaged: not the kind of key LabLog makes")
        self._key = key
        self._names = {
            limit.value
            for limit in limits.value.permitted_subtrees or ()
            if isinstance(limit, x509.DNSName)
        }

    @property
    def authority(self) -> bytes:
        """The authority's certificate (DER), for a computer to trust. It holds no secret."""
        return self._authority.public_bytes(serialization.Encoding.DER)

    @property
    def name(self) -> str:
        """What the certificate is called in a computer's list of the ones it trusts."""
        return str(self._authority.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value)

    @property
    def fingerprint(self) -> str:
        """The certificate's SHA-256 fingerprint, as Windows and others show it."""
        return self._authority.fingerprint(hashes.SHA256()).hex(":").upper()

    def context(self, address: str) -> ssl.SSLContext:
        """TLS settings for a connection that arrived at ``address``, one of this computer's.

        The certificate names the address the browser used, so any address
        this computer has works with nothing to set up. It is made when first
        needed and again every :data:`RENEW_AFTER`, so it never runs out.
        """
        at = self._private(address)
        now = self._now()
        ready = self._ready.get(at)
        if ready is None or not timedelta(0) <= now - ready.made < RENEW_AFTER:
            ready = _Ready(self._make_context(at, now), now)
            self._ready[at] = ready
        return ready.context

    @staticmethod
    def _private(address: str) -> Address | None:
        """``address``, if the authority may vouch for it."""
        ip = ipaddress.ip_address(address.partition("%")[0])
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        return ip if any(ip in ipaddress.ip_network(n) for n in NETWORKS) else None

    def _make_context(self, address: Address | None, now: datetime) -> ssl.SSLContext:
        names = ["localhost"]
        host = _host_name()
        if host:
            # The bare name only if it is the one the authority was made for.
            names += [f"{host}.local", *([host] if host in self._names else [])]
        alternatives: list[x509.GeneralName] = [x509.DNSName(n) for n in names]
        if address is not None:
            alternatives.append(x509.IPAddress(address))
        key = ec.generate_private_key(ec.SECP256R1())
        certificate = (
            x509.CertificateBuilder()
            .subject_name(_name("LabLog Engine"))
            .issuer_name(self._authority.subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - STARTS_BEFORE)
            .not_valid_after(now + CERTIFICATE_LASTS)
            .add_extension(x509.SubjectAlternativeName(alternatives), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(_key_usage(authority=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(self._key.public_key()),
                critical=False,
            )
            .sign(self._key, hashes.SHA256())
        )
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.set_alpn_protocols(["http/1.1"])
        # Python reads a certificate only from a file: one that is gone again at once.
        with tempfile.NamedTemporaryFile(dir=self._folder, prefix=".certificate.") as file:
            file.write(_pem(key, certificate))
            file.flush()
            context.load_cert_chain(file.name)
        return context
