"""The only function that downloads anything.

http and https only, public addresses only, every redirect rechecked, size capped, one request a
second per domain, robots.txt respected.
"""

import asyncio
import ipaddress
import socket
import time
from collections import defaultdict
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

USER_AGENT = "FinSightAI/0.1 (research)"
MAX_BYTES = 50 * 1024 * 1024
MAX_REDIRECTS = 5
GAP_SECONDS = 1.0
API_HOSTS = {"data.sec.gov", "api.tavily.com"}  # documented public APIs, not crawled pages


class FetchError(Exception):
    pass


class BlockedAddress(FetchError):
    pass


@dataclass
class Fetched:
    url: str
    content: bytes
    content_type: str
    etag: str | None


_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
_last: dict[str, float] = {}
_robots: dict[str, RobotFileParser] = {}


async def check_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise BlockedAddress(f"Only http and https addresses are allowed: {url[:200]}")
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise FetchError(f"Cannot resolve {parts.hostname}") from e
    for info in infos:
        _check_ip(str(info[4][0]))


def _check_ip(address: str) -> None:
    ip = ipaddress.ip_address(address.split("%")[0])
    if not ip.is_global or ip.is_multicast:
        raise BlockedAddress(f"Address {ip} is private or local")


async def safe_fetch(url: str, *, user_agent: str = USER_AGENT, max_bytes: int = MAX_BYTES,
                     seconds: float = 60, headers: dict[str, str] | None = None,
                     transport: httpx.AsyncBaseTransport | None = None) -> Fetched:
    async with httpx.AsyncClient(timeout=seconds, transport=transport,
                                 headers={"User-Agent": user_agent, **(headers or {})}) as client:
        for _ in range(MAX_REDIRECTS + 1):
            await check_url(url)
            host = urlsplit(url).hostname or ""
            if host not in API_HOSTS and not await _allowed_by_robots(client, url):
                raise FetchError(f"robots.txt does not allow {url}")
            async with _locks[host]:
                await _pace(host)
                try:
                    async with client.stream("GET", url) as r:
                        # The name may resolve differently at connect time, so check the real peer too.
                        stream = r.extensions.get("network_stream")
                        peer = stream.get_extra_info("server_addr") if stream else None
                        if peer:
                            _check_ip(str(peer[0]))
                        if r.is_redirect:
                            url = urljoin(url, r.headers["location"])
                            continue
                        if r.status_code != 200:
                            raise FetchError(f"HTTP {r.status_code} from {host}")
                        if int(r.headers.get("content-length") or 0) > max_bytes:
                            raise FetchError(f"File is larger than {max_bytes // 1024 // 1024} MB")
                        body = bytearray()
                        async for chunk in r.aiter_bytes():
                            body += chunk
                            if len(body) > max_bytes:
                                raise FetchError(f"File is larger than {max_bytes // 1024 // 1024} MB")
                        return Fetched(url, bytes(body), r.headers.get("content-type", ""), r.headers.get("etag"))
                except httpx.HTTPError as e:
                    raise FetchError(f"{host}: {type(e).__name__}") from e
        raise FetchError("Too many redirects")


async def _pace(host: str) -> None:
    wait = _last.get(host, 0) + GAP_SECONDS - time.monotonic()
    if wait > 0:
        await asyncio.sleep(wait)
    _last[host] = time.monotonic()


async def _allowed_by_robots(client: httpx.AsyncClient, url: str) -> bool:
    parts = urlsplit(url)
    base = f"{parts.scheme}://{parts.netloc}"
    if base not in _robots:
        rules = RobotFileParser()
        try:
            r = await client.get(base + "/robots.txt")
            rules.parse(r.text.splitlines() if r.status_code == 200 else [])
        except httpx.HTTPError:
            rules.parse([])
        _robots[base] = rules
    return _robots[base].can_fetch(USER_AGENT, url)
