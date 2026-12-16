#![forbid(unsafe_code)]
pub mod edit;
pub mod legacy_modes;
pub mod native_record;
pub mod recording;
use anyhow::{Context, ensure};
use image::{DynamicImage, ImageReader};
use std::{
    fs,
    io::{self, Read},
    path::Path,
};

pub async fn screenshot() -> anyhow::Result<std::path::PathBuf> {
    let request = ashpd::desktop::screenshot::Screenshot::request()
        .interactive(true)
        .send()
        .await?;
    let response = request.response()?;
    response
        .uri()
        .to_file_path()
        .map_err(|_| anyhow::anyhow!("Portal did not return a local file"))
}

// Bound encoded bytes, dimensions and decoded allocations before presenting the image.
pub fn read_capture(path: &Path) -> anyhow::Result<DynamicImage> {
    let metadata = fs::metadata(path)?;
    ensure!(metadata.is_file(), "Capture is not a regular file");
    let file = fs::File::open(path)?;
    ensure!(file.metadata()?.is_file(), "Capture is not a regular file");
    let mut bytes = Vec::new();
    file.take(64 * 1024 * 1024 + 1).read_to_end(&mut bytes)?;
    ensure!(bytes.len() <= 64 * 1024 * 1024, "Capture exceeds 64 MiB");
    let mut reader = ImageReader::with_format(io::Cursor::new(bytes), image::ImageFormat::Png);
    let mut limits = image::Limits::default();
    limits.max_image_width = Some(16384);
    limits.max_image_height = Some(16384);
    limits.max_alloc = Some(256 * 1024 * 1024);
    reader.limits(limits);
    reader.decode().context("Decode portal PNG")
}

// Save privately and atomically without overwriting another file.
pub fn save_new(img: &DynamicImage, destination: &Path) -> anyhow::Result<()> {
    let parent = destination
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    let mut temp = tempfile::NamedTempFile::new_in(parent)?;
    img.write_to(temp.as_file_mut(), image::ImageFormat::Png)?;
    temp.as_file().sync_all()?;
    temp.persist_noclobber(destination).map_err(|e| e.error)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn refuses_overwrite_and_saves_png() {
        let dir = tempfile::tempdir().unwrap();
        let p = dir.path().join("capture.png");
        let img = DynamicImage::new_rgba8(10, 10);
        save_new(&img, &p).unwrap();
        assert_eq!(read_capture(&p).unwrap().width(), 10);
        assert!(save_new(&img, &p).is_err());
        assert_eq!(read_capture(&p).unwrap().height(), 10);
    }
    #[test]
    fn rejects_invalid_capture() {
        let dir = tempfile::tempdir().unwrap();
        let p = dir.path().join("invalid.png");
        fs::write(&p, b"not an image").unwrap();
        assert!(read_capture(&p).is_err());
    }
}
