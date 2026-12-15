# Conversations

Веб-симулятор технического собеседования: живой диалог с рекрутером Harbor Labs, технические вопросы по выбранному стеку и грейду, вердict в конце звонка.

## Возможности

- Выбор языка общения (RU / EN), стека и грейда (Intern → Lead)
- Диалог через Cursor API (модель composer-2.5), рекрутер «Елена Morozova»
- Вердикт **HIRE** / **REJECT** в конце интервью
- Админка: Cursor API key, список сессий, блокировка по IP

## Быстрый старт

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # заполните переменные
./start.sh
```

Приложение: `http://127.0.0.1:8020/conversation/`

## Переменные окружения

| Переменная | Описание |
|------------|----------|
| `CONVERSATION_ADMIN_PASSWORD` | Пароль админки. Без него админка отключена |
| `CONVERSATION_SECRET_KEY` | Секрет Flask-сессий, обязателен: без него приложение не стартует. Длинная случайная строка, например `python3 -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `CONVERSATION_COOKIE_SECURE` | `0` только для локального запуска по http (по умолчанию cookie с флагом Secure) |
| `CURSOR_API_KEY` | Ключ Cursor (или через админку → `data/settings.json`) |
| `PORT` | Порт (по умолчанию 8020) |

## Деплой

Gunicorn за nginx:

```bash
gunicorn -b 127.0.0.1:8020 --timeout 180 --workers 1 --threads 4 app:app
```

Публичный URL: `https://ralovich.com/conversation/`
