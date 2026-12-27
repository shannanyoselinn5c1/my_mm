"""Структурные инварианты рендеров Mattermost Blocks."""

import re

import pytest

from mm_bot import blocks

AID_RE = re.compile(r'^[A-Za-z0-9_-]+$')

FUNCS = [
    ('примерный ОЦК', 'blood_vol_count'),
    ('SOFA', 'sofa_count'),
    ('APACHE II', 'apacheII_count'),
]
APACHES = [
    ('FiO2 пациента < 0.5', 'apacheIIFio2less50_count'),
    ('FiO2 пациента >= 0.5', 'apacheII_count'),
]
URL = "http://test/action"


def check_props(p: dict):
    """Контракт props: у каждого интерактивного блока есть запись в реестре
    и наоборот; action_id валиден; лимиты соблюдены; текст не пустой."""
    bl = p["mm_blocks"]
    reg = p["mm_blocks_actions"]
    assert 0 < len(bl) <= 100
    assert len(reg) <= 50

    used = set()
    for b in bl:
        if b["type"] in ("button", "static_select"):
            assert AID_RE.match(b["action_id"]), b["action_id"]
            assert b["action_id"] in reg, f"нет записи реестра: {b['action_id']}"
            used.add(b["action_id"])
        if b["type"] == "static_select":
            assert b["placeholder"], "placeholder обязателен"
            assert b["options"], "select без опций"
            for o in b["options"]:
                assert o["text"] and o["value"]
        if b["type"] == "button":
            assert b["text"]
    assert used == set(reg.keys()), "в реестре есть неиспользуемые записи"
    assert all(AID_RE.match(i) for i in reg)
    # каждая запись реестра несёт action_id в context (идентификация в колбэке)
    for i, entry in reg.items():
        assert entry["type"] == "external" and entry["url"] == URL
        assert entry["context"]["a"] == i


def test_func_menu():
    p = blocks.func_menu(FUNCS, has_results=False, action_url=URL)
    check_props(p)
    btns = [b for b in p["mm_blocks"] if b["type"] == "button"]
    assert len(btns) == 3
    assert not any(b["action_id"] == "finish-print" for b in btns)

    p2 = blocks.func_menu(FUNCS, has_results=True, action_url=URL)
    check_props(p2)
    assert any(b["action_id"] == "finish-print" and b["style"] == "success"
               for b in p2["mm_blocks"] if b["type"] == "button")


def test_sma_confirm():
    p = blocks.sma_confirm(URL)
    check_props(p)
    assert [b["action_id"] for b in p["mm_blocks"]] == ["ok-sma"]


def test_apache_change():
    p = blocks.apache_change(APACHES, URL)
    check_props(p)
    btns = [b for b in p["mm_blocks"] if b["type"] == "button"]
    assert len(btns) == 3  # 2 шкалы + назад


def test_params_menu():
    opts = [("рост", "height"), ("вес", "weight")]
    p = blocks.params_menu("топик", opts, "✓ рост: 170", count_flag=False, action_url=URL)
    check_props(p)
    sel = [b for b in p["mm_blocks"] if b["type"] == "static_select"][0]
    assert sel["options"] == [{"text": "рост", "value": "height"},
                              {"text": "вес", "value": "weight"}]
    assert not any(b.get("action_id") == "calculate" for b in p["mm_blocks"])

    p2 = blocks.params_menu("топик", opts, "", count_flag=True, action_url=URL)
    check_props(p2)
    assert any(b.get("action_id") == "calculate" for b in p2["mm_blocks"])


def test_param_values():
    variants = [("да", "yes"), ("нет", "no")]
    p = blocks.param_values("топик", variants, URL)
    check_props(p)
    btns = [b for b in p["mm_blocks"] if b["type"] == "button"]
    assert len(btns) == 3  # 2 значения + назад


def test_report():
    p = blocks.report("результат", URL)
    check_props(p)
    ids = {b["action_id"] for b in p["mm_blocks"] if b["type"] == "button"}
    assert ids == {"to-params", "to-funcs", "finish"}


def test_finish_no_actions():
    """Финал — чистый текст: props пуст, текст живёт в message поста."""
    assert blocks.finish("итоговый отчёт") == {}


def test_no_duplicate_text_blocks():
    """Регрессия двойного заголовка: текст живёт в message поста,
    в блоках его быть не должно (MM рендерит и message, и blocks)."""
    p = blocks.func_menu(FUNCS, False, URL)
    assert not any(b["type"] == "text" for b in p["mm_blocks"])
    pv = blocks.param_values("текст-в-message", [("да", "yes")], URL)
    assert not any(b["type"] == "text" for b in pv["mm_blocks"])
    sc = blocks.sma_confirm(URL)
    assert not any(b["type"] == "text" for b in sc["mm_blocks"])
    # в params_menu единственный text-блок — статусная строка
    pm = blocks.params_menu("топик", [("рост", "height")], "• статус", False, URL)
    texts = [b for b in pm["mm_blocks"] if b["type"] == "text"]
    assert len(texts) == 1 and texts[0]["text"] == "• статус"


def test_aid_sanitization():
    assert blocks.aid("func-bad:id!") == "func-bad_id_"
    assert blocks.aid("x" * 100) == "x" * 64


def test_params_menu_big_select_limits():
    """SOFA: 31 опция в одном select — реестр при этом крошечный."""
    opts = [(f"параметр {i}", f"p{i}") for i in range(31)]
    p = blocks.params_menu("SOFA", opts, "", count_flag=False, action_url=URL)
    check_props(p)
    sel = [b for b in p["mm_blocks"] if b["type"] == "static_select"][0]
    assert len(sel["options"]) == 31
    assert len(p["mm_blocks_actions"]) == 2  # param + to-funcs
