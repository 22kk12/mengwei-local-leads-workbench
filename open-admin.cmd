@echo off
setlocal

set "ADMIN_URL=http://127.0.0.1:8020/admin/login"
echo [INFO] Formal-only mode: opening admin console: %ADMIN_URL%
start "" "%ADMIN_URL%"

endlocal
