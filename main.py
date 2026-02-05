import os
from app import app
from models import init_db


def run_flask():
    host = "0.0.0.0"
    port = int(os.getenv("PORT", 10000))

    print("INIT DB...")
    init_db()

    print(f"START FLASK host={host} port={port}")
    app.run(host=host, port=port)


def main():
    # только Flask
    run_flask()


if __name__ == "__main__":
    main()
