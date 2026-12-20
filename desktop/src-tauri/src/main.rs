//! GrabBox desktop — Tauri shell.
//!
//! One Rust backend driving the *standalone* yt-dlp / ffmpeg / deno binaries
//! shipped as sidecars (yt-dlp's official builds embed Python, so there is
//! nothing for the user to install). The web UI in `grabbox/web` talks to the
//! commands below through `window.__TAURI__.core.invoke` — the exact same
//! shapes the Python server returns over HTTP, so one UI serves both.

mod config;
mod engine;
mod fsys;
mod horse;
mod jobs;
mod torrent;

/// The shared core engine: the parts that are implemented identically
/// in Python (`grabbox/engine/`) and Kotlin (`work/engine/`).
///
/// The transfer loop itself still lives in `horse.rs`; this module
/// holds the pieces that engine grew out of - segment math and file
/// categories - so the three implementations can be checked against
/// each other.
pub mod core;

use config::Config;
use engine::Engine;
use jobs::Manager;
use serde_json::{json, Value};
use std::fs;
use std::sync::{Arc, Mutex};
use tauri::{Emitter, Manager as _};
use tauri_plugin_opener::OpenerExt;

pub struct AppState {
    engine: Engine,
    config: Arc<Config>,
    manager: Manager,
    torrents: Arc<torrent::TorrentManager>,
    app: tauri::AppHandle,
    /// A URL handed to a *second* instance (`grabbox <url>` or the extension),
    /// waiting for the window to pick it up.
    pending_url: Arc<Mutex<Option<String>>>,
}

// ---------------------------------------------------------------- commands

