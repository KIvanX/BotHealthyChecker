import asyncio
import html
import logging
import os
from datetime import datetime
from uuid import uuid4

from aiogram import types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import FSInputFile
from aiogram.utils.keyboard import InlineKeyboardBuilder

from core.checker import checker
from core.config import bot, dp, tg_client, BotStates, users
from core.http_probe import parse_site_url, ping_site
from core.tg_client import get_bot, ping_bot
from core.utils import ok_button_keyboard, save_users, delete_message


@dp.startup()
async def on_start():
    await bot.set_my_commands([types.BotCommand(command='start', description='Мониторинг ботов и сайтов')])
    asyncio.create_task(checker())


@dp.shutdown()
async def on_shutdown():
    await tg_client.disconnect()
    await bot.session.close()


@dp.message(Command('logs'))
async def get_logs(message: types.Message):
    if str(message.chat.id) in os.environ.get('ADMINS', '').split(','):
        await delete_message(message)
        await bot.send_document(message.chat.id, FSInputFile('logs.log'), reply_markup=ok_button_keyboard())

        with open('logs.log', 'w') as file:
            file.write(str(datetime.now()) + '\n')


@dp.callback_query(F.data == 'start')
@dp.message(Command('start'))
async def start(data, state: FSMContext):
    message: types.Message = data.message if isinstance(data, types.CallbackQuery) else data
    keyboard = InlineKeyboardBuilder()
    await state.clear()

    if str(message.chat.id) not in users:
        users[str(message.chat.id)] = {'username': message.chat.username, 'bots': []}
        save_users(users)

    for user_bot in users[str(message.chat.id)]['bots']:
        keyboard.add(types.InlineKeyboardButton(text=user_bot["name"], callback_data=f'bot_{user_bot["username"]}'))
    for site in users[str(message.chat.id)].get('sites', []):
        label = site['url'].split('://', 1)[1]
        if len(label) > 40:
            label = label[:39] + '…'
        keyboard.add(types.InlineKeyboardButton(text=f'🌐 {label}', callback_data=f'site_{site["id"]}'))

    keyboard.adjust(2)
    keyboard.row(
        types.InlineKeyboardButton(text='➕ Добавить бота', callback_data='add_bot'),
        types.InlineKeyboardButton(text='➕ Добавить сайт', callback_data='add_site'),
    )

    send_message = message.edit_text if isinstance(data, types.CallbackQuery) else message.answer
    await send_message('<tg-emoji emoji-id="5359582963036069675">👀</tg-emoji> '
                       '<b>Привет!</b> Я слежу за Telegram-ботами и сайтами.\n\n'
                       'Добавь бота по имени пользователя или сайт по ссылке. '
                       'Если он не ответит на две проверки подряд, я пришлю уведомление.',
                       reply_markup=keyboard.as_markup())


@dp.callback_query(F.data == 'add_bot')
async def add_bot(call: types.CallbackQuery, state: FSMContext):
    keyboard = InlineKeyboardBuilder()
    keyboard.add(types.InlineKeyboardButton(text='🏠 Назад', callback_data='start'))

    await state.set_state(BotStates.bot_username)
    await call.message.edit_text('✏️ Введи <code>username</code> своего бота, я сообщу если он перестанет работать.',
                                 reply_markup=keyboard.as_markup())


