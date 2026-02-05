import os
import asyncio
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import FSInputFile  # <-- ВАЖНО
from dotenv import load_dotenv

load_dotenv()

API_TOKEN = os.getenv("API_TOKEN")
WEBHOOK_URL = "https://lilpika90.fvds.ru/webhook"
CERT_PATH = "/etc/ssl/certs/lilpika90.pem"

async def main():
    if not API_TOKEN:
        raise RuntimeError("API_TOKEN is not set")

    bot = Bot(token=API_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))

    # Сбрасываем старый вебхук и апдейты
    await bot.delete_webhook(drop_pending_updates=True)

    cert = FSInputFile(CERT_PATH)  # <-- оборачиваем в InputFile

    ok = await bot.set_webhook(
        url=WEBHOOK_URL,
        certificate=cert,
    )

    print("setWebhook result:", ok)
    info = await bot.get_webhook_info()
    print("getWebhookInfo:", info)

if __name__ == "__main__":
    asyncio.run(main())
