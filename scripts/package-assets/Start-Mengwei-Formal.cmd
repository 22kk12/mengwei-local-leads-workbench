@echo off
setlocal
chcp 65001 >nul
set "APP_DIR=%~dp0"
set "LOG_DIR=%APP_DIR%logs"
set "LOG_FILE=%LOG_DIR%\launcher.log"
set "PORT=8020"
if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

echo [%date% %time%] Formal launcher started>"%LOG_FILE%"
echo 姝ｅ湪鍚姩姊︽湭鍚屽煄鑾峰绯荤粺姝ｅ紡鐗堬紝璇风◢绛?..

if not exist "%APP_DIR%MengweiLocalWorkbench.exe" (
  echo [%date% %time%] Missing MengweiLocalWorkbench.exe>>"%LOG_FILE%"
  echo 杞欢鏂囦欢涓嶅畬鏁达細缂哄皯涓荤▼搴?MengweiLocalWorkbench.exe
  echo 璇烽噸鏂拌В鍘嬪畬鏁村畨瑁呭寘锛屾垨鑱旂郴浜や粯浜哄憳閲嶆柊鍙戝寘銆?
  echo.
  echo 濡傞渶鎺掓煡锛岃鍙屽嚮 Open-Logs.cmd 鎵撳紑鏃ュ織鐩綍銆?
  pause
  exit /b 1
)

if not exist "%APP_DIR%matrix-backend.exe" (
  echo [%date% %time%] Missing matrix-backend.exe>>"%LOG_FILE%"
  echo 杞欢鏂囦欢涓嶅畬鏁达細缂哄皯鏈湴鏈嶅姟 matrix-backend.exe
  echo 璇烽噸鏂拌В鍘嬪畬鏁村畨瑁呭寘锛屾垨鑱旂郴浜や粯浜哄憳閲嶆柊鍙戝寘銆?
  echo.
  echo 濡傞渶鎺掓煡锛岃鍙屽嚮 Open-Logs.cmd 鎵撳紑鏃ュ織鐩綍銆?
  pause
  exit /b 1
)

if not exist "%APP_DIR%resources\ms-playwright" (
  echo [%date% %time%] Missing resources\ms-playwright>>"%LOG_FILE%"
  echo 杞欢杩愯鐜涓嶅畬鏁达細缂哄皯娴忚鍣ㄨ嚜鍔ㄥ寲缁勪欢銆?
  echo 璐﹀彿鐧诲綍銆佽处鍙蜂綋妫€銆佽嚜鍔ㄥ彂甯冨彲鑳芥棤娉曚娇鐢ㄣ€?
  echo 璇烽噸鏂拌В鍘嬪畬鏁村畨瑁呭寘锛屾垨鑱旂郴浜や粯浜哄憳閲嶆柊鍙戝寘銆?
  echo.
  echo 濡傞渶鎺掓煡锛岃鍙屽嚮 Open-Logs.cmd 鎵撳紑鏃ュ織鐩綍銆?
  pause
  exit /b 1
)

if not exist "%APP_DIR%resources\ffmpeg\bin\ffmpeg.exe" (
  echo [%date% %time%] Missing resources\ffmpeg\bin\ffmpeg.exe>>"%LOG_FILE%"
  echo 杞欢杩愯鐜涓嶅畬鏁达細缂哄皯瑙嗛澶勭悊缁勪欢銆?
  echo 瑙嗛鍓緫鍜屾覆鏌撴棤娉曚娇鐢ㄣ€?
  echo 璇烽噸鏂拌В鍘嬪畬鏁村畨瑁呭寘锛屾垨鑱旂郴浜や粯浜哄憳閲嶆柊鍙戝寘銆?
  echo.
  echo 濡傞渶鎺掓煡锛岃鍙屽嚮 Open-Logs.cmd 鎵撳紑鏃ュ織鐩綍銆?
  pause
  exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $conn = Get-NetTCPConnection -LocalPort %PORT% -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1; if (-not $conn) { exit 0 }; $ownerProcessId = $conn.OwningProcess; $proc = Get-Process -Id $ownerProcessId -ErrorAction SilentlyContinue; $path = [string]$proc.Path; $name = [string]$proc.ProcessName; Write-Output ('Port %PORT% used by PID=' + $ownerProcessId + ' name=' + $name + ' path=' + $path); if ($path -like '*matrix-backend.exe') { Stop-Process -Id $ownerProcessId -Force; Start-Sleep -Seconds 1; exit 0 }; exit 2 } catch { Write-Output $_; exit 2 }" >>"%LOG_FILE%" 2>&1
if "%ERRORLEVEL%"=="2" (
  echo 鏈湴鏈嶅姟绔彛 %PORT% 琚叾浠栬蒋浠跺崰鐢紝姊︽湭绯荤粺鏃犳硶鍚姩銆?
  echo 璇峰厛鍏抽棴鍗犵敤绔彛鐨勮蒋浠讹紝鎴栭噸鍚數鑴戝悗鍐嶅弻鍑?Start-Mengwei.cmd銆?
  echo.
  echo 鎶€鏈汉鍛樻帓鏌ョ敤锛氳鍙屽嚮 Open-Logs.cmd锛屾妸 logs 鏂囦欢澶瑰彂鍥炪€?
  echo [%date% %time%] Port %PORT% is used by another app.>>"%LOG_FILE%"
  pause
  exit /b 2
)

