//! API keys live ONLY in the Windows Credential Manager (two entries). They are read into the engine's memory through the
//! private stdin pipe (`init` / `set_api_keys`) and nowhere else: never an env var, a CLI argument, a log line or `.studio/`.

use keyring::Entry;
use serde::{Deserialize, Serialize};

const SERVICE: &str = "PodcastStudioAI";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Provider {
    Gemini,
    Anthropic,
}

impl Provider {
    pub fn parse(s: &str) -> Result<Self, String> {
        match s {
            "gemini" => Ok(Self::Gemini),
            "anthropic" => Ok(Self::Anthropic),
            _ => Err("unknown_provider".into()),
        }
    }

    fn user(self) -> &'static str {
        match self {
            Self::Gemini => "gemini_api_key",
            Self::Anthropic => "anthropic_api_key",
        }
    }
}

fn entry(p: Provider) -> Result<Entry, String> {
    Entry::new(SERVICE, p.user()).map_err(|_| "keychain_unavailable".to_string())
}

pub fn get(p: Provider) -> Result<Option<String>, String> {
    match entry(p)?.get_password() {
        Ok(k) if !k.trim().is_empty() => Ok(Some(k)),
        Ok(_) | Err(keyring::Error::NoEntry) => Ok(None),
        Err(_) => Err("keychain_unavailable".into()),
    }
}

pub fn set(p: Provider, key: &str) -> Result<(), String> {
    let key = key.trim();
    if key.is_empty() || key.len() > 512 || key.chars().any(char::is_control) {
        return Err("invalid_key".into());
    }
    entry(p)?.set_password(key).map_err(|_| "keychain_unavailable".to_string())
}

pub fn delete(p: Provider) -> Result<(), String> {
    match entry(p)?.delete_credential() {
        Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
        Err(_) => Err("keychain_unavailable".into()),
    }
}

// ---------------------------------------------------------------------------------------------- typed Gemini key list
// One credential per key (`gemini_key:<id>`, the secret) + one index credential (`gemini_keys_index`, JSON of {id,tier,label}: no secrets).
// Separate credentials keep each blob far below the Credential Manager size limit however many keys the user adds.
const INDEX_USER: &str = "gemini_keys_index";

/// One `set_gemini_keys` row from the UI. `key` is absent/blank for an unchanged saved row.
#[derive(Debug, Clone, Deserialize)]
pub struct GeminiInput {
    pub id: String,
    pub tier: String,
    #[serde(default)]
    pub label: String,
    #[serde(default)]
    pub key: Option<String>,
    /// Per-key spend cap in ₪: forced to 0 for `free`; `None` on `paid` = legacy (the engine falls back to the global cap).
    #[serde(default)]
    pub cap_ils: Option<f64>,
}

/// A stored entry (with its secret). Only ever serialized into the engine's `init` / `set_api_keys` pipe message.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct GeminiEntry {
    pub id: String,
    pub key: String,
    pub tier: String,
    pub label: String,
    pub cap_ils: Option<f64>,
}

/// Masked metadata for `api_key_status`: never the key.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct GeminiKeyMeta {
    pub id: String,
    pub tier: String,
    pub label: String,
    pub last4: String,
    pub cap_ils: Option<f64>,
}

#[derive(Serialize, Deserialize)]
struct IndexRow {
    id: String,
    tier: String,
    #[serde(default)]
    label: String,
    #[serde(default)]
    cap_ils: Option<f64>,
}

pub const EMPTY_KEY_MSG: &str = "מפתח Gemini ריק: מלאו את המפתח או הסירו את השורה";

pub fn mask(entries: &[GeminiEntry]) -> Vec<GeminiKeyMeta> {
    entries
        .iter()
        .map(|e| {
            let chars: Vec<char> = e.key.chars().collect();
            GeminiKeyMeta { id: e.id.clone(), tier: e.tier.clone(), label: e.label.clone(), cap_ils: e.cap_ils, last4: chars[chars.len().saturating_sub(4)..].iter().collect() }
        })
        .collect()
}

pub const BAD_CAP_MSG: &str = "תקרת ההוצאה של מפתח בתשלום חייבת להיות מספר חיובי (₪) או ריקה";

