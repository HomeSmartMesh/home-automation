import base64
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_der_public_key
from cryptography.x509.oid import NameOID

from attestation import DESCRIPTION, REVOKED_SECONDS, Attestation, NotProven, Unavailable


def der(tag, *parts):
    body = b"".join(parts)
    size = bytes([len(body)]) if len(body) < 128 else bytes([0x82]) + len(body).to_bytes(2, "big")
    return tag + size + body


def number(value, tag=b"\x02"):
    return der(tag, bytes([value]))


def field(tag, content):
    """An explicit tag of the hardware's list."""
    return der(bytes([0xA0 | tag]) if tag < 31 else bytes([0xBF, 0x80 | tag >> 7, tag & 0x7F]), content)


def name(text):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])


class Maker:
    """Stands in for Google and for the secure hardware of a phone."""

    def __init__(self):
        self.now = datetime.now(timezone.utc)
        self.root_key, self.batch_key = (ec.generate_private_key(ec.SECP256R1()) for _ in range(2))
        self.root = self.certificate("root", self.root_key.public_key(), "root", self.root_key)
        self.batch = self.certificate("batch", self.batch_key.public_key(), "root", self.root_key)

    def certificate(self, subject, public, issuer, signer, description=None, days=10):
        builder = (x509.CertificateBuilder().subject_name(name(subject)).issuer_name(name(issuer)).public_key(public)
                   .serial_number(x509.random_serial_number()).not_valid_before(self.now - timedelta(days=20))
                   .not_valid_after(self.now + timedelta(days=days)))
        if description:
            builder = builder.add_extension(x509.UnrecognizedExtension(DESCRIPTION, description), critical=False)
        return builder.sign(signer, hashes.SHA256())

    def roots(self, path):
        path.write_bytes(self.root.public_bytes(Encoding.PEM))
        return path

    @staticmethod
    def description(challenge, level=2, origin=0, purposes=(2,), locked=255, boot=0, where="hardware"):
        enforced = der(b"\x30", field(1, der(b"\x31", *map(number, purposes))), field(2, number(3)), field(702, number(origin)),
                       field(704, der(b"\x30", der(b"\x04", b"k" * 32), number(locked, b"\x01"), number(boot, b"\x0a"),
                                      der(b"\x04", b"h" * 32))))
        lists = [der(b"\x30"), enforced] if where == "hardware" else [enforced, der(b"\x30")]
        return der(b"\x30", number(100), number(level, b"\x0a"), number(100), number(level, b"\x0a"),
                   der(b"\x04", challenge), der(b"\x04"), *lists)

    def chain(self, key, challenge, batch=None, **changes):
        leaf = self.certificate("key", load_der_public_key(key), "batch", self.batch_key, self.description(challenge, **changes))
        return self.encode(leaf, batch or self.batch, self.root)

    @staticmethod
    def encode(*certificates):
        return [base64.b64encode(item.public_bytes(Encoding.DER)).decode() for item in certificates]


class AttestationTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.maker, self.revoked = Maker(), {}
        self.check = Attestation(self.maker.roots(Path(folder.name) / "roots.pem"), lambda: {"entries": self.revoked})
        self.private = ec.generate_private_key(ec.SECP256R1())
        self.key = self.public(self.private)

    @staticmethod
    def public(private):
        return private.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)

    def refused(self, reason, chain, challenge=b"c" * 32):
        with self.assertRaisesRegex(NotProven, reason):
            self.check.check(self.key, chain, challenge)

    def test_a_key_in_hardware_is_accepted(self):
        for level, shown in ((1, "TEE"), (2, "StrongBox")):
            self.assertEqual(self.check.check(self.key, self.maker.chain(self.key, b"c" * 32, level=level), b"c" * 32), shown)

    def test_everything_else_is_refused(self):
        for reason, changes in (("secure hardware", {"level": 0}), ("wasn't made", {"origin": 2}), ("only for signing", {"purposes": (2, 7)}),
                                ("unlocked", {"locked": 0}), ("unlocked", {"boot": 2}), ("wasn't made", {"where": "software"})):
            self.refused(reason, self.maker.chain(self.key, b"c" * 32, **changes))
        good = self.maker.chain(self.key, b"c" * 32)
        self.refused("another request", good, b"d" * 32)
        self.refused("don't come from Google", Maker().chain(self.key, b"c" * 32))
        self.refused("don't belong together", [Maker().chain(self.key, b"c" * 32)[0], *good[1:]])
        self.refused("another key", self.maker.chain(self.public(ec.generate_private_key(ec.SECP256R1())), b"c" * 32))
        for broken in (None, [], good[:1], ["x", "y"], [good[0], 5], good * 5):
            self.refused("certificates of the key", broken)

    def test_an_attested_key_can_not_vouch_for_another(self):
        """The holder of a real key signs a certificate with a made-up description below it."""
        own = self.maker.certificate("own", self.private.public_key(), "batch", self.maker.batch_key, self.maker.description(b"c" * 32))
        copied = ec.generate_private_key(ec.SECP256R1())
        self.key = self.public(copied)
        fake = self.maker.certificate("fake", copied.public_key(), "own", self.private, self.maker.description(b"c" * 32))
        self.refused("another key", self.maker.encode(fake, own, self.maker.batch, self.maker.root))

    def test_expired_and_revoked_certificates_are_refused(self):
        old = self.maker.certificate("batch", self.maker.batch_key.public_key(), "root", self.maker.root_key, days=-1)
        self.refused("expired", self.maker.chain(self.key, b"c" * 32, batch=old))
        chain = self.maker.chain(self.key, b"c" * 32)
        self.check.check(self.key, chain, b"c" * 32)
        self.revoked[f"{self.maker.batch.serial_number:x}"] = {"status": "REVOKED"}
        self.check.fetched -= REVOKED_SECONDS + 1
        self.refused("revoked", chain)

    def test_without_the_list_nothing_is_accepted(self):
        def offline():
            raise OSError
        self.check.fetch = offline
        with self.assertRaises(Unavailable):
            self.check.check(self.key, self.maker.chain(self.key, b"c" * 32), b"c" * 32)

    def test_the_stored_roots_are_the_two_of_google(self):
        self.assertEqual(len(Attestation(fetch=dict).roots), 2)


if __name__ == "__main__":
    unittest.main()