set "PLAYWRIGHT_BROWSERS_PATH=%APP_DIR%resources\ms-playwright"
set "FFMPEG_BINARY=%APP_DIR%resources\ffmpeg\bin\ffmpeg.exe"
set "MATRIX_BACKEND_EXE=%APP_DIR%matrix-backend.exe"
set "BACKEND_STDOUT=%APP_DIR%logs\backend.out.log"
set "BACKEND_STDERR=%APP_DIR%logs\backend.err.log"
set "BROWSER_PROFILES_DIR=%APP_DIR%data\browser_profiles"
set "VIDEO_OUTPUT_DIR=%APP_DIR%data\videos"
set "MATRIX_RUNTIME_DIR=%APP_DIR%runtime"
set "DATABASE_URL=sqlite:///./data/matrix_local_workbench.db"
set "MATRIX_BUILD_PROFILE=prod"
set "MATRIX_ENV_KEY=prod"
set "MATRIX_ENV_LABEL=姝ｅ紡鐜"
set "ADMIN_WEB_ENABLED=false"
set "LICENSE_AUTH_MODE=remote"
set "LICENSE_SERVER_BASE_URL=__LICENSE_SERVER_BASE_URL__"
set "LICENSE_SERVER_TIMEOUT_SECONDS=8"
set "AMAP_PROXY_KEY=b66d4f5c2505a4f6199fb53d39f696d9"
set "AMAP_PROXY_BASE_URL=https://amap.bangban.cc/_AMapService"
set "RUNTIME_AMAP_JS_KEY=b66d4f5c2505a4f6199fb53d39f696d9"

echo 姝ｅ湪鍚姩鏈湴鏈嶅姟...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$env:PLAYWRIGHT_BROWSERS_PATH='%PLAYWRIGHT_BROWSERS_PATH%'; $env:FFMPEG_BINARY='%FFMPEG_BINARY%'; $env:MATRIX_BACKEND_EXE='%MATRIX_BACKEND_EXE%'; $env:HOST='127.0.0.1'; $env:PORT='%PORT%'; $env:LOGS_DIR='%LOG_DIR%'; $env:BROWSER_PROFILES_DIR='%BROWSER_PROFILES_DIR%'; $env:VIDEO_OUTPUT_DIR='%VIDEO_OUTPUT_DIR%'; $env:MATRIX_RUNTIME_DIR='%MATRIX_RUNTIME_DIR%'; $env:DATABASE_URL='%DATABASE_URL%'; $env:MATRIX_BUILD_PROFILE='%MATRIX_BUILD_PROFILE%'; $env:MATRIX_ENV_KEY='%MATRIX_ENV_KEY%'; $env:MATRIX_ENV_LABEL='%MATRIX_ENV_LABEL%'; $env:ADMIN_WEB_ENABLED='%ADMIN_WEB_ENABLED%'; $env:LICENSE_AUTH_MODE='%LICENSE_AUTH_MODE%'; $env:LICENSE_SERVER_BASE_URL='%LICENSE_SERVER_BASE_URL%'; $env:LICENSE_SERVER_TIMEOUT_SECONDS='%LICENSE_SERVER_TIMEOUT_SECONDS%'; $env:AMAP_PROXY_KEY='%AMAP_PROXY_KEY%'; $env:AMAP_PROXY_BASE_URL='%AMAP_PROXY_BASE_URL%'; $env:RUNTIME_AMAP_JS_KEY='%RUNTIME_AMAP_JS_KEY%'; New-Item -ItemType Directory -Force -Path $env:LOGS_DIR,$env:BROWSER_PROFILES_DIR,$env:VIDEO_OUTPUT_DIR,$env:MATRIX_RUNTIME_DIR | Out-Null; Start-Process -FilePath '%MATRIX_BACKEND_EXE%' -WorkingDirectory '%APP_DIR%' -RedirectStandardOutput '%BACKEND_STDOUT%' -RedirectStandardError '%BACKEND_STDERR%' -WindowStyle Hidden" >>"%LOG_FILE%" 2>&1
if not "%ERRORLEVEL%"=="0" (
  echo 鏈湴鏈嶅姟鍚姩澶辫触锛岃鍙屽嚮 Open-Logs.cmd锛屾妸 logs 鏂囦欢澶瑰彂鍥炪€?
  echo [%date% %time%] Failed to start backend process.>>"%LOG_FILE%"
  pause
  exit /b 3
)

echo 姝ｅ湪妫€娴嬫湰鍦版湇鍔℃槸鍚﹀氨缁?..
powershell -NoProfile -ExecutionPolicy Bypass -Command "$deadline = (Get-Date).AddSeconds(45); while((Get-Date) -lt $deadline) { try { $resp = Invoke-WebRequest 'http://127.0.0.1:%PORT%/api/v1/health' -UseBasicParsing -TimeoutSec 2; if ($resp.StatusCode -eq 200) { exit 0 } } catch { Start-Sleep -Milliseconds 800 } }; exit 3" >>"%LOG_FILE%" 2>&1
if "%ERRORLEVEL%"=="3" (
  echo 鏈湴鏈嶅姟鍚姩瓒呮椂锛岃蒋浠舵殏鏃舵棤娉曡繘鍏ャ€?
  echo 璇峰厛鍏抽棴杞欢鍚庨噸鏂板弻鍑?Start-Mengwei.cmd銆?
  echo 濡傛灉浠嶇劧澶辫触锛岃鍙屽嚮 Open-Logs.cmd锛屾妸 logs 鏂囦欢澶瑰彂鍥炪€?
  echo [%date% %time%] Local backend failed to become ready within 45 seconds.>>"%LOG_FILE%"
  pause
  exit /b 3
)

echo 鏈湴鏈嶅姟宸插氨缁紝姝ｅ湪鎵撳紑杞欢椤甸潰...
start "" "%APP_DIR%MengweiLocalWorkbench.exe"
echo [%date% %time%] Desktop app launched>>"%LOG_FILE%"
exit /b 0
