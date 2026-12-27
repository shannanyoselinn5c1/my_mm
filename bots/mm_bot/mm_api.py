"""Тонкий клиент Mattermost API v4 (Bearer-токен бота)."""

import logging
from typing import Any

import aiohttp

logger = logging.getLogger(__name__)


class MM:
    def __init__(self, base_url: str, token: str):
        self.base = base_url.rstrip("/")
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        self._http: aiohttp.ClientSession | None = None

    async def start(self) -> None:
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession(headers=self._headers,
                                                timeout=aiohttp.ClientTimeout(total=15))

    async def close(self) -> None:
        if self._http and not self._http.closed:
            await self._http.close()

    async def _post(self, path: str, payload: dict) -> dict | None:
        return await self._request("POST", path, payload)

    async def _put(self, path: str, payload: dict) -> dict | None:
        return await self._request("PUT", path, payload)

    async def _request(self, method: str, path: str,
                       payload: dict) -> dict | None:
        assert self._http is not None and not self._http.closed, "MM client not started"
        async with self._http.request(method, f"{self.base}{path}", json=payload) as r:
            if r.status >= 400:
                body = await r.text()
                logger.error("MM %s %s -> %s: %s", method, path, r.status, body[:500])
                r.raise_for_status()
            if r.content_type == "application/json":
                return await r.json()
            return None

    async def create_post(self, channel_id: str, message: str,
                          props: dict[str, Any] | None = None) -> dict | None:
        return await self._post("/api/v4/posts", {
            "channel_id": channel_id,
            "message": message,
            "props": props or {},
        })

    async def patch_post(self, post_id: str, message: str,
                         props: dict[str, Any] | None = None) -> dict | None:
        # PATCH поста в MM — метод PUT (POST на /patch даёт 405)
        return await self._put(f"/api/v4/posts/{post_id}/patch", {
            "message": message,
            "props": props or {},
        })

    async def delete_post(self, post_id: str) -> None:
        assert self._http is not None and not self._http.closed, "MM client not started"
        async with self._http.delete(f"{self.base}/api/v4/posts/{post_id}") as r:
            if r.status >= 400 and r.status != 404:
                body = await r.text()
                logger.error("MM DELETE /posts/%s -> %s: %s", post_id, r.status, body[:500])
                r.raise_for_status()

    async def get_me_id(self) -> str:
        """id бота (чтобы WS-слушатель не реагировал на собственные посты)."""
        assert self._http is not None and not self._http.closed, "MM client not started"
        async with self._http.get(f"{self.base}/api/v4/users/me") as r:
            r.raise_for_status()
            return (await r.json())["id"]

    async def open_dialog(self, trigger_id: str, url: str, dialog: dict) -> None:
        """Открыть модалку. url — сабмитный URL НА ВЕРХНЕМ уровне запроса:
        MM требует {trigger_id, url, dialog}; url внутри dialog = 400."""
        await self._post("/api/v4/actions/dialogs/open", {
            "trigger_id": trigger_id,
            "url": url,
            "dialog": dialog,
        })

    async def ephemeral(self, user_id: str, channel_id: str, message: str) -> None:
        await self._post("/api/v4/posts/ephemeral", {
            "user_id": user_id,
            "post": {"channel_id": channel_id, "message": message},
        })

    async def get_channel(self, channel_id: str) -> dict | None:
        assert self._http is not None and not self._http.closed, "MM client not started"
        async with self._http.get(f"{self.base}/api/v4/channels/{channel_id}") as r:
            if r.status == 404:
                return None
            if r.status >= 400:
                body = await r.text()
                logger.error("MM GET /channels/%s -> %s: %s", channel_id, r.status, body[:500])
                r.raise_for_status()
            return await r.json()