/// `free` -> always 0; `paid` -> `None` (legacy: global cap) or a finite number >= 0 (negative / NaN / inf are refused, Hebrew message).
fn normalize_cap(tier: &str, cap: Option<f64>) -> Result<Option<f64>, String> {
    match (tier, cap) {
        ("free", _) => Ok(Some(0.0)),
        (_, None) => Ok(None),
        (_, Some(c)) if c.is_finite() && c >= 0.0 => Ok(Some(c)),
        _ => Err(BAD_CAP_MSG.to_string()),
    }
}

/// Pure merge by `id` (no keychain): a known id with an omitted / blank key keeps its stored secret, a new id needs a key,
/// ids absent from `input` are dropped. Validates shape and returns Hebrew messages the UI can show.
pub fn merge_entries(existing: &[GeminiEntry], input: &[GeminiInput]) -> Result<Vec<GeminiEntry>, String> {
    let mut out: Vec<GeminiEntry> = Vec::with_capacity(input.len());
    for row in input {
        if row.id.trim().is_empty() || row.id.len() > 64 || out.iter().any(|e| e.id == row.id) {
            return Err("מזהה שורה לא תקין או כפול ברשימת המפתחות".into());
        }
        if !matches!(row.tier.as_str(), "free" | "paid") || row.label.chars().count() > 200 {
            return Err("סוג המפתח או התווית אינם תקינים".into());
        }
        let typed = row.key.as_deref().map(str::trim).unwrap_or("");
        let key = if typed.is_empty() {
            existing.iter().find(|e| e.id == row.id).map(|e| e.key.clone()).ok_or_else(|| EMPTY_KEY_MSG.to_string())?
        } else if typed.len() > 512 || typed.chars().any(char::is_control) {
            return Err("מפתח ה-API אינו תקין".into());
        } else {
            typed.to_owned()
        };
        let cap_ils = normalize_cap(&row.tier, row.cap_ils)?;
        out.push(GeminiEntry { id: row.id.clone(), key, tier: row.tier.clone(), label: row.label.trim().to_owned(), cap_ils });
    }
    Ok(out)
}

fn key_user(id: &str) -> String {
    format!("gemini_key:{id}")
}

fn named(user: &str) -> Result<Entry, String> {
    Entry::new(SERVICE, user).map_err(|_| "keychain_unavailable".to_string())
}

fn read_named(user: &str) -> Result<Option<String>, String> {
    match named(user)?.get_password() {
        Ok(k) if !k.trim().is_empty() => Ok(Some(k)),
        Ok(_) | Err(keyring::Error::NoEntry) => Ok(None),
        Err(_) => Err("keychain_unavailable".into()),
    }
}

fn delete_named(user: &str) -> Result<(), String> {
    match named(user)?.delete_credential() {
        Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
        Err(_) => Err("keychain_unavailable".into()),
    }
}

/// The saved typed list, or `None` when the user never saved one (then only the legacy single `gemini_api_key` may exist).
fn load_typed() -> Result<Option<Vec<GeminiEntry>>, String> {
    let Some(raw) = read_named(INDEX_USER)? else { return Ok(None) };
    let rows: Vec<IndexRow> = serde_json::from_str(&raw).map_err(|_| "keychain_unavailable".to_string())?;
    let mut out = Vec::with_capacity(rows.len());
    for r in rows {
        if let Some(key) = read_named(&key_user(&r.id))? {
            let cap_ils = if r.tier == "free" { Some(0.0) } else { r.cap_ils.filter(|c| c.is_finite() && *c >= 0.0) };   // a damaged / legacy value never wipes the entry
            out.push(GeminiEntry { id: r.id, key, tier: r.tier, label: r.label, cap_ils });
        }
    }
    Ok(Some(out))
}

/// Entries a merge starts from: the typed list, else the legacy single key as the untyped-free row `legacy` (so the UI's row survives a save).
fn existing_for_merge() -> Result<Vec<GeminiEntry>, String> {
    if let Some(list) = load_typed()? {
        return Ok(list);
    }
    Ok(get(Provider::Gemini)?.map(|key| vec![GeminiEntry { id: "legacy".into(), key, tier: "free".into(), label: String::new(), cap_ils: Some(0.0) }]).unwrap_or_default())
}

