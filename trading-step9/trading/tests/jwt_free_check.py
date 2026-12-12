"""Test helper: verifies an ES256 token (what a VAPID header carries) without a JWT library."""
import base64, json
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils

def unb64(t): return base64.urlsafe_b64decode(t + "=" * (-len(t) % 4))

def verify(token, raw):
    """Claims of the token when its signature matches the public key `raw` (uncompressed P-256 point); raises when it does not."""
    head, body, sig = token.split(".")
    key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)
    r, s = int.from_bytes(unb64(sig)[:32], "big"), int.from_bytes(unb64(sig)[32:], "big")
    key.verify(utils.encode_dss_signature(r, s), f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256()))
    return json.loads(unb64(body))
