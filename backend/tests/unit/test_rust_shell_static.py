"""Static guarantees about the Rust shell (runs without cargo): keys never reach logs/env/args/files, minimal capabilities."""
from __future__ import annotations

import json
import re
from pathlib import Path

TAURI = Path(__file__).resolve().parents[3] / "frontend" / "src-tauri"
SRC = sorted((TAURI / "src").glob("*.rs"))
TEXT = {p.name: p.read_text(encoding="utf-8") for p in SRC}


def code_lines(name: str):
    for n, line in enumerate(TEXT[name].splitlines(), 1):
        s = line.strip()
        if s and not s.startswith("//"):
            yield n, s


def test_shell_files_exist():
    assert {"main.rs", "lib.rs", "sidecar.rs", "secrets.rs", "power.rs", "watcher.rs", "commands.rs", "proto.rs"} <= set(TEXT)
    for f in ("Cargo.toml", "tauri.conf.json", "build.rs", "capabilities/default.json"):
        assert (TAURI / f).is_file(), f


def test_no_logging_macros_anywhere():
    bad = [(n, nm, s) for nm in TEXT for n, s in code_lines(nm) if re.search(r"\b(println|eprintln|print|eprint|dbg)!|\blog::|\btracing::", s)]
    assert bad == []


def test_keys_never_become_env_args_or_files():
    for nm in TEXT:
        for n, s in code_lines(nm):
            if re.search(r"\.env\(|\.envs\(|\.arg\(|\.args\(", s):
                assert not re.search(r"key|secret|token|password", s, re.I), (nm, n, s)
            assert not re.search(r"fs::write|File::create", s), (nm, n, s)
    assert not [1 for nm in TEXT for _, s in code_lines(nm) if ".studio" in s]
    envs = re.findall(r'\.env\("([A-Z0-9_]+)"', TEXT["sidecar.rs"])
    assert sorted(envs) == ["PYTHONIOENCODING", "PYTHONUTF8"]


def test_key_material_is_confined_to_the_keychain_and_the_pipe_modules():
    holders = {nm for nm, t in TEXT.items() if re.search(r"gemini_api_key|anthropic_api_key|get_password|set_password", t)}
    assert holders <= {"secrets.rs", "sidecar.rs", "commands.rs", "proto.rs"}
    assert "get_password" not in TEXT["commands.rs"] and "get_password" in TEXT["secrets.rs"]
    # the command that reports key state never returns a key
    # (the only extra field is masked metadata: `GeminiKeyMeta` below must stay free of any raw key)
    assert re.search(
        r"pub struct KeyStatus\s*\{\s*gemini: bool,\s*anthropic: bool,\s*(?:///[^\n]*\s*)*gemini_keys: Vec<secrets::GeminiKeyMeta>,?\s*\}",
        TEXT["commands.rs"],
    )
    meta = re.search(r"pub struct GeminiKeyMeta\s*\{([^}]*)\}", TEXT["secrets.rs"])
    assert meta and not re.search(r"\bkey\b|secret|token", meta.group(1), re.I)


def test_ui_cannot_send_secret_carrying_or_lifecycle_commands():
    m = re.search(r"RUST_ONLY: \[&str; \d\] = \[([^\]]*)\]", TEXT["proto.rs"])
    assert {x.strip().strip('"') for x in m.group(1).split(",")} == {"init", "set_api_keys", "shutdown"}


def test_job_object_kills_on_close_and_windows_are_hidden():
    s = TEXT["sidecar.rs"]
    assert "JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE" in s and "AssignProcessToJobObject" in s and "CREATE_NO_WINDOW" in s
    assert "HELLO_TIMEOUT: Duration = Duration::from_secs(10)" in s


def test_capabilities_are_minimal():
    cap = json.loads((TAURI / "capabilities" / "default.json").read_text(encoding="utf-8"))
    assert cap["windows"] == ["main"]
    for p in cap["permissions"]:
        assert not re.search(r"shell|fs:|http|process|updater", p), p
    conf = json.loads((TAURI / "tauri.conf.json").read_text(encoding="utf-8"))
    assert conf["app"]["withGlobalTauri"] is False
    csp = conf["app"]["security"]["csp"]
    assert "unsafe-eval" not in csp and "http://" not in csp.replace("http://asset.localhost", "").replace("http://ipc.localhost", "")


