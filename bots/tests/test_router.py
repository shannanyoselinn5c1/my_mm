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
        self.deleted = []
        self.ephemerals = []
        self._channel_type = channel_type
        self._fail = fail_get_channel

    async def open_dialog(self, trigger_id, url, dialog):
        self.dialogs.append((trigger_id, url, dialog))

    async def get_channel(self, channel_id):
        if self._fail:
            raise RuntimeError("MM unreachable")
        return {"id": channel_id, "type": self._channel_type}

    async def patch_post(self, post_id, message, props):
        self.patches.append((post_id, message, props))

    async def create_post(self, channel_id, message, props=None):
        self.posts.append((channel_id, message, props))
        return {"id": "post-1"}

    async def delete_post(self, post_id):
        self.deleted.append(post_id)

    async def ephemeral(self, user_id, channel_id, message):
        self.ephemerals.append((user_id, channel_id, message))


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


async def test_text_input_opens_dialog_with_top_level_url(env):
    """Выбор текстового параметра: модалка; URL сабмита — на верхнем уровне
    запроса (регрессия 400 «Invalid or missing url in request body»).
    Заголовок — короткий btn_text (регрессия обрезки «от 140» → «от 1»)."""
    store, mm = env
    await handle_action(action("u1", "func-blood_vol_count"), store, CFG, mm)
    resp = await handle_action(action("u1", "param", selected="weight"), store, CFG, mm)
    assert resp == {}
    assert len(mm.dialogs) == 1
    trigger, url, dialog = mm.dialogs[0]
    assert trigger == "t1"
    assert url == CFG.dialog_url           # url передан ОТДЕЛЬНО от dialog
    assert "url" not in dialog             # внутри dialog его быть не должно
    assert dialog["title"] == "вес"        # короткий заголовок, не topic
    assert dialog["state"] == "weight"
    assert dialog["elements"][0]["name"] == "value"
    assert dialog["elements"][0]["display_name"] == "вес"
    # полный топик с диапазоном и подсказкой округления — в introduction
    assert "40" in dialog["introduction_text"] and "160" in dialog["introduction_text"]
    assert "округл" in dialog["introduction_text"]
    assert "awaiting" not in store.get("u1")


async def test_text_input_fallback_when_dialog_fails(env):
    """Модалка не открылась: бот не молчит — режим ввода текстом в чат."""
    store, mm = env
    async def _fail(*a, **kw):
        raise RuntimeError("400 from MM")
    mm.open_dialog = _fail
    await handle_action(action("u1", "func-blood_vol_count"), store, CFG, mm)
    resp = await handle_action(action("u1", "param", selected="weight"), store, CFG, mm)
    assert "Введите значение" in resp["update"]["message"]
    assert store.get("u1")["awaiting"] == "weight"


def set_awaiting(store, user_id, pid):
    """Симуляция фолбэка: сессия в режиме ввода текстом."""
    store.get(user_id)["awaiting"] = pid


async def test_dialog_submit_sets_value_and_patches_post(env):
    store, mm = env
    await handle_action(action("u1", "func-blood_vol_count"), store, CFG, mm)
    await handle_action(action("u1", "param", selected="weight"), store, CFG, mm)
    mm.patches.clear()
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


async def test_dialog_submit_decimal_shows_without_trailing_zero(env):
    """Дробное округляется ядром (60,5 → 60.0), статус показывает «вес: 60кг»
    без хвостового «.0» (регрессия «вес: 60.0кг»)."""
    store, mm = env
    await handle_action(action("u1", "func-blood_vol_count"), store, CFG, mm)
    await handle_action(action("u1", "param", selected="weight"), store, CFG, mm)
    await handle_dialog_submit(
        {"user_id": "u1", "state": "weight", "submission": {"value": "60,5"}},
        store, CFG, mm)
    resp = await handle_action(action("u1", "to-params"), store, CFG, mm)
    status = "\n".join(b["text"] for b in resp["update"]["props"]["mm_blocks"]
                       if b["type"] == "text")
    assert "✓ вес: 60кг" in status
    assert "60.0" not in status


async def test_dialog_submit_lost_session(env):
    store, mm = env
    resp = await handle_dialog_submit(
        {"user_id": "ghost", "state": "weight", "submission": {"value": "70"}},
        store, CFG, mm)
    assert "errors" in resp


