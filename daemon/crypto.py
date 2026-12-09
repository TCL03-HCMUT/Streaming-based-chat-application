import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import dh
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.backends import default_backend
NONCE_LEN = 12
TAG_LEN = 16

PARAMS = None       # (p, g)
MY_PRIVATE = None   # private_key a, public_key A


class CryptoError(Exception):
    pass


def setup(p=None, g=2):
    global PARAMS, MY_PRIVATE
    if p is None:
        PARAMS = dh.generate_parameters(generator=g, key_size=512, backend=default_backend())
    else:
        PARAMS = dh.DHParameterNumbers(p, g).parameters(default_backend())
    MY_PRIVATE = PARAMS.generate_private_key() #random a and computes A


def params_info():
    return {"p": PARAMS.parameter_numbers().p,
            "g": PARAMS.parameter_numbers().g,
            "pub": my_public()}


def my_public():
    return MY_PRIVATE.public_key().public_numbers().y


def not_encrypted(headers):
    return headers.get("x-encrypted") != "1"


def pair_key(other_public):
    try:
        y = int(other_public)
        other = dh.DHPublicNumbers(y, PARAMS.parameter_numbers()).public_key(default_backend())
        shared = MY_PRIVATE.exchange(other)    
    except Exception:
        raise CryptoError("Key exchange failed")
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                info=b"streaprous", backend=default_backend()).derive(shared)


def encrypt_bytes(data, key):
    nonce = os.urandom(NONCE_LEN)
    return base64.b64encode(nonce + AESGCM(key).encrypt(nonce, data, None))


def decrypt_bytes(data, key):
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
