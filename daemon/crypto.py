import base64
import os

from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import dh
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

PARAMS = None       # (p, g)
MY_PRIVATE = None   # secret a and public A


def setup(p=None, g=2):
    global PARAMS, MY_PRIVATE
    if p is None:
        PARAMS = dh.generate_parameters(generator=g, key_size=512, backend=default_backend())
    else:
        PARAMS = dh.DHParameterNumbers(p, g).parameters(default_backend())
    MY_PRIVATE = PARAMS.generate_private_key()


def my_public():
    return MY_PRIVATE.public_key().public_numbers().y


def pair_key(other_public):
    other = dh.DHPublicNumbers(int(other_public), PARAMS.parameter_numbers()).public_key(default_backend())
    shared = MY_PRIVATE.exchange(other)
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                info=b"streaprous", backend=default_backend()).derive(shared)


def encrypt_bytes(data, key):
    nonce = os.urandom(12)
    return base64.b64encode(nonce + AESGCM(key).encrypt(nonce, data, None))


def decrypt_bytes(data, key):
    raw = base64.b64decode(data)
    return AESGCM(key).decrypt(raw[:12], raw[12:], None)
