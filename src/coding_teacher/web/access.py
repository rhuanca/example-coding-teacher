"""Second lock behind Cloudflare Access: verify the signed assertion it adds.

After sign-in, Cloudflare Access sends every request on with a
`Cf-Access-Jwt-Assertion` header: a JWT signed (RS256) with the team's keys,
naming this application (audience) and the team (issuer). The app checks it, so
a request that reaches it any other way (a misconfigured tunnel, something on
the same machine) is refused before any page runs.

Nothing secret is sent anywhere: the app only downloads the team's PUBLIC keys
from https://<team domain>/cdn-cgi/access/certs.
"""

import logging
import time
from collections.abc import Callable

import jwt

log = logging.getLogger(__name__)

HEADER = "Cf-Access-Jwt-Assertion"
FETCH_TIMEOUT = 3  # seconds to download the keys
KEYS_DOWN_SECONDS = 15  # after a failed download, refuse at once for this long


class AccessDenied(Exception):
    """The request did not come through Cloudflare Access for this application."""


def certs_url(team_domain: str) -> str:
    return f"https://{team_domain}/cdn-cgi/access/certs"


class AccessVerifier:
    def __init__(self, team_domain: str, audience: str,
                 key_for: Callable[[str], object] | None = None):
        """`key_for(token)` returns the public key that should have signed the
        token. By default it comes from the team's published keys (cached)."""
        self.issuer = f"https://{team_domain}"
        self.audience = audience
        self.client = None
        if key_for is None:
            self.client = jwt.PyJWKClient(certs_url(team_domain), cache_keys=True,
                                          timeout=FETCH_TIMEOUT)
            key_for = lambda token: self.client.get_signing_key_from_jwt(token).key  # noqa: E731
        self._key_for = key_for
        self._keys_down_until = 0.0

    def verify(self, token: str | None) -> str:
        """The signed-in email. Raises AccessDenied (and logs why) otherwise.

        Blocking (it may download the keys): call it from a worker thread.
        """
        if not token:
            raise AccessDenied("no access token")
        if time.monotonic() < self._keys_down_until:
            # The keys could not be downloaded a moment ago: do not make every
            # request wait for the network again. Refusing is the safe side.
            raise AccessDenied("keys unavailable")
        try:
            key = self._key_for(token)
        except (jwt.PyJWKClientConnectionError, OSError) as e:
            self._keys_down_until = time.monotonic() + KEYS_DOWN_SECONDS
            log.warning("access token rejected: %s: %s", type(e).__name__, e)
            raise AccessDenied(type(e).__name__) from e
        except (jwt.PyJWTError, ValueError) as e:
            log.warning("access token rejected: %s: %s", type(e).__name__, e)
            raise AccessDenied(type(e).__name__) from e
        try:
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],  # never what the token says it is
                audience=self.audience,
                issuer=self.issuer,
                options={"require": ["exp", "iat", "aud", "iss"]},
            )
        except (jwt.PyJWTError, ValueError) as e:
            log.warning("access token rejected: %s: %s", type(e).__name__, e)
            raise AccessDenied(type(e).__name__) from e
        return str(claims.get("email", ""))
