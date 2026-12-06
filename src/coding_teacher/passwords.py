"""Password hashing with stdlib scrypt. Used by the CLI (add-user) and web login.

Stored format: scrypt$n$r$p$salt_hex$digest_hex. The cost is stored with each
hash, so it can be raised later without breaking existing passwords.
"""

import hashlib
import hmac
import secrets

# OWASP minimum for scrypt. Needs ~128 MiB, above scrypt's 32 MiB default limit.
_N, _R, _P = 2**17, 8, 1
_MAXMEM = 2**28


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt, _N, _R, _P)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """True only for the right password. A malformed hash is simply False."""
    try:
        scheme, n, r, p, salt_hex, digest_hex = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = bytes.fromhex(digest_hex)
        digest = _scrypt(password, bytes.fromhex(salt_hex), int(n), int(r), int(p))
    except ValueError:
        return False
    return hmac.compare_digest(digest, expected)


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=_MAXMEM)
