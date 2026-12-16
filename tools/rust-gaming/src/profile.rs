use serde::{Deserialize, Serialize};
#[derive(Deserialize)]
pub struct Request {
    pub system: String,
    pub default_gpu: String,
    pub override_gpu: Option<String>,
    pub nvidia_ready: bool,
    pub resolution: u8,
    pub weak_gpu: bool,
    pub overlay: bool,
    pub gamemode: bool,
}
#[derive(Serialize)]
pub struct Plan {
    pub gpu: String,
    pub resolution: u8,
    pub overlay: bool,
    pub gamemode: bool,
    pub notes: Vec<String>,
}
pub fn plan(r: Request) -> Result<Plan, &'static str> {
    if !(1..=4).contains(&r.resolution) {
        return Err("Resolution must be 1–4");
    }
    let requested = r
        .override_gpu
        .as_deref()
        .filter(|s| !s.is_empty())
        .unwrap_or(&r.default_gpu);
    if !["builtin", "nvidia", "auto"].contains(&requested) {
        return Err("Invalid GPU choice");
    }
    let mut notes = vec![];
    // PS2 intentionally prefers integrated graphics in auto: existing 940MX
    // hardware tests showed offload can be slower. Explicit choices preserved.
    let wants_nvidia = requested == "nvidia" || (requested == "auto" && r.system != "ps2");
    let gpu = if wants_nvidia && r.nvidia_ready {
        "nvidia"
    } else {
        "builtin"
    };
    if wants_nvidia && !r.nvidia_ready {
        notes.push("NVIDIA offload unavailable; built-in fallback".into());
    }
    let resolution = if r.weak_gpu && r.resolution > 2 {
        notes.push("Suggested 2x cap on weak GPU; benchmark before applying".into());
        2
    } else {
        r.resolution
    };
    Ok(Plan {
        gpu: gpu.into(),
        resolution,
        overlay: r.overlay,
        gamemode: r.gamemode,
        notes,
    })
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn ps2_auto() {
        let p = plan(Request {
            system: "ps2".into(),
            default_gpu: "auto".into(),
            override_gpu: None,
            nvidia_ready: true,
            resolution: 4,
            weak_gpu: false,
            overlay: true,
            gamemode: true,
        })
        .unwrap();
        assert_eq!(p.gpu, "builtin");
        assert_eq!(p.resolution, 4);
    }
}
