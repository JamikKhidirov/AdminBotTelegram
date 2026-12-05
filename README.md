<div align="center">

<img src="docs/assets/banner.svg" alt="Telegram Deleted Saver" width="100%"/>

<br/>

<img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python"/>
<img src="https://img.shields.io/badge/aiogram-3.22-2CA5E0?style=for-the-badge&logo=telegram&logoColor=white" alt="aiogram"/>
<img src="https://img.shields.io/badge/Telethon-1.46-0088cc?style=for-the-badge&logo=telegram&logoColor=white" alt="Telethon"/>
<img src="https://img.shields.io/badge/SQLite-WAL-003B57?style=for-the-badge&logo=sqlite&logoColor=white" alt="SQLite"/>
<img src="https://img.shields.io/badge/Docker-ready-2496ED?style=for-the-badge&logo=docker&logoColor=white" alt="Docker"/>

<br/><br/>

**Личный «чёрный ящик» для Telegram:** привяжите свой аккаунт — бот пришлёт копию сообщения,<br/>
когда его удалят. Текст, фото, видео, голосовые, кружки, стикеры и файлы.

<sub>Один бот · много пользователей · у каждого — только свои аккаунты и свои уведомления</sub>

</div>

<img src="docs/assets/divider.svg" alt="" width="100%"/>

