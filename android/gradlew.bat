@echo off
setlocal
set GRADLE_VERSION=8.9
if "%GRADLE_USER_HOME%"=="" set GRADLE_USER_HOME=%USERPROFILE%\.gradle
set GRADLE_HOME_DIR=%GRADLE_USER_HOME%\teamhub-bootstrap\gradle-%GRADLE_VERSION%
if not exist "%GRADLE_HOME_DIR%\bin\gradle.bat" (
  echo Downloading Gradle %GRADLE_VERSION%...
  set ZIP=%TEMP%\teamhub-gradle-%GRADLE_VERSION%.zip
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; Invoke-WebRequest -Uri 'https://services.gradle.org/distributions/gradle-%GRADLE_VERSION%-bin.zip' -OutFile '%TEMP%\teamhub-gradle-%GRADLE_VERSION%.zip'; Expand-Archive -LiteralPath '%TEMP%\teamhub-gradle-%GRADLE_VERSION%.zip' -DestinationPath '%GRADLE_USER_HOME%\teamhub-bootstrap' -Force"
  if errorlevel 1 exit /b 1
  del "%ZIP%" 2>nul
)
call "%GRADLE_HOME_DIR%\bin\gradle.bat" -p "%~dp0" %*
exit /b %ERRORLEVEL%
