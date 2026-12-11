import asyncio
import time

from telethon import events


_locks = {}


async def probe_bot(client, bot, timeout=30):
    # UI checks and scheduled checks must not overlap for the same bot.
    async with _locks.setdefault(bot.id, asyncio.Lock()):
        response_event = asyncio.Event()
        response = {}

        async def handler(event):
            response['text'] = event.message.text or ''
            response_event.set()

        client.add_event_handler(handler, events.NewMessage(from_users=bot.id, incoming=True))
        started = time.monotonic()
        try:
            try:
                await asyncio.wait_for(client.send_message(bot, '/start'), timeout=timeout)
            except Exception as error:
                return {'status': 'error', 'response_time': None,
                        'error': f'{type(error).__name__}: {error}'}
            try:
                await asyncio.wait_for(response_event.wait(), timeout=timeout)
            except asyncio.TimeoutError:
                return {'status': 'timeout', 'response_time': None}
            return {'status': 'ok', 'response_time': round(time.monotonic() - started, 2),
                    'response_text': response['text']}
        finally:
            client.remove_event_handler(handler)


async def confirm_probe(ping, username, retry_delay=5):
    answer = await ping(username)
    if answer['status'] == 'timeout':
        await asyncio.sleep(retry_delay)
        answer = await ping(username)
    return answer
