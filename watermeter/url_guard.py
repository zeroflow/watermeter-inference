"""Guard for addresses the server contacts on behalf of a user: camera images and the MQTT connection test.

The only module that sends HTTP requests. Loopback, link-local and similar targets are refused and redirects are not
followed; private and carrier-grade NAT addresses are allowed, because cameras live there. A name is looked up once:
the connection goes to an address that was checked, never to the result of a second lookup.
"""

import asyncio
import ipaddress
import logging
import socket
import zlib
from contextlib import asynccontextmanager
from typing import AsyncIterator, Awaitable, Callable
from urllib.parse import urlsplit

import httpx

from .config_utils import mask_url

# Both log below WARNING what may contain camera credentials: httpx the full request URL, httpcore response headers.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)

# Checked in this order. The README lists the same ranges. The IPv6 part of "reserved" is everything outside global
# unicast (2000::/3), unique local (fc00::/7) and the old site-local range.
REFUSED_RANGES = {
    kind: [ipaddress.ip_network(network) for network in networks]
    for kind, networks in {
        "loopback": ["127.0.0.0/8", "::1/128"],
        "unspecified": ["0.0.0.0/8", "::/128"],
        "link-local": ["169.254.0.0/16", "fe80::/10"],
        "multicast": ["224.0.0.0/4", "ff00::/8"],
        "reserved": [
            "240.0.0.0/4",
            "::/3",
            "4000::/2",
            "8000::/2",
            "c000::/3",
            "e000::/4",
            "f000::/5",
            "f800::/6",
            "fe00::/9",
        ],
    }.items()
}

# What a fetch raises when the camera cannot be reached, answers with an error or has an unusable URL.
FETCH_ERRORS = (httpx.HTTPError, httpx.InvalidURL)

# Far above real cameras: a JPEG of 12 megapixels has up to about 10 MB, an uncompressed 4K image about 25 MB.
MAX_ANSWER_MB = 32

# Wait for one address of a name while there are others to try, so that a dead one costs little. Long enough for a lost
# first packet, which is repeated after 1 s.
NEXT_ADDRESS_AFTER = 3  # seconds

SAVE_CHECK_TIMEOUT = 5  # seconds to resolve a name while the user waits for the save

PERCENT_HINT = (
    "Write special characters in the user name or password as percent codes, for example %40 for @ and %3A for :"
)

FetchFn = Callable[[str], Awaitable[httpx.Response]]


class UrlRefused(Exception):
    """The address must not be contacted, so a retry does not help. The text is a clause without credentials."""


class AnswerTooLarge(httpx.HTTPError):
    """The answer has more than MAX_ANSWER_MB. One of FETCH_ERRORS; the text is meant for the user."""

    def __init__(self) -> None:
        super().__init__(f"The answer of the camera is larger than {MAX_ANSWER_MB} MB")


def describe_fetch_error(exc: Exception) -> str:
    """Reason of a failed camera fetch without the URL, which httpx puts into some of its messages."""
    if isinstance(exc, (UrlRefused, AnswerTooLarge)):
        return str(exc)
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code} {exc.response.reason_phrase}".strip()
    if isinstance(exc, httpx.InvalidURL):
        # The message of httpx quotes the part it could not parse
        return f"the URL is not valid. {PERCENT_HINT}"
    if isinstance(exc.__context__, httpx.InvalidURL):  # httpx quotes that error for an unusable redirect
        return "the camera redirects to an address that is not valid"
    if isinstance(exc, httpx.HTTPError) and str(exc):
        return f"{type(exc).__name__}: {exc}"
    return type(exc).__name__


def syntax_error(url: str) -> str | None:
    """What to correct in a typed camera URL that cannot be read, or None. Never quotes the URL.

    The errors of urlsplit() quote the user name and password.
    """
    try:
        parts = urlsplit(url)
        parts.port  # raises for a port that is not a number
        readable = bool(parts.scheme and parts.hostname)
    except ValueError:
        readable = False
    if readable:
        return None
    return f"The camera address cannot be read. It has to look like http://camera/img.jpg. {PERCENT_HINT}."


def _unmapped(address: str) -> str:
    """The IPv4 address inside an IPv6-mapped one, any other address as it is."""
    return str(getattr(ipaddress.ip_address(address), "ipv4_mapped", None) or address)


def refused_range(address: str) -> str | None:
    """Kind of the refused range an IP address belongs to, or None if it may be contacted."""
    ip = ipaddress.ip_address(_unmapped(address))
    for kind, networks in REFUSED_RANGES.items():
        if any(ip in network for network in networks):
            return kind
    return None


async def _lookup(host: str, port: int) -> list[str]:
    """All addresses of a host, the one that the resolver prefers first."""
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]


async def check_host(host: str, port: int, timeout: float | None = None) -> list[str]:
    """Refuse a host if any of its addresses is in a refused range.

    Returns the checked addresses. Connect to these: another lookup of the name can have another result.

    Raises:
        UrlRefused: the host must not be contacted.
        OSError: the name cannot be resolved (TimeoutError if that takes too long).
    """
    try:
        addresses = [str(ipaddress.ip_address(host))]
    except ValueError:  # a name, or a short, decimal or hexadecimal form that only the resolver understands
        try:
            addresses = await asyncio.wait_for(_lookup(host, port), timeout)
        except asyncio.TimeoutError:  # not the builtin TimeoutError before Python 3.11
            raise TimeoutError("The host name lookup timed out") from None
        except UnicodeError:
            raise OSError("The host name is not valid") from None
    for address in sorted(
        map(_unmapped, addresses)
    ):  # sorted: the same reason every time, whatever order the resolver returns
        kind = refused_range(address)
        if kind:
            raise UrlRefused(f"it points at a {kind} address ({address})")
    return list(dict.fromkeys(addresses))


