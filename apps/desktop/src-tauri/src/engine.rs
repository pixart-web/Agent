//! Starts the Kiko services on this Mac when the app is configured for a local server.
//!
//! `scripts/local/kiko-local.sh start` records its own location in `local-engine.json` in the
//! app config directory. When the local server does not answer, the UI asks the shell to run
//! that same script with the fixed argument `start`. The UI sends no path and no arguments,
//! and nothing runs when the app points to a remote server.

use std::fs::File;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Manager, State};
use url::Url;

use crate::api::ApiClient;

const ENGINE_FILE: &str = "local-engine.json";
const ENGINE_SCRIPT: &str = "kiko-local.sh";
const ENGINE_LOG: &str = "engine.log";
/// Apps opened from Finder get a minimal PATH; the services come from Homebrew.
const ENGINE_PATH: &str =
    "/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin";

#[derive(Debug, Serialize, Deserialize)]
struct EngineFile {
    script: PathBuf,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
#[serde(tag = "state", rename_all = "snake_case")]
pub enum EngineStatus {
    /// Remote server, or no local engine on this Mac.
    Unavailable,
    /// The engine lives on a disk that is not connected.
    DiskMissing {
        disk: String,
    },
    Starting,
    /// The start script finished successfully.
    Started,
    Failed {
        detail: String,
    },
}

#[derive(Default)]
pub struct Engine {
    child: Mutex<Option<Child>>,
}

pub fn is_loopback(url: &Url) -> bool {
    matches!(
        url.host_str(),
        Some("localhost" | "127.0.0.1" | "[::1]" | "::1")
    )
}

/// The registered script, if the file names a `kiko-local.sh` by absolute path.
pub fn registered_script(config_dir: &Path) -> Option<PathBuf> {
    let text = std::fs::read_to_string(config_dir.join(ENGINE_FILE)).ok()?;
    let script = serde_json::from_str::<EngineFile>(&text).ok()?.script;
    let valid =
        script.is_absolute() && script.file_name().and_then(|n| n.to_str()) == Some(ENGINE_SCRIPT);
    valid.then_some(script)
}

/// Name of the external disk a path lives on, when that disk is not mounted.
pub fn missing_disk(script: &Path) -> Option<String> {
    let name = script
        .strip_prefix("/Volumes")
        .ok()?
        .components()
        .next()?
        .as_os_str();
    (!Path::new("/Volumes").join(name).is_dir()).then(|| name.to_string_lossy().into_owned())
}

/// Last line the script wrote: its own error message when it stops early.
pub fn last_line(text: &str) -> String {
    text.lines()
        .rev()
        .map(str::trim)
        .find(|line| !line.is_empty())
        .unwrap_or_default()
        .chars()
        .take(300)
        .collect()
}

fn spawn(script: &Path, log: &Path) -> std::io::Result<Child> {
    if let Some(dir) = log.parent() {
        std::fs::create_dir_all(dir)?;
    }
    // A file, not a pipe: the services must survive the app being closed.
    let out = File::create(log)?;
    let err = out.try_clone()?;
    Command::new("/usr/bin/env")
        .arg("bash")
        .arg(script)
        .arg("start")
        .env("PATH", ENGINE_PATH)
        .env("LANG", "en_US.UTF-8")
        .current_dir("/")
        .stdin(Stdio::null())
        .stdout(out)
        .stderr(err)
        .spawn()
}

impl Engine {
    /// Start the script, unless a start from this app is still running.
    pub fn start(&self, script: &Path, log: &Path) -> EngineStatus {
        let mut slot = self.child.lock().expect("engine lock");
        if let Some(child) = slot.as_mut() {
            if matches!(child.try_wait(), Ok(None)) {
                return EngineStatus::Starting;
            }
        }
        match spawn(script, log) {
            Ok(child) => {
                *slot = Some(child);
                EngineStatus::Starting
            }
            Err(error) => EngineStatus::Failed {
                detail: error.to_string(),
            },
        }
    }

