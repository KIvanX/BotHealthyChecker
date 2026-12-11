import asyncio
import ipaddress
import socket
import time

import aiohttp
from yarl import URL


REDIRECT_CODES = {301, 302, 303, 307, 308}
GLOBAL_UNICAST = ipaddress.ip_network('2000::/3')


def _is_public(address):
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif ip not in GLOBAL_UNICAST or ip.sixtofour or ip.teredo:
            return False
    return ip.is_global and not ip.is_multicast


def parse_site_url(text):
    text = text.strip()
    if len(text) > 2048 or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in text):
        raise ValueError('Invalid URL text')
    url = URL(text).with_fragment(None)
    if url.raw_path == '/':
        url = url.with_path('/', keep_query=True)
    host = url.raw_host
    if (url.scheme not in ('http', 'https') or not host or url.user is not None
            or url.password is not None or url.port == 0 or len(str(url)) > 2048):
        raise ValueError('Invalid HTTP URL')
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if not host.rstrip('.').lower().endswith('.localhost') and '.' in host.rstrip('.'):
            return url
    else:
        if _is_public(address):
            return url
    raise ValueError('Expected a public host')


def _public_socket(addr_info):
    family, kind, proto, _, address = addr_info
    # Validate the address actually used to connect, including DNS results.
    if not _is_public(address[0]):
        raise OSError('Non-public address')
    return socket.socket(family, kind, proto)


async def ping_site(url, timeout=10):
    started = time.monotonic()
    try:
        url = parse_site_url(url)
        async with asyncio.timeout(timeout):
            connector = aiohttp.TCPConnector(socket_factory=_public_socket)
            async with aiohttp.ClientSession(connector=connector, cookie_jar=aiohttp.DummyCookieJar()) as session:
                for _ in range(6):
                    async with session.get(url, allow_redirects=False) as response:
                        location = response.headers.get('Location')
                        if response.status not in REDIRECT_CODES or not location:
                            return {'status': 'ok', 'http_status': response.status,
                                    'response_time': round(time.monotonic() - started, 2)}
                        url = parse_site_url(str(response.url.join(URL(location))))
                raise ValueError('Too many redirects')
    except TimeoutError:
        return {'status': 'timeout', 'response_time': None}
    except (aiohttp.ClientError, OSError, ValueError) as error:
        return {'status': 'error', 'response_time': None, 'error': type(error).__name__}
