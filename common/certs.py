"""Certificates and small helpers shared by the MVR servers (host, phone_games, streaming).

- detect_ips(): the laptop's LAN IPv4s the phones can reach (Wi-Fi first; Radmin/WSL/Docker skipped)
- ensure_ca() / ensure_cert(): our own certificate authority (install ca.pem on phones once) and a server
  certificate for the current IPs, remade when the IP changes
- ca_der(): the CA for /ca.crt downloads; make_icon(): a tiny PNG icon for "Add to Home Screen"

Everything is kept in data/cert/ (git-ignored). ca_key.pem is PRIVATE: never share it.
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import socket
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CERT_DIR = ROOT / "data" / "cert"
CERT_FILE = CERT_DIR / "cert.pem"
KEY_FILE = CERT_DIR / "key.pem"
CA_FILE = CERT_DIR / "ca.pem"            # public: install on phones (served as /ca.crt)
CA_KEY_FILE = CERT_DIR / "ca_key.pem"    # PRIVATE: never share (git-ignored with cert/)

# ── Network: find the Wi-Fi IPv4 the phones can reach ────────────────────────
def _usable(ip: str) -> bool:
    a = ipaddress.ip_address(ip)
    if a.version != 4 or a.is_loopback or a.is_link_local:      # 127.*, 169.254.*
        return False
    if a in ipaddress.ip_network("172.16.0.0/12"):             # WSL / Hyper-V / Docker
        return False
    if a in ipaddress.ip_network("26.0.0.0/8"):                # Radmin VPN
        return False
    return True


def detect_ips() -> list[str]:
    """LAN IPv4s, best first: the adapter called Wi-Fi, then other private LAN addresses."""
    found: list[tuple[int, str]] = []
    try:
        import psutil
        stats = psutil.net_if_stats()
        for name, addrs in psutil.net_if_addrs().items():
            if name in stats and not stats[name].isup:
                continue
            for a in addrs:
                if a.family == socket.AF_INET and _usable(a.address):
                    low = name.lower()
                    rank = 0 if low in ("wi-fi", "wifi", "wlan") else 1 if ("wi-fi" in low or "wlan" in low or "wireless" in low) else 2
                    if not ipaddress.ip_address(a.address).is_private:
                        rank += 2
                    found.append((rank, a.address))
    except Exception:
        pass
    if not found:   # no psutil: ask the OS which source address it would use for the LAN
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("192.168.1.1", 9))
            ip = s.getsockname()[0]
            s.close()
            if _usable(ip):
                found.append((1, ip))
        except OSError:
            pass
        try:
            for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
                if _usable(ip):
                    found.append((3, ip))
        except OSError:
            pass
    out: list[str] = []
    for _, ip in sorted(found):
        if ip not in out:
            out.append(ip)
    return out


# ── Certificate ──────────────────────────────────────────────────────────────
def cert_sans(path: Path) -> tuple[set[str], set[str]]:
    from cryptography import x509
    cert = x509.load_pem_x509_certificate(path.read_bytes())
    ext = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    return ({str(i) for i in ext.get_values_for_type(x509.IPAddress)},
            set(ext.get_values_for_type(x509.DNSName)))


CA_NETS = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8"]


def _load_ca():
    """Load the CA and refuse it unless it still is OUR constrained CA (files are on a shared drive)."""
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    ca = x509.load_pem_x509_certificate(CA_FILE.read_bytes())
    key = serialization.load_pem_private_key(CA_KEY_FILE.read_bytes(), password=None)
    nc = ca.extensions.get_extension_for_class(x509.NameConstraints)   # raises if missing
    pub = serialization.PublicFormat.SubjectPublicKeyInfo
    if (not nc.critical or not nc.value.permitted_subtrees or nc.value.excluded_subtrees
            or ca.public_key().public_bytes(serialization.Encoding.DER, pub)
            != key.public_key().public_bytes(serialization.Encoding.DER, pub)):
        raise RuntimeError("local CA files do not match / lost their name constraints")
    return ca, key


def _lock_down_cert_dir() -> None:
    """The cert folder inherits 'Authenticated Users: modify' from the drive. Only this user may touch it."""
    import getpass
    import subprocess
    if sys.platform != "win32":
        return
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        # 1) the folder: only this user, inherited by everything inside
        subprocess.run(["icacls", str(CERT_DIR), "/inheritance:r", "/grant:r", f"{getpass.getuser()}:(OI)(CI)F", "/Q"],
                       capture_output=True, timeout=20, creationflags=flags)
        # 2) the files: drop their own entries and inherit the folder's (OI/CI flags are folder-only;
        #    applying them to files with /T leaves the files with NO access at all)
        for f in CERT_DIR.iterdir():
            subprocess.run(["icacls", str(f), "/reset", "/Q"], capture_output=True, timeout=20, creationflags=flags)
    except Exception as e:
        print(f"  (could not restrict {CERT_DIR} permissions: {e})")


def ensure_ca():
    """A small LOCAL certificate authority, made once on this laptop. Installing CA_FILE on a phone
    (and trusting it) makes the phone trust this laptop's server certificates: no warnings, and iOS
    home-screen apps work. Name constraints limit it to private home-network addresses and
    .local/localhost names, so even if its key leaked it could not impersonate real websites."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    if CA_FILE.exists() or CA_KEY_FILE.exists():
        try:
            return _load_ca()
        except Exception as e:
            # Never silently replace an existing CA (phones may trust it, or someone swapped it)
            raise SystemExit(f"  !! local CA in {CERT_DIR} is unusable ({e}).\n"
                             f"     If you did not change it, delete ca.pem, ca_key.pem, cert.pem and key.pem there and restart\n"
                             f"     (phones then need the new /ca.crt installed again).")
    CERT_DIR.mkdir(parents=True, exist_ok=True)
    host = socket.gethostname()
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"Cross Reality home CA ({host})"),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Cross Reality Project Test")])
    now = dt.datetime.now(dt.timezone.utc)
    nets = CA_NETS
    constraints = x509.NameConstraints(
        permitted_subtrees=[x509.IPAddress(ipaddress.ip_network(n)) for n in nets] +
                           [x509.DNSName("local"), x509.DNSName("localhost"), x509.DNSName(host.lower())],
        excluded_subtrees=None)
    ca = (x509.CertificateBuilder()
          .subject_name(name).issuer_name(name)
          .public_key(key.public_key())
          .serial_number(x509.random_serial_number())
          .not_valid_before(now - dt.timedelta(days=1))
          .not_valid_after(now + dt.timedelta(days=3650))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(digital_signature=True, key_encipherment=False, content_commitment=False,
                                       data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                       crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
          .add_extension(constraints, critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
          .sign(key, hashes.SHA256()))
    CA_KEY_FILE.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                              serialization.NoEncryption()))
    CA_FILE.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    _lock_down_cert_dir()
    print(f"  made local certificate authority {CA_FILE}  (install it on phones: /ca.crt)")
    return ca, key


