"""Encryption between a building's controllers (docs/site-bus.md › Encryption).

The building network belongs to someone else, so nothing between the NUCs
travels in plain text: the site bus (MQTT) and a floor joining it are both
encrypted, and a floor talks only to the real facilities NUC.

Nothing is set up by hand. On its first start the facilities controller makes
its own certificate (with openssl, in its own folder) and tells Luxeia's
update server the certificate (it's public) with its own key, as it already
tells it its address. A floor gets the certificate from the update server with
the facilities NUC's address, and trusts that certificate and nothing else:
someone on the building network can neither read the traffic nor pretend to
be the facilities NUC. A rebuilt facilities NUC makes a new certificate, tells
the server, and the floors join it again by themselves.
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import ssl
import subprocess
from pathlib import Path

CERT_DAYS = 10000   # about 27 years: it's trusted by its exact fingerprint, not by a date
PEM = re.compile(r"^-----BEGIN CERTIFICATE-----\n[A-Za-z0-9+/=\n]{100,3000}\n-----END CERTIFICATE-----\n?$")


def make_cert(folder: Path, name: str) -> tuple[Path, Path]:
    """This NUC's certificate and its private key (made once, kept: 0600)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    cert, key = folder / "bus-cert.pem", folder / "bus-key.pem"
    if cert.exists() and key.exists() and PEM.match(cert.read_text()):
        return cert, key
    tmp_key, tmp_cert = folder / "bus-key.pem.tmp", folder / "bus-cert.pem.tmp"
    old = os.umask(0o077)
    try:
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
                        "-keyout", str(tmp_key), "-out", str(tmp_cert), "-days", str(CERT_DAYS), "-sha256",
                        "-subj", f"/CN={re.sub(r'[^A-Za-z0-9 ._-]', '', name)[:60] or 'Luxeia site bus'}",
                        # Its own authority: a floor trusts this one certificate and nothing else
                        "-addext", "basicConstraints=critical,CA:TRUE",
                        "-addext", "keyUsage=critical,digitalSignature,keyCertSign"],
                       check=True, capture_output=True, timeout=60)
    finally:
        os.umask(old)
    os.chmod(tmp_key, 0o600)
    os.chmod(tmp_cert, 0o600)
    tmp_key.replace(key)
    tmp_cert.replace(cert)
    return cert, key


def fingerprint(pem: str) -> str:
    """The certificate's SHA-256 fingerprint (as hex), for the log and the health report."""
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()


def valid_pem(pem: str) -> bool:
    if not isinstance(pem, str) or not PEM.match(pem.strip() + "\n"):
        return False
    try:
        base64.b64decode("".join(pem.strip().splitlines()[1:-1]), validate=True)
        ssl.PEM_cert_to_DER_cert(pem)
        return True
    except (ValueError, base64.binascii.Error):
        return False


def client_context(pem: str) -> ssl.SSLContext:
    """Trusts exactly this certificate (TLS 1.2 or newer). The facilities NUC is reached by
    its address, which can change, so the name isn't checked: the certificate is."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(cadata=pem)
    return ctx


def server_context(cert: Path, key: Path) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(str(cert), str(key))
    return ctx


def use_on(client, pem: str) -> None:
    """Puts a paho MQTT client on the encrypted site bus, trusting only this certificate."""
    client.tls_set_context(client_context(pem))