#[tauri::command]
async fn grabbox_health(state: tauri::State<'_, AppState>) -> Result<Value, String> {
    let engine = state.engine.clone();
    let cfg = state.config.clone();
    let app = state.app.clone();
    tauri::async_runtime::spawn_blocking(move || engine.health(&cfg, &app))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn grabbox_probe(
    state: tauri::State<'_, AppState>,
    url: String,
    cookies: Option<String>,
) -> Result<Value, String> {
    let engine = state.engine.clone();
    tauri::async_runtime::spawn_blocking(move || engine.probe(&url, cookies.as_deref()))
        .await
        .map_err(|e| e.to_string())?
        .map_err(|e| e)
}

#[tauri::command]
async fn grabbox_download(
    state: tauri::State<'_, AppState>,
    url: String,
    kind: Option<String>,
    quality: Option<String>,
    playlist: Option<bool>,
    dir: Option<String>,
    cookies: Option<String>,
    filename: Option<String>,
) -> Result<Value, String> {
    let engine = state.engine.clone();
    let cfg = state.config.clone();
    let manager = state.manager.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let job = manager.add(
            engine,
            cfg,
            &url,
            kind.as_deref().unwrap_or("file"),
            quality.as_deref(),
            playlist.unwrap_or(false),
            dir.as_deref(),
            cookies.as_deref(),
            filename.as_deref(),
        );
        Ok::<Value, String>(json!({ "job": job.snapshot() }))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
fn grabbox_jobs(state: tauri::State<'_, AppState>) -> Result<Value, String> {
    // Park finished torrents when the user hasn't opted into seeding. Fire
    // and forget; rows still report them as done (stats.finished wins).
    let seed_when_done = state.config.get_bool("torrent_seed_when_done");
    let mgr = state.torrents.clone();
    tauri::async_runtime::spawn(async move {
        mgr.stop_completed_seeding(seed_when_done).await;
    });
    let mut rows: Vec<Value> = state.manager.list().into_iter().map(|j| json!(j)).collect();
    rows.extend(state.torrents.snapshot());
    Ok(json!(rows))
}

#[tauri::command]
async fn grabbox_cancel(state: tauri::State<'_, AppState>, id: String) -> Result<Value, String> {
    if let Some(tid) = torrent::parse_torrent_id(&id) {
        let mgr = state.torrents.clone();
        return match mgr.pause(tid).await {
            Ok(_) => Ok(json!({ "ok": true })),
            Err(e) => Err(e),
        };
    }
    Ok(json!({ "ok": state.manager.cancel(&id) }))
}

#[tauri::command]
async fn grabbox_pause(state: tauri::State<'_, AppState>, id: String) -> Result<Value, String> {
    if let Some(tid) = torrent::parse_torrent_id(&id) {
        let mgr = state.torrents.clone();
        return match mgr.pause(tid).await {
            Ok(_) => Ok(json!({ "ok": true })),
            Err(e) => Err(e),
        };
    }
    Ok(json!({ "ok": state.manager.pause(&id) }))
}

#[tauri::command]
async fn grabbox_resume(
    state: tauri::State<'_, AppState>,
    id: String,
) -> Result<Value, String> {
    if let Some(tid) = torrent::parse_torrent_id(&id) {
        let mgr = state.torrents.clone();
        return match mgr.unpause(tid).await {
            Ok(_) => Ok(json!({ "ok": true })),
            Err(e) => Err(e),
        };
    }
    let engine = state.engine.clone();
    let cfg = state.config.clone();
    let manager = state.manager.clone();
    tauri::async_runtime::spawn_blocking(move || {
        Ok::<Value, String>(json!({ "ok": manager.resume(engine, cfg, &id) }))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn grabbox_download_batch(
    state: tauri::State<'_, AppState>,
    urls: Vec<String>,
) -> Result<Value, String> {
    let engine = state.engine.clone();
    let cfg = state.config.clone();
    let manager = state.manager.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let mut jobs = Vec::new();
        for url in &urls {
            let url = url.trim();
            if url.is_empty() {
                continue;
            }
            let job = manager.add(
                engine.clone(),
                cfg.clone(),
                url,
                "file",
                None,
                false,
                None,
                None,
                None,
            );
            jobs.push(job.snapshot());
        }
        Ok::<Value, String>(json!({ "jobs": jobs }))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn grabbox_torrent_add(
    state: tauri::State<'_, AppState>,
    magnet: String,
) -> Result<Value, String> {
    let dir = state.config.download_dir();
    state.torrents.add_magnet(&magnet, &dir).await
}

#[tauri::command]
async fn grabbox_torrent_add_file(
    state: tauri::State<'_, AppState>,
    data_b64: String,
) -> Result<Value, String> {
    let dir = state.config.download_dir();
    state.torrents.add_torrent_file(&data_b64, &dir).await
}

#[tauri::command]
async fn grabbox_torrent_inspect(
    state: tauri::State<'_, AppState>,
    magnet: String,
) -> Result<Value, String> {
    let dir = state.config.download_dir();
    // Magnet metadata can take a while to arrive from peers — cap the wait.
    match tokio::time::timeout(
        std::time::Duration::from_secs(90),
        state.torrents.inspect_magnet(&magnet, &dir),
    )
    .await
    {
        Ok(res) => res,
        Err(_) => Err("couldn't fetch the torrent's metadata in 90s — check the link".to_string()),
    }
}

#[tauri::command]
async fn grabbox_torrent_inspect_file(
    state: tauri::State<'_, AppState>,
    data_b64: String,
) -> Result<Value, String> {
    let dir = state.config.download_dir();
    state.torrents.inspect_torrent_file(&data_b64, &dir).await
}

#[tauri::command]
async fn grabbox_torrent_select(
    state: tauri::State<'_, AppState>,
    id: String,
    files: Vec<usize>,
) -> Result<Value, String> {
    let id = torrent::parse_torrent_id(&id).ok_or_else(|| "not a torrent job".to_string())?;
    state.torrents.select(id, files).await?;
    Ok(json!({ "ok": true }))
}

#[tauri::command]
async fn grabbox_torrent_discard(
    state: tauri::State<'_, AppState>,
    id: String,
) -> Result<Value, String> {
    if let Some(id) = torrent::parse_torrent_id(&id) {
        state.torrents.discard(id).await?;
    }
    Ok(json!({ "ok": true }))
}

#[tauri::command]
async fn grabbox_clear_jobs(state: tauri::State<'_, AppState>) -> Result<Value, String> {
    state.manager.clear_finished();
    state.torrents.clear_finished().await;
    Ok(json!({ "ok": true }))
}

#[tauri::command]
async fn grabbox_files(state: tauri::State<'_, AppState>) -> Result<Value, String> {
    let cfg = state.config.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let dir = cfg.download_dir();
        Ok::<Value, String>(json!({ "dir": dir, "files": fsys::list_files(&dir) }))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
fn grabbox_file_action(
    state: tauri::State<'_, AppState>,
    path: Option<String>,
    action: Option<String>,
) -> Result<Value, String> {
    let root = state.config.download_dir();
    let target = path.unwrap_or_else(|| root.clone());
    let action = action.unwrap_or_else(|| "reveal".to_string());
    let ok = match action.as_str() {
        "delete" => fsys::delete(&target, &root),
        "open" => fsys::open_file(&state.app, &target),
        _ => fsys::reveal(&state.app, &target),
    };
    Ok(json!({ "ok": ok }))
}

#[tauri::command]
fn grabbox_get_config(state: tauri::State<'_, AppState>) -> Result<Value, String> {
    Ok(state.config.to_json())
}

#[tauri::command]
fn grabbox_set_config(state: tauri::State<'_, AppState>, config: Value) -> Result<Value, String> {
    state.config.update(&config)?;
    // Torrent caps apply live to the running session (and at creation).
    let down = state.config.get_i64("torrent_download_kbps", 0).max(0) as u64;
    let up = state.config.get_i64("torrent_upload_kbps", 0).max(0) as u64;
    state.torrents.set_rate_limits(down, up);
    Ok(state.config.to_json())
}

#[tauri::command]
fn grabbox_clipboard(state: tauri::State<'_, AppState>) -> Result<Value, String> {
    use tauri_plugin_clipboard_manager::ClipboardExt;
    let watching = state.config.get_bool("watch_clipboard");
    let mut item: Value = Value::Null;
    if watching {
        if let Ok(text) = state.app.clipboard().read_text() {
            if let Some(url) = engine::first_url(&text) {
                let mut last = state.engine.last_clip.lock().unwrap();
                if last.as_deref() != Some(url.as_str()) {
                    *last = Some(url.clone());
                    item = json!({ "url": url });
                }
            }
        }
    }
    Ok(json!({ "item": item, "watching": watching }))
}

#[tauri::command]
async fn grabbox_update_ytdlp(state: tauri::State<'_, AppState>) -> Result<Value, String> {
    let engine = state.engine.clone();
    tauri::async_runtime::spawn_blocking(move || engine.update_ytdlp())
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn grabbox_pick_folder(state: tauri::State<'_, AppState>) -> Result<Value, String> {
    use tauri_plugin_dialog::DialogExt;
    let app = state.app.clone();
    // blocking_pick_folder blocks the calling thread until the portal/dialog
    // answers — keep it off the main thread and turn any failure (including a
    // panic inside the dialog backend) into an error string.
    let picked = tauri::async_runtime::spawn_blocking(move || {
        app.dialog()
            .file()
            .set_title("Choose where downloads go")
            .blocking_pick_folder()
    })
    .await
    .map_err(|e| format!("folder dialog failed: {e}"))?;
    match picked {
        Some(p) => {
            let raw = p.to_string();
            let dir = config::normalize_dir(&raw)?;
            Ok(Value::String(dir))
        }
        None => Ok(Value::Null),
    }
}

#[tauri::command]
fn grabbox_open_extension_folder(state: tauri::State<'_, AppState>) -> Result<Value, String> {
    Ok(json!({ "ok": fsys::open_extension_folder(&state.app) }))
}

/// Open the browser's extension page, so the onboarding tour can send
/// the user straight to where they load the extension.
///
/// Each browser keeps its extensions on its own page, and the page
/// differs between Chromium browsers and Firefox. We guess from the
/// browser the user actually has; the UI also offers a button that
/// opens the extension folder as a fallback, which always works.
#[tauri::command]
async fn grabbox_open_extension_page(state: tauri::State<'_, AppState>) -> Result<Value, String> {
    let app = state.app.clone();
    // Finding the browser asks the system a question, which can take a
    // moment. We do it off the UI thread so the window never stutters.
    let url = tauri::async_runtime::spawn_blocking(move || extension_page_for(&app))
        .await
        .map_err(|e| e.to_string())?;
    let opened = open_extension_url(&state.app, &url);
    Ok(json!({ "ok": opened, "url": url }))
}

/// Hand a URL to the browser.
///
/// The opener plugin only lets through the schemes it knows, and the
/// pages we want here (`chrome://extensions`,
/// `about:debugging#/runtime/this-firefox`) are not among them. So we
/// ask the plugin first and, when it refuses, give the URL to the
/// operating system, which always knows how to open it.
fn open_extension_url(app: &tauri::AppHandle, url: &str) -> bool {
    if app
        .opener()
        .open_url(url.to_string(), None::<&str>)
        .map(|_| true)
        .unwrap_or(false)
    {
        return true;
    }
    open_with_system(url)
}

/// Give a URL to the desktop's default handler.
///
/// On Linux and BSD this is `xdg-open`; on macOS it is `open`; on
/// Windows it is `rundll32 url.dll,FileProtocolHandler`.
///
/// The Windows path deliberately avoids `cmd`. `cmd /C` parses whatever
/// follows as a command line, so a URL that contains `&`, `|` or `%`
/// would be broken apart or expanded - and a quote that arrives in its
/// own argument stays a literal character, so quoting it does not
/// help either. `rundll32` is handed the URL as one plain argument and
/// passes it to the same default handler the shell would have used.
fn open_with_system(url: &str) -> bool {
    if cfg!(target_os = "windows") {
        return std::process::Command::new("rundll32.exe")
            .args(["url.dll,FileProtocolHandler", url])
            .spawn()
            .map(|_| true)
            .unwrap_or(false);
    }
    let program = if cfg!(target_os = "macos") { "open" } else { "xdg-open" };
    std::process::Command::new(program)
        .arg(url)
        .spawn()
        .map(|_| true)
        .unwrap_or(false)
}

/// The extension page of the browser GrabBox is running in.
///
/// Tauri does not tell us which browser that is, so this looks at the
/// default browser's name in the system's browser list. When it cannot
/// tell, the Chromium page is the better guess: it is what most
/// people have, and the Firefox page is one click away in the tour.
fn extension_page_for(app: &tauri::AppHandle) -> String {
    let name = default_browser_name(app).unwrap_or_default();
    let lower = name.to_lowercase();
    if lower.contains("firefox") {
        "about:debugging#/runtime/this-firefox".to_string()
    } else {
        "chrome://extensions".to_string()
    }
}

/// The name of the system's default browser, if we can find it.
///
/// Each OS records the default browser in its own place. We read the
/// usual spots and look for a browser we recognise. When we cannot
/// tell, the caller falls back to the Chromium page.
fn default_browser_name(_app: &tauri::AppHandle) -> Option<String> {
    // Windows: the shell writes the chosen browser's ProgID under
    // "UserChoice". The ProgID names the browser ("FirefoxURL-...",
    // "MSEdgeHTM", "ChromeHTML"), which is all we need.
    if cfg!(target_os = "windows") {
        if let Some(name) = windows_default_browser() {
            return Some(name);
        }
    }

    let home = std::env::var("HOME")
        .or_else(|_| std::env::var("USERPROFILE"))
        .ok()?;

    // Linux and BSD: the desktop entry's "browser" preference.
    let mimeapps = std::path::Path::new(&home).join(".config/mimeapps.list");
    if let Ok(text) = fs::read_to_string(&mimeapps) {
        for line in text.lines() {
            if !line.starts_with("x-scheme-handler/http") {
                continue;
            }
            if let Some(name) = line.split(';').next() {
                let name = name.trim();
                if name.contains("firefox") {
                    return Some("firefox".to_string());
                }
                if name.contains("chrom") || name.contains("edge") {
                    return Some(name.to_string());
                }
            }
        }
    }

    // macOS: the default handler for web URLs.
    let plist = std::path::Path::new(&home).join(
        "Library/Preferences/com.apple.LaunchServices/com.apple.launchservices.secure.plist",
    );
    if let Ok(bytes) = fs::read(&plist) {
        let text = String::from_utf8_lossy(&bytes).to_lowercase();
        if text.contains("firefox") {
            return Some("firefox".to_string());
        }
    }

    None
}

/// The default browser on Windows, read from the shell's own setting.
///
/// The shell keeps the choice under
/// "UserChoice\\UrlAssociations\\http" as a ProgID. We read it with
/// `reg query`, which is present on every Windows install, so the
/// desktop build does not need a registry crate.
#[cfg(target_os = "windows")]
fn windows_default_browser() -> Option<String> {
    let key = r"HKCU\Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice";
    let out = std::process::Command::new("reg")
        .args(["query", key, "/v", "ProgId"])
        .output()
        .ok()?;
    if !out.status.success() {
        return None;
    }
    let text = String::from_utf8_lossy(&out.stdout).to_lowercase();
    if text.contains("firefox") {
        return Some("firefox".to_string());
    }
    if text.contains("msedge") || text.contains("edge") {
        return Some("edge".to_string());
    }
    if text.contains("brave") {
        return Some("brave".to_string());
    }
    if text.contains("chrome") {
        return Some("chrome".to_string());
    }
    None
}

/// Not Windows: there is no registry to read.
#[cfg(not(target_os = "windows"))]
fn windows_default_browser() -> Option<String> {
    None
}

/// The UI polls this once at startup (and listens for `grab-url` events after).
#[tauri::command]
fn grabbox_take_pending_url(state: tauri::State<'_, AppState>) -> Result<Value, String> {
    let url = state.pending_url.lock().unwrap().take();
    match url {
        Some(u) => Ok(json!({ "url": u })),
        None => Ok(json!({ "url": Value::Null })),
    }
}

// ------------------------------------------------------------- tray etc. --

fn show_main_window(app: &tauri::AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.unminimize();
        let _ = win.show();
        let _ = win.set_focus();
    }
}

fn setup_tray(app: &tauri::AppHandle) -> Result<(), Box<dyn std::error::Error>> {
    use tauri::menu::{Menu, MenuItem};
    use tauri::tray::{MouseButton, TrayIconBuilder, TrayIconEvent};

    let show = MenuItem::with_id(app, "show", "Show GrabBox", true, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&show, &quit])?;

    let mut tray = TrayIconBuilder::with_id("main-tray").menu(&menu);
    if let Some(icon) = app.default_window_icon().cloned() {
        tray = tray.icon(icon);
    }
    tray.on_menu_event(|app, event| match event.id.as_ref() {
        "show" => show_main_window(app),
        "quit" => app.exit(0),
        _ => {}
    })
    .on_tray_icon_event(|tray, event| {
        if let TrayIconEvent::DoubleClick {
            button: MouseButton::Left,
            ..
        } = event
        {
            show_main_window(tray.app_handle());
        }
    })
    .build(app)?;
    Ok(())
}

// ------------------------------------------------------------------- main

pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, args, _cwd| {
            // Second launch: forward the URL (if any) to the running window.
            show_main_window(app);
            if let Some(url) = args.iter().find_map(|a| engine::first_url_arg(a)) {
                if let Some(state) = app.try_state::<AppState>() {
                    *state.pending_url.lock().unwrap() = Some(url.clone());
                }
                let _ = app.emit("grab-url", url);
            }
        }))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_clipboard_manager::init())
        .plugin(tauri_plugin_notification::init())
        .setup(|app| {
            let engine = Engine::new(app.handle());
            let config = Arc::new(Config::load());
            let manager = Manager::new(
                config.get_i64("concurrency", 2).max(1) as usize,
                Some(app.handle().clone()),
            );
            let torrents = Arc::new(torrent::TorrentManager::new());
            // Warm-restore previously persisted torrents, but only for users
            // who actually have torrent state on disk.
            if torrent::TorrentManager::has_persisted_state() {
                let warm = torrents.clone();
                tauri::async_runtime::spawn(async move {
                    warm.ensure_session().await;
                });
            }
            let pending_url = Arc::new(Mutex::new(
                std::env::args().find_map(|a| engine::first_url_arg(&a)),
            ));
            app.manage(AppState {
                engine,
                config,
                manager,
                torrents,
                app: app.handle().clone(),
                pending_url,
            });

            setup_tray(app.handle())?;

            // Close button hides to the tray instead of killing downloads.
            if let Some(win) = app.get_webview_window("main") {
                let hide_window = win.clone();
                win.on_window_event(move |event| {
                    if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                        let _ = hide_window.hide();
                        api.prevent_close();
                    }
                });
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            grabbox_health,
            grabbox_probe,
            grabbox_download,
            grabbox_jobs,
            grabbox_cancel,
            grabbox_pause,
            grabbox_resume,
            grabbox_download_batch,
            grabbox_clear_jobs,
            grabbox_files,
            grabbox_file_action,
            grabbox_get_config,
            grabbox_set_config,
            grabbox_clipboard,
            grabbox_update_ytdlp,
            grabbox_pick_folder,
            grabbox_open_extension_folder,
            grabbox_open_extension_page,
            grabbox_take_pending_url,
            grabbox_torrent_add,
            grabbox_torrent_add_file,
            grabbox_torrent_inspect,
            grabbox_torrent_inspect_file,
            grabbox_torrent_select,
            grabbox_torrent_discard,
        ])
        .run(tauri::generate_context!())
        .expect("error while running GrabBox");
}

fn main() {
    run();
}
