import os
import asyncio

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import FSInputFile
from dotenv import load_dotenv


load_dotenv()


def _env(name: str, default: str | None = None) -> str | None:
    v = os.getenv(name)
    if v is None:
        return default
    v = v.strip()
    return v if v else default


API_TOKEN = _env("API_TOKEN")


async def main():
    if not API_TOKEN:
        raise RuntimeError("API_TOKEN is not set")

    webhook_url = _env("WEBHOOK_URL")
    if not webhook_url:
        raise RuntimeError("WEBHOOK_URL is not set")

    cert_path = _env("WEBHOOK_CERT_PATH")  # optional

    bot = Bot(
        token=API_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    await bot.delete_webhook(drop_pending_updates=True)

    kwargs = {"url": webhook_url}
    if cert_path:
        kwargs["certificate"] = FSInputFile(cert_path)

    ok = await bot.set_webhook(**kwargs)
    print("setWebhook result:", ok)

    info = await bot.get_webhook_info()
    print("getWebhookInfo:", info)


if __name__ == "__main__":
    asyncio.run(main())
