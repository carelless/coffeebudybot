import asyncio
import threading

from app import app                  # <-- твой Flask
from bot import main as bot_main     # async def main() из bot.py


def run_flask():
    app.run(host="0.0.0.0", port=80)


async def run_bot():
    await bot_main()


def main():
    # Flask в отдельном потоке
    flask_thread = threading.Thread(target=run_flask, daemon=True)
    flask_thread.start()

    # В главном потоке — aiogram
    asyncio.run(run_bot())


if __name__ == "__main__":
    main()
