# MRP Vision Receiving

**Pet-project для автоматизации приёмки сырья по фотографии: Telegram → n8n → Odoo 19 → OpenRouter.**

Пользователь отправляет фотографию в Telegram-бота. Система передаёт изображение в Odoo, вызывает vision-модель через OpenRouter, сохраняет результат в журнале **AI Vision Receiving** и возвращает в Telegram номер записи, описание, количество и ссылку на карточку Odoo. После проверки человеком Odoo создаёт входящий `stock.picking` с одной складской строкой.

Проект демонстрирует не только вызов AI, но и сквозной бизнес-процесс: валидацию входных данных, REST API, нумерацию, хранение доказательств, обработку ошибок, подтверждение результата человеком и создание складского документа.

> **Статус:** рабочий proof of concept. Анализ, журнал, Telegram-ответ, подтверждение/отклонение и создание входящего `stock.picking` реализованы. Поставка создаётся в черновике: фактическую приёмку и изменение остатков пользователь выполняет отдельно в Inventory.

## Демонстрация

### Telegram

![Результат анализа в Telegram](docs/images/telegram-result.png)

### Карточка анализа после подтверждения

![Подтверждённая карточка AI Vision Receiving](docs/images/odoo-receipt-form.png)

На примере анализа `VR/00009` выделены:

1. **Confirmed** — результат проверен и подтверждён человеком;
2. **Stock Receipt** — продукт, скорректированное количество и единица измерения для складской строки;
3. **Operation Type / Stock Picking** — входящий тип операции и ссылка на созданную поставку `WH/IN/00001`.

### Созданная входящая поставка

![Входящая поставка, созданная после подтверждения анализа](docs/images/odoo-stock-picking.png)

На карточке поставки видно:

1. **Draft** — документ создан в черновике, остатки ещё не изменены;
2. **Source Document = VR/00009** — поставка связана с исходным AI-анализом;
3. **Operations** — продукт `Бревно` и Demand `3.00`, переданные в `stock.move`.

### Журнал анализов

![Журнал AI Vision Receiving](docs/images/odoo-receipt-journal.png)

## Что реализовано

- приём обычной фотографии через Telegram Trigger;
- загрузка изображения в большом размере;
- отбор только сообщений с фотографией и ответ на неподдерживаемые типы сообщений;
- преобразование binary data в Base64 через JavaScript Code node;
- вызов `POST /ai_receiving/analyze` с авторизацией `X-API-Key`;
- проверка MIME-типа, Base64 и размера изображения до 10 МБ;
- поддержка JPEG, PNG и WebP;
- вызов vision-модели OpenRouter с настройками из Odoo;
- структурированный JSON-результат: тип объекта, количество, единица измерения, уверенность, описание и предупреждения;
- русские описание и единицы измерения, включая преобразование `pcs` в `шт.`;
- автоматическая нумерация `VR/00001`, `VR/00002` и далее;
- журнал `mrp.vision.receipt` с фотографией, исходным ответом модели и статусом;
- ссылка `record_url` на form view записи;
- динамический базовый адрес ссылки через `web.base.url`;
- выбор продукта и входящего типа операции по умолчанию в настройках;
- редактируемые продукт и количество приёмки до подтверждения;
- создание `stock.picking` и одного `stock.move` после Confirm;
- сохранение связи анализа с поставкой и возврат `picking_record_url` через API;
- запрет создания поставки без продукта, положительного количества, входящего типа операции и складских локаций;
- подтверждение или отклонение анализа в Odoo;
- API `POST /ai_receiving/confirm` для внешнего подтверждения;
- отдельные Telegram-ответы для успешного и неуспешного анализа;
- Docker Compose для n8n и PostgreSQL.

## Архитектура

```mermaid
flowchart LR
    U[Пользователь] -->|Фотография| T[Telegram Bot]
    T -->|Webhook| N[n8n workflow]
    N -->|POST /ai_receiving/analyze<br/>X-API-Key + Base64| O[Odoo 19<br/>mrp_vision]
    O -->|Изображение + prompt| R[OpenRouter<br/>Vision LLM]
    R -->|Структурированный JSON| O
    O -->|mrp.vision.receipt| D[(База Odoo)]
    O -->|reference, result, record_url| N
    N -->|Русский ответ и ссылка| T
    U -->|Проверка и Confirm| O
    O -->|stock.picking + stock.move<br/>черновик входящей поставки| D
```

OpenRouter API Key хранится только в Odoo. В n8n находятся Telegram Bot Token и общий ключ для `X-API-Key`.

## Как работает workflow

![Workflow n8n](docs/images/n8n-workflow.png)