/// Masked list for `api_key_status` (typed entries, else the legacy key as one `legacy` row).
pub fn gemini_status() -> Result<Vec<GeminiKeyMeta>, String> {
    Ok(mask(&existing_for_merge()?))
}

/// Merge `input` into storage: writes new/changed secrets, then the index, then deletes secrets of removed rows and the retired legacy key.
pub fn set_gemini_entries(input: &[GeminiInput]) -> Result<(), String> {
    let before = existing_for_merge()?;
    let merged = merge_entries(&before, input)?;
    for e in &merged {
        named(&key_user(&e.id))?.set_password(&e.key).map_err(|_| "keychain_unavailable".to_string())?;
    }
    let rows: Vec<IndexRow> = merged.iter().map(|e| IndexRow { id: e.id.clone(), tier: e.tier.clone(), label: e.label.clone(), cap_ils: e.cap_ils }).collect();
    named(INDEX_USER)?.set_password(&serde_json::to_string(&rows).map_err(|e| e.to_string())?).map_err(|_| "keychain_unavailable".to_string())?;
    for gone in before.iter().filter(|b| !merged.iter().any(|e| e.id == b.id)) {
        delete_named(&key_user(&gone.id))?;
    }
    delete_named(Provider::Gemini.user())?; // the typed list retires the legacy single key (the engine does the same)
    Ok(())
}

/// Remove every Gemini credential (typed list + legacy).
pub fn clear_gemini() -> Result<(), String> {
    if let Some(list) = load_typed()? {
        for e in list {
            delete_named(&key_user(&e.id))?;
        }
    }
    delete_named(INDEX_USER)?;
    delete_named(Provider::Gemini.user())
}

/// Everything the engine's `init` / `set_api_keys` carries. Typed list present -> `gemini_keys` (legacy key retired); else the legacy key.
#[derive(Debug, Default, PartialEq)]
pub struct Keys {
    pub gemini_legacy: Option<String>,
    pub gemini_keys: Vec<GeminiEntry>,
    pub anthropic: Option<String>,
}

impl Keys {
    /// Insert the key fields into an `init` / `set_api_keys` message.
    pub fn apply(&self, msg: &mut serde_json::Value) {
        msg["gemini_api_key"] = serde_json::json!(self.gemini_legacy);
        msg["gemini_keys"] = serde_json::json!(self.gemini_keys);
        msg["anthropic_api_key"] = serde_json::json!(self.anthropic);
    }
}

/// Keys for the `init` message. A missing keychain is not fatal: the engine just has no keys.
pub fn both() -> Keys {
    both_strict().unwrap_or_else(|_| Keys {
        gemini_legacy: get(Provider::Gemini).ok().flatten(),
        gemini_keys: Vec::new(),
        anthropic: get(Provider::Anthropic).ok().flatten(),
    })
}