    pub fn status(&self, log: &Path) -> EngineStatus {
        let mut slot = self.child.lock().expect("engine lock");
        let Some(child) = slot.as_mut() else {
            return EngineStatus::Unavailable;
        };
        match child.try_wait() {
            Ok(None) => EngineStatus::Starting,
            Ok(Some(code)) if code.success() => EngineStatus::Started,
            Ok(Some(_)) => EngineStatus::Failed {
                detail: last_line(&std::fs::read_to_string(log).unwrap_or_default()),
            },
            Err(error) => EngineStatus::Failed {
                detail: error.to_string(),
            },
        }
    }
}

fn log_path(app: &AppHandle) -> Result<PathBuf, String> {
    let dir = app.path().app_log_dir().map_err(|e| e.to_string())?;
    Ok(dir.join(ENGINE_LOG))
}

/// Start the services on this Mac. Takes no input from the UI.
#[tauri::command]
pub async fn start_local_engine(
    app: AppHandle,
    client: State<'_, ApiClient>,
    engine: State<'_, Engine>,
) -> Result<EngineStatus, String> {
    if !is_loopback(&client.base_url().await) {
        return Ok(EngineStatus::Unavailable);
    }
    let dir = app.path().app_config_dir().map_err(|e| e.to_string())?;
    let Some(script) = registered_script(&dir) else {
        return Ok(EngineStatus::Unavailable);
    };
    if let Some(disk) = missing_disk(&script) {
        return Ok(EngineStatus::DiskMissing { disk });
    }
    Ok(engine.start(&script, &log_path(&app)?))
}

#[tauri::command]
pub async fn local_engine_status(
    app: AppHandle,
    engine: State<'_, Engine>,
) -> Result<EngineStatus, String> {
    Ok(engine.status(&log_path(&app)?))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp_dir(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("kiko-engine-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn finished(engine: &Engine, log: &Path) -> EngineStatus {
        for _ in 0..200 {
            let status = engine.status(log);
            if status != EngineStatus::Starting {
                return status;
            }
            std::thread::sleep(std::time::Duration::from_millis(25));
        }
        panic!("the script did not finish");
    }

    #[test]
    fn only_loopback_servers_have_a_local_engine() {
        for (url, expected) in [
            ("http://localhost:8000", true),
            ("http://127.0.0.1:8000", true),
            ("https://kiko.example.com", false),
            ("https://localhost.example.com", false),
        ] {
            assert_eq!(is_loopback(&Url::parse(url).unwrap()), expected, "{url}");
        }
    }

    #[test]
    fn only_the_kiko_script_is_accepted() {
        let dir = temp_dir("register");
        assert_eq!(registered_script(&dir), None);
        for (script, accepted) in [
            ("/Volumes/Disk/Kiko/scripts/local/kiko-local.sh", true),
            ("scripts/local/kiko-local.sh", false),
            ("/bin/sh", false),
        ] {
            let body = serde_json::json!({ "script": script }).to_string();
            std::fs::write(dir.join(ENGINE_FILE), body).unwrap();
            assert_eq!(registered_script(&dir).is_some(), accepted, "{script}");
        }
        std::fs::write(dir.join(ENGINE_FILE), "not json").unwrap();
        assert_eq!(registered_script(&dir), None);
        std::fs::remove_dir_all(dir).ok();
    }

    #[test]
    fn names_the_disk_that_is_not_connected() {
        let script = Path::new("/Volumes/No Such Kiko Disk/Agent/kiko-local.sh");
        assert_eq!(missing_disk(script).as_deref(), Some("No Such Kiko Disk"));
        assert_eq!(missing_disk(Path::new("/Users/x/kiko-local.sh")), None);
    }

    #[test]
    fn runs_the_script_with_start_and_reports_the_result() {
        let dir = temp_dir("run");
        let script = dir.join(ENGINE_SCRIPT);
        let log = dir.join("logs/engine.log");
        let engine = Engine::default();
        assert_eq!(engine.status(&log), EngineStatus::Unavailable);

        std::fs::write(&script, "[ \"$1\" = start ] && echo ok\n").unwrap();
        assert_eq!(engine.start(&script, &log), EngineStatus::Starting);
        assert_eq!(finished(&engine, &log), EngineStatus::Started);

        std::fs::write(&script, "echo one\necho 'port busy' >&2\nexit 1\n").unwrap();
        engine.start(&script, &log);
        assert_eq!(
            finished(&engine, &log),
            EngineStatus::Failed {
                detail: "port busy".into()
            }
        );
        std::fs::remove_dir_all(dir).ok();
    }
}
