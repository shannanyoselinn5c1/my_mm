import logging

from aiohttp import web

from .config import from_env
from .server import build_app


def main():
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s %(levelname)-8s %(name)s: %(message)s',
    )
    cfg = from_env()
    if not cfg.bot_token:
        raise SystemExit("MM_BOT_TOKEN не задан (см. deploy/.env)")
    app = build_app(cfg)
    web.run_app(app, host="0.0.0.0", port=cfg.port, print=None)


if __name__ == "__main__":
    main()
