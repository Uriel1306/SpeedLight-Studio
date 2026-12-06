// Release builds are GUI-subsystem apps: no console window next to the WebView.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    podcaststudio_lib::run()
}