@dp.message(F.text, ~F.text.startswith('/'), BotStates.bot_username)
async def save_new_bot(message: types.Message, state: FSMContext):
    username = message.text.replace('@', '').replace('https://t.me/', '')
    old = next((b for b in users[str(message.chat.id)]['bots'] if b['username'] == username), None)
    if old:
        await message.delete()
        await message.answer(f'❕ Этот бот уже добавлен', reply_markup=ok_button_keyboard())
        return 0

    bot_info = await get_bot(username)
    if bot_info is None:
        await message.delete()
        await message.answer(f'🤷 Бот <b>{html.escape(username)}</b> не найден, '
                             f'проверь <code>username</code> и попробуй снова',
                             reply_markup=ok_button_keyboard())
        return 0
    elif not bot_info:
        await message.delete()
        await message.answer(f'🚫 Этот username не бота',
                             reply_markup=ok_button_keyboard())
        return 0

    answer = await ping_bot(username, timeout=3)
    if answer['status'] != 'ok':
        await message.delete()
        await message.answer(f'⛔️ Этот бот не отвечает',
                             reply_markup=ok_button_keyboard())
        return 0

    users[str(message.chat.id)]['bots'].append({'id': bot_info.id, 'username': username, 'name': bot_info.first_name,
                                                'status': 'start', 'period': 10})
    save_users(users)

    await start(message, state)


@dp.callback_query(F.data == 'add_site')
async def add_site(call: types.CallbackQuery, state: FSMContext):
    await state.set_state(BotStates.site_url)
    keyboard = InlineKeyboardBuilder()
    keyboard.button(text='🏠 Назад', callback_data='start')
    await call.message.edit_text('✏️ Отправь полную ссылку на сайт или страницу проверки с <code>https://</code> '
                                 'или <code>http://</code>.',
                                 reply_markup=keyboard.as_markup())
    await call.answer()


@dp.message(F.text, ~F.text.startswith('/'), BotStates.site_url)
async def save_new_site(message: types.Message, state: FSMContext):
    try:
        url = str(parse_site_url(message.text))
    except ValueError:
        await message.answer('⚠️ Отправь корректную ссылку на публичный сайт с <code>https://</code> '
                             'или <code>http://</code>.', reply_markup=ok_button_keyboard())
        return

    sites = users[str(message.chat.id)].setdefault('sites', [])
    if any(site['url'] == url for site in sites):
        await message.answer('❕ Этот сайт уже добавлен', reply_markup=ok_button_keyboard())
        return

    sites.append({'id': uuid4().hex, 'url': url, 'status': 'start', 'period': 10})
    try:
        save_users(users)
    except OSError:
        sites.pop()
        raise
    await start(message, state)


def find_target(chat_id, ref):
    prefix, _, key = ref.partition('_')
    if prefix not in ('bot', 'site'):
        return [], None
    kind, field = ('sites', 'id') if prefix == 'site' else ('bots', 'username')
    targets = users.get(str(chat_id), {}).get(kind, [])
    return targets, next((target for target in targets if target[field] == key), None)


def target_label(target):
    if 'url' in target:
        return f'🌐 Сайт <code>{html.escape(target["url"])}</code>'
    return f'🤖 Бот <b>{html.escape(target["name"])}</b> (@{html.escape(target["username"])})'


async def render_target(chat_id, message_id, ref, target):
    if 'url' in target:
        answer = await ping_site(target['url'])
    else:
        answer = await ping_bot(target['username'], timeout=3)

    active = target['status'] == 'start'
    status_text = '💤 Остановить отслеживание' if active else '🆙 Запустить отслеживание'
    keyboard = InlineKeyboardBuilder()
    keyboard.button(text=status_text, callback_data=f'toggle:{ref}')
    keyboard.button(text='🔁 Изменить период проверок', callback_data=f'period:{ref}')
    keyboard.button(text='🗑 Удалить', callback_data=f'confirm:{ref}')
    keyboard.button(text='🏠 Назад', callback_data='start')
    keyboard.adjust(1, 1, 2)

    text = (f'{target_label(target)}\n\n'
            f'Отслеживание <b>{"🆙 Запущено" if active else "💤 Остановлено"}</b>\n'
            f'Период проверок <b>{target["period"]} мин</b>\n')
    if answer['status'] == 'ok':
        http_status = answer.get('http_status')
        icon = '⚠️' if http_status is not None and http_status >= 400 else '🟢'
        text += f'{icon} Получен ответ за <b>{answer["response_time"]} сек</b>\n'
        if http_status is not None:
            text += f'Код HTTP <b>{http_status}</b>'
        else:
            response_text = answer['response_text']
            if len(response_text) > 50:
                response_text = response_text[:50] + '…'
            text += f'\nОтвет на <code>/start</code>\n{html.escape(response_text)}'
    elif answer['status'] == 'timeout':
        text += '🔴 Не отвечает (таймаут)'
    else:
        text += '⚠️ Не удалось выполнить проверку'

    await bot.edit_message_text(text, chat_id=chat_id, message_id=message_id, reply_markup=keyboard.as_markup())


