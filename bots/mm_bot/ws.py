"""WebSocket-слушатель личных сообщений: ввод значений параметров текстом.

MM ws-протокол: connect → hello; authentication_challenge с токеном бота;
события {"event": "posted", "data": {...}}, где data.post — JSON-строка,
data.channel_type — тип канала ('D' = личка). Keepalive — heartbeat aiohttp.
"""
import asyncio
import json
import logging

import aiohttp

from .router import handle_chat_message

logger = logging.getLogger(__name__)


class WsListener:
    def __init__(self, mm, cfg, store):
        self._mm = mm
        self._cfg = cfg
        self._store = store
        self._bot_id: str | None = None
        self._seq = 0

    def set_bot_id(self, bot_id: str) -> None:
        self._bot_id = bot_id

    async def run(self) -> None:
        backoff = 1
        while True:
            session = aiohttp.ClientSession()
            try:
                async with session.ws_connect(self._cfg.ws_url, heartbeat=25) as ws:
                    await self._auth(ws)
                    backoff = 1
                    async for msg in ws:
                        if msg.type != aiohttp.WSMsgType.TEXT:
                            continue
                        self._dispatch(json.loads(msg.data))
            except asyncio.CancelledError:
                await session.close()
                logger.info("WS-слушатель остановлен")
                return
            except Exception:
                logger.exception("WS обрыв, переподключение через %ss", backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30)
            finally:
                if not session.closed:
                    await session.close()

    async def _auth(self, ws) -> None:
        self._seq += 1
        await ws.send_json({
            "action": "authentication_challenge",
            "seq": self._seq,
            "data": {"token": self._cfg.bot_token},
        })

    def _dispatch(self, m: dict) -> None:
        if m.get("event") != "posted":
            return
        data = m.get("data") or {}
        if data.get("channel_type") != "D":
            return  # бот живёт только в личке
        try:
            post = json.loads(data.get("post") or "{}")
        except ValueError:
            return
        user_id = post.get("user_id")
        text = (post.get("message") or "").strip()
        if (not user_id or not text or user_id == self._bot_id
                or text.startswith("/")):
            return
        asyncio.get_running_loop().create_task(
            handle_chat_message(user_id, post.get("channel_id", ""), text,
                                self._store, self._cfg, self._mm))
