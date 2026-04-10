"""
Generate SSL certificate that works on LAN / Hotspot.
Uses Python's cryptography library — no openssl command needed.

Run this ONCE before starting the server, or re-run whenever your IP changes.
Usage:
    python generate_certs.py
"""

import socket
import sys
import ipaddress
from pathlib import Path
from datetime import datetime, timezone, timedelta

try:
    from cryptography import x509
    from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
except ImportError:
    print("[x] Missing library. Run:  pip install cryptography")
    sys.exit(1)

CERTS_DIR = Path(__file__).parent / "certs"
CERTS_DIR.mkdir(exist_ok=True)
KEY_FILE  = CERTS_DIR / "server.key"
CRT_FILE  = CERTS_DIR / "server.crt"


def get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def generate():
    lan_ip = get_lan_ip()

    print("=" * 54)
    print("  SSL Certificate Generator  -  LAN Edition")
    print("=" * 54)
    print(f"  Detected LAN IP : {lan_ip}")
    print()

    if lan_ip == "127.0.0.1":
        print("  [!] WARNING: Could not detect a LAN IP.")
        print("      Connect to WiFi or enable hotspot first.\n")

    # ── Generate private key ──────────────────────────────────
    print("  Generating private key...")
    key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )

    # ── Build certificate ─────────────────────────────────────
    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME,         lan_ip),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME,   "CNProject"),
        x509.NameAttribute(NameOID.COUNTRY_NAME,        "IN"),
    ])

    san = x509.SubjectAlternativeName([
        x509.IPAddress(ipaddress.IPv4Address(lan_ip)),
        x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
        x509.DNSName("localhost"),
    ])

    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + timedelta(days=365))
        .add_extension(san, critical=False)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True, key_encipherment=True,
                content_commitment=False, key_agreement=False,
                data_encipherment=True,  key_cert_sign=False,
                crl_sign=False, encipher_only=False, decipher_only=False,
            ),
            critical=False,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )

    # ── Write files ───────────────────────────────────────────
    KEY_FILE.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    CRT_FILE.write_bytes(
        cert.public_bytes(serialization.Encoding.PEM)
    )

    print(f"  [OK] Certificate : {CRT_FILE}")
    print(f"  [OK] Private key : {KEY_FILE}")
    print()
    print("  Certificate covers:")
    print(f"    IP  : {lan_ip}  (LAN/hotspot IP)")
    print(f"    IP  : 127.0.0.1")
    print(f"    DNS : localhost")
    print()
    print("-" * 54)
    print("  NEXT STEPS:")
    print()
    print("  1. Give classmates:  server.crt  +  client.py")
    print("     They put server.crt in their certs/ folder")
    print()
    print("  2. You run:   python server/server.py")
    print()
    print("  3. They run:  python client/client.py")
    print(f"     IP  ->  {lan_ip}")
    print(f"     Port->  9000")
    print("=" * 54)


if __name__ == "__main__":
    generate()
