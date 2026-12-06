//! API keys live ONLY in the Windows Credential Manager (two entries). They are read into the engine's memory through the
//! private stdin pipe (`init` / `set_api_keys`) and nowhere else: never an env var, a CLI argument, a log line or `.studio/`.

use keyring::Entry;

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

/// `(gemini, anthropic)` keys for the `init` message. A missing keychain is not fatal: the engine just has no keys.
pub fn both() -> (Option<String>, Option<String>) {
    (get(Provider::Gemini).ok().flatten(), get(Provider::Anthropic).ok().flatten())
}

/// Like `both`, but a keychain failure is an error: used when the result REPLACES the engine's keys, so that an
/// unreadable keychain can never wipe keys the engine already holds.
pub fn both_strict() -> Result<(Option<String>, Option<String>), String> {
    Ok((get(Provider::Gemini)?, get(Provider::Anthropic)?))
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

    #[test]
    fn rejects_unusable_keys_before_touching_the_keychain() {
        assert_eq!(set(Provider::Gemini, "   "), Err("invalid_key".into()));
        assert_eq!(set(Provider::Gemini, "ab\ncd"), Err("invalid_key".into()));
        assert_eq!(set(Provider::Gemini, &"k".repeat(600)), Err("invalid_key".into()));
    }
}