@dp.callback_query(F.data.startswith(('bot_', 'site_')))
async def target_menu(call: types.CallbackQuery, state: FSMContext):
    _, target = find_target(call.message.chat.id, call.data)
    if target is None:
        return await call.answer('Эта запись уже удалена')
    await state.clear()
    await call.answer()
    await render_target(call.message.chat.id, call.message.message_id, call.data, target)


@dp.callback_query(F.data.startswith(('toggle:', 'period:', 'confirm:', 'remove:')))
async def target_action(call: types.CallbackQuery, state: FSMContext):
    action, _, ref = call.data.partition(':')
    chat_id = call.message.chat.id
    await state.clear()
    targets, target = find_target(chat_id, ref)
    if target is None:
        return await call.answer('Эта запись уже удалена')

    if action == 'toggle':
        status = 'stop' if target['status'] == 'start' else 'start'
        update_target(target, 'status', status)
        await call.answer('✅ Готово')
        return await render_target(chat_id, call.message.message_id, ref, target)
    if action == 'remove':
        index = targets.index(target)
        targets.pop(index)
        try:
            save_users(users)
        except OSError:
            targets.insert(index, target)
            raise
        await call.answer('🗑 Запись удалена')
        return await start(call, state)

    keyboard = InlineKeyboardBuilder()
    if action == 'confirm':
        keyboard.button(text='✅ Подтвердить', callback_data=f'remove:{ref}')
        text = f'{target_label(target)}\n\n❕ Удалить из отслеживаемых?'
    else:
        await state.set_state(BotStates.target_period)
        await state.update_data(ref=ref, message_id=call.message.message_id)
        text = '✏️ Введи новый период проверок в минутах целым числом.'
    keyboard.button(text='🏠 Назад', callback_data=ref)
    keyboard.adjust(1)
    await call.message.edit_text(text, reply_markup=keyboard.as_markup())
    await call.answer()


def update_target(target, field, value):
    previous = target[field]
    target[field] = value
    try:
        save_users(users)
    except OSError:
        target[field] = previous
        raise


@dp.message(F.text, ~F.text.startswith('/'), BotStates.target_period)
async def save_period(message: types.Message, state: FSMContext):
    state_data = await state.get_data()
    await delete_message(message)
    value = message.text.strip()
    if not value.isdecimal() or len(value) > 10 or int(value) < 1:
        return await message.answer('⚠️ Введи целое число минут больше нуля (до 10 цифр).',
                                    reply_markup=ok_button_keyboard())

    ref = state_data.get('ref', '')
    _, target = find_target(message.chat.id, ref)
    if target is None:
        await state.clear()
        return await message.answer('Эта запись уже удалена')
    update_target(target, 'period', int(value))
    await state.clear()
    await render_target(message.chat.id, state_data['message_id'], ref, target)


@dp.message(F.entities)
async def got_text(message: types.Message):
    text = 'Премиум эмодзи:\n'

    for i, entity in enumerate(message.entities):
        text += f'<tg-emoji emoji-id="{entity.custom_emoji_id}">👍</tg-emoji> - <code>{entity.custom_emoji_id}</code>\n'
    text += '\nHTML текст:\n<code>' + html.escape(message.html_text) + '</code>'

    await message.answer(text)


async def main():
    dp.message.register(start, Command('start'))
    dp.callback_query.register(delete_message, F.data == 'del')

    await tg_client.start()
    logging.warning('Bot is running...')
    await dp.start_polling(bot)


if __name__ == '__main__':
    asyncio.run(main())
