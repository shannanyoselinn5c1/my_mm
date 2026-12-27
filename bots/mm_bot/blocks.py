"""Рендер окон patient_dialog в Mattermost Blocks.

Чистые функции: на входе данные окна, на выходе props поста
(mm_blocks + mm_blocks_actions). Ни MM API, ни oac тут нет — тестируется без сети.

Схема (docs.mattermost.com, mm-blocks reference, сервер 12.2):
- mm_blocks: массив блоков (text, button, static_select, ...), лимит 100;
- mm_blocks_actions: реестр {action_id: {type: "external", url, context}},
  лимит 50; каждый action_id у интерактивного блока обязан иметь запись,
  неиспользуемых записей быть не должно;
- action_id: [A-Za-z0-9_-]+, до 64 символов;
- в колбэке кнопки/селекта идентификация действия приходит ТОЛЬКО в
  body.context (action_id в теле запроса нет) — поэтому кладём его
  в context.a; выбранная опция селекта добавляется в context.selected_option.
"""

import re

MAX_BLOCKS = 100
MAX_ACTIONS = 50

_AID_RE = re.compile(r'^[A-Za-z0-9_-]+$')


def aid(s: str) -> str:
    """action_id: только [A-Za-z0-9_-], до 64 символов."""
    s = re.sub(r'[^A-Za-z0-9_-]', '_', s)
    return s[:64]


def _text(t: str, **kw) -> dict:
    return {"type": "text", "text": t, **kw}


def _button(text: str, action_id: str, style: str | None = None) -> dict:
    b = {"type": "button", "text": text, "action_id": aid(action_id)}
    if style:
        b["style"] = style
    return b


def _select(action_id: str, placeholder: str, options: list[tuple[str, str]]) -> dict:
    return {
        "type": "static_select",
        "action_id": aid(action_id),
        "placeholder": placeholder,
        "options": [{"text": t, "value": v} for t, v in options],
    }


def _registry(action_url: str, action_ids: list[str]) -> dict:
    return {aid(i): {"type": "external", "url": action_url, "context": {"a": aid(i)}}
            for i in action_ids}


def props(blocks: list, registry: dict) -> dict:
    assert len(blocks) <= MAX_BLOCKS, f"blocks > {MAX_BLOCKS}"
    assert len(registry) <= MAX_ACTIONS, f"actions > {MAX_ACTIONS}"
    return {"mm_blocks": blocks, "mm_blocks_actions": registry}


# ---------------------------------------------------------------- окна

def func_menu(funcs: list[tuple[str, str]], action_url: str) -> dict:
    """greet_window: выбор функции расчёта + выход («спасибо, не надо»).

    Текст заголовка передаётся полем message поста — здесь только кнопки,
    иначе MM отрисует заголовок дважды. Печать сводного отчёта не нужна:
    каждый результат печатается отдельным постом при возврате из расчёта.
    """
    blocks = []
    ids = []
    for text, fid in funcs:
        ids.append(f"func-{fid}")
        blocks.append(_button(text, f"func-{fid}", style="primary"))
    ids.append("finish")
    blocks.append(_button("спасибо, не надо", "finish"))
    return props(blocks, _registry(action_url, ids))


def sma_confirm(action_url: str) -> dict:
    """sma_confirm_window: «Понимаю» (текст дисклеймера — в message)."""
    blocks = [_button("Понимаю", "ok-sma", style="primary")]
    return props(blocks, _registry(action_url, ["ok-sma"]))


def apache_change(apaches: list[tuple[str, str]], action_url: str) -> dict:
    """apache_change_window: выбор шкалы APACHE II (текст — в message)."""
    blocks = []
    ids = []
    for text_, fid in apaches:
        ids.append(f"apache-{fid}")
        blocks.append(_button(text_, f"apache-{fid}", style="primary"))
    ids.append("to-funcs")
    blocks.append(_button("<< назад", "to-funcs"))
    return props(blocks, _registry(action_url, ids))


def params_menu(topic: str,
                options: list[tuple[str, str]],
                filled_summary: str,
                count_flag: bool,
                action_url: str) -> dict:
    """params_menu: меню параметров (select) + «рассчитать» (когда всё заполнено).

    topic идёт полем message; в блоках — статусная строка (не дублируется)
    и интерактив. options: (текст_кнопки, id_параметра).
    """
    blocks = []
    if filled_summary:
        blocks.append(_text(filled_summary, is_subtle=True, size="small"))
    blocks.append(_select("param", "Выберите параметр", options))
    ids = ["param"]
    if count_flag:
        ids.append("calculate")
        blocks.append(_button("рассчитать", "calculate", style="success"))
    ids.append("to-funcs")
    blocks.append(_button("<< назад", "to-funcs"))
    return props(blocks, _registry(action_url, ids))


def param_values(topic: str,
                 variants: list[tuple[str, str]],
                 action_url: str) -> dict:
    """param_value_onclickinput_menu: выбор значения кнопками (текст — в message)."""
    blocks = []
    ids = []
    for text, vid in variants:
        ids.append(f"value-{vid}")
        blocks.append(_button(text, f"value-{vid}", style="primary"))
    ids.append("to-params")
    blocks.append(_button("<< назад", "to-params"))
    return props(blocks, _registry(action_url, ids))


def input_window(action_url: str) -> dict:
    """Режим ввода с клавиатуры: инструкция — в message, здесь только «назад»."""
    blocks = [_button("<< назад", "to-params")]
    return props(blocks, _registry(action_url, ["to-params"]))


def report(result: str, action_url: str) -> dict:
    """report_menu: результат (message) + навигация."""
    blocks = [
        _button("<< изменить параметры", "to-params"),
        _button("<< назад в меню функций", "to-funcs"),
        _button("задача решена!", "finish", style="success"),
    ]
    return props(blocks, _registry(action_url, ["to-params", "to-funcs", "finish"]))


def finish(result: str) -> dict:
    """finish_window: итоговый отчёт — чистый текст, блоков нет (message)."""
    del result  # текст живёт в message; props пуст
    return {}
