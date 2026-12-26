# prof-medics-chat — Mattermost deploy (Caddy + Let's Encrypt)

Развёртывание Mattermost (team-edition) + Postgres + Caddy + Postfix по регламенту `deploy_req.txt`.
TLS терминируется внутри Caddy через автоматический Let's Encrypt: при первом запросе на
`https://${MM_DOMAIN}` Caddy сам получает и далее обновляет сертификат.

## Структура

```
deploy/
  docker-compose.yml
  Dockerfile           # образ mattermost-caddy (target: mattermost-caddy)
  .env / .env.example
  README.md
  volumes/             # bind mounts на хосте (создаются на бутстрапе; в .gitignore)
caddy/
  Caddyfile            # копируется внутрь mattermost-caddy
.dockerignore          # минимальный, контекст сборки = корень репо (п. 8)
```

## Бутстрап (выполняется один раз перед первым запуском)

1. Скопировать `.env.example` в `.env` и заполнить значения:

   ```
   cp deploy/.env.example deploy/.env
   ${EDITOR:-nano} deploy/.env
   ```

   - `POSTGRES_PASSWORD` — сгенерировать через `openssl rand -base64 24`.
   - `MM_DOMAIN` — полное имя без протокола, например `chat.example.com`. Должно резолвиться в публичный IP сервера (см. ниже про DNS).
   - `ACME_EMAIL` — email для уведомлений Let's Encrypt о просрочке (используется только LE, наружу не публикуется).

2. Создать директории под bind mounts (в `deploy/volumes`) с правами для UID `nobody` (65534).
   Команды выполняются из корня репозитория:

   ```
   sudo mkdir -p deploy/volumes/postgres/data \
                 deploy/volumes/mattermost/{config,data,logs,plugins,client-plugins,bleve-indexes} \
                 deploy/volumes/caddy/{data,config} \
                 deploy/volumes/postfix/dkim
   sudo chown -R 65534:65534 deploy/volumes
   sudo chmod 700 deploy/volumes/postgres/data
   ```

   Postgres работает под `user: nobody`, поэтому каталог его данных должен
   принадлежать UID 65534 (`chown` выше) — иначе `initdb` при первом старте упадёт на правах
   (`mkdir: cannot create directory '/var/lib/postgresql/data/pgdata': Permission denied`).
   Каталог в compose смонтирован как `./volumes/...` (относительно `deploy/`), то есть на хосте
   это `deploy/volumes/...` — создавайте и `chown`-айте именно его, иначе docker создаст путь
   заново под `root` и postgres не сможет в него писать.

3. Подготовить DNS: A-запись `${MM_DOMAIN}` → публичный IP сервера. Проверка с локальной машины:

   ```
   dig +short @1.1.1.1 chat.example.com
   ```

   Перед запуском compose эта запись **уже должна резолвиться** — иначе Let's Encrypt не пройдёт HTTP-01-валидацию.

4. Открыть в фаерволе VM порты `80/tcp`, `443/tcp`, `443/udp` (HTTP/3) на публичном интерфейсе.
   Для cloud-провайдеров — security group / firewall rules, для bare-metal — `ufw`/`nftables`.

5. Собрать кастомный образ Caddy (директива `build` запрещена п. 4.2 — собираем отдельно).
   Команда из корня репозитория (контекст сборки = корень, п. 3.3):

   ```
   docker build \
     --tag hub.xtra.vg/prof-medics-chat/mattermost-caddy:2.8.4 \
     --target mattermost-caddy \
     --file deploy/Dockerfile .
   ```

   Имя образа уже в формате `hub.xtra.vg/{slug}/{image-name}` (п. 4.2). Реестра `hub.xtra.vg`
   пока нет, поэтому образ остаётся в локальном кэше docker и compose берёт его оттуда по этому
   тегу; `docker push` отложен до появления реестра (временное отклонение, см. «Известные отклонения»).

## Запуск

```
docker compose -f deploy/docker-compose.yml up -d
docker compose -f deploy/docker-compose.yml ps
docker compose -f deploy/docker-compose.yml logs -f caddy
```

В логах Caddy при первом старте увидишь строки `obtaining certificate` и затем
`certificate obtained successfully` — значит, LE отработал. После этого
`https://${MM_DOMAIN}` отвечает рабочим сертификатом.

## TLS

