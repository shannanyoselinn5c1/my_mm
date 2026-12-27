"""Валидация свободного ввода значений (ввод текстом в чат).

Перенос on_entered_parameter_value из oac/dialogs/patient_dialog/selected.py:
запятая→точка, isreal, fast_real, пределы LimitedParameter, >0 для остальных.
"""

from fastnumbers import fast_real, isreal

from oac.program_logic.patientparameter import BaseParameter, LimitedParameter


class InvalidValue(ValueError):
    """Недопустимое значение параметра."""


def validate_value(param, raw: str):
    """Валидация свободного ввода: '1,5' -> 1.5; иначе InvalidValue."""
    value = raw.strip().replace(',', '.')
    if not isreal(value):
        raise InvalidValue('недопустимое значение')
    value = fast_real(value)
    assert isinstance(value, (int, float))

    match param:
        case LimitedParameter():
            if value not in param.limits:
                raise InvalidValue('недопустимое значение')
        case BaseParameter():
            if value <= 0:
                raise InvalidValue('недопустимое значение')
    return value


def _rounding_hint(param) -> str:
    """Подсказка об округлении: after_dot=0 -> до целых, иначе до N знаков."""
    nd = getattr(param, 'ndigits', None)
    if nd is None:
        return ""
    if nd == 0:
        return " Дробное значение будет округлено до целых (170,5 → 171)."
    return f" Значение будет округлено до {nd} знака(ов) после запятой."


def dialog_for_param(param) -> dict:
    """Диалог ввода значения параметра (замена окна value_textinput).

    title — короткий btn_text («рост»), лимит MM 80 символов; полный topic
    (с диапазоном и подсказкой округления) — в introduction_text; подпись
    поля не дублирует топик. URL сабмита передаётся ОТДЕЛЬНО, на верхнем
    уровне запроса dialogs/open ({trigger_id, url, dialog}).
    """
    title = (param.btn_text or param.id)[:80]
    return {
        "title": title,
        "introduction_text": f"{param.topic.rstrip('.')}.{_rounding_hint(param)}",
        "elements": [
            {
                "type": "text",
                "display_name": title,
                "name": "value",
            }
        ],
        "submit_label": "OK",
        "state": param.id,
        "notify_on_cancel": False,
    }

