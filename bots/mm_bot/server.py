"""aiohttp-сервер: action-колбэки, slash-команда и WS-слушатель лички."""

import asyncio
import logging

from aiohttp import web

from . import router
from .mm_api import MM
from .session import SessionStore
from .ws import WsListener

logger = logging.getLogger(__name__)


def build_app(cfg) -> web.Application:
    store = SessionStore()
    mm = MM(cfg.mm_url, cfg.bot_token)
    app = web.Application()
    app["cfg"] = cfg
    app["store"] = store
    app["mm"] = mm

    async def on_startup(app):
        await mm.start()
        try:
            app["bot_id"] = await mm.get_me_id()
        except Exception:
            logger.exception("Не удалось получить id бота — WS-фильтр своих постов деградирует")
            app["bot_id"] = None
        ws = WsListener(mm, cfg, store)
        ws.set_bot_id(app["bot_id"] or "")
        app["ws_task"] = asyncio.create_task(ws.run())

    async def on_cleanup(app):
        task = app.get("ws_task")
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await mm.close()

    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)

    async def health(_request):
        return web.json_response({"ok": True})

    async def action(request: web.Request) -> web.Response:
        payload = await request.json()
        try:
            resp = await router.handle_action(payload, request.app["store"],
                                               request.app["cfg"], request.app["mm"])
        except Exception:
            logger.exception("Ошибка обработки action: %r", payload)
            resp = {"error": {"message": "Внутренняя ошибка бота"}}
        return web.json_response(resp)

    async def slash(request: web.Request) -> web.Response:
        # slash-команды приходят как application/x-www-form-urlencoded
        form = await request.post()
        cfg = request.app["cfg"]
        if cfg.slash_token and form.get("token") != cfg.slash_token:
            return web.json_response({"error": "bad token"}, status=403)
        try:
            resp = await router.handle_slash({k: str(v) for k, v in form.items()},
                                             request.app["store"], cfg,
                                             request.app["mm"])
        except Exception:
            logger.exception("Ошибка обработки slash-команды")
            resp = {"text": "Внутренняя ошибка бота"}
        return web.json_response(resp)

    async def dialog(request: web.Request) -> web.Response:
        payload = await request.json()
        try:
            resp = await router.handle_dialog_submit(payload, request.app["store"],
                                                     request.app["cfg"],
                                                     request.app["mm"])
        except Exception:
            logger.exception("Ошибка обработки dialog: %r", payload)
            resp = {"errors": {"value": "Внутренняя ошибка бота"}}
        return web.json_response(resp)

    app.router.add_get("/health", health)
    app.router.add_post("/action", action)
    app.router.add_post("/dialog", dialog)
    app.router.add_post("/slash", slash)
    return app
