#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde::Serialize;
use std::{
    env,
    fs::{create_dir_all, read_to_string, OpenOptions},
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::{Mutex, OnceLock},
    thread,
    time::{Duration, SystemTime, UNIX_EPOCH},
};

#[cfg(target_os = "windows")]
use std::os::windows::process::CommandExt;

#[cfg(target_os = "windows")]
const CREATE_NO_WINDOW: u32 = 0x08000000;

static BACKEND_CHILD: OnceLock<Mutex<Option<Child>>> = OnceLock::new();

#[derive(Clone, Serialize)]
struct ServiceStatePayload {
    service: String,
    active: bool,
}

#[derive(Clone, Serialize)]
struct SystemEngineRepairReport {
    ready: bool,
    restarted: bool,
    port_occupied: bool,
    port_owner_pid: Option<u32>,
    message: String,
    log_path: String,
}

fn backend_child() -> &'static Mutex<Option<Child>> {
    BACKEND_CHILD.get_or_init(|| Mutex::new(None))
}

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("repo root should exist")
        .to_path_buf()
}

fn backend_root() -> PathBuf {
    repo_root().join("backend")
}

fn backend_python() -> PathBuf {
    backend_root().join(".venv").join("Scripts").join("python.exe")
}

fn backend_log_path() -> PathBuf {
    runtime_app_dir().join("logs").join("tauri-backend.log")
}

fn packaged_resource_dir() -> Option<PathBuf> {
    env::current_exe()
        .ok()
        .and_then(|path| path.parent().map(Path::to_path_buf))
        .map(|dir| dir.join("resources"))
}

fn packaged_app_dir() -> Option<PathBuf> {
    env::current_exe()
        .ok()
        .and_then(|path| path.parent().map(Path::to_path_buf))
}

fn runtime_app_dir() -> PathBuf {
    if let Some(configured) = env::var_os("MATRIX_RUNTIME_DIR") {
        return PathBuf::from(configured);
    }

    if let Some(packaged_backend_dir) = resolve_packaged_backend_exe()
        .and_then(|path| path.parent().map(Path::to_path_buf))
    {
        return packaged_backend_dir.join("runtime");
    }

    env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(|| repo_root().join(".runtime"))
        .join("matrix-local-workbench")
}

fn device_id_path() -> PathBuf {
    runtime_app_dir().join("device_id.txt")
}

fn ensure_backend_log_parent() -> Result<(), String> {
    let log_dir = backend_log_path()
        .parent()
        .map(Path::to_path_buf)
        .unwrap_or_else(runtime_app_dir);
    create_dir_all(&log_dir).map_err(|error| format!("创建系统引擎日志目录失败: {error}"))
}

fn ensure_runtime_parent() -> Result<(), String> {
    create_dir_all(runtime_app_dir()).map_err(|error| format!("创建设备目录失败: {error}"))
}

fn child_is_running(child: &mut Child) -> bool {
    matches!(child.try_wait(), Ok(None))
}

fn backend_port() -> String {
    env::var("PORT")
        .ok()
        .filter(|port| !port.trim().is_empty())
        .unwrap_or_else(|| "8020".to_string())
}

fn backend_health_endpoint() -> String {
    format!("http://127.0.0.1:{}/api/v1/health", backend_port())
}

fn backend_ready() -> bool {
    match ureq::get(&backend_health_endpoint()).call() {
        Ok(response) => response.status() == 200,
        Err(_) => false,
    }
}

fn detect_port_owner_pid() -> Option<u32> {
    let output = run_powershell(
        &format!(
            "Get-NetTCPConnection -LocalPort {} -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty OwningProcess",
            backend_port()
        ),
    )
    .ok()?;
    output.trim().parse::<u32>().ok()
}

