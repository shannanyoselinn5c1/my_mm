"""Валидация ввода значений (перенос on_entered_parameter_value).

Параметры берём из реального Patient (каталог data):
- age: NumericParameter без пределов;
- fio2: LimitedParameter 0.21..1.0.
"""

import pytest

from mm_bot.dialogs import InvalidValue, validate_value
from oac.program_logic.patient import Patient


def catalog_param(pid: str):
    p = Patient()
    p.func_id = "sofa_count"
    p.set_current_params()
    data = p.params.data
    assert data is not None and pid in data
    return data[pid]


@pytest.fixture(scope="module")
def numeric():
    return catalog_param("age")


@pytest.fixture(scope="module")
def limited():
    return catalog_param("fio2")


def test_valid_number(numeric):
    assert validate_value(numeric, "70") == 70
    assert validate_value(numeric, " 36.6 ") == 36.6


def test_comma_becomes_dot(limited):
    assert validate_value(limited, "0,5") == 0.5


def test_not_a_number(numeric):
    for bad in ("abc", "", "1..2", "-", "семь"):
        with pytest.raises(InvalidValue):
            validate_value(numeric, bad)


def test_numeric_parameter_positive_only(numeric):
    with pytest.raises(InvalidValue):
        validate_value(numeric, "0")
    with pytest.raises(InvalidValue):
        validate_value(numeric, "-5")


def test_limited_parameter_inside(limited):
    assert validate_value(limited, "0.4") == 0.4


def test_limited_parameter_outside(limited):
    with pytest.raises(InvalidValue):
        validate_value(limited, "2")
    with pytest.raises(InvalidValue):
        validate_value(limited, "0.1")
