"""Fetch a web page and extract its article text. Links come from strangers, so every address is
checked, and the connection goes to the address that was checked."""

import asyncio
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import httpx
import trafilatura

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; news-reader/1.0)", "Accept": "text/html"}
TIMEOUT = 10
MAX_BYTES = 2_000_000
MAX_REDIRECTS = 5
MIN_TEXT = 600  # shorter results are usually cookie notices or error pages


class Refused(Exception):
    pass


async def _public_address(host: str, port: int) -> str:
    """Resolve a host, refusing private, local and cloud-metadata addresses. IPv4 only."""
    infos = await asyncio.get_running_loop().getaddrinfo(
        host, port, family=socket.AF_INET, type=socket.SOCK_STREAM
    )
    addresses = [ipaddress.ip_address(info[4][0]) for info in infos]
    if not addresses or any(not a.is_global or a.is_multicast for a in addresses):
        raise Refused("not a public address")
    return str(addresses[0])


async def _get(client: httpx.AsyncClient, url: str) -> str:
    for _ in range(MAX_REDIRECTS + 1):
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)
        if parts.scheme not in ("http", "https") or not host or port not in (80, 443):
            raise Refused("not a normal web link")
        if host == "medium.com" or host.endswith(".medium.com"):
            raise Refused("Medium pages are never fetched")

        address = await _public_address(host, port)
        request = client.build_request(
            "GET",
            httpx.URL(url).copy_with(host=address, fragment=None, userinfo=b""),
            headers={"Host": httpx.URL(url).netloc.rpartition(b"@")[2].decode()},
            extensions={"sni_hostname": host},  # certificate is still checked against the real name
        )
        response = await client.send(request, stream=True)
        try:
            if response.is_redirect:
                url = urljoin(url, response.headers["location"])
                continue
            response.raise_for_status()
            if "html" not in response.headers.get("content-type", ""):
                raise Refused("not an HTML page")
            body = bytearray()
            async for chunk in response.aiter_bytes(65536):
                body += chunk
                if len(body) >= MAX_BYTES:
                    break
            return bytes(body[:MAX_BYTES]).decode(response.charset_encoding or "utf-8", "replace")
        finally:
            await response.aclose()
    raise Refused("too many redirects")


async def fetch_text(url: str) -> str:
    """The article's text, or "" if the page is refused, blocked or has too little text."""
    for attempt in (1, 2):
        try:
            async with asyncio.timeout(TIMEOUT):
                # A client per page: connections are keyed by address, which several sites can share
                async with httpx.AsyncClient(headers=HEADERS, timeout=TIMEOUT, trust_env=False) as client:
                    html = await _get(client, url)
            text = await asyncio.to_thread(trafilatura.extract, html) or ""
            return text if len(text) >= MIN_TEXT else ""
        except Exception as e:
            print(f"[fetch] No text from {urlsplit(url).hostname}: {type(e).__name__}: {str(e)[:100]}")
            if attempt == 2 or not isinstance(e, (OSError, httpx.TransportError)):  # OSError covers timeouts
                return ""
            await asyncio.sleep(2)  # possibly a brief network problem: try once more
