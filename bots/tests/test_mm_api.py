"""Контракт mm_api с реальным HTTP (aiohttp TestServer): методы и payload'ы.

Регрессии: PATCH поста — метод PUT (POST на /patch давал 405 и «замерзание»
меню после модалок); open_dialog — url на верхнем уровне запроса.
"""

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from mm_bot.mm_api import MM


async def _make_server(routes):
    app = web.Application()
    for method, path, handler in routes:
        app.router.add_route(method, path, handler)
    server = TestServer(app)
    await server.start_server()
    return server


async def test_patch_post_uses_put():
    calls = []

    async def handler(request):
        calls.append((request.method, request.path))
        calls.append(await request.json())
        return web.json_response({"id": "p1"})

    server = await _make_server([("PUT", "/api/v4/posts/{pid}/patch", handler)])
    mm = MM(str(server.make_url("")), "token")
    await mm.start()
    try:
        await mm.patch_post("p1", "сообщение", {"mm_blocks": []})
    finally:
        await mm.close()
        await server.close()

    assert calls[0] == ("PUT", "/api/v4/posts/p1/patch")
    assert calls[1]["message"] == "сообщение"
    assert calls[1]["props"] == {"mm_blocks": []}


async def test_open_dialog_payload_url_top_level():
    captured = []

    async def handler(request):
        captured.append(await request.json())
        return web.json_response({"status": "OK"})

    server = await _make_server([("POST", "/api/v4/actions/dialogs/open", handler)])
    mm = MM(str(server.make_url("")), "token")
    await mm.start()
    try:
        await mm.open_dialog("t1", "http://bot/dialog", {"state": "weight"})
    finally:
        await mm.close()
        await server.close()

    assert captured == [{
        "trigger_id": "t1",
        "url": "http://bot/dialog",
        "dialog": {"state": "weight"},
    }]


async def test_create_post_and_auth_header():
    captured = []

    async def handler(request):
        captured.append((request.method, request.path,
                         request.headers.get("Authorization")))
        captured.append(await request.json())
        return web.json_response({"id": "post-9"})

    server = await _make_server([("POST", "/api/v4/posts", handler)])
    mm = MM(str(server.make_url("")), "token")
    await mm.start()
    try:
        result = await mm.create_post("ch1", "текст", {"a": 1})
    finally:
        await mm.close()
        await server.close()

    assert captured[0] == ("POST", "/api/v4/posts", "Bearer token")
    assert captured[1]["channel_id"] == "ch1"
    assert captured[1]["props"] == {"a": 1}
    assert result is not None and result["id"] == "post-9"