/// Like `both`, but a keychain failure is an error: used when the result REPLACES the engine's keys, so that an
/// unreadable keychain can never wipe keys the engine already holds.
pub fn both_strict() -> Result<Keys, String> {
    let (gemini_legacy, gemini_keys) = match load_typed()? {
        Some(list) => (None, list),
        None => (get(Provider::Gemini)?, Vec::new()),
    };
    Ok(Keys { gemini_legacy, gemini_keys, anthropic: get(Provider::Anthropic)? })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn providers() {
        assert_eq!(Provider::parse("gemini"), Ok(Provider::Gemini));
        assert_eq!(Provider::parse("anthropic"), Ok(Provider::Anthropic));
        assert!(Provider::parse("openai").is_err());
        assert_ne!(Provider::Gemini.user(), Provider::Anthropic.user());
    }

    fn stored() -> Vec<GeminiEntry> {
        vec![
            GeminiEntry { id: "a".into(), key: "SECRET-AAAA-1111".into(), tier: "free".into(), label: "א".into(), cap_ils: Some(0.0) },
            GeminiEntry { id: "b".into(), key: "SECRET-BBBB-2222".into(), tier: "paid".into(), label: "ב".into(), cap_ils: None },
        ]
    }
    fn row(id: &str, tier: &str, key: Option<&str>) -> GeminiInput {
        GeminiInput { id: id.into(), tier: tier.into(), label: String::new(), key: key.map(str::to_owned), cap_ils: None }
    }

    #[test]
    fn merge_keeps_the_saved_secret_when_key_is_omitted_none_or_blank() {
        for k in [None, Some(""), Some("   \t")] {
            let m = merge_entries(&stored(), &[row("a", "paid", k)]).unwrap();
            assert_eq!((m[0].key.as_str(), m[0].tier.as_str()), ("SECRET-AAAA-1111", "paid"));
        }
        let m = merge_entries(&stored(), &[row("a", "free", Some("  NEW-KEY  "))]).unwrap();
        assert_eq!(m[0].key, "NEW-KEY");
    }

    #[test]
    fn merge_drops_omitted_ids_and_rejects_a_new_id_without_a_key() {
        let m = merge_entries(&stored(), &[row("b", "paid", None)]).unwrap();
        assert_eq!(m.iter().map(|e| e.id.as_str()).collect::<Vec<_>>(), ["b"]);
        assert!(merge_entries(&stored(), &[]).unwrap().is_empty());
        for k in [None, Some(" ")] {
            assert_eq!(merge_entries(&stored(), &[row("new", "free", k)]), Err(EMPTY_KEY_MSG.to_string()));
        }
        assert!(merge_entries(&stored(), &[row("a", "gold", None)]).is_err());
        assert!(merge_entries(&stored(), &[row("a", "free", None), row("a", "free", None)]).is_err());
    }

    #[test]
    fn cap_is_forced_to_zero_on_free_and_validated_on_paid() {
        let with_cap = |tier: &str, cap: Option<f64>| GeminiInput { cap_ils: cap, ..row("x", tier, Some("K")) };
        assert_eq!(merge_entries(&[], &[with_cap("free", Some(50.0))]).unwrap()[0].cap_ils, Some(0.0));
        assert_eq!(merge_entries(&[], &[with_cap("paid", None)]).unwrap()[0].cap_ils, None);
        assert_eq!(merge_entries(&[], &[with_cap("paid", Some(12.5))]).unwrap()[0].cap_ils, Some(12.5));
        for bad in [-1.0, f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
            assert_eq!(merge_entries(&[], &[with_cap("paid", Some(bad))]), Err(BAD_CAP_MSG.to_string()));
        }
        let json = serde_json::to_string(&mask(&stored())).unwrap();
        assert!(json.contains("\"cap_ils\":0.0") && !json.contains("SECRET"));
    }

    #[test]
    fn status_is_masked_and_the_message_carries_the_typed_list() {
        let json = serde_json::to_string(&mask(&stored())).unwrap();
        assert!(json.contains("\"last4\":\"1111\"") && !json.contains("SECRET"));
        let mut msg = serde_json::json!({"type": "set_api_keys"});
        Keys { gemini_legacy: None, gemini_keys: stored(), anthropic: None }.apply(&mut msg);
        assert_eq!(msg["gemini_keys"][1]["key"], "SECRET-BBBB-2222");
        assert!(msg["gemini_api_key"].is_null() && msg["anthropic_api_key"].is_null());
        let mut only_anthropic = serde_json::json!({});
        Keys { anthropic: Some("sk".into()), ..Default::default() }.apply(&mut only_anthropic);
        assert_eq!((only_anthropic["gemini_keys"].as_array().unwrap().len(), only_anthropic["anthropic_api_key"].as_str()), (0, Some("sk")));
    }

    #[test]
    fn rejects_unusable_keys_before_touching_the_keychain() {
        assert_eq!(set(Provider::Gemini, "   "), Err("invalid_key".into()));
        assert_eq!(set(Provider::Gemini, "ab\ncd"), Err("invalid_key".into()));
        assert_eq!(set(Provider::Gemini, &"k".repeat(600)), Err("invalid_key".into()));
    }
}
