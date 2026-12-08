"""
Payload encryption between nodes (peer <-> tracker, peer <-> peer).

Classic Diffie-Hellman (Kurose slide 54-55). The tracker makes the public DH
parameters (p, g) once at start and gives them to peers with its public key.
Every node makes its own DH key pair (private a, public A = g^a mod p).
Two nodes get the same secret g^(ab) mod p without sending it; HKDF
(RFC 5869) turns it into an AES-256 key.

Payloads are encrypted with AES-256-GCM: a new random 12-byte nonce per
payload and a 16-byte tag, so a changed or fake payload is detected.

Wire format: base64(nonce 12 B + ciphertext + tag 16 B).
The sender puts its public value A (hex) in the X-Pub header.
"""

import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import dh
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

NONCE_LEN = 12
TAG_LEN = 16

PARAMS = None       # DH parameters (p, g), the same on every node
MY_PRIVATE = None   # private key a of this node


class CryptoError(Exception):
    """Raised when an encrypted payload cannot be trusted."""


def setup(p=None, g=2):
    """Tracker: setup() makes new parameters. Peer: setup(p, g) uses the tracker's."""
    global PARAMS, MY_PRIVATE
    if p is None:
        PARAMS = dh.generate_parameters(generator=g, key_size=2048, backend=None)
    else:
        PARAMS = dh.DHParameterNumbers(p, g).parameters(backend=None)
    MY_PRIVATE = PARAMS.generate_private_key()


def params_info():
    """Public parameters and public key of this node, to send to others."""
    return {"p": "%x" % PARAMS.parameter_numbers().p,
            "g": PARAMS.parameter_numbers().g,
            "pub": my_public()}


def my_public():
    """Public value A = g^a mod p of this node, as hex."""
    return "%x" % MY_PRIVATE.public_key().public_numbers().y


def not_encrypted(headers):
    """True if a request between nodes came without encryption."""
    return headers.get("x-encrypted") != "1"


def pair_key(other_public_hex):
    """AES key known only by this node and the owner of other_public_hex."""
    try:
        y = int(other_public_hex, 16)
        other = dh.DHPublicNumbers(y, PARAMS.parameter_numbers()).public_key(backend=None)
        shared = MY_PRIVATE.exchange(other)              # g^(ab) mod p
    except Exception:
        raise CryptoError("Bad public key")
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                info=b"streaprous", backend=None).derive(shared)


def encrypt_bytes(data, key):
    """Encrypt bytes with AES-256-GCM. Returns base64 bytes."""
    nonce = os.urandom(NONCE_LEN)
    return base64.b64encode(nonce + AESGCM(key).encrypt(nonce, data, None))


def decrypt_bytes(data, key):
    """Decrypt and check the GCM tag. Raise CryptoError if anything is wrong."""
    try:
        raw = base64.b64decode(data, validate=True)
    except ValueError:
        raise CryptoError("Encrypted payload is not valid base64")
    if len(raw) < NONCE_LEN + TAG_LEN:
        raise CryptoError("Encrypted payload is too short")
    try:
        return AESGCM(key).decrypt(raw[:NONCE_LEN], raw[NONCE_LEN:], None)
    except InvalidTag:
        raise CryptoError("Bad payload tag (changed or wrong key)")