Caddy автоматически:
- получает сертификат при первом обращении к домену (HTTP-01 challenge на 80-м порту);
- обновляет сертификат за ~30 дней до истечения;
- хранит сертификат и состояние ACME в `deploy/volumes/caddy/data` — этот каталог **обязательно**
  должен переживать перезапуски, иначе при каждом рестарте будет новый запрос к LE и риск
  упереться в rate limit (5 сертификатов на домен в неделю).

`MM_SERVICESETTINGS_SITEURL` собирается из `MM_DOMAIN` автоматически (`https://${MM_DOMAIN}`),
правки в env для этого не нужны.

## Сетевая модель

- `db` (internal) — postgres + mattermost. Изолирован от интернета.
- `web` (internal) — mattermost + caddy + oa-bot. Внутренняя связь между reverse proxy,
  приложением и ботом (бот ходит в MM API `http://mattermost:8065`, MM дёргает
  колбэки кнопок `http://oa-bot:8000`; у mattermost для этого включён
  `MM_SERVICESETTINGS_ALLOWEDUNTRUSTEDINTERNALCONNECTIONS: "oa-bot"`).
- `mail` (internal) — mattermost + postfix. SMTP для email-уведомлений и инвайтов.
- `egress` — caddy + mattermost + postfix. Caddy: ACME (Let's Encrypt) и OCSP.
  Mattermost: push-уведомления. Postfix: исходящая отправка email.
- Marketplace-плагины, link previews и diagnostics в Mattermost отключены.

## SMTP / Email

Для отправки email-уведомлений и инвайтов используется собственный Postfix (send-only).
Postfix автоматически генерирует DKIM-ключи при первом запуске.

### DNS-записи (обязательно)

В панели Timeweb Cloud → DNS для домена `prof-medics.ru`:

| Тип | Имя | Значение |
|---|---|---|
| A | `mail` | `<IP сервера>` |
| TXT | `@` | `v=spf1 a a:mail.prof-medics.ru ~all` |
| TXT | `mail._domainkey` | `v=DKIM1; k=rsa; p=<ключ из контейнера>` |
| TXT | `_dmarc` | `v=DMARC1; p=quarantine; rua=mailto:admin@prof-medics.ru` |

PTR-запись (Reverse DNS): настраивается в Timeweb Cloud → Cloud Серверы → Сеть.

### Получение DKIM-ключа

```bash
docker compose -f deploy/docker-compose.yml exec postfix \
  cat /etc/opendkim/keys/prof-medics.ru/mail.txt
```

## Бэкап

База:

```
mkdir -p backups
docker compose -f deploy/docker-compose.yml exec -T postgres \
  sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB"' | gzip > backups/db-$(date +%F).sql.gz
```

Переменные берутся из env контейнера postgres (deploy/.env не нужен,
значения не попадают в историю shell).

Файлы Mattermost (вложения, конфиг) и сертификаты Caddy:

```
sudo tar czf backups/mm-files-$(date +%F).tar.gz \
    deploy/volumes/mattermost/data deploy/volumes/mattermost/config deploy/volumes/caddy/data
```

Восстановление БД (на пустую новую установку, до первого старта mattermost):

```
gunzip -c backups/db-YYYY-MM-DD.sql.gz | \
  docker compose -f deploy/docker-compose.yml exec -T postgres \
  sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

Восстановление файлов Mattermost и Caddy (из mm-files-*.tar.gz). Нужно только
при потере/повреждении томов — апгрейд MM и миграции трогают только БД,
файловые тома не меняют. При откате апгрейда достаточно БД + возврата тега.

```
docker compose -f deploy/docker-compose.yml stop mattermost caddy
sudo tar xzf backups/mm-files-YYYY-MM-DD.tar.gz        # из корня репо, пути в архиве уже deploy/volumes/...
sudo chown -R 65534:65534 deploy/volumes/mattermost deploy/volumes/caddy
docker compose -f deploy/docker-compose.yml up -d
```

Порядок полного восстановления с нуля: поднять стек до старта mattermost
(или остановить mattermost) → восстановить файлы → восстановить БД → up.
Восстановить БД старой схемы поверх уже мигрировавшей нельзя — сначала
возвращаем дамп, потом версия образа, которая с этой схемой совместима.

## Обновление

1. Поднять тег `image:` сервиса в `docker-compose.yml` (зафиксированный, п. 4.2).
2. Сделать бэкап (см. выше).
3. Собрать образы `hub.xtra.vg/...` локально (реестра пока нет — отклонение №3),
   из корня репо:
   ```bash
   docker build --tag hub.xtra.vg/prof-medics-chat/oa-bot:0.1.0 --file bots/Dockerfile .
   docker build --tag hub.xtra.vg/prof-medics-chat/mattermost-caddy:2.8.4 \
     --target mattermost-caddy --file deploy/Dockerfile .
   ```
4. `docker compose -f deploy/docker-compose.yml pull postgres mattermost postfix`
   (только внешние образы!) и `docker compose -f deploy/docker-compose.yml up -d`.
   Глобальный `pull` без списка сервисов упадёт на несуществующем hub.xtra.vg.
5. Mattermost сам мигрирует схему БД при старте (п. 6.1).

### Major-апгрейд 10.5 → 12.2 (декабрь 2026)

Причина: 10.5 ESR потерял поддержку 2025-11-15 (security-патчей нет больше года); заодно
с v11.10 доступны Mattermost Blocks — формат интерактивных постов для будущего бота
OA_calc (legacy message attachments продолжают работать и транслируются в Blocks при рендере).

Особенности выбранного пути:

- Прыжок 10.5 ESR → 12.2 минует 11.7 ESR. Mattermost такой переход поддерживает, но не
  тестирует (протестирован только ESR → ESR). Поэтому бэкап БД **обязателен**, откат —
  только восстановлением из бэкапа + возвратом тега.
- `start_period` healthcheck mattermost поднят до 240s: миграции схемы major-версии
  идут при старте, пинговать раньше времени нельзя.
- Образ v12+ дистролесс (нет shell/curl): healthcheck заменён с HTTP-ping через
  curl на `/mattermost/bin/mattermost version` (exit 0). Сигнал «приложение
  слушает 8065» теперь не проверяется изнутри контейнера — при живом контейнере
  и неработающем HTTP смотреть `logs -f mattermost`.
- **До** апгрейда проверить, что Bleve-поиск выключен (System Console → Experimental →
  Bleve, в config.json — `BleveSettings`): в v11 Bleve удалён, включённый до апгрейда
  Bleve + `DisableDatabaseSearch=true` ломает поиск после. По умолчанию тут DB-поиск,
  том `bleve-indexes` смонтирован «на вырост» — после успешного апгрейда можно убрать.
- Playbooks на Team Edition в v11+ не работает — для этого деплоя неактуально:
  prepackaged-плагины отключены (env + пустой tmpfs), плагинов нет.
- GitLab SSO из Team Edition удалён — не используется.
- Лимит Team Edition снижен до 250 пользователей (было 1000) — для нашего масштаба не критично.
- Site URL и SMTP в v11+ меняются только системными админами; у нас они задаются
  env-переменными при старте контейнера — это не рядовой пользователь, поведение то же.

После `up -d` смотреть `docker compose -f deploy/docker-compose.yml logs -f mattermost`:
миграции должны пройти без ошибок, затем healthcheck зелёный и вход через
`https://${MM_DOMAIN}` работает.

## Бот oa-bot (калькулятор OA_calc)

Сервис `oa-bot` (образ `hub.xtra.vg/prof-medics-chat/oa-bot:0.1.0`, собирается
из корня репо: `docker build --tag hub.xtra.vg/prof-medics-chat/oa-bot:0.1.0
--file bots/Dockerfile .`). Код и регистрация бота/slash-команды — см.
`bots/README.md`.

- env из `deploy/.env`: `MM_BOT_TOKEN` (обязателен), `MM_SLASH_TOKEN` (опционален).
- Сети: только `web`; публичных портов нет; в `db` не подключён.
- Режим: только личные сообщения — /start из канала отклоняется, сессии
  создаются только в DM (проверка типа канала через MM API).
- Сессии в RAM: рестарт контейнера сбрасывает незавершённые диалоги пользователей.
- Логи: `docker compose -f deploy/docker-compose.yml logs -f oa-bot`.

## Лимиты ресурсов (под сервер 2c × 3.2 ГГц / 4 ГБ / 50 ГБ)

| сервис     | cpus | mem    |
|------------|------|--------|
| postgres   | 0.75 | 1g     |
| mattermost | 1.0  | 1g     |
| oa-bot     | 0.5  | 256m   |
| caddy      | 0.25 | 128m   |
| postfix    | 0.25 | 128m   |
| **итого**  | 2.75 | ~2.5g  |

Запас по CPU и RAM — для ОС, бэкапов, всплесков. Лимиты в пределах регламента
(≤1 на сервис, ≤3 суммарно — пп. 4.14, 4.15). `mem_limit` = `memswap_limit` у всех сервисов,
чтобы исключить своп.

## Известные отклонения от регламента (согласовываются по п. 1.5)

1. **Caddy публикует порты на `0.0.0.0`** (80/tcp, 443/tcp, 443/udp), а не на `127.0.0.1`
   (п. 4.12). Caddy — интернет-фронт: без публичного 80 не работает HTTP-01 challenge
   Let's Encrypt, без публичного 443 чат недоступен снаружи. Альтернатива на будущее —
   DNS-01 challenge с API-токеном DNS-провайдера, тогда 80 можно убрать (443 всё равно нужен).

2. **У Caddy `cap_drop` без `ALL`**: оставлен `NET_BIND_SERVICE`, чтобы процесс под
   `user: nobody` мог открыть порты 80/443; остальные capabilities отброшены явным списком
   (отступление от духа п. 4.16, но безопаснее, чем полный набор). Если в конкретном ядре
   связка `nobody` + `no-new-privileges` всё же ломается на привязке портов — фолбэк
   `sudo sysctl -w net.ipv4.ip_unprivileged_port_start=80` (с записью в `/etc/sysctl.d/99-caddy.conf`).

3. **Образ Caddy собирается и хранится локально**, `docker push` отложен — реестра `hub.xtra.vg`
   пока нет. Формат имени образа соблюдён (`hub.xtra.vg/prof-medics-chat/mattermost-caddy`, п. 4.2).
   Временное отклонение до появления реестра.

4. **Bind mounts расположены в `deploy/volumes`**, а не в `.deploy/volumes`, как требует п. 4.8;
   из-за этого в каталоге `deploy/` присутствует не только `Dockerfile`/`docker-compose.yml`/`.env`/`README.md`
   (отступление от п. 2.3). Расположение томов внутри `deploy/` — требование куратора.
   Каталог `deploy/volumes` добавлен в `.gitignore` (рантайм-данные в репозиторий не попадают)
   и в `.dockerignore` (не входит в контекст сборки).

5. **Postfix: root + `cap_add` + без `read_only`** (пп. 4.6, 4.7, 4.19). Это свойство
   архитектуры Postfix (демон `master` стартует под root, слушает привилегированные порты,
   раздаёт работу процессам под разными uid) и образа `boky/postfix` (генерирует конфиг и
   DKIM-ключи на старте в `/etc/postfix`, `/etc/opendkim`, `/var/lib/postfix`, `/var/run`;
   монтировать всё это через tmpfs хрупко и зависит от версии образа).
   **Почему риск приемлем:** контейнер postfix **не публикует порты на хост** (нет `ports:`) —
   из интернета напрямую недоступен; **не подключён к сети `db`** — доступа к Postgres и
   перепискам у него нет; достижим только латерально из уже скомпрометированного Mattermost
   по internal-сети `mail`. Компенсирующие меры: `cap_drop: ALL` + минимальный `cap_add`,
   `no-new-privileges`, запиненный (`boky/postfix:v5.1.0`) и регулярно обновляемый образ, лимиты ресурсов.
   Альтернатива на будущее — внешний SMTP-relay вместо self-hosted Postfix, что убрало бы это отклонение.

**Приведены к норме:** Postgres, Mattermost и Caddy запускаются под `user: nobody`,
`read_only: true`, `security_opt: no-new-privileges`, `cap_drop: ALL` (у Caddy — с явным
списком, см. п. 2). Bind mounts вынесены в `deploy/volumes` (см. отклонение п. 4 выше),
внешние образы запинены (п. 4.2), сети сегментированы: `db`/`web`/`mail` — `internal`,
интернет (`egress`) только у Caddy, Mattermost и Postfix.

### Следствия `read_only` у Mattermost

- Прекомпилированные плагины отключены: `MM_PLUGINSETTINGS_AUTOMATICPREPACKAGEDPLUGINS=false`
  **плюс** каталог `/mattermost/prepackaged_plugins` перекрыт пустым `tmpfs`. Одного флага мало:
  Mattermost распаковывает ~20 встроенных плагинов (boards, calls, jira…) в `/tmp` ещё до проверки
  флага и упирается в размер tmpfs (`no space left on device`), а раздувать `/tmp` нельзя
  (п. 4.18 ограничивает tmpfs 512 МБ). Пустой `tmpfs` поверх каталога убирает сами бандлы —
  распаковывать нечего. Плагины этому деплою не нужны (marketplace и загрузка тоже выключены).
- В логе при старте возможна строка `Failed to update root.html ... read-only file system` — это
  попытка переписать статику под subpath на read-only ФС. При корневом `SITEURL`
  (`https://${MM_DOMAIN}`, наш случай) ошибка безвредна.