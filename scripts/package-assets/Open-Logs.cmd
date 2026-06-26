@echo off
setlocal
chcp 65001 >nul
set "APP_DIR=%~dp0"
set "LOG_DIR=%APP_DIR%logs"
if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"
echo 正在打开日志目录...
start "" "%LOG_DIR%"
exit /b 0
