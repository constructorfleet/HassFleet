"""SCRAM-SHA-256 for the disposable EMQX dashboard acceptance client."""

import base64
import hashlib
import hmac


def scram_proof(username, password, client_nonce, challenge):
    salt = challenge["salt"]
    iterations = challenge["iterations"]
    decoded = base64.b64decode(
        salt + "=" * (-len(salt) % 4), altchars=b"-_", validate=True
    )
    assert (
        challenge["mechanism"] == "SCRAM-SHA-256"
        and type(iterations) is int
        and 4096 <= iterations <= 10_000_000
        and len(decoded) == 16
        and 1 <= len(challenge["server_nonce"]) <= 128
    ), "Unexpected EMQX SCRAM challenge profile"
    server_nonce = challenge["server_nonce"]
    combined = client_nonce + server_nonce
    escaped = username.replace("=", "=3D").replace(",", "=2C")
    message = (
        f"n={escaped},r={client_nonce},r={combined},s={salt},i={iterations},c=biws,r={combined}"
    ).encode()
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), decoded, iterations)
    client_key = hmac.digest(salted, b"Client Key", "sha256")
    client_signature = hmac.digest(
        hashlib.sha256(client_key).digest(), message, "sha256"
    )
    verifier = bytes(a ^ b for a, b in zip(client_key, client_signature, strict=True))
    server_key = hmac.digest(salted, b"Server Key", "sha256")
    signature = hmac.digest(server_key, message, "sha256")
    return (
        combined,
        base64.b64encode(verifier).decode(),
        base64.b64encode(signature).decode(),
    )