fn spawn_backend_process() -> Result<Child, String> {
    ensure_backend_log_parent()?;

    let log_path = backend_log_path();
    let runtime_dir = runtime_app_dir();
    create_dir_all(runtime_dir.join("logs")).map_err(|error| format!("创建运行日志目录失败: {error}"))?;
    create_dir_all(runtime_dir.join("browser_profiles")).map_err(|error| format!("创建浏览器配置目录失败: {error}"))?;
    create_dir_all(runtime_dir.join("media").join("videos")).map_err(|error| format!("创建视频输出目录失败: {error}"))?;
    let stdout = OpenOptions::new()
        .create(true)
        .append(true)
        .open(&log_path)
        .map_err(|error| format!("打开系统引擎日志文件失败: {error}"))?;
    let stderr = stdout
        .try_clone()
        .map_err(|error| format!("复制系统引擎日志句柄失败: {error}"))?;

    let mut command = if let Some(backend_exe) = resolve_packaged_backend_exe() {
        let mut command = Command::new(&backend_exe);
        if let Some(parent) = backend_exe.parent() {
            command.current_dir(parent);
        }
        command
    } else {
        let python_path = backend_python();
        if !python_path.exists() {
            return Err(format!(
                "未找到系统引擎运行环境。朋友测试包需要 matrix-backend.exe，开发机需要 {}",
                python_path.display()
            ));
        }

        let mut command = Command::new(&python_path);
        command
            .current_dir(backend_root())
            .arg("-m")
            .arg("uvicorn")
            .arg("app.main:app")
            .arg("--host")
            .arg("127.0.0.1")
            .arg("--port")
            .arg(backend_port());
        command
    };
    command
        .env("HOST", "127.0.0.1")
        .env("PORT", backend_port())
        .env("LOGS_DIR", runtime_dir.join("logs"))
        .env("BROWSER_PROFILES_DIR", runtime_dir.join("browser_profiles"))
        .env("VIDEO_OUTPUT_DIR", runtime_dir.join("media").join("videos"))
        .env("MATRIX_RUNTIME_DIR", &runtime_dir)
        .env("MATRIX_BUILD_PROFILE", "prod")
        .env("MATRIX_ENV_KEY", "prod")
        .env("MATRIX_ENV_LABEL", "正式环境")
        .env("ADMIN_WEB_ENABLED", "false")
        .env(
            "LICENSE_AUTH_MODE",
            env::var("LICENSE_AUTH_MODE")
                .ok()
                .filter(|value| !value.trim().is_empty())
                .unwrap_or_else(|| "remote".to_string()),
        )
        .env(
            "LICENSE_SERVER_BASE_URL",
            env::var("LICENSE_SERVER_BASE_URL")
                .ok()
                .filter(|value| !value.trim().is_empty())
                .unwrap_or_else(|| "http://127.0.0.1:8010".to_string()),
        )
        .env("LICENSE_SERVER_TIMEOUT_SECONDS", "8")
        .stdout(Stdio::from(stdout))
        .stderr(Stdio::from(stderr));
    if resolve_packaged_backend_exe().is_some() {
            command
            .env("MATRIX_BUILD_PROFILE", "prod")
            .env("MATRIX_ENV_KEY", "prod")
            .env("MATRIX_ENV_LABEL", "正式环境");
        if let Some(app_dir) = packaged_app_dir() {
            command.env(
                "DATABASE_URL",
                format!("sqlite:///{}", app_dir.join("data").join("matrix_local_workbench.db").display()),
            );
        }
    }
    if let Some(resources_dir) = packaged_resource_dir() {
        let playwright_dir = resources_dir.join("ms-playwright");
        let ffmpeg_binary = resources_dir.join("ffmpeg").join("bin").join("ffmpeg.exe");
        if playwright_dir.exists() {
            command.env("PLAYWRIGHT_BROWSERS_PATH", playwright_dir);
        }
        if ffmpeg_binary.exists() {
            command.env("FFMPEG_BINARY", ffmpeg_binary);
        }
    }

    #[cfg(target_os = "windows")]
    {
        command.creation_flags(CREATE_NO_WINDOW);
    }

    command
        .spawn()
        .map_err(|error| format!("启动系统引擎失败: {error}"))
}

fn resolve_packaged_backend_exe() -> Option<PathBuf> {
    if let Some(configured) = env::var_os("MATRIX_BACKEND_EXE").map(PathBuf::from) {
        if configured.exists() {
            return Some(configured);
        }
    }

    let current_exe_dir = env::current_exe().ok()?.parent()?.to_path_buf();
    let candidates = [
        current_exe_dir.join("matrix-backend.exe"),
        current_exe_dir.join("resources").join("matrix-backend.exe"),
        current_exe_dir.join("resources").join("bin").join("matrix-backend.exe"),
    ];
    candidates.into_iter().find(|candidate| candidate.exists())
}

