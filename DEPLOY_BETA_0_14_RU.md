# Обновление TEAM HUB до Beta 0.14

## Перед обновлением
1. В Render не меняйте текущие значения `SECRET_KEY`, `TELEGRAM_BOT_TOKEN` и остальные Environment Variables.
2. Если у сервиса есть Persistent Disk, перед обновлением скачайте резервную копию SQLite-файла и каталога `uploads`.
3. Не меняйте `DATABASE_PATH`, `TEAMHUB_DATA_DIR` или `UPLOAD_DIR` во время этого визуального обновления. Код должен продолжить использовать те же пути, что и текущая версия.

## GitHub Codespaces
1. Загрузите `TEAM_HUB_Beta_0_14_VISUAL_IDENTITY.zip` в корень репозитория.
2. В терминале выполните:

```bash
unzip -o TEAM_HUB_Beta_0_14_VISUAL_IDENTITY.zip -d .
python -m py_compile app.py
python -m unittest discover -s tests -v
```

3. При успешном результате сохраните изменения:

```bash
git add -A
git status --short
git commit -m "Update TEAM HUB Beta 0.14 visual identity"
git push origin main
```

Не выполняйте `git clean -fd`, не удаляйте `.git`, не меняйте значения Render Environment.

## Render
Если Web Service подключён к ветке `main`, после `git push` Render начнёт деплой автоматически. Существующие Build Command и Start Command оставьте прежними:

```bash
pip install -r requirements.txt
```

```bash
gunicorn --bind 0.0.0.0:$PORT --workers 2 --threads 4 --timeout 120 app:app
```

Health Check: `/api/health`. После деплоя проверьте адрес `/api/health`, вход в существующий аккаунт и сохранность команд/проектов.

## Важно
Beta 0.14 основана на Beta 0.13. Если сейчас на Render запущена Beta 0.11, этот архив содержит кодовую базу 0.13 плюс новый UI. Перед обновлением обязательно сохраните базу и загрузки, особенно если включён Persistent Disk. Если Render Free использует временную файловую систему, данные могут пропасть при перезапуске/деплое; не используйте её для единственного экземпляра важных данных.

Проверено автоматическими тестами и статическими проверками в среде сборки. Живой HTTP-запуск с Flask и проверка на Render должны быть выполнены после деплоя.