> [!WARNING]
> **Токен бота, засветившийся в переписке, считается скомпрометированным.**
> Откройте [@BotFather](https://t.me/BotFather) → `/mybots` → ваш бот → **API Token** → **Revoke current token**,
> получите новый и впишите в `.env`.
>
> Сессии Telegram-аккаунтов хранятся в базе **в зашифрованном виде** (Fernet), но доступ к серверу
> и файлу `data/secret.key` всё равно равен доступу к аккаунтам. Берегите их.

---

## 📑 Содержание

- [Что это и для кого](#-что-это-и-для-кого)
- [Возможности](#-возможности)
- [Как это работает](#-как-это-работает)
- [Архитектура](#-архитектура)
- [Быстрый старт](#-быстрый-старт)
- [Настройки `.env`](#-настройки-env)
- [Команды бота](#-команды-бота)
- [Админ-панель](#-админ-панель)
- [Docker](#-docker)
- [Фоновый сервис](#-фоновый-сервис)
- [Безопасность и приватность](#-безопасность-и-приватность)
- [Ограничения](#-ограничения)
- [Решение проблем](#-решение-проблем)
- [Структура проекта](#-структура-проекта)
- [Лицензия и ответственность](#-лицензия-и-ответственность)

---

## 🎯 Что это и для кого

**Telegram Deleted Saver** — self-hosted бот для **своего** Telegram-аккаунта. Вы привязываете аккаунт
через официальный MTProto API (Telethon), бот кэширует входящие сообщения и медиа, а когда сообщение
удаляют — присылает вам его копию в личный чат с ботом.

Проект рассчитан на **много пользователей одновременно**:

| Роль | Что видит и может |
|---|---|
| **Пользователь** | Привязывает **свои** аккаунты (до `MAX_ACCOUNTS_PER_USER`), получает уведомления только о них, меняет личные настройки |
| **Администратор** (`ADMIN_IDS`) | Агрегированную статистику, список пользователей, блокировку/разблокировку. **Не видит** чужие сообщения, чаты и контакты |

Каждый аккаунт изолирован: своя зашифрованная сессия, свой кэш (`account_id`), свой получатель уведомлений.
Это инструмент **личного архива**, а не слежки: бот не может подключиться к чужому аккаунту без входа в него.

---

## ✨ Возможности

<table>
<tr>
<td width="50%" valign="top">

**Для пользователя**

- 🔐 Вход из бота: номер → код → пароль 2FA
- 👥 Несколько аккаунтов на одного человека
- 🗑 Уведомления об удалённых сообщениях
- 🖼 Медиа сохраняется **в момент получения**
- ⏳ «Исчезающие» сообщения с таймером
- 👤 Автор: имя, `@username`, ID
- 🔗 Ссылка на сообщение в публичных чатах
- ⚙️ Личные настройки и очистка кэша

</td>
<td width="50%" valign="top">

**Для оператора**

- 🛡 Админка только для `ADMIN_IDS`
- 📊 Сводная статистика по ботам
- 👥 Список пользователей и их аккаунтов
- ⛔ Блокировка нарушителей в один клик
- 🔒 Сессии шифруются (Fernet)
- 🧹 Автоочистка кэша (7 дней по умолчанию)
- 🐳 Docker + systemd / launchd / Windows-служба
- 📦 Офлайн-установка из `wheels/`

</td>
</tr>
</table>

---

## 🔄 Как это работает

```mermaid
flowchart LR
    subgraph TG["Telegram Cloud"]
        A["Ваш аккаунт<br/>MTProto"]
        B["Чат с ботом<br/>Bot API"]
    end

    subgraph APP["Процесс бота"]
        direction TB
        M["AccountManager<br/>сессии всех аккаунтов"]
        C["AccountClient<br/>кэш · медиа · события"]
        N["Notifier<br/>отправка владельцу"]
        D[("SQLite<br/>messages / chats<br/>accounts / users")]
        R["aiogram<br/>команды и меню"]
    end

    A -- "NewMessage / MessageDeleted" --> C
    C -- "сохранить" --> D
    C -- "payload" --> N
    N -- "только владельцу" --> B
    B <--> R
    R -- "привязка / отвязка" --> M
    M -- "создаёт клиентов" --> C
```

1. **Новое сообщение.** Telethon присылает `NewMessage`. Бот сохраняет метаданные в SQLite,
   а медиа сразу скачивает в `data/media/<account_id>/<chat_id>/`. Это ключевой момент: после удаления
   файл с серверов Telegram уже не получить.
2. **Удаление.** Приходит `MessageDeleted` со списком `message_id`. В каналах и супергруппах есть `chat_id`,
   в личных чатах и обычных группах его нет — бот находит чат по кэшу (ID сообщений уникальны в рамках аккаунта).
3. **Уведомление.** `Notifier` собирает HTML-карточку и отправляет **владельцу аккаунта**, затем — медиафайл.
4. **TTL.** Для сообщений с таймером уведомление уходит сразу при получении и помечается, чтобы не дублироваться
   при последующем удалении.

---

## 🧱 Архитектура

Слоистая структура, зависимости направлены **внутрь** — от интерфейса к домену:

```mermaid
flowchart TB
    subgraph Presentation["bot — интерфейс"]
        B1["handlers<br/>common · account · settings · admin"]
        B2["keyboards · views · middleware"]
    end

    subgraph Integrations["telegram + notifications"]
        T1["AccountManager"]
        T2["AccountClient"]
        T3["Notifier"]
        T4["formatters · extractors"]
    end

    subgraph Data["storage"]
        S1["database.py<br/>SQLite · схема v2"]
    end

    subgraph Domain["domain"]
        D1["Account · UserRecord<br/>CachedMessage · MessagePayload"]
    end

    subgraph Core["core + config"]
        K1["settings"]
        K2["logging"]
        K3["security<br/>Fernet"]
    end

    Presentation --> Integrations
    Presentation --> Data
    Integrations --> Data
    Integrations --> Domain
    Data --> Domain
    Core --> Data
    Core --> Integrations
```

| Слой | Пакет | Ответственность |
|---|---|---|
| Конфигурация | `app/config.py` | `.env` → неизменяемый `Settings` |
| Ядро | `app/core/` | Логирование, шифрование сессий |
| Домен | `app/domain/` | DTO и сущности без зависимостей от Telegram/SQLite |
| Хранение | `app/storage/` | Единственное соединение SQLite, все запросы |
| Интеграции | `app/telegram/`, `app/notifications/` | Telethon-клиенты, события, отправка уведомлений |
| Интерфейс | `app/bot/` | aiogram: роутеры, FSM, клавиатуры, админка |
| Сборка | `app/main.py` | Composition root: создаёт компоненты и задачи |

Подробное описание потоков, схемы БД и компромиссов — в [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

### Фоновые задачи

| Задача | Что делает |
|---|---|
| `aiogram-polling` | Общается с пользователями: меню, вход, настройки, админка |
| `accounts-supervisor` | Раз в 60 с проверяет все аккаунты, переподключает, поднимает после сбоев |
| `cache-cleaner` | Раз в 6 часов удаляет записи и файлы старше `CACHE_DAYS` |

---

## 🚀 Быстрый старт

Нужен **Python 3.11+** (проверено на 3.12). Все библиотеки ставятся **внутрь проекта** — в `.venv`.

### 1. Зависимости

**Автоматически (рекомендуется):**

```powershell
# Windows
powershell -ExecutionPolicy Bypass -File scripts\bootstrap.ps1
```

```bash
# macOS / Linux
bash scripts/bootstrap.sh
```

**Вручную:**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

> 💡 Если есть папка `wheels/`, bootstrap поставит зависимости офлайн.
> Скачать колёса заранее: `scripts\download_wheels.ps1` (Windows) или `scripts/download_wheels.sh`.

### 2. Получите `API_ID` и `API_HASH`

1. Откройте <https://my.telegram.org> и войдите по номеру телефона.
2. **API development tools** → создайте приложение (название и платформа любые).
3. Скопируйте `App api_id` и `App api_hash`.

### 3. Заполните `.env`

```env
BOT_TOKEN=новый_токен_от_BotFather
API_ID=12345678
API_HASH=0123456789abcdef0123456789abcdef

# Ваш Telegram ID — чтобы получить /admin (несколько — через запятую)
ADMIN_IDS=123456789
```

Свой ID можно узнать у [@userinfobot](https://t.me/userinfobot) или командой `/whoami` в боте
(но `/admin` появится только после перезапуска с заполненным `ADMIN_IDS`).

### 4. Запуск

| Способ | Команда |
|---|---|
| Windows, с окном | `run.bat` |
| Windows, без окна | `run_hidden.vbs` |
| macOS / Linux | `bash run.sh` |
| Вручную, любой ОС | `python run.py` |

`run.py` сам подхватывает `.venv` проекта, поэтому `python run.py` работает даже без активации окружения.

### 5. Привязка аккаунта

1. Откройте своего бота в Telegram, отправьте `/start`.
2. Нажмите **«🔐 Привязать аккаунт»**.
3. Введите номер в формате `+79991234567`.
4. Введите код, который придёт **в приложение Telegram** (не в SMS).
5. Если включена двухфакторка — введите пароль 2FA.

Готово: бот начнёт присылать удалённые и исчезающие сообщения. Чат можно закрыть — работа идёт в фоне.
Второй и последующие аккаунты добавляются так же, через `/login` или кнопку «Добавить аккаунт».

---

## ⚙️ Настройки `.env`

| Переменная | По умолчанию | Описание |
|---|---|---|
| `BOT_TOKEN` | — | Токен бота от [@BotFather](https://t.me/BotFather). **Обязательно** |
| `API_ID` | — | `api_id` с my.telegram.org. Нужен для входа в аккаунты |
| `API_HASH` | — | `api_hash` с my.telegram.org. Нужен для входа в аккаунты |
| `ADMIN_IDS` | — | Telegram ID администраторов через запятую. Пусто — админки нет |
| `MAX_ACCOUNTS_PER_USER` | `5` | Сколько аккаунтов может привязать один пользователь |
| `SESSION_SECRET` | — | Ключ Fernet для шифрования сессий. Пусто — создаётся `data/secret.key` |
| `CACHE_DAYS` | `7` | Сколько дней хранить кэш сообщений и медиа |
| `MAX_MEDIA_MB` | `20` | Максимальный размер скачиваемого медиа, МБ |
| `DOWNLOAD_MEDIA` | `true` | Скачивать медиа сразу при получении |
| `NOTIFY_TTL` | `true` | Уведомлять об исчезающих сообщениях |
| `LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARNING` |

> `OWNER_ID` поддерживается как устаревший синоним `ADMIN_IDS`.

Пользовательские переключатели (**скачивать медиа**, **исчезающие**, **свои удаления**) хранятся отдельно
для каждого пользователя и меняются в `/settings` — они не затрагивают других.

Сгенерировать `SESSION_SECRET`:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

> [!IMPORTANT]
> Если задан `SESSION_SECRET`, он должен быть **постоянным**. Потеря ключа = невозможность расшифровать
> сессии = повторная привязка всех аккаунтов.

---

## 🤖 Команды бота

| Команда | Действие |
|---|---|
| `/start` | Главное меню и краткий статус |
| `/accounts` | Список привязанных аккаунтов и карточки |
| `/status` | То же, что `/accounts` |
| `/login` | Привязать ещё один аккаунт |
| `/logout` | Выбрать аккаунт для отвязки |
| `/settings` | Переключатели и очистка кэша |
| `/help` | Справка и ограничения |
| `/whoami` | Показать свой Telegram ID |
| `/cancel` | Отменить ввод кода/пароля |
| `/admin` | Админ-панель (только `ADMIN_IDS`) |

---

## 🛡 Админ-панель

Доступна **только** пользователям из `ADMIN_IDS`. Остальным бот отвечает отказом.

| Команда | Действие |
|---|---|
| `/admin` | Дашборд: пользователи, аккаунты, кэш, удаления |
| `/admin users` | Список пользователей с пагинацией |
| `/admin block <id>` | Заблокировать пользователя |
| `/admin unblock <id>` | Разблокировать пользователя |

Что происходит при блокировке:

- все аккаунты пользователя останавливаются и исключаются из супервизора;
- пользователь получает отказ на любые действия;
- данные **не удаляются** — разблокировка возвращает аккаунты в работу.

**Граница приватности.** Админка показывает только агрегаты и метаданные аккаунтов
(имя, `@username`, Telegram ID, статус). Она **не** показывает тексты сообщений, списки чатов,
контакты и медиа. Это осознанное ограничение: оператор управляет сервисом, но не читает чужую переписку.

---

## 🐳 Docker

```bash
docker compose up -d --build
docker compose logs -f
```

Остановить:

```bash
docker compose down
```

- `restart: unless-stopped` — контейнер сам поднимается после перезагрузки хоста.
- База, сессии и медиа лежат в томе `bot-data` и переживают пересоздание контейнера.
- Хотите видеть файлы на хосте — раскомментируйте в `docker-compose.yml`:

  ```yaml
  volumes:
    - ./data:/app/data
  ```

- Полный сброс (удалит сессии и кэш): `docker compose down -v`.
- `.env` передаётся через `env_file`, `Dockerfile` менять не нужно.

Проверить конфигурацию без запуска:

```bash
docker compose config
```

---

## 🖥 Фоновый сервис

### Windows

**Вариант A — служба через NSSM (рекомендуется).**
Скачайте [NSSM](https://nssm.cc/download), положите `nssm.exe` в `PATH`, затем в PowerShell **от администратора**:

```powershell
cd C:\Users\user\Desktop\AdminBotTelegram
.\service\windows\install-service.ps1
```

Служба `TelegramDeletedSaver` стартует вместе с Windows и перезапускается при падении.
Удаление: `.\service\windows\uninstall-service.ps1`.

**Вариант B — Планировщик задач (без сторонних программ).**
Запускается при входе пользователя, в фоне, без окна:

```powershell
.\service\windows\install-task.ps1
```

Логи: `data\bot.log`, `data\service-out.log`, `data\service-err.log`.

### Linux (systemd)

```bash
sudo bash service/linux/install.sh
systemctl status telegram-deleted-saver
journalctl -u telegram-deleted-saver -f
```

Удаление: `sudo bash service/linux/uninstall.sh`.

### macOS (launchd)

```bash
bash service/macos/install.sh
launchctl list | grep com.deleted-saver.bot
tail -f data/bot.log
```

Удаление: `bash service/macos/uninstall.sh`.

---

## 🔐 Безопасность и приватность

В `data/` лежат чувствительные данные:

| Файл | Что это |
|---|---|
| `app.db` | Пользователи, аккаунты, **зашифрованные** сессии, кэш сообщений |
| `secret.key` | Ключ Fernet, если не задан `SESSION_SECRET` |
| `media/` | Скачанные фото, видео, голосовые, документы |
| `bot.log` | Технические логи (без кодов и паролей) |

Рекомендации:

- не коммитьте `.env`, `data/`, `*.session` — они уже в `.gitignore`;
- на сервере запускайте бота отдельным пользователем и поставьте `chmod 700 data`;
- задайте `ADMIN_IDS`, иначе админ-команды никому не доступны;
- если токен или сессия утекли — отзовите токен у [@BotFather](https://t.me/BotFather) и завершите
  сеанс в Telegram → Настройки → Устройства;
- делайте резервную копию `data/` вместе с ключом шифрования — иначе сессии не восстановить.

**Что бот НЕ делает:**

- не подключается к чужим аккаунтам без логина;
- не пересылает сообщения третьим лицам;
- не показывает администратору содержимое чужих чатов;
- не хранит пароли и коды подтверждения;
- не читает секретные чаты (недоступны через API).

---

## ⚠️ Ограничения

- **Секретные чаты** Telegram недоступны через API — их бот не видит.
- **Кто именно удалил сообщение**, Telegram не сообщает (кроме админ-лога каналов). Бот показывает
  автора удалённого сообщения и чат.
- **Файлы больше ~50 МБ** не отправить через Bot API. Они сохраняются на диск, но в чат не придут
  (бот предупредит).
- **Сообщения, отправленные пока бот выключен**, не кэшируются. Удаления за это время тоже неизвестны.
- Telegram **не гарантирует** доставку события удаления в 100% случаев — это особенность API.
- **Исчезающие сообщения** уведомляются в момент получения, а таймер в Telegram стартует при открытии.
  Это компромисс: главное — успеть сохранить контент.
- Если выйти из аккаунта в «Активных сеансах» Telegram, сессия умрёт — нужно привязать заново.
- Использование userbot-аккаунтов — серая зона с точки зрения Telegram ToS. Используйте только
  на **своём** аккаунте и на свой риск.
- Компьютер или сервер должен быть включён и иметь интернет.

---

## 🧰 Решение проблем

| Симптом | Что делать |
|---|---|
| `API_ID_INVALID` | Проверьте `API_ID`/`API_HASH`, при необходимости создайте приложение на my.telegram.org заново |
| «В `.env` не заданы API_ID и API_HASH» | Заполните оба поля и перезапустите бота |
| `FloodWaitError` | Telegram ограничил попытки — подождите указанное время |
| Не приходит код | Код приходит в приложение Telegram; проверьте номер с `+` и кодом страны |
| «Неверный пароль» 2FA | Нужен пароль двухфакторной аутентификации, а не код из SMS |
| `The authorization key is unregistered` | Сессия отозвана: `/logout`, затем `/login` |
| «Не удалось расшифровать сессию» | Изменился `SESSION_SECRET` или потерян `data/secret.key` — привяжите аккаунты заново |
| Бот не видит удаления | Проверьте `/accounts`, что аккаунт активен; перезапустите бота; секретные чаты не поддерживаются |
| Нет `/admin` | Добавьте свой ID в `ADMIN_IDS` и перезапустите бота; ID покажет `/whoami` |
| `database is locked` | Запущено два экземпляра — оставьте один |
| `TelegramConflictError: terminated by other getUpdates request` | Бот уже запущен в другом месте (второй ПК/контейнер) — остановите его |
| `pip` очень медленно качает пакеты | Используйте зеркало: `pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple` |
| Docker: не сохраняются данные | Проверьте том `bot-data` или bind-mount `./data:/app/data` |
| Долго скачиваются медиа | Уменьшите `MAX_MEDIA_MB` или отключите медиа в `/settings` |

Логи: `data/bot.log` (ротация 5 МБ × 3), для сервисов — ещё `service-*.log` / `journalctl`.

---

## 🗂 Структура проекта

```text
AdminBotTelegram/
├── run.py                      # точка входа + автоподхват .venv
├── run.bat / run.sh            # запуск вручную
├── run_hidden.vbs              # запуск без окна (Windows)
├── requirements.txt
├── .env / .env.example
├── Dockerfile
├── docker-compose.yml
├── app/
│   ├── main.py                 # composition root и фоновые задачи
│   ├── config.py               # настройки из .env
│   ├── core/                   # логирование, шифрование сессий
│   ├── domain/                 # Account, UserRecord, CachedMessage, MessagePayload
│   ├── storage/
│   │   └── database.py         # SQLite: схема v2, все запросы
│   ├── telegram/
│   │   ├── manager.py          # AccountManager: сессии, вход, супервизор
│   │   ├── client.py           # AccountClient: кэш, медиа, удаления
│   │   └── extractors.py       # имена, типы чатов, медиатипы, TTL
│   ├── notifications/
│   │   ├── notifier.py         # отправка владельцу
│   │   └── formatters.py       # HTML-карточка уведомления
│   ├── bot/
│   │   ├── router.py           # сборка роутеров + middleware
│   │   ├── handlers/           # common, account, settings, admin
│   │   ├── keyboards.py        # inline-клавиатуры
│   │   ├── views.py            # тексты экранов
│   │   ├── middleware.py       # регистрация, блокировка, is_admin
│   │   ├── access.py / filters.py
│   │   ├── states.py           # FSM входа
│   │   └── render.py
│   └── utils/                  # вспомогательные функции
├── scripts/                    # bootstrap + офлайн-колёса
├── service/                    # windows / linux / macos
├── docs/
│   ├── ARCHITECTURE.md
│   └── assets/                 # анимированные SVG
└── data/                       # создаётся автоматически (gitignored)
```

---

## 📜 Лицензия и ответственность

Проект предоставляется «как есть» для личного использования. Автор не несёт ответственности
за блокировки аккаунта, потерю данных или нарушение правил Telegram.

Проект **не предназначен** для слежки за другими людьми, массового сбора данных или доступа
к чужим аккаунтам. Используйте только на своих аккаунтах и с согласия участников ваших чатов.

<div align="center">
<br/>
<img src="docs/assets/divider.svg" alt="" width="100%"/>
<sub>Сделано с ❤️ для личного цифрового архива</sub>
</div>
