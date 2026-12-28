//! Colors from the desktop's own KDE scheme, so Box follows ReyOS Looks.
use std::path::{Path, PathBuf};

type Rgb = (u8, u8, u8);

pub struct Palette {
    window: Rgb,
    text: Rgb,
    muted: Rgb,
    view: Rgb,
    accent: Rgb,
    accent_text: Rgb,
}

fn lookup(config: &str, section: &str, key: &str) -> Option<Rgb> {
    let mut inside = false;
    for line in config.lines().map(str::trim) {
        if line.starts_with('[') {
            inside = line == section;
        } else if inside
            && let Some((name, value)) = line.split_once('=')
            && name.trim() == key
        {
            let mut parts = value.split(',').map(|n| n.trim().parse().ok());
            return Some((parts.next()??, parts.next()??, parts.next()??));
        }
    }
    None
}

fn hex((r, g, b): Rgb) -> String {
    format!("#{r:02x}{g:02x}{b:02x}")
}

impl Palette {
    pub fn path(home: &Path) -> PathBuf {
        std::env::var_os("XDG_CONFIG_HOME")
            .map(PathBuf::from)
            .unwrap_or_else(|| home.join(".config"))
            .join("kdeglobals")
    }

    pub fn load(home: &Path) -> Self {
        Self::parse(&std::fs::read_to_string(Self::path(home)).unwrap_or_default())
    }

    fn parse(config: &str) -> Self {
        let get = |section, key, fallback| lookup(config, section, key).unwrap_or(fallback);
        Self {
            window: get("[Colors:Window]", "BackgroundNormal", (20, 16, 13)),
            text: get("[Colors:Window]", "ForegroundNormal", (255, 243, 230)),
            muted: get("[Colors:Window]", "ForegroundInactive", (190, 169, 148)),
            view: get("[Colors:View]", "BackgroundNormal", (13, 11, 9)),
            accent: get("[Colors:Selection]", "BackgroundNormal", (201, 121, 50)),
            accent_text: get("[Colors:Selection]", "ForegroundNormal", (255, 255, 255)),
        }
    }

    pub fn is_dark(&self) -> bool {
        let (r, g, b) = self.window;
        u32::from(r) * 3 + u32::from(g) * 6 + u32::from(b) < 1280
    }

    pub fn css(&self, accent: Option<&str>) -> String {
        let (window, text, muted, view) = (
            hex(self.window),
            hex(self.text),
            hex(self.muted),
            hex(self.view),
        );
        let (accent, on_accent) = match accent {
            Some(color) => (color.to_string(), "#ffffff".to_string()),
            None => (hex(self.accent), hex(self.accent_text)),
        };
        // Window buttons keep the desktop's own images.
        let b = "button:not(.minimize):not(.maximize):not(.close)";
        format!(
            "window, dialog {{ background: {window}; color: {text}; }}
headerbar {{ background: {window}; color: {text}; border-bottom: 1px solid alpha({text}, 0.12); box-shadow: none; }}
popover > contents {{ background: {window}; color: {text}; border: 1px solid alpha({text}, 0.12); }}
.dim-label {{ color: {muted}; opacity: 1; }}
paned > separator {{ background: alpha({text}, 0.10); min-width: 1px; background-image: none; }}
{b}, entry, dropdown > button {{ background: alpha({text}, 0.07); color: {text}; border: 1px solid alpha({text}, 0.12); border-radius: 8px; box-shadow: none; text-shadow: none; }}
{b}:hover {{ background: alpha({accent}, 0.28); border-color: {accent}; }}
{b}:active, {b}:checked {{ background: alpha({accent}, 0.45); border-color: {accent}; }}
{b}:disabled {{ opacity: 0.4; }}
entry:focus-within {{ border-color: {accent}; outline: none; }}
.pathbar {{ padding: 10px 12px 0 12px; }}
.pathbar entry.location {{ min-height: 34px; }}
.toolbar {{ background: transparent; padding: 10px 12px 8px 12px; }}
.toolbar separator {{ background: alpha({text}, 0.12); margin: 4px 4px; min-width: 1px; }}
.views {{ padding: 0 12px 12px 12px; }}
.views > separator, .pair > separator {{ background: transparent; min-width: 10px; }}
.view {{ background: {view}; border: 1px solid alpha({text}, 0.12); border-radius: 10px; }}
.view.active {{ border-color: {accent}; }}
.view .status {{ padding: 5px 12px; border-top: 1px solid alpha({text}, 0.08); font-size: 0.92em; }}
.preview {{ background: {view}; border: 1px solid alpha({text}, 0.12); border-radius: 10px; padding: 10px; margin-left: 10px; }}
.preview-name {{ font-weight: bold; }}
.sidebar {{ background: alpha({text}, 0.035); }}
list, textview, textview text {{ background: {view}; color: {text}; }}
list {{ padding: 4px; }}
row {{ padding: 7px 8px; border-radius: 7px; background: transparent; color: {text}; }}
row:hover {{ background: alpha({text}, 0.07); }}
row:selected {{ background: {accent}; color: {on_accent}; }}
row:selected .dim-label {{ color: {on_accent}; }}
list.places {{ background: transparent; padding: 6px 8px; }}
list.places row {{ padding: 10px 10px; font-size: 1.06em; }}
list.places row:selected {{ background: alpha({accent}, 0.35); color: {text}; }}
.place-header {{ color: {muted}; font-size: 0.98em; font-weight: bold; padding: 14px 10px 6px 10px; }}
check {{ background: {view}; border: 1px solid alpha({text}, 0.35); color: {text}; }}
check:checked {{ background: {accent}; color: {on_accent}; }}
"
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_only_the_right_section() {
        let p = Palette::parse(
            "[Colors:View]\nBackgroundNormal=1,2,3\n[Colors:Window]\nBackgroundNormal=250,250,250\n[Colors:Selection]\nBackgroundNormal=bad\n",
        );
        assert_eq!((p.view, p.window), ((1, 2, 3), (250, 250, 250)));
        assert_eq!(p.accent, (201, 121, 50));
        assert!(!p.is_dark());
        assert!(Palette::parse("").is_dark());
    }
}