def test_every_registered_command_is_defined():
    block = re.search(r"generate_handler!\[(.*?)\]", TEXT["lib.rs"], re.S).group(1)
    reg = re.findall(r"commands::(\w+)", block)
    for name in reg:
        assert re.search(rf"pub (async )?fn {name}\(", TEXT["commands.rs"]), name
    assert {"engine_send", "list_models", "test_model", "set_api_key", "pick_folder", "reveal"} <= set(reg)


def test_workspace_marker_matches_the_engine_and_gates_the_asset_scope():
    from podcast_engine.workspace.root import MARKER

    assert f'WORKSPACE_MARKER: &str = "{MARKER}"' in TEXT["commands.rs"]
    body = re.search(r"pub fn set_workspace.*?\n}\n", TEXT["commands.rs"], re.S).group(0)
    assert body.index("WORKSPACE_MARKER") < body.index("allow_directory")
    assert "forbid_file" in body


def test_no_js_reachable_plugins_and_resources_exist():
    cargo = (TAURI / "Cargo.toml").read_text(encoding="utf-8")
    assert "tauri-plugin-opener" not in cargo and "Win32_System_Threading" in cargo
    cap = json.loads((TAURI / "capabilities" / "default.json").read_text(encoding="utf-8"))
    assert cap["permissions"] == ["core:default"]
    conf = json.loads((TAURI / "tauri.conf.json").read_text(encoding="utf-8"))
    for src in conf["bundle"]["resources"]:
        assert (TAURI / src).is_dir(), src


def test_engine_stdin_is_not_guarded_by_the_process_mutex_and_generation_is_claimed_atomically():
    s = TEXT["sidecar.rs"]
    assert re.search(r"stdin: Mutex<Option<ChildStdin>>", s)
    assert not re.search(r"struct Running \{[^}]*stdin", s, re.S)
    assert s.count("compare_exchange(gen, gen + 1") == 2
    assert "start_lock" in s and "redact_secrets" in s


def test_key_push_refuses_to_wipe_on_keychain_errors_and_start_failures_are_published():
    assert "both_strict()?" in TEXT["commands.rs"]
    assert "start_or_report" in TEXT["commands.rs"] and "start_or_report" in TEXT["lib.rs"]
    assert "fn snapshot" in TEXT["sidecar.rs"] and "sidecar.snapshot()" in TEXT["commands.rs"]


def _fn_body(text: str, name: str) -> str:
    return re.search(rf"fn {name}\b.*?\n    }}\n", text, re.S).group(0)


def test_teardown_kills_the_child_before_taking_the_stdin_lock():
    s = TEXT["sidecar.rs"]
    for name in ("stop_now", "kill_and_report", "report_down"):
        body = _fn_body(s, name)
        assert body.index("child.kill()") < body.index("lock(&self.stdin).take()"), name
    for name in ("kill_and_report", "report_down"):
        assert "start_lock" in _fn_body(s, name), name


def test_clippy_prone_shapes_are_absent():
    assert not [1 for nm in TEXT for _, ln in code_lines(nm) if "&PathBuf" in ln]
    assert "ErrorKind::Other" not in TEXT["sidecar.rs"]
    c = TEXT["commands.rs"]
    assert "pub fn reveal(path: String, workspace" in c
    for name in ("engine_send", "engine_restart", "set_api_key", "api_key_status", "list_models", "test_model", "watch_project"):
        assert re.search(rf"#\[tauri::command\(async\)\]\s*pub fn {name}\(", c), name


def test_release_builds_only_run_the_bundled_engine():
    s = TEXT["sidecar.rs"]
    assert s.index("cfg!(debug_assertions)") < s.index("PODCASTSTUDIO_ENGINE_EXE")
    assert 'return Err("engine_missing".into())' in s


def test_watchdog_and_cancel_escalation_match_the_spec():
    s = TEXT["sidecar.rs"]
    assert "SILENCE_LIMIT: Duration = Duration::from_secs(30)" in s
    assert "CANCEL_GRACE: Duration = Duration::from_secs(5)" in s and '"cancel_timeout"' in s
    assert "arm_cancel_watch(&app, &line)" in TEXT["commands.rs"]
