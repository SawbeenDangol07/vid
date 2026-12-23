import ipaddress
import socket
import time
from collections import defaultdict, deque
from threading import Lock
from urllib.parse import urlparse


class SecurityError(ValueError):
    """Raised when a URL fails safety or SSRF validation."""


def validate_public_url(raw_url: str) -> str:
    if not raw_url or not isinstance(raw_url, str):
        raise SecurityError("Please enter a valid video or song link.")

    url = raw_url.strip()
    if len(url) > 2048:
        raise SecurityError("URL is too long.")

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise SecurityError("Only http:// and https:// links are supported.")

    hostname = (parsed.hostname or "").strip().lower()
    if not hostname or "." not in hostname or hostname in ("localhost", "localhost.localdomain"):
        raise SecurityError("Invalid or unsupported domain name.")

    try:
        addr_infos = socket.getaddrinfo(hostname, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise SecurityError("Could not resolve the domain name. Please check the link.") from exc

    if not addr_infos:
        raise SecurityError("Could not resolve host address.")

    for info in addr_infos:
        ip_str = info[4][0]
        ip_obj = ipaddress.ip_address(ip_str)
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            raise SecurityError("Private or internal network URLs are not permitted.")

    return url


class SlidingWindowRateLimiter:
    def __init__(self, max_requests: int, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()
        self._last_gc = time.monotonic()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            if now - self._last_gc > 120:
                stale_keys = [
                    k for k, q in self._hits.items() if not q or q[-1] < cutoff
                ]
                for k in stale_keys:
                    del self._hits[k]
                self._last_gc = now

            bucket = self._hits[key]
            while bucket and bucket[0] < cutoff:
                bucket.popleft()

            if len(bucket) >= self.max_requests:
                return False

            bucket.append(now)
            return True
