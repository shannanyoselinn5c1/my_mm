# bots — боты для prof-medics-chat (Mattermost)

## mm_bot — бот-калькулятор для Mattermost (порт patient_dialog)

HTTP-only сервис на aiohttp: приём action-колбэков кнопок Mattermost Blocks,
сабмитов модалок и slash-команды; посты/патчи через MM API v4. Логика —
вендоренное ядро `oac`. Сессии в RAM (user_id → Patient + post_id), как
MemoryStorage в TG-версии. План порта: `../.hermes/plans/` (декабрь 2026).

Структура:

- `mm_bot/blocks.py` — рендер окон → mm_blocks JSON (чистые функции);
- `mm_bot/router.py` — стейт-машина (перенос selected.py/getters.py);
- `mm_bot/dialogs.py` — модалки + валидация ввода (on_entered_parameter_value);
- `mm_bot/mm_api.py` — тонкий клиент MM API v4;
- `mm_bot/session.py` — SessionStore в RAM;
- `mm_bot/server.py`, `mm_bot/__main__.py` — aiohttp-сервер, вход `python -m mm_bot`.

Карта окон: пост = окно aiogram-dialog, кнопка/select = callback (context.a +
selected_option), ответ `update` = edit_message_text, модалка = TextInput,
пагинация не нужна (select на 31 опцию SOFA).

## Тесты

```bash
cd bots && .venv/bin/python -m pytest tests -q   # blocks + валидация + флоу роутера
```

## Локальный запуск (без docker)

```bash
cd bots
MM_BOT_TOKEN=xxx MM_URL=http://localhost:8065 PORT=8000 \
  MM_BOT_BASE_URL=http://localhost:8000 .venv/bin/python -m mm_bot
```

## Сборка образа и деплой

Сборка (контекст = корень репо, по регламенту; запускает пользователь):

```bash
docker build \
  --tag hub.xtra.vg/prof-medics-chat/oa-bot:0.1.0 \
  --file bots/Dockerfile .
```

Сервис `oa-bot` в `deploy/docker-compose.yml`: сети `web` (internal), без
публичных портов, `db` не подключён. env: `MM_BOT_TOKEN` (deploy/.env),
`MM_SLASH_TOKEN` (опционально). У mattermost включён
`MM_SERVICESETTINGS_ALLOWEDUNTRUSTEDINTERNALCONNECTIONS: "oa-bot"` — иначе MM
отвергает колбэки на внутренний URL (400 "address forbidden").

Регистрация (System Console, руками):

1. Integrations → Bot Accounts: создать бота (username `oa_calc`), включить
   post:all/messages, скопировать personal access token → `MM_BOT_TOKEN`.
2. Slash-команда (создаётся в пользовательском меню ☰ → Integrations →
   Slash Commands → Add): trigger word `start`, request URL
   `http://oa-bot:8000/slash`, метод POST; токен команды → `MM_SLASH_TOKEN`.
   Бот отвечает только в личке: /start из канала получит ephemeral-отказ,
   сессии создаются только из DM.
3. `docker compose -f deploy/docker-compose.yml up -d`, писать боту в DM /start.

## oa_calc (ядро, провенианс)

Провенианс: скопировано из рабочего каталога исходника после коммита `fe43c2d`
(«перешел на новые стандарты деплоя», 2026-12-25). Синки из исходника — простым
копированием поверх `oac/`; имя пакета `oac` менять нельзя — все внутренние
импорты `from oac...`.

Скоуп порта (решение 2026-12-25): портирована только ветка калькулятора —
`oac/dialogs/patient_dialog/`. `criteria_dialogs`, `KES_dialog`, `misc_dialogs`
остаются лежать как референс, aiogram-импорты в них не чинить, пока не
возьмёмся. `oac/patients/` (служба сбора статистики) не переносилась — данные
пациентов в этот репозиторий не попадают.

- `oac/program_logic/` — расчётное ядро (SOFA, APACHE II, AaDO2, ОЦК/кровопотеря,
  дозировки, СМА) + `data/*.json`. Не зависит от aiogram.
- `oac/dialogs/` — aiogram-диалоги исходника (референс для порта).
- `scripts/` — dev-скрипты сборки базы критериев (нужны pdfplumber и пр.).
- `test_*.py` — smoke-тесты логики: `cd bots && python test_keyboard.py`.

Зависимости: fastnumbers, prettytable, pydantic, aiohttp (см. pyproject.toml).

## Известный нюанс

`CriteriaService` по умолчанию ищет данные по относительному пути
`oac/program_logic/data` (от CWD). MM-бот передаёт путь явно;
запуск из корня `bots/` тоже работает.
