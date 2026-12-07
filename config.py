import asyncio
import os
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from dotenv import load_dotenv


load_dotenv(Path(__file__).with_name(".env"))

BOT_TOKEN = os.getenv("BOT_TOKEN")
REEF_API_KEY = os.getenv("REEF_API_KEY")
APIPOINT_TOKEN = os.getenv("APIPOINT_TOKEN")
ADMIN_USER_ID_TEXT = os.getenv("ADMIN_USER_ID")

if not BOT_TOKEN:
    raise RuntimeError("В .env не задан BOT_TOKEN.")
if not REEF_API_KEY:
    raise RuntimeError("В .env не задан REEF_API_KEY.")
if not ADMIN_USER_ID_TEXT or not ADMIN_USER_ID_TEXT.isdigit():
    raise RuntimeError("В .env не задан корректный ADMIN_USER_ID.")

ADMIN_USER_ID = int(ADMIN_USER_ID_TEXT)

API_BASE = "https://api.reefapi.com"
DROM_SEARCH_URL = f"{API_BASE}/drom/v1/search"
DROM_MODELS_URL = f"{API_BASE}/drom/v1/models"
AVITO_CARS_SEARCH_URL = f"{API_BASE}/avito/v1/cars/search"
CREDITS_URL = f"{API_BASE}/account/v1/credits"

API_CALLS_PER_USER_PER_DAY = 8
API_COOLDOWN_SECONDS = 3

api_usage: dict[int, tuple[str, int]] = {}
api_last_call: dict[int, float] = {}
api_usage_lock = asyncio.Lock()

drom_models_cache: dict[str, list[dict[str, str]]] = {}

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())
