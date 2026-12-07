//! The only protocol knowledge Rust has: the NDJSON envelope (`type`, `job`, `code`), outgoing-line validation and the
//! keep-awake state machine. Payloads are never interpreted; lines are relayed to the WebView verbatim.

use serde_json::Value;

/// Hard cap that mirrors the engine's `MAX_LINE_BYTES`.
pub const MAX_LINE_BYTES: usize = 16_000_000;
pub const PROTOCOL: u32 = 1;

/// Commands that only Rust may send (they carry secrets or control the process lifecycle).
const RUST_ONLY: [&str; 3] = ["init", "set_api_keys", "shutdown"];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Envelope {
    pub kind: String,
    pub job: Option<String>,
    pub code: Option<String>,
}

pub fn parse_envelope(line: &str) -> Option<Envelope> {
    let v: Value = serde_json::from_str(line).ok()?;
    let obj = v.as_object()?;
    let text = |k: &str| obj.get(k).and_then(Value::as_str).map(str::to_owned);
    Some(Envelope { kind: text("type")?, job: text("job"), code: text("code") })
}

/// Validate a line the UI wants to send: one JSON object with a string `type`, no newline, under the size cap,
/// and not one of the Rust-only commands.
pub fn validate_outgoing(line: &str) -> Result<(), String> {
    let line = line.trim_end_matches(['\r', '\n']);
    if line.is_empty() || line.len() >= MAX_LINE_BYTES {
        return Err("bad_length".into());
    }
    if line.contains('\n') || line.contains('\r') {
        return Err("multi_line".into());
    }
    let env = parse_envelope(line).ok_or_else(|| "not_a_command".to_string())?;
    if RUST_ONLY.contains(&env.kind.as_str()) {
        return Err("forbidden_command".into());
    }
    Ok(())
}

/// Replace anything shaped like a provider API key in engine stderr with `[REDACTED]` before it is written to disk.
pub fn redact_secrets(line: &[u8]) -> Vec<u8> {
    const PREFIXES: [&[u8]; 2] = [b"AIza", b"sk-ant-"];
    let is_key_char = |b: u8| b.is_ascii_alphanumeric() || b == b'_' || b == b'-';
    let mut out = Vec::with_capacity(line.len());
    let mut i = 0;
    while i < line.len() {
        if let Some(p) = PREFIXES.iter().find(|p| line[i..].starts_with(p)) {
            let mut end = i + p.len();
            while end < line.len() && is_key_char(line[end]) {
                end += 1;
            }
            if end - i >= p.len() + 16 {
                out.extend_from_slice(b"[REDACTED]");
                i = end;
                continue;
            }
        }
        out.push(line[i]);
        i += 1;
    }
    out
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Awake {
    On,
    Off,
    Keep,
}

/// Tracks the single active job and says when the machine must (not) be kept awake.
#[derive(Debug, Default)]
pub struct JobTracker {
    active: Option<String>,
}

impl JobTracker {
    pub fn on_event(&mut self, ev: &Envelope) -> Awake {
        match (ev.kind.as_str(), ev.job.as_deref()) {
            ("job_accepted", Some(job)) => {
                self.active = Some(job.to_owned());
                Awake::On
            }
            ("job_done" | "job_cancelled" | "error", Some(job)) if self.active.as_deref() == Some(job) => {
                self.active = None;
                Awake::Off
            }
            _ => Awake::Keep,
        }
    }

    /// The engine died or was restarted: nothing can still be running.
    pub fn reset(&mut self) -> Awake {
        if self.active.take().is_some() {
            Awake::Off
        } else {
            Awake::Keep
        }
    }

    pub fn is_active(&self) -> bool {
        self.active.is_some()
    }
}

/// Model ids come from the live provider list or are typed by the user; they end up in a provider URL.
pub fn valid_model_id(id: &str) -> bool {
    let mut chars = id.chars();
    match chars.next() {
        Some(c) if c.is_ascii_alphanumeric() => {}
        _ => return false,
    }
    id.len() <= 100 && !id.contains("..") && chars.all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | ':' | '/' | '-'))
}

