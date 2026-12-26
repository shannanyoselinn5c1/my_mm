# bots — боты для prof-medics-chat (Mattermost)

## oa_calc (порт TG-бота EgorVjalkov/OA_calc)

Провенианс: скопировано из рабочего каталога исходника после коммита `fe43c2d`
(«перешел на новые стандарты деплоя», 2026-12-25). Синки из исходника — простым
копированием поверх `oac/`; имя пакета `oac` менять нельзя — все внутренние
импорты `from oac...`.

Скоуп порта (решение 2026-12-25): первой портируется только ветка калькулятора —
`oac/dialogs/patient_dialog/` (+ `start_commands`, `states`, `variants_with_id`).
`criteria_dialogs`, `KES_dialog`, `misc_dialogs` остаются лежать как референс,
aiogram-импорты в них не чинить, пока не возьмёмся. `oac/patients/` (служба
сбора статистики) не переносилась — данные пациентов в этот репозиторий
не попадают.

Структура:

- `oac/program_logic/` — расчётное ядро (SOFA, APACHE II, AaDO2, ОЦК/кровопотеря,
  дозировки, СМА) + `data/*.json`. Не зависит от aiogram.
- `oac/dialogs/` — aiogram-диалоги исходника (референс для порта).
- `scripts/` — dev-скрипты сборки базы критериев (нужны pdfplumber и пр.,
  ставить по мере надобности).
- `test_*.py` — smoke-тесты логики.

## Запуск тестов

```bash
cd bots && python test_keyboard.py   # и test_new_patient.py, test_drug_empty.py
```

Зависимости ядра: fastnumbers, prettytable (см. pyproject.toml).