async def test_dialog_submit_beats_fallback_awaiting(env):
    """Модалка сабмитится даже если сессия успела уйти в фолбэк-ожидание."""
    store, mm = env
    await handle_action(action("u1", "func-blood_vol_count"), store, CFG, mm)
    await handle_action(action("u1", "param", selected="weight"), store, CFG, mm)
    set_awaiting(store, "u1", "weight")
    resp = await handle_dialog_submit(
        {"user_id": "u1", "state": "weight", "submission": {"value": "70"}},
        store, CFG, mm)
    assert resp == {}
    assert "awaiting" not in store.get("u1")


async def test_chat_message_sets_value_and_patches_post(env):
    from mm_bot.router import handle_chat_message
    store, mm = env
    await handle_action(action("u1", "func-blood_vol_count"), store, CFG, mm)
    await handle_action(action("u1", "param", selected="weight"), store, CFG, mm)
    set_awaiting(store, "u1", "weight")
    mm.patches.clear()
    await handle_chat_message("u1", "ch1", "70", store, CFG, mm)
    assert store.get("u1")["patient"].params.data["weight"].value == 70
    assert "awaiting" not in store.get("u1")
    assert mm.patches and mm.patches[0][0] == "p1"
    assert not mm.ephemerals


async def test_chat_message_invalid_value_loops(env):
    """Неверное значение: ephemeral-подсказка, сессия ждёт дальше."""
    from mm_bot.router import handle_chat_message
    store, mm = env
    await handle_action(action("u1", "func-blood_vol_count"), store, CFG, mm)
    await handle_action(action("u1", "param", selected="weight"), store, CFG, mm)
    set_awaiting(store, "u1", "weight")
    await handle_chat_message("u1", "ch1", "abc", store, CFG, mm)
    assert store.get("u1")["awaiting"] == "weight"
    assert mm.ephemerals and "недопустимое" in mm.ephemerals[0][2]
    assert not mm.patches
    # правильное значение после ошибки принимается (цикл)
    await handle_chat_message("u1", "ch1", "70", store, CFG, mm)
    assert store.get("u1")["patient"].params.data["weight"].value == 70


async def test_chat_message_without_session_is_silent(env):
    from mm_bot.router import handle_chat_message
    store, mm = env
    await handle_chat_message("ghost", "ch1", "70", store, CFG, mm)
    assert not mm.ephemerals and not mm.patches


async def test_chat_message_not_awaiting_is_ignored(env):
    """Не в режиме ввода: сообщения в личке игнорируются."""
    from mm_bot.router import handle_chat_message
    store, mm = env
    await handle_action(action("u1", "func-blood_vol_count"), store, CFG, mm)
    await handle_chat_message("u1", "ch1", "привет, посчитай мне", store, CFG, mm)
    assert not mm.ephemerals and not mm.patches
    assert "awaiting" not in store.get("u1")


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


async def test_thanks_no_closes_session_without_report(env):
    """«спасибо, не надо» из меню функций: сессия закрыта, флуда нет."""
    store, mm = env
    await handle_action(action("u1", "func-blood_vol_count"), store, CFG, mm)
    mm.posts.clear()
    resp = await handle_action(action("u1", "finish"), store, CFG, mm)
    assert resp["update"]["props"] == {}
    assert "До встречи" in resp["update"]["message"]
    assert not mm.posts  # без расчётов — ничего не печатаем
    assert store.get("u1") is None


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

    # финал «задача решена»: непропечатанный отчёт уходит отдельным постом,
    # сессия закрывается, пост становится коротким прощанием без кнопок
    mm.posts.clear()
    resp3 = await handle_action(action("u1", "finish"), store, CFG, mm)
    assert resp3["update"]["props"] == {}
    assert mm.posts and "результат" in mm.posts[0][1].lower()
    assert store.get("u1") is None


async def test_back_to_funcs_recreates_menu_below_report(env):
    """Возврат из расчёта: отчёт печатается, НОВЫЙ пост меню создаётся ниже
    (меню — всегда свежее сообщение), старый удаляется, контекст жив."""
    store, mm = env
    await handle_action(action("u1", "func-blood_vol_count"), store, CFG, mm)
    fill_all(store.get("u1")["patient"])
    await handle_action(action("u1", "calculate"), store, CFG, mm)
    mm.posts.clear()

    resp = await handle_action(action("u1", "to-funcs"), store, CFG, mm)
    assert resp == {}  # старый пост не патчим — он удалён
    # два поста: отчёт, затем меню (в этом порядке — меню ниже)
    assert len(mm.posts) == 2
    assert "результат" in mm.posts[0][1].lower()
    assert mm.posts[0][2] == {}  # отчёт без кнопок
    assert any(b["type"] == "button" for b in mm.posts[1][2]["mm_blocks"])
    # старый интерактивный пост удалён, сессия указывает на новый
    assert mm.deleted == ["p1"]
    assert store.get("u1")["post_id"] == "post-1"
    assert not store.get("u1")["patient"].is_results_empty