pub fn valid_provider(p: &str) -> bool {
    matches!(p, "gemini" | "anthropic")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn envelope_reads_only_type_job_code() {
        let e = parse_envelope(r#"{"v":1,"type":"error","job":"j1","code":"E_BUSY","he_message":"\u05e9"}"#).unwrap();
        assert_eq!(e, Envelope { kind: "error".into(), job: Some("j1".into()), code: Some("E_BUSY".into()) });
        assert!(parse_envelope("not json").is_none());
        assert!(parse_envelope(r#"[1,2]"#).is_none());
        assert!(parse_envelope(r#"{"no_type":1}"#).is_none());
    }

    #[test]
    fn outgoing_validation() {
        assert!(validate_outgoing(r#"{"v":1,"type":"ping","id":"1"}"#).is_ok());
        assert!(validate_outgoing("{\"type\":\"ping\"}\n").is_ok());
        assert_eq!(validate_outgoing(""), Err("bad_length".into()));
        assert_eq!(validate_outgoing("{\"type\":\"ping\"}\n{\"type\":\"ping\"}"), Err("multi_line".into()));
        assert_eq!(validate_outgoing("hello"), Err("not_a_command".into()));
        for t in RUST_ONLY {
            assert_eq!(validate_outgoing(&format!(r#"{{"type":"{t}"}}"#)), Err("forbidden_command".into()));
        }
        let huge = format!(r#"{{"type":"ping","pad":"{}"}}"#, "x".repeat(MAX_LINE_BYTES));
        assert_eq!(validate_outgoing(&huge), Err("bad_length".into()));
    }

    fn ev(kind: &str, job: Option<&str>) -> Envelope {
        Envelope { kind: kind.into(), job: job.map(Into::into), code: None }
    }

    #[test]
    fn keep_awake_follows_the_job_lifecycle() {
        let mut t = JobTracker::default();
        assert_eq!(t.on_event(&ev("progress", Some("a"))), Awake::Keep);
        assert_eq!(t.on_event(&ev("job_accepted", Some("a"))), Awake::On);
        assert!(t.is_active());
        assert_eq!(t.on_event(&ev("error", None)), Awake::Keep);          // a command error is not the job's
        assert_eq!(t.on_event(&ev("job_done", Some("other"))), Awake::Keep);
        assert_eq!(t.on_event(&ev("job_done", Some("a"))), Awake::Off);
        assert!(!t.is_active());
        t.on_event(&ev("job_accepted", Some("b")));
        assert_eq!(t.on_event(&ev("error", Some("b"))), Awake::Off);
        t.on_event(&ev("job_accepted", Some("c")));
        assert_eq!(t.on_event(&ev("job_cancelled", Some("c"))), Awake::Off);
    }

    #[test]
    fn a_crash_releases_keep_awake() {
        let mut t = JobTracker::default();
        assert_eq!(t.reset(), Awake::Keep);
        t.on_event(&ev("job_accepted", Some("a")));
        assert_eq!(t.reset(), Awake::Off);
        assert_eq!(t.reset(), Awake::Keep);
    }

    #[test]
    fn stderr_is_redacted() {
        let line = b"retry failed key=AIzaSyD-1234567890abcdefghij end
sk-ant-api03-ABCDEFGHIJKLMNOP1234 x
";
        let out = String::from_utf8(redact_secrets(line)).unwrap();
        assert_eq!(out, "retry failed key=[REDACTED] end
[REDACTED] x
");
        assert_eq!(redact_secrets("שלום AIza short".as_bytes()), "שלום AIza short".as_bytes());
    }

    #[test]
    fn model_ids() {
        assert!(valid_model_id("gemini-3.8-flash"));
        assert!(valid_model_id("claude-sonnet-5-5"));
        assert!(valid_model_id("tunedModels/my_model:1"));
        for bad in ["", "-x", "a b", "a;rm", "x/../y", "a..b", "x\\y", "é", &"a".repeat(101)] {
            assert!(!valid_model_id(bad), "{bad}");
        }
        assert!(valid_provider("gemini") && valid_provider("anthropic") && !valid_provider("openai"));
    }
}
