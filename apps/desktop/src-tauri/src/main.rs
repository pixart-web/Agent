// Prevents an additional console window on Windows in release builds.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    // launchd runs the executable this way to start the services outside the app.
    if std::env::args().nth(1).as_deref() == Some(kiko_desktop_lib::engine::ENGINE_ARG) {
        std::process::exit(kiko_desktop_lib::engine::run_helper());
    }
    kiko_desktop_lib::run()
}
