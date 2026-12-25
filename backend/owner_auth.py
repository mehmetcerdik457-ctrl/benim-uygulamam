"""Verify a pre-provisioned local capability, not a Google identity."""
import hashlib
import hmac
import re


def verify_owner(token, digest):
    if type(token) is not str or type(digest) is not str:
        return False
    if not re.fullmatch(r'[0-9a-f]{64}', token) or not re.fullmatch(r'[0-9a-f]{64}', digest):
        return False
    return hmac.compare_digest(hashlib.sha256(token.encode('ascii')).hexdigest(), digest)
