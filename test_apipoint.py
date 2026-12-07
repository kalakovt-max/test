import asyncio
import aiohttp
from dotenv import load_dotenv
import os

load_dotenv()

TOKEN = os.getenv("APIPOINT_TOKEN")
URL = "https://apipoint.ru/api/call"


async def main():
    if not TOKEN:
        print("Добавь APIPOINT_TOKEN в файл .env")
        return

    headers = {
        "Authorization": f"Bearer {TOKEN}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    payload = {
        "sources": "probeg",
        "vin": "Y4K8844WXKB001247",
    }

    timeout = aiohttp.ClientTimeout(total=60)

    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(
            URL,
            headers=headers,
            json=payload,
        ) as response:
            text = await response.text()

            print("HTTP:", response.status)
            print(text[:2000])

            if response.status == 401:
                print("Токен недействителен.")
            elif response.status == 403:
                print("Токен заблокирован или нет доступа к методу.")
            elif response.status == 200:
                print("Токен работает.")

asyncio.run(main())
