//! Starts the Kiko services on this Mac when the app is configured for a local server.
//!
//! `scripts/local/kiko-local.sh start` records its own location in `local-engine.json` in the
//! app config directory. When the local server does not answer, the UI asks the shell to run
//! that same script with the fixed argument `start`. The UI sends no path and no arguments,
//! and nothing runs when the app points to a remote server.
//!
//! The script does not run as a child of the app. When an app is closed from the Dock, macOS
//! also terminates every process that belongs to it, which stopped the services. launchd
//! runs this same executable with `ENGINE_ARG` instead; that short-lived helper runs the
//! script, writes its exit code to `engine.exit` and ends, leaving the services on their own.

use std::fs::File;
use std::path::{Path, PathBuf};
use std::process::{Command, ExitStatus, Stdio};
use std::sync::Mutex;

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Manager, State};
use url::Url;

use crate::api::ApiClient;

const ENGINE_FILE: &str = "local-engine.json";
const ENGINE_SCRIPT: &str = "kiko-local.sh";
const ENGINE_LOG: &str = "engine.log";
const ENGINE_EXIT: &str = "engine.exit";
const ENGINE_JOB: &str = "engine-job.plist";
const ENGINE_LABEL: &str = "pt.pixart.kiko.engine";
const APP_ID: &str = "pt.pixart.kiko";
/// Runs the helper instead of the app window.
pub const ENGINE_ARG: &str = "--start-local-engine";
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

/// Process id of the helper started by this app, if any.
#[derive(Default)]
pub struct Engine {
    helper: Mutex<Option<u32>>,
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

/// Run the script to the end and record its exit code next to the log.
fn run_script(script: &Path, log: &Path) -> std::io::Result<ExitStatus> {
    if let Some(dir) = log.parent() {
        std::fs::create_dir_all(dir)?;
    }
    // A file, not a pipe: the services keep writing after this process ends.
    let out = File::create(log)?;
    let err = out.try_clone()?;
    let status = Command::new("/usr/bin/env")
        .arg("bash")
        .arg(script)
        .arg("start")
        .env("PATH", ENGINE_PATH)
        .env("LANG", "en_US.UTF-8")
        .current_dir("/")
        .stdin(Stdio::null())
        .stdout(out)
        .stderr(err)
        .status()?;
    std::fs::write(
        log.with_file_name(ENGINE_EXIT),
        status.code().unwrap_or(1).to_string(),
    )?;
    Ok(status)
}

/// Entry point of the helper. Reads the same registry file as the app and takes no path.
pub fn run_helper() -> i32 {
    let Some(library) = std::env::var_os("HOME").map(|home| PathBuf::from(home).join("Library"))
    else {
        return 1;
    };
    let Some(script) = registered_script(&library.join("Application Support").join(APP_ID)) else {
        return 1;
    };
    let log = library.join("Logs").join(APP_ID).join(ENGINE_LOG);
    match run_script(&script, &log) {
        Ok(status) => status.code().unwrap_or(1),
        Err(_) => 1,
    }
}

/// launchd job for the helper. It is loaded on request and never runs at login.
pub fn job_plist(executable: &Path) -> String {
    let executable = executable
        .to_string_lossy()
        .replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;");
    format!(
        r#"<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{ENGINE_LABEL}</string>
  <key>ProgramArguments</key>
  <array><string>{executable}</string><string>{ENGINE_ARG}</string></array>
  <key>AbandonProcessGroup</key><true/>
  <key>ProcessType</key><string>Interactive</string>
</dict>
</plist>
"#
    )
}

fn run_tool(program: &str, args: &[&str]) -> Result<String, String> {
    let output = Command::new(program)
        .args(args)
        .stdin(Stdio::null())
        .output()
        .map_err(|e| e.to_string())?;
    if output.status.success() {
        Ok(String::from_utf8_lossy(&output.stdout).trim().to_string())
    } else {
        Err(last_line(&String::from_utf8_lossy(&output.stderr)))
    }
}

/// Load the job (again when the app moved) and start it. Returns the helper's process id.
fn launch_helper(config_dir: &Path) -> Result<u32, String> {
    let executable = std::env::current_exe().map_err(|e| e.to_string())?;
    let plist = config_dir.join(ENGINE_JOB);
    let wanted = job_plist(&executable);
    let domain = format!("gui/{}", run_tool("/usr/bin/id", &["-u"])?);
    let job = format!("{domain}/{ENGINE_LABEL}");
    let loaded = run_tool("/bin/launchctl", &["print", &job]).is_ok();
    let current = std::fs::read_to_string(&plist).is_ok_and(|text| text == wanted);
    if !(loaded && current) {
        if loaded {
            run_tool("/bin/launchctl", &["bootout", &job])?;
        }
        std::fs::write(&plist, wanted).map_err(|e| e.to_string())?;
        let path = plist.to_string_lossy();
        run_tool("/bin/launchctl", &["bootstrap", &domain, &path])?;
    }
    let started = run_tool("/bin/launchctl", &["kickstart", "-p", &job])?;
    helper_pid(&started).ok_or_else(|| format!("launchctl: {started}"))
}

/// `kickstart -p` prints the process id, alone or after a label.
pub fn helper_pid(output: &str) -> Option<u32> {
    output.split_whitespace().last()?.parse().ok()
}

fn is_running(pid: u32) -> bool {
    run_tool("/bin/kill", &["-0", &pid.to_string()]).is_ok()
}

/// State from the exit code the helper wrote, or from whether it is still running.
fn read_status(log: &Path, running: impl Fn() -> bool) -> EngineStatus {
    let exit = || std::fs::read_to_string(log.with_file_name(ENGINE_EXIT)).ok();
    let code = match exit() {
        Some(code) => Some(code),
        None if running() => return EngineStatus::Starting,
        // It may have finished between the two checks.
        None => exit(),
    };
    if code.as_deref() == Some("0") {
        return EngineStatus::Started;
    }
    EngineStatus::Failed {
        detail: last_line(&std::fs::read_to_string(log).unwrap_or_default()),
    }
}

impl Engine {
    /// Start the helper, unless one started by this app is still running.
    pub fn start(&self, config_dir: &Path, log: &Path) -> EngineStatus {
        let mut slot = self.helper.lock().expect("engine lock");
        if slot.is_some_and(is_running) {
            return EngineStatus::Starting;
        }
        // Files from an earlier start would be read as the result of this one.
        for old in [log.to_path_buf(), log.with_file_name(ENGINE_EXIT)] {
            let _ = std::fs::remove_file(old);
        }
        match launch_helper(config_dir) {
            Ok(pid) => {
                *slot = Some(pid);
                EngineStatus::Starting
            }
            Err(detail) => EngineStatus::Failed { detail },
        }
    }

