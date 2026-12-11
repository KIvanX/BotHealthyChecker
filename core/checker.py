import asyncio
import html
import logging
import random
import subprocess
import time

from core.config import users, bot, tg_client
from core.http_probe import ping_site
from core.tg_client import ping_bot
from core.probe import confirm_probe
from core.utils import save_users


async def checker():
    await asyncio.sleep(10)
    await asyncio.gather(
        check_targets('bots', 'username', check_bot),
        check_targets('sites', 'url', ping_site),
    )


async def check_bot(username):
    if not tg_client.is_connected():
        await tg_client.connect()
    return await ping_bot(username)


async def check_targets(kind, key, ping):
    while True:
        answers = {}
        for user_id, user in list(users.items()):
            targets = user.get(kind, [])
            for target in list(targets):
                try:
                    due_at = target.get('last_check', 0) + target['period'] * 60
                    if target not in targets or target['status'] == 'stop' or time.time() < due_at:
                        continue

                    address = target[key]
                    if address not in answers:
                        answers[address] = await confirm_probe(ping, address)
                    answer = answers[address]
                    if target not in targets or target['status'] == 'stop':
                        continue

                    target_id = target['id'] if kind == 'sites' else address
                    if answer['status'] == 'timeout':
                        logging.error('%s %s did not respond to two probes', kind, target_id)
                        await notify_timeout(user_id, target)
                    elif answer['status'] != 'ok':
                        logging.error('Could not check %s %s: %s', kind, target_id, answer)

                    target['last_check'] = time.time()
                    save_users(users)
                    await asyncio.sleep(random.random())
                except Exception as e:
                    logging.error(e, exc_info=True)

        await asyncio.sleep(3)


async def notify_timeout(user_id, target):
    if 'url' in target:
        text = f'❗️ Сайт <code>{html.escape(target["url"])}</code> не ответил на два HTTP-запроса подряд.'
    else:
        username = target['username']
        if username == 'personal_reminding_bot':
            await asyncio.to_thread(subprocess.run, ['pm2', 'restart', 'reminder'])
            return
        text = (f'❗️ Бот <a href="https://t.me/{html.escape(username)}">{html.escape(target["name"])}</a>'
                ' не ответил на две проверки /start подряд')
    await bot.send_message(chat_id=user_id, text=text)
