import logging

from .config import Settings
from .server import create_server


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = Settings()
    create_server(settings).run(transport="streamable-http")


if __name__ == "__main__":
    main()