    pub fn status(&self, log: &Path) -> EngineStatus {
        match *self.helper.lock().expect("engine lock") {
            Some(pid) => read_status(log, || is_running(pid)),
            None => EngineStatus::Unavailable,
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
    Ok(engine.start(&dir, &log_path(&app)?))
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
        assert_eq!(Engine::default().status(&log), EngineStatus::Unavailable);
        assert_eq!(read_status(&log, || true), EngineStatus::Starting);

        std::fs::write(&script, "[ \"$1\" = start ] && echo ok\n").unwrap();
        assert!(run_script(&script, &log).unwrap().success());
        assert_eq!(read_status(&log, || false), EngineStatus::Started);

        std::fs::write(&script, "echo one\necho 'port busy' >&2\nexit 1\n").unwrap();
        run_script(&script, &log).unwrap();
        assert_eq!(
            read_status(&log, || false),
            EngineStatus::Failed {
                detail: "port busy".into()
            }
        );
        std::fs::remove_dir_all(dir).ok();
    }

    #[test]
    fn a_helper_that_dies_without_a_result_is_a_failure() {
        let dir = temp_dir("died");
        let status = read_status(&dir.join(ENGINE_LOG), || false);
        assert!(matches!(status, EngineStatus::Failed { .. }));
        std::fs::remove_dir_all(dir).ok();
    }

    #[test]
    fn the_job_leaves_the_services_running_and_is_valid() {
        let dir = temp_dir("job");
        let plist = dir.join(ENGINE_JOB);
        let text = job_plist(Path::new("/Applications/A & B.app/Contents/MacOS/kiko"));
        assert!(text.contains("<key>AbandonProcessGroup</key><true/>"));
        assert!(!text.contains("RunAtLoad") && !text.contains("KeepAlive"));
        std::fs::write(&plist, text).unwrap();
        let path = plist.to_string_lossy();
        run_tool("/usr/bin/plutil", &["-lint", &path]).unwrap();
        let program = ["-extract", "ProgramArguments.0", "raw", &path];
        assert_eq!(
            run_tool("/usr/bin/plutil", &program).unwrap(),
            "/Applications/A & B.app/Contents/MacOS/kiko"
        );
        std::fs::remove_dir_all(dir).ok();
    }

    #[test]
    fn reads_the_helper_process_id() {
        assert_eq!(helper_pid("4321"), Some(4321));
        assert_eq!(helper_pid("service spawned with pid: 4321"), Some(4321));
        assert_eq!(helper_pid(""), None);
    }
}