1. **Telegram Trigger** получает сообщение и загружает фотографию.
2. **If** проверяет наличие `message.photo`.
3. **Code in JavaScript** читает binary data и формирует Base64, имя файла и MIME-тип.
4. **Get photo** отправляет пользователю подтверждение получения изображения.
5. **Odoo vision** вызывает REST API Odoo.
6. **Analysis success** возвращает результат и ссылку на запись.
7. **Analysis error** сообщает об ошибке API.
8. **Invalid message** обрабатывает текст, документы, видео и другие неподдерживаемые сообщения.

После успешного анализа Odoo создаёт запись со статусом **Waiting for Confirmation**. В неё копируются продукт и тип операции из настроек, а **Receiving Quantity** заполняется количеством из ответа AI.

Пользователь проверяет фотографию и результат, при необходимости меняет продукт, количество или тип операции и нажимает **Confirm**. Odoo создаёт входящий `stock.picking` с одним `stock.move`, связывает его с анализом и переводит анализ в **Confirmed**. **Reject** только отклоняет анализ и не создаёт складской документ.

AI ничего не проводит на складе автоматически. Созданная поставка остаётся в черновике; резервирование, фактические количества и Validate выполняются штатными средствами Inventory.

## Технологии

| Компонент | Назначение |
|---|---|
| Odoo 19 + MRP + Inventory | Бизнес-объекты, настройки, REST API, журнал, подтверждение и складская поставка |
| Python + Requests | Контроллеры, валидация и вызов OpenRouter |
| n8n | Telegram webhook, маршрутизация, Base64 и ответы пользователю |
| PostgreSQL | Хранение данных n8n; в pet-контуре запускается через Docker Compose |
| Telegram Bot API | Входной канал и доставка результата |
| OpenRouter | Доступ к vision-модели |
| Docker Compose | Локальный запуск n8n и его PostgreSQL |

В коде задана модель по умолчанию `nvidia/nemotron-3.5-super-vl:free`. Её можно заменить в настройках Odoo. На демонстрационных скриншотах использована `google/gemma-4-26b-a4b-it`. Выбранная модель должна поддерживать изображения и указанный в коде provider.

## Требования

- Git;
- Docker с Docker Compose v2;
- отдельно установленная **Odoo 19** с приложениями **Manufacturing / MRP** и **Inventory**;
- Python-пакет `requests` в среде Odoo;
- складской продукт и входящий тип операции с заполненными source/destination locations;
- права пользователя Odoo на просмотр и обработку поставок Inventory;
- Telegram-бот и токен от BotFather;
- OpenRouter API Key и доступная vision-модель;
- сетевой доступ из контейнера n8n к Odoo;
- публичный HTTPS-адрес n8n для production Telegram webhook.

Для локальной разработки публичный webhook можно организовать через Pinggy, Cloudflare Tunnel или другой HTTPS-туннель.

Odoo **не входит** в текущий `docker-compose.yml`: Compose запускает только n8n и PostgreSQL для n8n.

## Структура проекта

```text
mrp_vision/
├── docker-compose.yml
├── .env.example
├── odoo_addons/
│   └── mrp_vision/
│       ├── controllers/main.py
│       ├── data/ir_sequence.xml
│       ├── models/
│       ├── security/ir.model.access.csv
│       └── views/
├── workflows/
│   └── MRP Vision.json
└── docs/
    └── images/
```

## Развёртывание

### 1. Получить проект

```bash
git clone <repository-url> mrp_vision
cd mrp_vision
```

### 2. Создать `.env`

```bash
cp .env.example .env
```

Сгенерировать независимые секреты:

```bash
openssl rand -hex 32  # N8N_ENCRYPTION_KEY
openssl rand -hex 24  # POSTGRES_PASSWORD
```

Заполнить `.env`:

| Параметр | Назначение |
|---|---|
| `N8N_ENCRYPTION_KEY` | Постоянный ключ шифрования n8n Credentials; после первого запуска не менять |
| `POSTGRES_PASSWORD` | Пароль PostgreSQL для n8n |
| `WEBHOOK_URL` | Публичный URL n8n для Telegram webhook, например HTTPS-туннель |
| `N8N_SECURE_COOKIE` | `true` только при работе n8n через HTTPS |
| `GENERIC_TIMEZONE` | Часовой пояс, по умолчанию `Europe/Minsk` |
| `ODOO_BASE_URL` | Адрес Odoo, доступный из n8n; после импорта также проверить URL узла `Odoo vision` |

`.env` уже исключён из Git. Не добавляйте его в репозиторий.

### 3. Запустить n8n

