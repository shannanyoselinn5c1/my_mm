"""Стейт-машина: action_id из колбэка MM → переход окна → ответ- update поста.

Перенос логики oac/dialogs/patient_dialog/selected.py + getters.py
без aiogram-сигнатур.
"""

import logging

from oac.dialogs.variants_with_id import (apache_text, apaches, funcs,
                                           sma_confirm_text)

from . import blocks
from .dialogs import InvalidValue, dialog_for_param, validate_value

logger = logging.getLogger(__name__)


# ------------------------------------------------------------- рендер

def _params_options(patient) -> list[tuple[str, str]]:
    btns = patient.params.get_btns()
    return [(b.text, b.id) for b in btns]


def _params_status(patient) -> str:
    """Статус ВСЕХ параметров функции в человекочитаемом виде.

    button_text у параметров сам кодирует состояние: для выбора —
    «вес плода от 2.5 до 4кг»/«плодный пузырь: норма» (дефолты легальны),
    для текстового ввода — «рост: 170» или просто «рост», если не введён.
    Числовые с after_dot=0 показываем без хвостового «.0» (170.0 → 170).
    """
    lines = []
    for pid in patient.params.current_params:
        p = patient.params.current_params[pid]
        v = getattr(p, 'value', None)
        mark = "✓" if v else "•"
        text = p.button_text
        if (v is not None and getattr(p, 'ndigits', None) == 0
                and isinstance(v, float) and v.is_integer()):
            try:
                text = p.btn_text_filled.format(int(v))
            except Exception:
                pass
        lines.append(f"{mark} {text}")
    return "\n".join(lines)


def _render_params_menu(patient, cfg) -> dict:
    patient.set_current_params()
    return blocks.params_menu(
        topic=patient.topic,
        options=_params_options(patient),
        filled_summary=_params_status(patient),
        count_flag=patient.params.all_params_filled,
        action_url=cfg.action_url,
    )


def _render_func_menu(patient, cfg) -> dict:
    patient.func_id = None
    return blocks.func_menu(funcs, has_results=not patient.is_results_empty,
                            action_url=cfg.action_url)


def _update(message: str, props: dict) -> dict:
    return {"update": {"message": message, "props": props}}


# ------------------------------------------------------------- экшены

def _match(action: str, prefix: str, items: list[tuple[str, str]]) -> str | None:
    for _text, fid in items:
        if action == blocks.aid(f"{prefix}{fid}"):
            return fid
    return None