async def test_back_to_funcs_from_params_no_duplicate_print(env):
    """Возврат из меню параметров без расчёта: отчёт не дублируется,
    пост меню пересоздаётся; после нового расчёта — новая печать."""
    store, mm = env
    await handle_action(action("u1", "func-blood_vol_count"), store, CFG, mm)
    fill_all(store.get("u1")["patient"])
    await handle_action(action("u1", "calculate"), store, CFG, mm)
    await handle_action(action("u1", "to-funcs"), store, CFG, mm)  # печать №1 + меню
    reports = [p for p in mm.posts if p[2] == {}]
    assert len(reports) == 1

    # зашли в новую функцию («Понимаю» -> меню параметров СМА), заполнили,
    # вернулись БЕЗ расчёта — печати нет
    await handle_action(action("u1", "func-sma_count"), store, CFG, mm)
    await handle_action(action("u1", "ok-sma"), store, CFG, mm)
    fill_all(store.get("u1")["patient"])
    await handle_action(action("u1", "to-funcs"), store, CFG, mm)
    reports = [p for p in mm.posts if p[2] == {}]
    assert len(reports) == 1  # без новой печати

    # новый расчёт и возврат — вторая печать
    await handle_action(action("u1", "func-sma_count"), store, CFG, mm)
    await handle_action(action("u1", "ok-sma"), store, CFG, mm)
    fill_all(store.get("u1")["patient"])
    await handle_action(action("u1", "calculate"), store, CFG, mm)
    await handle_action(action("u1", "to-funcs"), store, CFG, mm)
    reports = [p for p in mm.posts if p[2] == {}]
    assert len(reports) == 2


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


# ------------------------------------------------------------- затирка старой сессии при /start

async def test_start_deletes_old_post_without_results():
    from mm_bot.router import handle_slash
    store = SessionStore()
    mm = FakeMM(channel_type="D")
    # старая сессия без расчётов, пост p-old с кнопками
    store.start("u1", "dm1", post_id="p-old")
    resp = await handle_slash({"user_id": "u1", "channel_id": "dm1"}, store, CFG, mm)
    assert resp == {}
    assert mm.deleted == ["p-old"]
    assert mm.posts and mm.posts[0][0] == "dm1"  # новое меню создано


async def test_start_cleanup_prints_unprinted_and_deletes_old_post():
    """Новый /start: непропечатанный отчёт старой сессии уходит отдельным
    постом (результаты не теряются), интерактивный пост удаляется."""
    from mm_bot.router import handle_slash
    store = SessionStore()
    store.start("u1", "dm1", post_id="p-old")
    mm = FakeMM(channel_type="D")
    # расчёт в старой сессии — отчёт ещё не напечатан
    await handle_action(action("u1", "func-blood_vol_count"), store, CFG, mm)
    fill_all(store.get("u1")["patient"])
    await handle_action(action("u1", "calculate"), store, CFG, mm)
    mm.posts.clear()

    resp = await handle_slash({"user_id": "u1", "channel_id": "dm1"}, store, CFG, mm)
    assert resp == {}
    # непропечатанный отчёт уцелел отдельным постом
    assert mm.posts and "результат" in mm.posts[0][1].lower()
    assert mm.posts[0][2] == {}
    # старый интерактивный пост удалён, новая сессия с новым меню
    assert "p1" in mm.deleted
    new_sess = store.get("u1")
    assert new_sess is not None
    assert new_sess["patient"].is_results_empty  # новая сессия без результатов


async def test_start_cleanup_failure_does_not_block_new_session():
    from mm_bot.router import handle_slash
    store = SessionStore()
    mm = FakeMM(channel_type="D")
    store.start("u1", "dm1", post_id="p-old")
    mm.delete_post = _raise
    resp = await handle_slash({"user_id": "u1", "channel_id": "dm1"}, store, CFG, mm)
    assert resp == {}
    assert mm.posts and store.get("u1") is not None