```bash
docker compose up -d
docker compose ps
```

Локальный интерфейс:

```text
http://localhost:5678
```

При первом запуске создайте владельца n8n.

### 4. Подключить модуль к Odoo

Добавьте каталог `odoo_addons` из проекта в `addons_path` Odoo:

```ini
addons_path = /path/to/odoo/addons,/absolute/path/to/mrp_vision/odoo_addons
```

Перезапустите Odoo, обновите список приложений и установите **MRP Vision Receiving** через Apps.

Альтернатива из командной строки:

```bash
odoo -d <odoo_database> -i mrp_vision --stop-after-init
```

Для обновления существующего модуля до версии со складскими поставками:

```bash
odoo -d <odoo_database> -u mrp_vision --stop-after-init --no-http
```

После обновления перезапустите основной процесс Odoo. `--no-http` не даёт временному процессу обновления занять порт уже работающего сервера.

### 5. Настроить Odoo

Откройте **Manufacturing → Configuration → Settings → AI Vision Receiving**.

![Настройки MRP Vision в Odoo](docs/images/odoo-settings.png)

На скриншоте выделены три группы настроек:

1. **n8n Connection** — общий ключ для авторизации запросов из n8n;
2. **OpenRouter** — ключ, API URL и ID vision-модели;
3. **Stock Receipt** — продукт и входящий тип операции для новых анализов.

Заполните параметры подключения:

- **n8n API Key** — отдельный случайный общий секрет;
- **OpenRouter API Key** — ключ OpenRouter;
- **OpenRouter API URL** — по умолчанию `https://openrouter.ai/api/v1/chat/completions`;
- **Vision Model** — точный ID модели OpenRouter.

Один и тот же n8n API Key должен быть указан в Odoo и в n8n Header Auth credential. Это не Telegram token и не OpenRouter key.

В блоке **Stock Receipt** укажите:

- **Default Receiving Product** — продукт, который будет подставляться в новые анализы;
- **Incoming Operation Type** — входящий тип операции, например `My Company: Receipts`.

В выбранном типе операции должны быть заполнены **Default Source Location** и **Default Destination Location**. Продукт и тип операции можно изменить отдельно в каждом анализе до Confirm. Для уже существующих черновиков анализа заполните эти поля вручную: новые настройки по умолчанию применяются при создании записи.

Складская строка использует **Unit of Measure продукта Odoo**, а не текстовую единицу измерения, распознанную AI. Перед Confirm проверьте, что количество выражено именно в этой единице.

Дополнительно проверьте **Settings → Technical → System Parameters → `web.base.url`**:

```text
http://127.0.0.1:8069
```

Для сервера укажите реальный внешний адрес:

```text
https://odoo.example.com
```

Без завершающего `/`. Именно этот параметр определяет `record_url` и `picking_record_url`, поэтому при переносе проекта n8n workflow менять не требуется.

### 6. Импортировать workflow

В n8n выберите **Import from File** и загрузите:

```text
workflows/MRP Vision.json
```

Workflow не содержит реальные секреты. После импорта создайте или выберите credentials.

#### Telegram API

- **Credential type:** Telegram;
- **Access Token:** токен от BotFather;
- назначьте credential всем Telegram-узлам.

#### Odoo Header Auth

- **Credential type:** Header Auth;
- **Name:** `X-API-Key`;
- **Value:** тот же ключ, что указан в Odoo;
- назначьте credential узлу `Odoo vision`.

### 7. Проверить адрес Odoo в n8n

В узле **Odoo vision** проверьте URL.

Для Odoo на хосте Docker Desktop:

```text
http://host.docker.internal:8069/ai_receiving/analyze
```

Для удалённой Odoo:

```text
https://odoo.example.com/ai_receiving/analyze
```

`localhost` внутри контейнера указывает на сам контейнер n8n, а не на хост с Odoo.

На Linux может понадобиться добавить в сервис n8n:

```yaml
extra_hosts:
  - "host.docker.internal:host-gateway"
```

### 8. Настроить публичный webhook

Опубликуйте n8n через HTTPS-туннель или reverse proxy и укажите полученный адрес в `WEBHOOK_URL`:

```dotenv
WEBHOOK_URL=https://your-n8n-domain.example/
```

Примените изменения:

```bash
docker compose up -d
```

После публикации workflow n8n зарегистрирует Telegram webhook. При смене публичного адреса проверьте Telegram Trigger и повторную публикацию workflow.

## Проверка сценария

