# Обновление TEAM HUB до Beta 0.13

## GitHub через Codespaces

1. Добавьте архив `TEAM_HUB_Beta_0_13_FUNCTIONAL_CORE.zip` в корень Codespace (через Upload Files или перетащив файл в Explorer).
2. В терминале Codespaces выполните:

```bash
unzip -o TEAM_HUB_Beta_0_13_FUNCTIONAL_CORE.zip -d .
python -m py_compile app.py
python -m unittest discover -s tests -v
```

3. Если проверки успешны, сохраните обновление:

```bash
git add -A
git status --short
git commit -m "Update TEAM HUB Beta 0.13 functional core"
git push origin main
```

Не используйте `git clean -fd`, не удаляйте `.git` и не кладите проект во вложенную папку. Старые архивы из корня репозитория можно оставить вне коммита или удалить вручную после проверки; в релизный ZIP архив не вложен.

## Render

Render должен автоматически начать deploy после `git push`, если Web Service подключён к ветке `main`.

Существующие значения `SECRET_KEY` и `TELEGRAM_BOT_TOKEN` не меняйте. Start Command:

```bash
gunicorn --bind 0.0.0.0:$PORT --workers 2 --threads 4 --timeout 120 app:app
```

Build Command:

```bash
pip install -r requirements.txt
```

Health Check Path: `/api/health`.

## Первичная активация администратора платформы

1. В Render → Environment добавьте переменную `PLATFORM_BOOTSTRAP_TOKEN`.
2. В качестве Value задайте самостоятельно сгенерированный случайный секрет длиной не менее 32 символов. Не помещайте этот токен в GitHub или в файл `.env` репозитория.
3. После успешного деплоя зарегистрируйте свой обычный аккаунт и войдите в него.
4. В верхней панели появится кнопка «Активировать админа». Нажмите её и введите `PLATFORM_BOOTSTRAP_TOKEN`.
5. После успешного назначения удалите `PLATFORM_BOOTSTRAP_TOKEN` из Render Environment и сохраните изменения. Повторный bootstrap блокируется, когда в базе уже есть superadmin.

## Данные и постоянное хранение

Схема обновляется при запуске без удаления существующих таблиц/данных. Однако Render Free использует эфемерную файловую систему: SQLite и загрузки могут исчезнуть при перезапуске/новом деплое. Для сохранения пользовательских данных нужен persistent disk или внешняя БД/файловое хранилище. Не считайте файловую систему бесплатного контейнера постоянной.
