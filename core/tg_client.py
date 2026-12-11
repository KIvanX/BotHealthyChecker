import logging

from core.config import tg_client
from core.probe import probe_bot


async def get_bot(username: str):
    try:
        chat = await tg_client.get_entity(username)
        return chat
    except Exception as e:
        logging.error(e, exc_info=True)
        return None


async def ping_bot(username: str, timeout=30):
    bot = await get_bot(username)
    if not bot:
        return {
            "status": "error",
            "response_time": None,
            "error": 'Bot not found',
        }

    return await probe_bot(tg_client, bot, timeout)
