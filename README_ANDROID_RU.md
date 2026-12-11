# TEAM HUB — Android Preview 0.17

В репозиторий добавлена нативная Android-оболочка для существующего TEAM HUB Beta 0.16. Это первый APK-прототип: Android-приложение открывает защищённую HTTPS-версию `/miniapp`, а API, авторизация, команды, файлы и база данных остаются на сервере Flask/Render.

## Что уже сделано

- Отдельный Android-проект `android/` на Kotlin.
- Экран первого запуска для ввода адреса Render. Адрес сохраняется на устройстве.
- Автоматическое добавление `/miniapp`, если введён только корневой адрес сайта.
- WebView с JavaScript, DOM Storage, cookies и безопасным режимом HTTPS.
- Запрет смешанного HTTP-контента и локального файлового доступа из веб-страницы.
- Навигация назад, обновление страницы и смена сервера.
- Загрузка файлов через системный Android-пикер.
- Скачивание материалов через Download Manager с передачей cookie текущей сессии.
- Внешние ссылки открываются системным приложением/браузером, а не подменяют страницу TEAM HUB.
- Базовая обработка сетевых ошибок и прогресса загрузки.
- Иконка приложения, тема, ресурсы и GitHub Actions workflow для автоматической сборки APK.

## Важно про сервер

APK не содержит Python/Flask-сервер и базу данных. Сначала сайт TEAM HUB должен быть опубликован на Render по HTTPS. При первом запуске APK вставь полный HTTPS-адрес своего сайта, например `https://имя-сервиса.onrender.com`. Приложение само откроет `/miniapp`.

Не вставляй токен Telegram, `SECRET_KEY`, пароли или другие секреты в URL или Gradle-файлы. APK хранит только адрес сервера; вход выполняется внутри самого TEAM HUB.

## Сборка через Android Studio

1. Скачай и распакуй проект целиком.
2. Открой папку `android` в Android Studio.
3. Установи Android SDK Platform 35 и JDK 17, если Studio попросит.
4. Дождись Gradle Sync.
5. Выбери `Build → Build Bundle(s) / APK(s) → Build APK(s)`.
6. Debug APK появится здесь: `android/app/build/outputs/apk/debug/app-debug.apk`.
7. Установи APK на Android-телефон и при первом запуске укажи HTTPS-адрес Render.

Сборочные настройки закреплены: Gradle 8.9, Android Gradle Plugin 8.7.3, Kotlin 2.0.21, compile/target SDK 35, минимальная Android 8.0 (API 26), JDK 17.

## Сборка через GitHub Actions

В репозитории уже добавлен workflow `.github/workflows/build-android-apk.yml`.

1. Добавь папку `android/`, файл workflow и README в свой GitHub-репозиторий.
2. Открой вкладку **Actions**.
3. Выбери **Build TEAM HUB Android APK**.
4. Нажми **Run workflow**.
5. После успешной сборки открой результат запуска и скачай artifact `TEAM-HUB-Android-debug-APK`.

Workflow проверяет Python-синтаксис и текущие тесты backend, устанавливает Android SDK и собирает debug APK. Для debug APK отдельный ключ подписи не нужен. Для публикации в Google Play понадобится отдельная release-подпись — приватный keystore в этот проект не включён.

## Дополнительная настройка адреса при сборке

Можно задать адрес сервера Gradle-параметром, чтобы экран настройки был пропущен:

```bash
./gradlew assembleDebug -PteamHubUrl=https://your-service.onrender.com
```

На Windows:

```bat
gradlew.bat assembleDebug -PteamHubUrl=https://your-service.onrender.com
```

Если параметр не задан, приложение спросит адрес при первом запуске.

## Ограничения первого APK

- Нужен интернет и работающий Render-сервис.
- APK — это Android-клиент к веб-платформе, не отдельная автономная установка backend.
- Уведомления TEAM HUB пока работают через существующую веб/Telegram-логику; нативный FCM push в этой версии не подключён.
- Камера и микрофон из WebView намеренно не разрешаются. Выбор существующих файлов поддерживается.
- Workflow собирает debug APK для тестирования; release-канал и Play Store ещё не настроены.

## Проверки

Исходный backend Beta 0.16 проверен отдельно: `py_compile` прошёл, все 50 тестов прошли. В текущей среде нет Android SDK/Gradle и нет сетевого доступа к Maven/Google SDK, поэтому локальную компиляцию APK здесь выполнить нельзя. APK должен быть собран Android Studio или GitHub Actions; успешный Gradle build ещё не заменяет проверку установки на реальном устройстве и подключения к Render.
