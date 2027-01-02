#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

use tao::event::{Event, WindowEvent};
use tao::event_loop::{ControlFlow, EventLoopBuilder};
use tao::window::{Icon, Theme, WindowBuilder};
use wry::WebViewBuilder;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Debug)]
enum UserEvent {
    BackendReady(String),
    BackendFailed(String),
    DragWindow,
    MinimizeWindow,
    MaximizeWindow,
    CloseWindow,
    ApplyUpdate,
    UpdateFailed(String),
}

fn pick_free_port() -> u16 {
    TcpListener::bind("127.0.0.1:0")
        .expect("Failed to bind ephemeral port")
        .local_addr()
        .expect("Failed to read local_addr")
        .port()
}

fn find_repo_src(start: &Path) -> Option<PathBuf> {
    let mut cur = Some(start);
    while let Some(dir) = cur {
        let candidate = dir.join("src").join("harness").join("cli.py");
        if candidate.is_file() {
            return Some(dir.join("src"));
        }
        let nested = dir.join("micro-harness").join("src").join("harness").join("cli.py");
        if nested.is_file() {
            return Some(dir.join("micro-harness").join("src"));
        }
        cur = dir.parent();
    }
    None
}

fn spawn_backend(port: u16) -> Result<Child, String> {
    let exe_dir = std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(|d| d.to_path_buf()))
        .unwrap_or_else(|| PathBuf::from("."));

    let port_str = port.to_string();

    // 1. Prefer bundled sidecar next to ZeroHarness.exe if present (--onedir or --onefile)
    let sidecars = [
        exe_dir.join("zeroharness-server").join("zeroharness-server.exe"),
        exe_dir.join("zeroharness-server.exe"),
    ];
    for sidecar in sidecars {
        if sidecar.is_file() {
            let mut cmd = Command::new(&sidecar);
            cmd.args(["web", "--no-open", "--port", &port_str])
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::piped());
            #[cfg(windows)]
            cmd.creation_flags(CREATE_NO_WINDOW);
            if let Ok(child) = cmd.spawn() {
                return Ok(child);
            }
        }
    }

    // 2. Try local repo checkout (src/harness/cli.py) via python
    let cwd = std::env::current_dir().unwrap_or_else(|_| exe_dir.clone());
    let repo_src = find_repo_src(&exe_dir).or_else(|| find_repo_src(&cwd));

    let python_bins = ["python", "py"];
    for py in python_bins {
        let mut cmd = Command::new(py);
        if py == "py" {
            cmd.arg("-3");
        }
        cmd.args(["-m", "harness.cli", "web", "--no-open", "--port", &port_str])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::piped());
        if let Some(ref src_dir) = repo_src {
            cmd.env("PYTHONPATH", src_dir);
        }
        #[cfg(windows)]
        cmd.creation_flags(CREATE_NO_WINDOW);
        if let Ok(child) = cmd.spawn() {
            return Ok(child);
        }
    }

    // 3. Fallback to installed `zeroharness` CLI on PATH
    let mut cmd = Command::new("zeroharness");
    cmd.args(["web", "--no-open", "--port", &port_str])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::piped());
    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);
    cmd.spawn()
        .map_err(|e| format!("Failed to start ZeroHarness backend (python/zeroharness): {e}"))
}

fn wait_for_health(
    port: u16,
    timeout: Duration,
    child_holder: &Arc<Mutex<Option<Child>>>,
) -> Result<(), String> {
    let start = Instant::now();
    let addr = format!("127.0.0.1:{port}");
    let sock_addr: std::net::SocketAddr = addr.parse().unwrap();
    while start.elapsed() < timeout {
        if let Some(ref mut child) = *child_holder.lock().unwrap() {
            if let Ok(Some(status)) = child.try_wait() {
                let mut err_txt = String::new();
                if let Some(mut stderr) = child.stderr.take() {
                    let _ = stderr.read_to_string(&mut err_txt);
                }
                return Err(format!(
                    "ZeroHarness backend exited early ({status}).\n{}",
                    err_txt.trim()
                ));
            }
        }
        if let Ok(mut stream) = TcpStream::connect_timeout(&sock_addr, Duration::from_millis(300)) {
            let _ = stream.set_read_timeout(Some(Duration::from_millis(500)));
            let req = format!("GET /health HTTP/1.1\r\nHost: {addr}\r\nConnection: close\r\n\r\n");
            if stream.write_all(req.as_bytes()).is_ok() {
                let mut buf = [0u8; 512];
                if let Ok(n) = stream.read(&mut buf) {
                    let s = String::from_utf8_lossy(&buf[..n]);
                    if s.contains("200") {
                        return Ok(());
                    }
                }
            }
        }
        std::thread::sleep(Duration::from_millis(120));
    }
    Err("ZeroHarness backend timed out on /health.".to_string())
}

