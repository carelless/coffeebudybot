import os
from app import app
from models import init_db


def run_flask():
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("DEBUG", "0") == "1"

    print("INIT DB...")
    init_db()

    print(f"START FLASK host={host} port={port} debug={debug}")
    app.run(host=host, port=port, debug=debug)


def main():
    run_flask()


if __name__ == "__main__":
    main()
