"""Single enrolled device request-signing protocol; no claim of hardware attestation."""
import base64
import hashlib
import json
import re
import time
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.exceptions import InvalidSignature

class Denied(ValueError):
    pass


def load_key(pem):
    key = serialization.load_pem_public_key(pem)
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError('P-256 public key required')
    return key


def message(device, method, path, timestamp, nonce, body):
    return json.dumps(['OMEGA-REQUEST-V1', device, method, path, timestamp, nonce,
                       hashlib.sha256(body).hexdigest()], separators=(',', ':'), ensure_ascii=True).encode('ascii')


def verify(key, expected_device, method, path, body, headers, now=None):
    try:
        device = headers['x-device-id']
        stamp = headers['x-omega-timestamp']
        nonce = headers['x-omega-nonce']
        encoded = headers['x-omega-signature']
        if device != expected_device or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', device):
            raise Denied('request rejected')
        if not re.fullmatch(r'[0-9]{1,10}', stamp) or not re.fullmatch(r'[0-9a-f]{32}', nonce):
            raise Denied('request rejected')
        if abs((time.time() if now is None else now) - int(stamp)) > 60 or len(encoded) > 128:
            raise Denied('request rejected')
        signature = base64.b64decode(encoded, validate=True)
        key.verify(signature, message(device, method, path, stamp, nonce, body), ec.ECDSA(hashes.SHA256()))
        return device, nonce
    except (KeyError, ValueError, TypeError, InvalidSignature):
        raise Denied('request rejected') from None
