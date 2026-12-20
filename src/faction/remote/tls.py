"""Self-signed TLS for the phone remote. Generated once, kept in ~/.config/faction/remote/.

Phones will show a one-time certificate warning (no public CA can sign a LAN IP).
HTTPS is still required: it makes the page a secure context (camera QR scanning, clipboard)
and keeps the pairing key off the air in clear text.
"""
import datetime
import ipaddress
import os
import socket
import ssl
from pathlib import Path


def cert_covers(cert: Path, ip: str) -> bool:
    """True if the certificate's SAN lists this IP (or the IP is loopback/unknown)."""
    if not ip or ip == "127.0.0.1":
        return True
    try:
        from cryptography import x509
        crt = x509.load_pem_x509_certificate(Path(cert).read_bytes())
        sans = crt.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        return ipaddress.ip_address(ip) in sans.get_values_for_type(x509.IPAddress)
    except Exception:
        return False


def ensure_cert(directory: Path, hostname: str | None = None, ip: str | None = None) -> tuple[Path, Path]:
    """Create the cert once; re-issue it when the LAN address it was made for has changed.
    The service starts before Wi-Fi is up on most boots, so the first cert often has no LAN IP."""
    directory = Path(directory)
    cert, key = directory / "cert.pem", directory / "key.pem"
    ip = local_ip() if ip is None else ip
    if cert.exists() and key.exists() and cert_covers(cert, ip):
        return cert, key
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    hostname = hostname or socket.gethostname() or "faction"
    pkey = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"F4CTi0N OS ({hostname})")])
    sans = [x509.DNSName(hostname), x509.DNSName(f"{hostname}.local"), x509.DNSName("localhost"),
            x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
    if ip and ip != "127.0.0.1":
        sans.append(x509.IPAddress(ipaddress.ip_address(ip)))
    now = datetime.datetime.now(datetime.timezone.utc)
    crt = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
           .public_key(pkey.public_key()).serial_number(x509.random_serial_number())
           .not_valid_before(now - datetime.timedelta(days=1))
           .not_valid_after(now + datetime.timedelta(days=3650))
           .add_extension(x509.SubjectAlternativeName(sans), critical=False)
           .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
           .sign(pkey, hashes.SHA256()))
    directory.mkdir(parents=True, exist_ok=True)
    fd = os.open(key, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(pkey.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                   serialization.NoEncryption()))
    cert.write_bytes(crt.public_bytes(serialization.Encoding.PEM))
    return cert, key


def server_context(cert: Path, key: Path) -> ssl.SSLContext:
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(cert, key)
    return ctx


def local_ip() -> str:
    """LAN address of the default route. Connecting a UDP socket sends no packets."""
    for target in ("192.0.2.1", "2001:db8::1"):
        fam = socket.AF_INET6 if ":" in target else socket.AF_INET
        try:
            with socket.socket(fam, socket.SOCK_DGRAM) as s:
                s.connect((target, 9))
                return s.getsockname()[0]
        except OSError:
            continue
    return "127.0.0.1"
