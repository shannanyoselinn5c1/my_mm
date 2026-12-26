"""Стейт-машина роутера: полный сценарий калькулятора на реальном Patient."""

from types import SimpleNamespace

import pytest

from mm_bot.router import handle_action, handle_dialog_submit
from mm_bot.session import SessionStore

CFG = SimpleNamespace(action_url="http://test/action", dialog_url="http://test/dialog")


class FakeMM:
    def __init__(self, channel_type="D", fail_get_channel=False):
        self.dialogs = []
        self.patches = []
        self.posts = []
        self._channel_type = channel_type
        self._fail = fail_get_channel

    async def get_channel(self, channel_id):
        if self._fail:
            raise RuntimeError("MM unreachable")
        return {"id": channel_id, "type": self._channel_type}

    async def open_dialog(self, trigger_id, dialog):
        self.dialogs.append((trigger_id, dialog))

    async def patch_post(self, post_id, message, props):
        self.patches.append((post_id, message, props))

    async def create_post(self, channel_id, message, props=None):
        self.posts.append((channel_id, message, props))
        return {"id": "post-1"}

    async def ephemeral(self, user_id, channel_id, message):
        pass


def action(user_id, a, selected=None, trigger="t1", post="p1"):
    ctx = {"a": a}
    if selected is not None:
        ctx["selected_option"] = selected
    return {"user_id": user_id, "context": ctx, "trigger_id": trigger,
            "post_id": post, "channel_id": "ch1"}


@pytest.fixture
def env():
    store = SessionStore()
    store.start("u1", "ch1")
    return store, FakeMM()


def interactive_ids(resp):
    props = resp["update"]["props"]
    reg = props["mm_blocks_actions"]
    used = {b["action_id"] for b in props["mm_blocks"]
            if b["type"] in ("button", "static_select")}
    assert used == set(reg)
    return reg


async def test_no_session_ephemeral(env):
    store, mm = env
    resp = await handle_action(action("stranger", "func-blood_vol_count"), store, CFG, mm)
    assert "ephemeral_text" in resp
    assert "Сессия" in resp["ephemeral_text"]


async def test_func_selection_opens_params_menu(env):
    store, mm = env
    resp = await handle_action(action("u1", "func-blood_vol_count"), store, CFG, mm)
    assert "update" in resp
    props = resp["update"]["props"]
    sels = [b for b in props["mm_blocks"] if b["type"] == "static_select"]
    assert sels and sels[0]["action_id"] == "param"
    # параметры ОЦК: рост/вес присутствуют
    values = {o["value"] for o in sels[0]["options"]}
    assert {"height", "weight"} <= values
    interactive_ids(resp)
    store.get("u1")["patient"].func_id == "blood_vol_count"


async def test_sma_confirmation_flow(env):
    store, mm = env
    resp = await handle_action(action("u1", "func-sma_count"), store, CFG, mm)
    reg = interactive_ids(resp)
    assert "ok-sma" in reg
    resp2 = await handle_action(action("u1", "ok-sma"), store, CFG, mm)
    assert [b for b in resp2["update"]["props"]["mm_blocks"]
            if b["type"] == "static_select"]
    assert store.get("u1")["patient"].func_id == "sma_count"


async def test_apache_redirect(env):
    store, mm = env
    resp = await handle_action(action("u1", "func-apacheII_count"), store, CFG, mm)
    reg = interactive_ids(resp)
    assert "to-funcs" in reg
    btn_texts = [b["text"] for b in resp["update"]["props"]["mm_blocks"]
                 if b["type"] == "button"]
    assert any("0.5" in t for t in btn_texts)


async def test_text_input_opens_dialog(env):
    store, mm = env
    await handle_action(action("u1", "func-blood_vol_count"), store, CFG, mm)
    resp = await handle_action(action("u1", "param", selected="weight"), store, CFG, mm)
    assert resp == {}
    assert len(mm.dialogs) == 1
    trigger, dialog = mm.dialogs[0]
    assert trigger == "t1"
    assert dialog["state"] == "weight"
    assert dialog["url"] == CFG.dialog_url
    assert dialog["elements"][0]["name"] == "value"


async def test_dialog_submit_sets_value_and_patches_post(env):
    store, mm = env
    await handle_action(action("u1", "func-blood_vol_count"), store, CFG, mm)
    await handle_action(action("u1", "param", selected="weight"), store, CFG, mm)
    resp = await handle_dialog_submit(
        {"user_id": "u1", "state": "weight", "submission": {"value": "70"}},
        store, CFG, mm)
    assert resp == {}
    assert store.get("u1")["patient"].params.data["weight"].value == 70
    assert mm.patches and mm.patches[0][0] == "p1"


async def test_dialog_submit_invalid_value(env):
    store, mm = env
    await handle_action(action("u1", "func-blood_vol_count"), store, CFG, mm)
    await handle_action(action("u1", "param", selected="weight"), store, CFG, mm)
    resp = await handle_dialog_submit(
        {"user_id": "u1", "state": "weight", "submission": {"value": "abc"}},
        store, CFG, mm)
    assert resp == {"errors": {"value": "недопустимое значение"}}
    assert not mm.patches


async def test_dialog_submit_lost_session(env):
    store, mm = env
    resp = await handle_dialog_submit(
        {"user_id": "ghost", "state": "weight", "submission": {"value": "70"}},
        store, CFG, mm)
    assert "errors" in resp


