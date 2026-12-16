use serde::{Deserialize, Serialize};
#[derive(Deserialize, Serialize)]
pub struct Record {
    pub game: String,
    pub system: String,
    pub gpu: String,
    pub driver: String,
    pub resolution: u8,
    pub runner: String,
    pub result: Rating,
    pub notes: String,
}
#[derive(Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Rating {
    Untested,
    Playable,
    Issues,
    Failed,
}
pub fn validate(r: &Record) -> bool {
    !r.game.trim().is_empty()
        && r.game.len() <= 512
        && r.system.len() <= 64
        && r.gpu.len() <= 256
        && r.driver.len() <= 256
        && r.runner.len() <= 256
        && r.notes.len() <= 4096
        && (1..=4).contains(&r.resolution)
}