def ca_der() -> bytes:
    from cryptography.hazmat.primitives import serialization
    ca, _ = _load_ca()          # serve only; never create a CA from a web request
    return ca.public_bytes(serialization.Encoding.DER)


def ensure_cert(ips: list[str], force: bool = False) -> None:
    """Server certificate for every LAN IP, localhost and the hostname, signed by the local CA."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    ca, ca_key = ensure_ca()
    _lock_down_cert_dir()
    # The CA may only vouch for private addresses; one public IP in the list would void the whole
    # certificate on every phone, so leave those out.
    allowed = [ipaddress.ip_network(n) for n in CA_NETS]
    dropped = [i for i in ips if not any(ipaddress.ip_address(i) in n for n in allowed)]
    for i in dropped:
        print(f"  note: {i} is not a home-network address; not putting it in the certificate")
    want_ips = (set(ips) - set(dropped)) | {"127.0.0.1"}
    if CERT_FILE.exists() and KEY_FILE.exists() and not force:
        try:
            have_ips, _ = cert_sans(CERT_FILE)
            leaf = x509.load_pem_x509_certificate(CERT_FILE.read_bytes())
            expires = leaf.not_valid_after_utc
            try:
                leaf.verify_directly_issued_by(ca)
                signed_by_ca = True
            except Exception:
                signed_by_ca = False
            if not signed_by_ca:
                print("  certificate is not signed by the local CA (older version); making a new one")
            elif expires < dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=2):
                print(f"  certificate expires {expires:%Y-%m-%d}; making a new one")
            elif want_ips <= have_ips:
                return
            else:
                print(f"  certificate does not cover {sorted(want_ips - have_ips)}; making a new one")
        except Exception as e:  # unreadable -> regenerate
            print(f"  certificate unreadable ({e}); making a new one")

    CERT_DIR.mkdir(parents=True, exist_ok=True)
    host = socket.gethostname()
    dns = sorted({"localhost", host.lower(), f"{host}.local".lower()})
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"{host.lower()}.local"),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Cross Reality Project Test")])
    now = dt.datetime.now(dt.timezone.utc)
    san = x509.SubjectAlternativeName(
        [x509.DNSName(d) for d in dns] +
        [x509.IPAddress(ipaddress.ip_address(i)) for i in sorted(want_ips)])
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(ca.subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=390))      # Apple rejects > 398 days
            .add_extension(san, critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, key_encipherment=False,
                                         content_commitment=False, data_encipherment=False,
                                         key_agreement=False, key_cert_sign=False, crl_sign=False,
                                         encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))
    KEY_FILE.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                           serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    # Serve the chain (server cert + CA) so phones can build the path to the installed CA
    CERT_FILE.write_bytes(cert.public_bytes(serialization.Encoding.PEM) + ca.public_bytes(serialization.Encoding.PEM))
    print(f"  made server certificate {CERT_FILE}  (IPs {sorted(want_ips)}, names {dns}), signed by the local CA")


# ── Tiny PNG icon (for Add to Home Screen), no image library needed ──────────
def make_icon(size: int) -> bytes:
    rows = []
    c = size / 2
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            dx, dy = (x - c) / size, (y - c) / size
            r2 = dx * dx + dy * dy
            if 0.09 < r2 < 0.13:                     # ring
                px = (230, 230, 240)
            elif abs(dx) < 0.05 and dy < 0 and r2 < 0.09 and dy > -0.28:
                px = (220, 40, 40)                   # red "north" needle
            elif abs(dx) < 0.05 and dy >= 0 and r2 < 0.09:
                px = (40, 80, 220)                   # blue "south" needle
            elif abs(dy) < 0.05 and dx > 0 and r2 < 0.09:
                px = (40, 170, 60)                   # green east
            elif abs(dy) < 0.05 and dx < 0 and r2 < 0.09:
                px = (220, 190, 30)                  # yellow west
            else:
                px = (12, 16, 30)
            row += bytes(px)
        rows.append(bytes(row))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))