async def test_select_param_without_textinput_shows_values(env):
    """Параметр с fill_by_text_input='False' -> окно кнопок-значений."""
    store, mm = env
    # sma_count: сначала дисклеймер, потом «Понимаю» -> меню параметров
    await handle_action(action("u1", "func-sma_count"), store, CFG, mm)
    await handle_action(action("u1", "ok-sma"), store, CFG, mm)
    patient = store.get("u1")["patient"]
    pid = next(p for p, v in patient.params.current_params.items()
               if str(v.fill_by_text_input) != "True")
    resp = await handle_action(action("u1", "param", selected=pid), store, CFG, mm)
    props = resp["update"]["props"]
    btns = [b for b in props["mm_blocks"] if b["type"] == "button"]
    assert btns, "ожидались кнопки значений"
    assert not mm.dialogs
    # выбор значения кнопкой возвращает в меню параметров
    pick = btns[0]
    resp2 = await handle_action(action("u1", pick["action_id"]), store, CFG, mm)
    assert [b for b in resp2["update"]["props"]["mm_blocks"]
            if b["type"] == "static_select"]


def fill_all(patient):
    for pid, p in patient.params.current_params.items():
        if str(p.fill_by_text_input) == "True":
            p.value = 70 if pid == "weight" else 170
        else:
            p.value = p.get_btns()[0].id


async def test_full_calculation_and_finish(env):
    store, mm = env
    await handle_action(action("u1", "func-blood_vol_count"), store, CFG, mm)
    patient = store.get("u1")["patient"]
    fill_all(patient)
    assert patient.params.all_params_filled

    resp = await handle_action(action("u1", "calculate"), store, CFG, mm)
    assert "update" in resp
    assert "результат" in resp["update"]["message"].lower() or \
        "результаты" in resp["update"]["message"]
    reg = interactive_ids(resp)
    assert {"to-params", "to-funcs", "finish"} <= set(reg)

    # назад в меню функций: появляется «печать результатов»
    resp2 = await handle_action(action("u1", "to-funcs"), store, CFG, mm)
    assert "finish-print" in interactive_ids(resp2)

    # финал: печать результатов, сессия закрыта
    resp3 = await handle_action(action("u1", "finish-print"), store, CFG, mm)
    assert resp3["update"]["props"]["mm_blocks_actions"] == {}
    assert store.get("u1") is None


async def test_back_to_params_from_report_keeps_values(env):
    store, mm = env
    await handle_action(action("u1", "func-blood_vol_count"), store, CFG, mm)
    patient = store.get("u1")["patient"]
    fill_all(patient)
    await handle_action(action("u1", "calculate"), store, CFG, mm)
    resp = await handle_action(action("u1", "to-params"), store, CFG, mm)
    text_blocks = [b for b in resp["update"]["props"]["mm_blocks"]
                   if b["type"] == "text"]
    assert any("✓" in b["text"] for b in text_blocks), "заполненные значения потерялись"
    assert any("170" in b["text"] for b in text_blocks), "введённые значения не видны"


async def test_params_menu_human_readable_status(env):
    """Регрессия «normal_f вместо русского»: статусная строка меню СМА
    показывает человекочитаемые состояния ВСЕХ параметров, включая
    незаполненные рост/вес, и не содержит сырых id вариантов."""
    store, mm = env
    await handle_action(action("u1", "func-sma_count"), store, CFG, mm)
    await handle_action(action("u1", "ok-sma"), store, CFG, mm)
    resp = await handle_action(action("u1", "to-params"), store, CFG, mm)
    texts = [b["text"] for b in resp["update"]["props"]["mm_blocks"]
             if b["type"] == "text"]
    status = "\n".join(texts)
    assert "normal_f" not in status and "normal_b" not in status
    assert "no_discomfort" not in status
    # незаполненные текстовые параметры видны в списке
    assert "•" in status and "рост" in status and "вес" in status
    # дефолты параметров-выбора показаны по-русски
    assert "норма" in status or "2.5" in status


async def test_unknown_action(env):
    store, mm = env
    resp = await handle_action(action("u1", "no-such-action"), store, CFG, mm)
    assert "error" in resp


# ------------------------------------------------------------- /start (slash)

async def test_start_creates_session_in_dm():
    from mm_bot.router import handle_slash
    store = SessionStore()
    mm = FakeMM(channel_type="D")
    resp = await handle_slash({"user_id": "u1", "channel_id": "dm1"}, store, CFG, mm)
    assert resp == {}
    assert mm.posts and mm.posts[0][0] == "dm1"
    assert store.get("u1") is not None
    props = mm.posts[0][2]
    assert any(b["type"] == "button" for b in props["mm_blocks"])


async def test_start_rejected_outside_dm():
    from mm_bot.router import handle_slash
    store = SessionStore()
    mm = FakeMM(channel_type="O")  # публичный канал
    resp = await handle_slash({"user_id": "u1", "channel_id": "pub1"}, store, CFG, mm)
    assert "только в личных" in resp["text"]
    assert not mm.posts
    assert store.get("u1") is None


async def test_start_mm_unreachable_fails_gracefully():
    """MM недоступен: не падаем, пост не создаётся, сессия откатывается."""
    from mm_bot.router import handle_slash
    store = SessionStore()
    mm = FakeMM(channel_type="D", fail_get_channel=False)
    mm.create_post = _raise
    resp = await handle_slash({"user_id": "u1", "channel_id": "dm1"}, store, CFG, mm)
    assert "не смог" in resp["text"]
    assert store.get("u1") is None


async def _raise(*a, **kw):
    raise RuntimeError("MM unreachable")
