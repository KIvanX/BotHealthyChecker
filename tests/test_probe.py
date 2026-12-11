import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from core.probe import _locks, confirm_probe, probe_bot


class FakeClient:
    def __init__(self, reply=True, error=None):
        self.handlers = []
        self.reply = reply
        self.error = error

    def add_event_handler(self, handler, event):
        self.handlers.append(handler)

    def remove_event_handler(self, handler):
        self.handlers.remove(handler)

    async def send_message(self, bot, text):
        if self.error:
            raise self.error
        if self.reply:
            # A read acknowledgement may fail even though the reply arrived.
            event = SimpleNamespace(message=SimpleNamespace(text='ok'),
                                    mark_read=AsyncMock(side_effect=OSError('read ack failed')))
            await self.handlers[0](event)


class ProbeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        _locks.clear()
        self.bot = SimpleNamespace(id=123)

    async def test_reply_does_not_depend_on_read_acknowledgement(self):
        client = FakeClient()
        self.assertEqual((await probe_bot(client, self.bot))['status'], 'ok')
        self.assertEqual(client.handlers, [])

    async def test_send_error_is_not_a_bot_timeout_and_cleans_up(self):
        client = FakeClient(error=OSError('connection lost'))
        answer = await probe_bot(client, self.bot)
        self.assertEqual(answer['status'], 'error')
        self.assertEqual(client.handlers, [])

    async def test_response_timeout_cleans_up(self):
        client = FakeClient(reply=False)
        self.assertEqual((await probe_bot(client, self.bot, timeout=0.001))['status'], 'timeout')
        self.assertEqual(client.handlers, [])

    async def test_cancelled_probe_cleans_up(self):
        client = FakeClient(reply=False)
        task = asyncio.create_task(probe_bot(client, self.bot))
        await asyncio.sleep(0.01)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(client.handlers, [])

    async def test_temporary_timeout_recovers_on_confirmation(self):
        ping = AsyncMock(side_effect=[{'status': 'timeout'}, {'status': 'ok'}])
        self.assertEqual((await confirm_probe(ping, 'example', retry_delay=0))['status'], 'ok')
        self.assertEqual(ping.await_count, 2)

    async def test_two_timeouts_confirm_failure(self):
        ping = AsyncMock(return_value={'status': 'timeout'})
        self.assertEqual((await confirm_probe(ping, 'example', retry_delay=0))['status'], 'timeout')
        self.assertEqual(ping.await_count, 2)

    async def test_transport_error_does_not_confirm_bot_failure(self):
        ping = AsyncMock(return_value={'status': 'error'})
        self.assertEqual((await confirm_probe(ping, 'example', retry_delay=0))['status'], 'error')
        self.assertEqual(ping.await_count, 1)

    async def test_same_bot_checks_are_serialized(self):
        client = FakeClient()
        replies = await asyncio.gather(probe_bot(client, self.bot), probe_bot(client, self.bot))
        self.assertEqual([reply['status'] for reply in replies], ['ok', 'ok'])
        self.assertEqual(client.handlers, [])


if __name__ == '__main__':
    unittest.main()