fn stop_backend_process() {
    if let Ok(mut guard) = backend_child().lock() {
        if let Some(mut child) = guard.take() {
            #[cfg(target_os = "windows")]
            {
                let mut command = Command::new("taskkill");
                command
                    .args(["/PID", &child.id().to_string(), "/T", "/F"])
                    .stdout(Stdio::null())
                    .stderr(Stdio::null())
                    .creation_flags(CREATE_NO_WINDOW);
                let _ = command.status();
            }
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

fn run_powershell(script: &str) -> Result<String, String> {
    let mut command = Command::new("powershell");
    command
        .args([
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            script,
        ])
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    #[cfg(target_os = "windows")]
    {
        command.creation_flags(CREATE_NO_WINDOW);
    }

    let output = command
        .output()
        .map_err(|error| format!("执行设备指纹命令失败: {error}"))?;

    if !output.status.success() {
        return Err(String::from_utf8_lossy(&output.stderr).trim().to_string());
    }

    Ok(String::from_utf8_lossy(&output.stdout).trim().to_string())
}

fn normalize_hardware_value(raw: &str) -> String {
    raw.lines()
        .map(str::trim)
        .filter(|line| !line.is_empty())
        .find(|line| {
            let lowered = line.to_ascii_lowercase();
            lowered != "serialnumber"
                && lowered != "not available"
                && lowered != "to be filled by o.e.m."
        })
        .unwrap_or("")
        .to_string()
}

fn resolve_hardware_seed() -> Result<String, String> {
    let bios = normalize_hardware_value(&run_powershell(
        "(Get-CimInstance Win32_BIOS | Select-Object -First 1 -ExpandProperty SerialNumber)",
    )?);
    let disk = normalize_hardware_value(&run_powershell(
        "(Get-CimInstance Win32_DiskDrive | Where-Object { $_.SerialNumber } | Select-Object -First 1 -ExpandProperty SerialNumber)",
    )?);
    let board = normalize_hardware_value(&run_powershell(
        "(Get-CimInstance Win32_BaseBoard | Select-Object -First 1 -ExpandProperty SerialNumber)",
    )?);

    let seed = format!("{bios}|{board}|{disk}");
    if seed.replace('|', "").trim().is_empty() {
        return Err("未能读取主板或硬盘序列号".to_string());
    }

    Ok(seed)
}

fn load_persisted_device_id() -> Option<String> {
    let path = device_id_path();
    let content = read_to_string(path).ok()?;
    let normalized = content.trim().to_string();
    if normalized.is_empty() {
        None
    } else {
        Some(normalized)
    }
}

fn generate_fallback_device_id() -> String {
    let computer_name = env::var("COMPUTERNAME").unwrap_or_default();
    let user_name = env::var("USERNAME").unwrap_or_default();
    let timestamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_nanos().to_string())
        .unwrap_or_else(|_| "0".to_string());
    let seed = format!("{computer_name}|{user_name}|{timestamp}");
    format!("{:x}", md5::compute(seed.as_bytes()))
}

fn persist_device_id(device_id: &str) -> Result<(), String> {
    ensure_runtime_parent()?;
    std::fs::write(device_id_path(), device_id)
        .map_err(|error| format!("写入设备指纹缓存失败: {error}"))
}

#[tauri::command]
async fn get_device_id() -> Result<String, String> {
    if let Some(existing) = load_persisted_device_id() {
        return Ok(existing);
    }

    let device_id = match resolve_hardware_seed() {
        Ok(seed) => format!("{:x}", md5::compute(seed.as_bytes())),
        Err(_) => generate_fallback_device_id(),
    };

    persist_device_id(&device_id)?;
    Ok(device_id)
}

#[tauri::command]
async fn ensure_backend_started() -> Result<bool, String> {
    if backend_ready() {
        return Ok(true);
    }

    let mut guard = backend_child()
        .lock()
        .map_err(|_| "系统引擎进程锁获取失败".to_string())?;

    if let Some(child) = guard.as_mut() {
        if child_is_running(child) {
            return Ok(true);
        }
    }

    *guard = None;
    let child = spawn_backend_process()?;
    *guard = Some(child);
    Ok(true)
}

#[tauri::command]
async fn repair_system_engine() -> Result<SystemEngineRepairReport, String> {
    if backend_ready() {
        return Ok(SystemEngineRepairReport {
            ready: true,
            restarted: false,
            port_occupied: false,
            port_owner_pid: None,
            message: "系统引擎运行正常，无需修复。".to_string(),
            log_path: backend_log_path().display().to_string(),
        });
    }

    stop_backend_process();
    thread::sleep(Duration::from_millis(800));

    if let Some(pid) = detect_port_owner_pid() {
        return Ok(SystemEngineRepairReport {
            ready: false,
            restarted: false,
            port_occupied: true,
            port_owner_pid: Some(pid),
            message: format!("系统引擎端口被其他进程占用，进程号 {pid}。请关闭占用程序后再点一键修复。"),
            log_path: backend_log_path().display().to_string(),
        });
    }

    {
        let mut guard = backend_child()
            .lock()
            .map_err(|_| "系统引擎进程锁获取失败".to_string())?;
        *guard = Some(spawn_backend_process()?);
    }

    for _ in 0..30 {
        if backend_ready() {
            return Ok(SystemEngineRepairReport {
                ready: true,
                restarted: true,
                port_occupied: false,
                port_owner_pid: None,
                message: "系统引擎已修复并重新启动。".to_string(),
                log_path: backend_log_path().display().to_string(),
            });
        }
        thread::sleep(Duration::from_secs(1));
    }

    Ok(SystemEngineRepairReport {
        ready: false,
        restarted: true,
        port_occupied: false,
        port_owner_pid: None,
        message: "系统引擎已尝试重启，但健康检查仍未通过，请导出日志给技术人员。".to_string(),
        log_path: backend_log_path().display().to_string(),
    })
}

#[tauri::command]
fn sync_service_state(service: String, active: bool) -> Result<ServiceStatePayload, String> {
    Ok(ServiceStatePayload { service, active })
}

fn main() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_notification::init())
        .invoke_handler(tauri::generate_handler![
            ensure_backend_started,
            get_device_id,
            repair_system_engine,
            sync_service_state
        ])
        .build(tauri::generate_context!())
        .expect("error while building tauri application");

    app.run(|_, event| {
        if let tauri::RunEvent::Exit = event {
            stop_backend_process();
        }
    });
}