1. Опубликуйте workflow в n8n.
2. Отправьте боту обычную фотографию, не документ и не сжатый файл.
3. Дождитесь сообщения «Фотография получена. Готов к обработке».
4. Проверьте ответ с номером `VR/*`, русским описанием, количеством и ссылкой.
5. Откройте **Manufacturing → AI Vision Receiving**.
6. Сверьте фотографию, распознанные данные и исходный JSON.
7. В блоке **Stock Receipt** проверьте продукт, **Receiving Quantity**, единицу измерения и входящий тип операции.
8. Нажмите **Confirm**.
9. Откройте связанный **Stock Picking** и проверьте одну строку с выбранным продуктом и количеством, исходную и конечную локации.
10. Убедитесь, что поставка находится в черновике. При необходимости подтвердите и проведите её вручную в Inventory.
11. Повторный Confirm должен вернуть ошибку и не создать вторую поставку.
12. Для другого нового анализа нажмите **Reject** и убедитесь, что поле Stock Picking осталось пустым.
13. Отдельно отправьте текстовое сообщение и проверьте ветку неподдерживаемого типа.

Если обязательные складские данные не заполнены, Confirm вернёт ошибку с конкретной причиной. Анализ останется в **Waiting for Confirmation**, поэтому данные можно исправить и повторить подтверждение.

Для Telegram-ссылки используется Markdown Legacy:

```text
[Открыть запись в Odoo]({{ $json.record_url }})
```

## REST API

### Анализ изображения

```http
POST /ai_receiving/analyze
Content-Type: application/json
X-API-Key: <shared-secret>
```

```json
{
  "image_base64": "<base64>",
  "filename": "telegram-photo.jpg",
  "mimetype": "image/jpeg",
  "caption": "Необязательный комментарий"
}
```

Успешный ответ:

```json
{
  "success": true,
  "draft_id": 42,
  "reference": "VR/00042",
  "record_url": "https://odoo.example.com/web#id=42&model=mrp.vision.receipt&view_type=form",
  "summary": "Три деревянных бревна",
  "state": "analyzed",
  "result": {
    "object_type": "logs",
    "quantity": 3.0,
    "unit": "шт.",
    "confidence": 0.98,
    "summary": "Три деревянных бревна",
    "warnings": []
  }
}
```

### Подтверждение или отклонение

```http
POST /ai_receiving/confirm
Content-Type: application/json
X-API-Key: <shared-secret>
```

```json
{
  "draft_id": 42,
  "approved": true
}
```

Для отклонения передайте `"approved": false`.

Успешный ответ после подтверждения:

```json
{
  "success": true,
  "draft_id": 42,
  "reference": "VR/00042",
  "record_url": "https://odoo.example.com/web#id=42&model=mrp.vision.receipt&view_type=form",
  "state": "confirmed",
  "summary": "Три деревянных бревна",
  "picking_id": 17,
  "picking_reference": "WH/IN/00017",
  "picking_record_url": "https://odoo.example.com/web#id=17&model=stock.picking&view_type=form"
}
```

После отклонения `state` будет `rejected`, а `picking_id`, `picking_reference` и `picking_record_url` — `null`.

Основные ошибки подтверждения:

- `400` — неверный `draft_id` или `approved`;
- `401` — отсутствует или неверен `X-API-Key`;
- `404` — анализ не найден;
- `409` — анализ уже подтверждён или отклонён;
- `422` — не выбран продукт или тип операции, выбрана услуга вместо товара, количество неположительное, тип операции не входящий, не совпадает компания либо не настроены складские локации;
- `500` — Odoo не смогла создать поставку или сохранить решение; подробности нужно смотреть в журнале сервера.

## Credentials и передеплой

Credentials n8n хранятся в PostgreSQL в зашифрованном виде. При сохранении volumes и неизменном `N8N_ENCRYPTION_KEY` повторно вводить токены после обновления или перезапуска контейнеров не нужно.

Не используйте `docker compose down -v` без резервной копии: флаг `-v` удаляет volumes.

Для миграции на другой сервер используйте экспорт/импорт credentials n8n или создайте их один раз вручную. Импорт одного workflow без credentials не переносит токены.

## Текущие ограничения

- результат AI является оценкой и требует проверки человеком;
- нет автоматического сопоставления распознанного объекта с `product.product`: используется продукт по умолчанию или ручной выбор;
- один анализ создаёт одну поставку с одной складской строкой;
- текстовая единица измерения AI не конвертируется автоматически в единицу измерения продукта;
- поставка создаётся в черновике и не валидируется автоматически;
- обрабатываются только обычные Telegram-фотографии;
- provider OpenRouter задан в коде, поэтому смена модели может потребовать изменения provider;
- для production нужны HTTPS, отдельная политика секретов, мониторинг и регулярные резервные копии;


