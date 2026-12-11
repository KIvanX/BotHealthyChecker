import asyncio
import unittest
from unittest.mock import patch

from aiohttp import web

from core.http_probe import _is_public, parse_site_url, ping_site
from core.probe import confirm_probe


class SiteURLTests(unittest.TestCase):
    def test_fragment_does_not_change_monitored_url(self):
        self.assertEqual(str(parse_site_url(' https://example.com/health?deep=1#status ')),
                         'https://example.com/health?deep=1')

    def test_rejects_non_http_private_and_authenticated_urls(self):
        for url in ('file:///health', 'https://localhost/', 'http://127.0.0.1/',
                    'http://[::ffff:127.0.0.1]/', 'https://user@example.com/'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                parse_site_url(url)


class SiteProbeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        app = web.Application()
        app.router.add_get('/{path}', self.respond)
        runner = web.AppRunner(app, shutdown_timeout=0.1)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        site = web.TCPSite(runner, '127.0.0.1', port=0)
        await site.start()
        self.base_url = f'http://127.0.0.1:{runner.addresses[0][1]}'

    async def respond(self, request):
        path = request.match_info['path']
        self.requests.append(path)
        if path == 'timeout':
            await asyncio.sleep(0.5)
        if path == 'redirect':
            raise web.HTTPFound('/health?deep=1')
        if path == 'private':
            raise web.HTTPFound('http://127.0.0.2/health')
        return web.Response(status=503, text=request.query_string)

    @patch('core.http_probe._is_public', side_effect=lambda ip: str(ip) == '127.0.0.1' or _is_public(ip))
    async def test_redirect_follows_get_and_503_counts_as_an_answer(self, public_address):
        answer = await ping_site(f'{self.base_url}/redirect')
        self.assertEqual(answer['status'], 'ok', answer)
        self.assertEqual(answer['http_status'], 503)
        self.assertEqual(self.requests, ['redirect', 'health'])

    @patch('core.http_probe._is_public', side_effect=lambda ip: str(ip) == '127.0.0.1' or _is_public(ip))
    async def test_rejects_redirect_to_private_address(self, public_address):
        answer = await ping_site(f'{self.base_url}/private')
        self.assertEqual(answer['status'], 'error')
        self.assertEqual(self.requests, ['private'])

    async def test_refuses_private_dns_result_before_connection(self):
        loop = asyncio.get_running_loop()
        actual_getaddrinfo = loop.getaddrinfo

        async def resolve_locally(host, port, **kwargs):
            return await actual_getaddrinfo('127.0.0.1', port, **kwargs)

        url = f'{self.base_url.replace("127.0.0.1", "example.com")}/health'
        with patch.object(loop, 'getaddrinfo', side_effect=resolve_locally):
            answer = await ping_site(url)
        self.assertEqual(answer['status'], 'error')
        self.assertEqual(self.requests, [])

    @patch('core.http_probe._is_public', side_effect=lambda ip: str(ip) == '127.0.0.1' or _is_public(ip))
    async def test_requires_two_http_timeouts(self, public_address):
        async def short_ping(url):
            return await ping_site(url, timeout=0.1)

        answer = await confirm_probe(short_ping, f'{self.base_url}/timeout', retry_delay=0)
        self.assertEqual(answer['status'], 'timeout')
        self.assertEqual(self.requests, ['timeout', 'timeout'])
