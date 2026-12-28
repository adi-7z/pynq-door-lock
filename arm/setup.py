"""Create credentials once on the board, with a certificate for its LAN IPv4 address."""
from datetime import datetime, timedelta, timezone

from ipaddress import IPv4Address
import os
from pathlib import Path
import sys

from cryptography import x509
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


def setup(root, address):
    os.umask(0o077)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any((root / n).exists() for n in ("board.db", "profile.key", "admin", "key.pem", "cert.pem")):
        raise FileExistsError("Keep existing credentials. Use a fresh directory for a new installation.")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, str(address))])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=90))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(address)]), critical=False)
            .sign(key, hashes.SHA256()))
    (root / "key.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    (root / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))

    (root / "profile.key").write_bytes(Fernet.generate_key())
    print("Certificate SHA256", cert.fingerprint(hashes.SHA256()).hex())


if __name__ == "__main__":
    setup(Path(os.environ["LOCK_DIR"]), IPv4Address(sys.argv[1]))


