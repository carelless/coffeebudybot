import os
import threading
import asyncio

from app import app
from models import init_db
from bot import main as bot_main  # async def main() из bot.py


def run_flask():
    host = "0.0.0.0"
    port = int(os.getenv("PORT", 10000))

    print("INIT DB...")
    init_db()

    print(f"START FLASK host={host} port={port}")
    app.run(host=host, port=port)


async def run_bot():
    await bot_main()


def main():
    # Flask в отдельном потоке
    flask_thread = threading.Thread(target=run_flask, daemon=True)
    flask_thread.start()

    # в главном потоке – aiogram
    asyncio.run(run_bot())


if __name__ == "__main__":
    main()



# import asyncio
# import threading
# import os

# from app import app
# # временно отключаем бот
# # from bot import main as bot_main  # async def main()

# def run_flask():
#     host = "0.0.0.0"
#     port = int(os.getenv("PORT", 10000))
#     app.run(host=host, port=port)

# # временно убираем
# # async def run_bot():
# #     await bot_main()

# def main():
#     # только Flask
#     run_flask()
#     # если вернём бота:
#     # flask_thread = threading.Thread(target=run_flask, daemon=True)
#     # flask_thread.start()
#     # asyncio.run(run_bot())

# if __name__ == "__main__":
#     main()


# # import asyncio
# # import threading
# # from app import app #временные строки
# # import os #временные строки


# # from app import app                  # <-- твой Flask
# # from bot import main as bot_main     # async def main() из bot.py


# # def run_flask():
# #     host = "0.0.0.0"
# #     port = int(os.getenv("PORT", 10000))  # Render подставит свой порт
# #     app.run(host=host, port=port)


# # async def run_bot():
# #     await bot_main()


# # def main():
# #     # Flask в отдельном потоке
# #     flask_thread = threading.Thread(target=run_flask, daemon=True)
# #     flask_thread.start()

# #     # В главном потоке — aiogram
# #     asyncio.run(run_bot())


# # if __name__ == "__main__":
# #     host = os.getenv("HOST", "0.0.0.0")
# #     port = int(os.getenv("PORT", 80))
# #     print(f"START FLASK ONLY host={host} port={port}")
# #     app.run(host=host, port=port)



# # #if __name__ == "__main__":
# #     #main()
