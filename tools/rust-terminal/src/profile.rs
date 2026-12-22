use std::{
    fs,
    path::{Path, PathBuf},
};
#[derive(Clone, Debug)]
pub struct Profile {
    pub shell: PathBuf,
    pub scrollback: u32,
    pub font_scale: f64,
    pub theme: usize,
}
pub const THEMES: [(&str, &str, &str); 6] = [
    ("Copper", "#171719", "#ad7041"),
    ("Crimson", "#191519", "#ce4a52"),
    ("Forest", "#141a17", "#5fa873"),
    ("Graphite", "#191919", "#898989"),
    ("Slate", "#151b22", "#789ab7"),
    ("Violet", "#1b1723", "#a389d4"),
];
pub fn valid_shell(path: &Path) -> bool {
    use std::os::unix::fs::PermissionsExt;
    path.is_absolute()
        && fs::metadata(path).is_ok_and(|m| m.is_file() && m.permissions().mode() & 0o111 != 0)
}
impl Default for Profile {
    fn default() -> Self {
        let shell = std::env::var_os("SHELL")
            .map(PathBuf::from)
            .filter(|p| valid_shell(p))
            .unwrap_or_else(|| "/bin/bash".into());
        Self {
            shell,
            scrollback: 10000,
            font_scale: 1.,
            theme: 0,
        }
    }
}
pub fn accent_from_kde(text: &str) -> Option<String> {
    let mut selection = false;
    for line in text.lines() {
        let line = line.trim();
        if line.starts_with('[') {
            selection = line == "[Colors:Selection]";
            continue;
        }
        if selection && let Some(value) = line.strip_prefix("DecorationFocus=") {
            let rgb: Vec<u8> = value
                .split(',')
                .map(|s| s.trim().parse())
                .collect::<Result<_, _>>()
                .ok()?;
            if rgb.len() == 3 {
                return Some(format!("#{:02x}{:02x}{:02x}", rgb[0], rgb[1], rgb[2]));
            }
        }
    }
    None
}
pub const TAB_NAME: &str = "ReyOS Terminal";
// Programs choose the title, so keep it to one short, printable line.
pub fn tab_name(title: &str) -> String {
    const MAX: usize = 32;
    // Line separators and invisible direction marks could fake or reorder the name.
    let hidden = |c: char| {
        c.is_control()
            || matches!(c, '\u{061c}' | '\u{200b}' | '\u{200e}'..='\u{200f}' | '\u{2028}'..='\u{202e}')
            || matches!(c, '\u{2060}'..='\u{206f}' | '\u{feff}')
    };
    let clean: String = title.chars().filter(|&c| !hidden(c)).collect();
    let clean = clean.trim();
    // Joiners and fillers stay for the scripts and emoji that need them, but alone
    // they show nothing.
    let blank = |c: char| {
        c.is_whitespace()
            || matches!(c, '\u{200c}' | '\u{200d}' | '\u{2800}')
            || matches!(c, '\u{115f}' | '\u{1160}' | '\u{3164}' | '\u{ffa0}')
    };
    if clean.chars().all(blank) {
        return TAB_NAME.into();
    }
    if clean.chars().count() <= MAX {
        return clean.into();
    }
    clean.chars().take(MAX - 1).chain(['…']).collect()
}
pub fn needs_paste_confirmation(text: &str) -> bool {
    text.chars().any(|c| c.is_control() && c != '\t') || text.contains('\t') || text.len() > 4096
}
// Plain text as a PCRE2 pattern: a backslash before ASCII punctuation is always literal.
pub fn regex_literal(text: &str) -> String {
    let mut out = String::new();
    for c in text.chars() {
        if c.is_ascii() && !c.is_ascii_alphanumeric() {
            out.push('\\');
        }
        out.push(c);
    }
    out
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn search_text_is_literal() {
        assert_eq!(regex_literal("a.b (é)"), "a\\.b\\ \\(é\\)");
    }
    #[test]
    fn paste() {
        assert!(!needs_paste_confirmation("ls -la"));
        assert!(needs_paste_confirmation("ls\n"));
        assert!(needs_paste_confirmation("\x1b[200~"));
        assert!(needs_paste_confirmation("a\tb"));
    }
    #[test]
    fn tab_names() {
        assert_eq!(tab_name("Raspi5 Menu"), "Raspi5 Menu");
        assert_eq!(tab_name(" \n"), TAB_NAME);
        assert_eq!(tab_name("a\x1b\nb"), "ab");
        assert_eq!(tab_name("a\u{2028}\u{202e}\u{2066}b"), "ab");
        assert_eq!(tab_name("\u{200b}\u{feff}"), TAB_NAME);
        assert_eq!(tab_name("\u{200c} \u{200d}"), TAB_NAME);
        assert_eq!(tab_name("\u{2800}\u{3164}"), TAB_NAME);
        assert_eq!(tab_name("a\u{200d}b"), "a\u{200d}b");
        assert_eq!(tab_name(&"é".repeat(32)), "é".repeat(32));
        assert_eq!(tab_name(&"é".repeat(33)), "é".repeat(31) + "…");
    }
    #[test]
    fn accent() {
        assert_eq!(
            accent_from_kde("[Colors:Selection]\nDecorationFocus=206,74,82"),
            Some("#ce4a52".into())
        );
        assert!(accent_from_kde("[Other]\nDecorationFocus=1,2,3").is_none());
        assert!(accent_from_kde("[Colors:Selection]\nDecorationFocus=999,1,2").is_none());
    }
}
