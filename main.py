print("MAIN.PY STARTED")

from app import app
import os

if __name__ == "__main__":
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", 80))
    print(f"START FLASK ONLY host={host} port={port}")
    app.run(host=host, port=port)


# import asyncio
# import threading
# from app import app #временные строки
# import os #временные строки


# from app import app                  # <-- твой Flask
# from bot import main as bot_main     # async def main() из bot.py


# def run_flask():
#     import os
#     host = os.getenv("HOST", "0.0.0.0")
#     port = int(os.getenv("PORT", 80))
#     app.run(host=host, port=port)


# async def run_bot():
#     await bot_main()


# def main():
#     # Flask в отдельном потоке
#     flask_thread = threading.Thread(target=run_flask, daemon=True)
#     flask_thread.start()

#     # В главном потоке — aiogram
#     asyncio.run(run_bot())


# if __name__ == "__main__":
#     host = os.getenv("HOST", "0.0.0.0")
#     port = int(os.getenv("PORT", 80))
#     print(f"START FLASK ONLY host={host} port={port}")
#     app.run(host=host, port=port)



# #if __name__ == "__main__":
#     #main()
