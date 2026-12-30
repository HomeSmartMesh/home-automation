"""Android's proof that a key was made in the secure hardware of a phone, and can't leave it.

The phone sends a chain of certificates. The first one describes the key, the last one is Google's. The rules are from
https://developer.android.com/privacy-and-security/security-key-attestation
"""

import base64
import json
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

ROOTS = Path(__file__).with_name("attestation-roots.pem")   # From https://android.googleapis.com/attestation/root
REVOKED = "https://android.googleapis.com/attestation/status"
REVOKED_SECONDS = 86400                                     # Google lets the list be kept for a day
DESCRIPTION = x509.ObjectIdentifier("1.3.6.1.4.1.11129.2.1.17")
FACTORY_ROOT = "f92009e853b6b045"   # Google: trust chains of this root also after their certificates expired
CHAIN_MOST = 10
HARDWARE = {1: "TEE", 2: "StrongBox"}
PURPOSE, ORIGIN, ROOT_OF_TRUST = 1, 702, 704                # Tags in the list of what the hardware enforces
SIGN, VERIFY, GENERATED, VERIFIED = 2, 3, 0, 0


class NotProven(ValueError):
    """The certificates don't show that the key is in secure hardware."""


class Unavailable(Exception):
    """Google's list of revoked certificates can't be read now."""


def _items(data):
    """The (tag, content) pairs of a DER sequence or set. Android uses tags above 30, which take more than one byte."""
    items, at = [], 0
    while at < len(data):
        tag, at = data[at], at + 1
        if tag & 0x1F == 0x1F:
            tag = 0
            while True:
                byte, at = data[at], at + 1
                tag = tag << 7 | byte & 0x7F
                if not byte & 0x80:
                    break
            tag += 0x1000           # Kept apart from the one-byte tags
        size, at = data[at], at + 1
        if size & 0x80:
            count = size & 0x7F
            size, at = int.from_bytes(data[at:at + count], "big"), at + count
        if at + size > len(data):
            raise NotProven("The certificate of the key is damaged")
        items.append((tag, data[at:at + size]))
        at += size
    return items


def _field(items, number):
    """The content of the explicit tag, or None."""
    wanted = 0xA0 | number if number < 31 else 0x1000 + number
    return next((_items(content)[0][1] for tag, content in items if tag == wanted), None)


def _number(content):
    return None if content is None else int.from_bytes(content, "big")


def _public(certificate):
    return certificate.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)


class Attestation:
    def __init__(self, roots=ROOTS, fetch=None):
        self.roots = {_public(root) for root in x509.load_pem_x509_certificates(Path(roots).read_bytes())}
        self.fetch = fetch or self._fetch
        self.lock = threading.Lock()
        self.revoked, self.fetched = frozenset(), 0

    @staticmethod
    def _fetch():
        with urllib.request.urlopen(REVOKED, timeout=8) as reply:
            return json.load(reply)

    def _revoked(self):
        with self.lock:
            if not self.fetched or time.time() - self.fetched > REVOKED_SECONDS:
                try:
                    self.revoked = frozenset(self.fetch()["entries"])
                except (OSError, ValueError, KeyError, TypeError) as error:
                    raise Unavailable("Silent can't read Google's list of revoked certificates now") from error
                self.fetched = time.time()
            return self.revoked

    def check(self, key, chain, challenge):
        """Where the hardware keeps the key, or NotProven. `key` is X.509 DER, `chain` a list of base64 DER."""
        try:
            return self._check(key, chain, challenge)
        except (IndexError, TypeError, ValueError) as error:
            if isinstance(error, NotProven):
                raise
            raise NotProven("The certificates of the key can't be read") from error

    def _check(self, key, chain, challenge):
        if not isinstance(chain, list) or not 2 <= len(chain) <= CHAIN_MOST:
            raise NotProven("The certificates of the key are missing")
        certificates = [x509.load_der_x509_certificate(base64.b64decode(item, validate=True)) for item in chain]
        root = certificates[-1]
        if _public(root) not in self.roots:
            raise NotProven("The certificates of the key don't come from Google")
        try:
            for certificate, issuer in zip(certificates, certificates[1:] + [root]):
                certificate.verify_directly_issued_by(issuer)
        except (InvalidSignature, ValueError, TypeError) as error:
            raise NotProven("The certificates of the key don't belong together") from error

        now = datetime.now(timezone.utc)
        names = {str(part.value).lower() for part in root.subject}
        if FACTORY_ROOT not in names and any(
                not item.not_valid_before_utc <= now <= item.not_valid_after_utc for item in certificates[1:]):
            raise NotProven("A certificate of the key has expired")
        revoked = self._revoked()
        if any(f"{item.serial_number:x}" in revoked for item in certificates):
            raise NotProven("Google has revoked a certificate of the key")

        # Whoever holds an attested key could sign another description below it. Only the one nearest to the root counts.
        described = [index for index, item in enumerate(certificates)
                     if any(extension.oid == DESCRIPTION for extension in item.extensions)]
        if described != [0] or _public(certificates[0]) != key:
            raise NotProven("The certificates describe another key")
        content = certificates[0].extensions.get_extension_for_oid(DESCRIPTION).value.value
        description = _items(_items(content)[0][1])
        level, keymaster_level = _number(description[1][1]), _number(description[3][1])
        if level not in HARDWARE or keymaster_level not in HARDWARE:
            raise NotProven("The key isn't in secure hardware")
        if description[4][1] != challenge:
            raise NotProven("The proof is for another request")
        enforced = _items(description[7][1])
        if _number(_field(enforced, ORIGIN)) != GENERATED:
            raise NotProven("The key wasn't made in the secure hardware")
        purposes = {_number(item) for _, item in _items(_field(enforced, PURPOSE) or b"")}
        if SIGN not in purposes or purposes - {SIGN, VERIFY}:
            raise NotProven("The key isn't only for signing")
        trust = _items(_field(enforced, ROOT_OF_TRUST) or b"")
        if len(trust) < 3 or not _number(trust[1][1]) or _number(trust[2][1]) != VERIFIED:
            raise NotProven("Android on this phone is unlocked or changed")
        return HARDWARE[min(level, keymaster_level)]