async def handle_action(payload: dict, store, cfg, mm) -> dict:
    """Обработка клика кнопки/селекта. Возвращает JSON-ответ для MM."""
    user_id = payload.get("user_id", "")
    ctx = payload.get("context") or {}
    action = ctx.get("a", "")
    post_id = payload.get("post_id")
    channel_id = payload.get("channel_id")

    sess = store.get(user_id)
    if sess is None:
        return {"ephemeral_text": "Сессия не найдена (или чужая). Начните заново: /start"}
    patient = sess["patient"]
    if post_id:
        sess["post_id"] = post_id
    if channel_id:
        sess["channel_id"] = channel_id
    # защита от кликов по устаревшему посту до первого рендера меню параметров
    if patient.func_id and patient.params.current_params is None:
        patient.set_current_params()

    # --- меню функций: выбор функции
    fid = _match(action, "func-", funcs)
    if fid is not None:
        if fid == "apacheII_count":
            return _update(apache_text,
                           blocks.apache_change(apaches, cfg.action_url))
        if fid == "sma_count":
            return _update(sma_confirm_text,
                           blocks.sma_confirm(cfg.action_url))
        patient.func_id = fid
        return _update(patient.topic, _render_params_menu(patient, cfg))

    # --- смa: подтверждение
    if action == "ok-sma":
        patient.func_id = "sma_count"
        return _update(patient.topic, _render_params_menu(patient, cfg))

    # --- выбор шкалы APACHE
    aid_fid = _match(action, "apache-", apaches)
    if aid_fid is not None:
        patient.func_id = aid_fid
        return _update(patient.topic, _render_params_menu(patient, cfg))

    # --- выбор параметра (select)
    if action == "param":
        pid = ctx.get("selected_option")
        if not pid or pid not in patient.params.data:
            return {"error": {"message": "Параметр не найден"}}
        patient.params.parameter_id = pid
        current = patient.params.current
        if str(current.fill_by_text_input) == "True":
            # основной путь: модалка (URL сабмита — верхний уровень запроса).
            # фолбэк: если модалка не открылась — ввод текстом в чат (awaiting)
            try:
                await mm.open_dialog(payload.get("trigger_id", ""),
                                     cfg.dialog_url,
                                     dialog_for_param(current))
                return {}
            except Exception:
                logger.exception("Модалка не открылась — фолбэк на ввод текстом в чат")
            sess["awaiting"] = pid
            message = (f"{current.topic}\n\nВведите значение сообщением в этот чат "
                       "(числом, можно с запятой: 170 или 1,5).")
            return _update(message, blocks.input_window(cfg.action_url))
        sess.pop("awaiting", None)
        variants = [(b.text, b.id) for b in current.get_btns()]
        return _update(current.topic,
                       blocks.param_values(current.topic, variants, cfg.action_url))

    # --- выбор значения параметра кнопкой
    if action.startswith("value-"):
        current = patient.params.current
        for text, vid in [(b.text, b.id) for b in current.get_btns()]:
            if action == blocks.aid(f"value-{vid}"):
                current.value = vid
                return _update(patient.topic, _render_params_menu(patient, cfg))
        return {"error": {"message": "Значение не найдено"}}

    # --- навигация
    if action == "to-params":
        sess.pop("awaiting", None)
        return _update(patient.topic, _render_params_menu(patient, cfg))

    if action == "to-funcs":
        sess.pop("awaiting", None)
        return _update("Выберите функцию для расчетов",
                       _render_func_menu(patient, cfg))

    if action == "calculate":
        sess.pop("awaiting", None)
        patient.change_func()
        patient.get_result()
        result = patient.get_reports(last=True)
        return _update(result, blocks.report(result, cfg.action_url))

    if action == "finish":
        result = patient.get_reports()
        store.close(user_id)
        return _update(result, blocks.finish(result))

    if action == "finish-print":
        result = patient.get_reports()
        store.close(user_id)
        return _update(result, blocks.finish(result))

    logger.warning("Неизвестное действие: %r", action)
    return {"error": {"message": "Неизвестное действие"}}


# ------------------------------------------------------------- slash-команда /start

async def handle_slash(form: dict, store, cfg, mm) -> dict:
    """Входная точка /start. Бот работает ТОЛЬКО в личке (DM).

    form — поля slash-запроса (строки): user_id, channel_id, token.
    Возвращает JSON-ответ slash-команды: текст по умолчанию ephemeral.
    """
    user_id = str(form.get("user_id", ""))
    channel_id = str(form.get("channel_id", ""))
    if not user_id or not channel_id:
        return {"text": "Не понял, кто спрашивает. Попробуйте ещё раз."}

    # бот — только для личных сообщений: канал должен быть типа D
    try:
        channel = await mm.get_channel(channel_id)
        channel_type = (channel or {}).get("type", "")
    except Exception:
        logger.exception("Не удалось получить тип канала %s", channel_id)
        channel_type = ""  # MM недоступен — ниже пост всё равно не создастся
    if channel_type and channel_type != "D":
        return {"text": "Считаю показатели только в личных сообщениях. "
                        "Напишите мне в DM и введите /start."}

    from oac.program_logic.patient import Patient

    # затирка старой сессии: пост без результатов удаляем, с результатами —
    # обезоруживаем (кнопки прочь, остаётся текст отчёта)
    old = store.get(user_id)
    if old and old.get("post_id"):
        try:
            old_patient = old["patient"]
            if old_patient is not None and not old_patient.is_results_empty:
                report = old_patient.get_reports()
                await mm.patch_post(old["post_id"], report, blocks.finish(report))
            else:
                await mm.delete_post(old["post_id"])
        except Exception:
            # не блокируем старт новой сессией из-за неудачной зачистки
            logger.exception("Не удалось зачистить пост старой сессии %s", old["post_id"])

    store.start(user_id, channel_id, patient=Patient())
    props = blocks.func_menu(funcs=funcs, has_results=False, action_url=cfg.action_url)
    try:
        await mm.create_post(channel_id, "Выберите функцию для расчетов", props)
    except Exception:
        logger.exception("Не удалось создать пост меню функций")
        store.close(user_id)
        return {"text": "Бот не смог создать меню. Подробности в логах oa-bot."}
    return {}


