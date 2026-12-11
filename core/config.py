import logging
from logging.handlers import RotatingFileHandler
import sys
import os

import dotenv
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from telethon import TelegramClient
from aiogram.fsm.state import StatesGroup, State

from core.storage import load_users


class BotStates(StatesGroup):
    bot_username = State()
    site_url = State()
    target_period = State()


dotenv.load_dotenv()
bot = Bot(token=os.environ['TOKEN'], default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()
tg_client = TelegramClient(session='tg_session',
                           api_id=int(os.environ['TELETHON_API_ID']),
                           api_hash=os.environ['TELETHON_API_HASH'],
                           device_model="iPhone 13 Pro Max",
                           system_version='4.16.30-vxCUSTOM',
                           app_version="8.4",
                           lang_code="en",
                           system_lang_code="en-US")

logging.root.handlers.clear()
logging.basicConfig(
    level=logging.WARNING,
    format="%(asctime)s %(levelname)s %(message)s\n" + '_' * 100,
    handlers=[
        RotatingFileHandler("logs.log", maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"),
        logging.StreamHandler(sys.stdout)
    ]
)

users = load_users()