fn splash_html() -> &'static str {
    r#"<!doctype html>
<html>
<head>
<meta charset="utf-8" />
<style>
  html, body {
    margin: 0; height: 100%; background: #18181b; color: #f4f4f6;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    display: flex; align-items: center; justify-content: center;
  }
  .wrap { text-align: center; }
  .title { font-family: "JetBrains Mono", Consolas, monospace; font-size: 26px; font-weight: 600; letter-spacing: -0.03em; }
  .title span { color: #8b8b96; font-weight: 400; }
  .sub { margin-top: 10px; font-size: 13px; color: #8b8b96; }
</style>
</head>
<body>
  <div class="wrap">
    <div class="title">zero<span>harness</span></div>
    <div class="sub">Starting local runtime...</div>
  </div>
</body>
</html>"#
}

fn open_external(url: &str) {
    #[cfg(windows)]
    {
        let mut cmd = Command::new("cmd");
        cmd.args(["/C", "start", "", url])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        cmd.creation_flags(CREATE_NO_WINDOW);
        let _ = cmd.spawn();
    }
}

fn load_window_icon() -> Option<Icon> {
    let rgba = include_bytes!("../assets/icon.rgba");
    Icon::from_rgba(rgba.to_vec(), 64, 64).ok()
}

fn main() {
    let port = pick_free_port();
    let base_url = format!("http://127.0.0.1:{port}");

    let event_loop = EventLoopBuilder::<UserEvent>::with_user_event().build();
    let proxy = event_loop.create_proxy();

    let mut wb = WindowBuilder::new()
        .with_title("ZeroHarness")
        .with_inner_size(tao::dpi::LogicalSize::new(1280.0, 820.0))
        .with_min_inner_size(tao::dpi::LogicalSize::new(820.0, 560.0))
        .with_decorations(false)
        .with_theme(Some(Theme::Dark));
    if let Some(icon) = load_window_icon() {
        wb = wb.with_window_icon(Some(icon));
    }
    let window = wb.build(&event_loop).expect("Failed to create window");

    let base_url_nav = base_url.clone();
    let ipc_proxy = event_loop.create_proxy();
    let upd_proxy_base = event_loop.create_proxy();
    let webview = WebViewBuilder::new()
        .with_background_color((24, 24, 27, 255))
        .with_html(splash_html())
        .with_initialization_script("window.__ZH_DESKTOP__ = true;")
        .with_ipc_handler(move |req| {
            match req.body().as_str() {
                "drag" => { let _ = ipc_proxy.send_event(UserEvent::DragWindow); }
                "minimize" => { let _ = ipc_proxy.send_event(UserEvent::MinimizeWindow); }
                "maximize" => { let _ = ipc_proxy.send_event(UserEvent::MaximizeWindow); }
                "close" => { let _ = ipc_proxy.send_event(UserEvent::CloseWindow); }
                "apply-update" => { let _ = ipc_proxy.send_event(UserEvent::ApplyUpdate); }
                _ => {}
            }
        })
        .with_devtools(cfg!(debug_assertions))
        .with_new_window_req_handler(move |url| {
            if url.starts_with(&base_url_nav) {
                true
            } else {
                open_external(&url);
                false
            }
        })
        .build(&window)
        .expect("Failed to create WebView2");

    let child_holder: Arc<Mutex<Option<Child>>> = Arc::new(Mutex::new(None));
    let child_bg = Arc::clone(&child_holder);
    let ready_url = base_url.clone();

    std::thread::spawn(move || match spawn_backend(port) {
        Ok(child) => {
            *child_bg.lock().unwrap() = Some(child);
            match wait_for_health(port, Duration::from_secs(30), &child_bg) {
                Ok(()) => {
                    let _ = proxy.send_event(UserEvent::BackendReady(ready_url));
                }
                Err(err) => {
                    let _ = proxy.send_event(UserEvent::BackendFailed(err));
                }
            }
        }
        Err(err) => {
            let _ = proxy.send_event(UserEvent::BackendFailed(err));
        }
    });

    event_loop.run(move |event, _, control_flow| {
        *control_flow = ControlFlow::Wait;
        match event {
            Event::UserEvent(UserEvent::BackendReady(url)) => {
                let _ = webview.load_url(&url);
            }
            Event::UserEvent(UserEvent::BackendFailed(msg)) => {
                let escaped = msg.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;");
                let html = format!(
                    "<html><body style='background:#18181b;color:#f4f4f6;font-family:sans-serif;padding:40px'><h2>Failed to start ZeroHarness</h2><pre style='color:#f87171'>{escaped}</pre></body></html>"
                );
                let _ = webview.load_html(&html);
            }
            Event::UserEvent(UserEvent::DragWindow) => {
                let _ = window.drag_window();
            }
            Event::UserEvent(UserEvent::MinimizeWindow) => {
                window.set_minimized(true);
            }
            Event::UserEvent(UserEvent::MaximizeWindow) => {
                window.set_maximized(!window.is_maximized());
            }
            Event::UserEvent(UserEvent::CloseWindow) => {
                if let Some(mut child) = child_holder.lock().unwrap().take() {
                    let _ = child.kill();
                    let _ = child.wait();
                }
                *control_flow = ControlFlow::Exit;
            }
            Event::UserEvent(UserEvent::UpdateFailed(msg)) => {
                let json_msg = format!("{:?}", msg);
                let js = format!("window.dispatchEvent(new CustomEvent('zh-update-failed', {{ detail: {json_msg} }}));");
                let _ = webview.evaluate_script(&js);
            }
            Event::UserEvent(UserEvent::ApplyUpdate) => {
                let upd_proxy = upd_proxy_base.clone();
                std::thread::spawn(move || {
                    let setup_path = std::env::temp_dir().join("ZeroHarnessSetup.exe");
                    let setup_str = setup_path.to_string_lossy().to_string();
                    let url = "https://github.com/zeroharness-ai/zeroharness/releases/latest/download/ZeroHarnessSetup.exe";
                    let mut dl = Command::new("curl.exe");
                    dl.args(["-L", "-f", "-s", "-S", "-o", &setup_str, url])
                        .stdin(Stdio::null())
                        .stdout(Stdio::null())
                        .stderr(Stdio::piped());
                    #[cfg(windows)]
                    dl.creation_flags(CREATE_NO_WINDOW);
                    match dl.output() {
                        Ok(out) if out.status.success() && setup_path.metadata().map(|m| m.len() > 1_000_000).unwrap_or(false) => {
                            let exe_path = std::env::current_exe()
                                .ok()
                                .map(|p| p.to_string_lossy().to_string())
                                .unwrap_or_else(|| r"$env:LOCALAPPDATA\Programs\ZeroHarness\ZeroHarness.exe".to_string());
                            let script = format!(
                                "Start-Sleep -Milliseconds 1200; Start-Process -FilePath '{}' -ArgumentList '/S' -Wait; Start-Process -FilePath '{}'",
                                setup_str.replace('\'', "''"),
                                exe_path.replace('\'', "''")
                            );
                            let mut handoff = Command::new("powershell");
                            handoff
                                .args(["-NoProfile", "-WindowStyle", "Hidden", "-Command", &script])
                                .stdin(Stdio::null())
                                .stdout(Stdio::null())
                                .stderr(Stdio::null());
                            #[cfg(windows)]
                            handoff.creation_flags(CREATE_NO_WINDOW);
                            if handoff.spawn().is_ok() {
                                let _ = upd_proxy.send_event(UserEvent::CloseWindow);
                            } else {
                                let _ = upd_proxy.send_event(UserEvent::UpdateFailed("Failed to launch installer handoff.".to_string()));
                            }
                        }
                        Ok(out) => {
                            let err = String::from_utf8_lossy(&out.stderr).trim().to_string();
                            let _ = upd_proxy.send_event(UserEvent::UpdateFailed(
                                if err.is_empty() { "Failed to download ZeroHarnessSetup.exe.".to_string() } else { err }
                            ));
                        }
                        Err(e) => {
                            let _ = upd_proxy.send_event(UserEvent::UpdateFailed(format!("Download error: {e}")));
                        }
                    }
                });
            }
            Event::WindowEvent {
                event: WindowEvent::CloseRequested,
                ..
            } => {
                if let Some(mut child) = child_holder.lock().unwrap().take() {
                    let _ = child.kill();
                    let _ = child.wait();
                }
                *control_flow = ControlFlow::Exit;
            }
            Event::LoopDestroyed => {
                if let Some(mut child) = child_holder.lock().unwrap().take() {
                    let _ = child.kill();
                    let _ = child.wait();
                }
            }
            _ => {}
        }
    });
}