# ------------------------------------------------------------- сабмиты модалок

async def handle_dialog_submit(payload: dict, store, cfg, mm) -> dict:
    """Сабмит модалки ввода значения. Ошибки — полем errors (модалка остаётся)."""
    user_id = payload.get("user_id", "")
    state = payload.get("state") or ""
    raw = (payload.get("submission") or {}).get("value") or ""

    sess = store.get(user_id)
    if sess is None or not state:
        return {"errors": {"value": "Сессия потеряна. Начните заново: /start"}}
    sess.pop("awaiting", None)  # модалка приоритетнее фолбэка
    patient = sess["patient"]
    if getattr(patient, "params", None) is None:
        return {"errors": {"value": "Сессия потеряна. Начните заново: /start"}}

    param = patient.params.data.get(state)
    if param is None:
        return {"errors": {"value": "Параметр не найден. Начните заново: /start"}}

    try:
        value = validate_value(param, raw)
    except InvalidValue:
        return {"errors": {"value": "недопустимое значение"}}

    param.value = value

    post_id = sess.get("post_id")
    if post_id:
        try:
            await mm.patch_post(post_id, patient.topic,
                                _render_params_menu(patient, cfg))
        except Exception:
            logger.exception("Не удалось обновить пост меню после модалки")
    return {}


# ------------------------------------------------------------- ввод значений текстом в чат

async def handle_chat_message(user_id: str, channel_id: str, text: str,
                              store, cfg, mm) -> None:
    """Свободный ввод в DM: бот ждёт значение параметра (sess['awaiting']).

    Цикл как в aiogram TextInput: неверное значение — ephemeral-подсказка,
    сессия остаётся в ожидании; верное — записываем и обновляем меню.
    """
    sess = store.get(user_id)
    if sess is None:
        return  # без сессии молчим (меню создают /start и кнопки)
    pid = sess.get("awaiting")
    if not pid:
        return  # не в режиме ввода — игнорируем болтовню

    patient = sess["patient"]
    param = patient.params.data.get(pid) if getattr(patient, "params", None) else None
    if param is None:
        sess.pop("awaiting", None)
        return

    try:
        value = validate_value(param, text)
    except InvalidValue:
        try:
            await mm.ephemeral(user_id, channel_id,
                               "недопустимое значение, попробуйте ещё раз "
                               "(числом, можно с запятой: 170 или 1,5)")
        except Exception:
            logger.exception("Не удалось отправить ephemeral в DM %s", channel_id)
        return

    param.value = value
    sess.pop("awaiting", None)

    post_id = sess.get("post_id")
    if post_id:
        try:
            await mm.patch_post(post_id, patient.topic,
                                _render_params_menu(patient, cfg))
        except Exception:
            logger.exception("Не удалось обновить пост меню после ввода")
    else:
        try:
            await mm.ephemeral(user_id, channel_id, "Принято. Продолжайте по кнопкам.")
        except Exception:
            pass