async def check_url(url: str, timeout: float | None = None) -> list[str]:
    """Check scheme and target of an image URL without contacting it. Returns the checked addresses of its host.

    Raises:
        UrlRefused: the URL must not be fetched.
        FETCH_ERRORS: the URL is malformed, or its host name cannot be resolved.
    """
    try:
        parsed = httpx.URL(url)  # the parser of the library that sends the request, so both see the same host
    except (TypeError, ValueError):  # not text, or a character that cannot be encoded; the message can quote the URL
        raise httpx.InvalidURL("Not a URL") from None
    if parsed.scheme not in ("http", "https"):
        raise UrlRefused("it has to start with http:// or https://")
    host = parsed.raw_host.decode("ascii")
    if not host:
        raise httpx.InvalidURL("No host")
    try:
        return await check_host(host, parsed.port or (443 if parsed.scheme == "https" else 80), timeout)
    except TimeoutError as e:
        raise httpx.ConnectTimeout(str(e)) from None
    except OSError as e:
        raise httpx.ConnectError(str(e)) from None


async def save_error(url: str) -> str | None:
    """Why this camera URL must not be saved, or None. An unknown host name is accepted: the camera may be offline."""
    try:
        await check_url(url, SAVE_CHECK_TIMEOUT)
    except (UrlRefused, httpx.InvalidURL) as e:
        return f"The camera address is not allowed: {describe_fetch_error(e)}."
    except httpx.HTTPError:
        pass
    return None


async def _read(response: httpx.Response) -> bytes:
    """The body, read in pieces, so that an endless one cannot fill the memory. Content-Length may be missing or wrong."""
    limit = MAX_ANSWER_MB * 1024 * 1024
    declared = response.headers.get("content-length", "")
    if declared.isdecimal() and int(declared) > limit:
        raise AnswerTooLarge
    packing = response.headers.get("content-encoding", "identity").strip().lower()
    if packing not in ("", "identity", "gzip", "x-gzip", "deflate"):  # also refuses several layers
        raise httpx.DecodingError("The answer is packed in an unknown way")
    unpacker = None if packing in ("", "identity") else zlib.decompressobj(wbits=47)  # 47: gzip or zlib
    body, received = bytearray(), 0
    # Not aiter_bytes(): it unpacks a whole piece before the limit can stop it
    async for piece in response.aiter_raw():
        received += len(piece)  # counted as well: what follows the packed data adds nothing to the body
        try:
            body += unpacker.decompress(piece, limit + 1 - len(body)) if unpacker else piece
        except zlib.error:
            raise httpx.DecodingError("The packed answer is damaged") from None
        if max(len(body), received) > limit:
            raise AnswerTooLarge
    return bytes(body)


async def _get(client: httpx.AsyncClient, url: httpx.URL, address: str, timeout: httpx.Timeout) -> httpx.Response:
    """Request a URL from this address of its host. Host header and certificate check still use the name."""
    async with client.stream(
        "GET",
        url.copy_with(host=address),
        headers={"Host": url.netloc.decode("ascii"), "Accept-Encoding": "identity"},
        extensions={"sni_hostname": url.raw_host.decode("ascii")},
        timeout=timeout,
    ) as response:
        if response.next_request is not None:
            target = mask_url(url.join(response.headers["location"]))
            raise UrlRefused(f"it redirects to {target}. Redirects are not followed, enter the final address")
        response.raise_for_status()
        return httpx.Response(response.status_code, content=await _read(response), request=response.request)


@asynccontextmanager
async def session(timeout: float | None) -> AsyncIterator[FetchFn]:
    """Yield a guarded fetch function; its requests share connections.

    The function returns a successful response or raises UrlRefused (also for a redirect) or one of FETCH_ERRORS.
    """
    # No proxy from the environment: it would make the connection itself, and not to the checked address
    direct = {"http://": None, "https://": None, "all://": None}
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, mounts=direct) as client:
        answered: set[str] = set()  # tried first, so that the images of a reading share one connection

        async def fetch_one(url: str) -> httpx.Response:
            addresses = sorted(await check_url(url, timeout), key=lambda address: address not in answered)
            brief = NEXT_ADDRESS_AFTER if timeout is None else min(timeout, NEXT_ADDRESS_AFTER)
            for left in reversed(range(len(addresses))):  # how many addresses there are after this one
                address = addresses[-left - 1]
                wait = httpx.Timeout(timeout, connect=brief if left else timeout)
                try:
                    response = await _get(client, httpx.URL(url), address, wait)
                except (httpx.ConnectError, httpx.ConnectTimeout):  # nothing was sent yet
                    if not left:
                        raise
                else:
                    answered.add(address)
                    return response
            raise httpx.ConnectError("The host name has no address")

        yield fetch_one


async def fetch(url: str, timeout: float | None) -> httpx.Response:
    """Fetch a single URL through the guard; see ``session``."""
    async with session(timeout) as fetch_one:
        return await fetch_one(url)
