use anyhow::{Context, Result, ensure};
use image::{DynamicImage, Rgba};
#[derive(Clone, Copy, Debug)]
pub enum Edit {
    Crop,
    Redact,
    Rectangle,
    Arrow,
    Blur,
}
pub fn apply(img: &DynamicImage, mode: Edit, a: (u32, u32), b: (u32, u32)) -> Result<DynamicImage> {
    let (x, y) = (a.0.min(b.0), a.1.min(b.1));
    let (r, t) = (a.0.max(b.0), a.1.max(b.1));
    // An arrow may be perfectly horizontal or vertical; the others need an area.
    let drawable = if matches!(mode, Edit::Arrow) {
        a != b
    } else {
        r > x && t > y
    };
    ensure!(
        r < img.width() && t < img.height() && drawable,
        "Invalid selection"
    );
    if matches!(mode, Edit::Crop) {
        return Ok(img.crop_imm(x, y, r - x + 1, t - y + 1));
    }
    let mut out = img.to_rgba8();
    let ink = Rgba([220, 45, 55, 255]);
    match mode {
        Edit::Redact => {
            for yy in y..=t {
                for xx in x..=r {
                    out.put_pixel(xx, yy, Rgba([0, 0, 0, 255]));
                }
            }
        }
        Edit::Rectangle => {
            for yy in y..=t {
                for xx in x..=r {
                    if xx - x < 3 || r - xx < 3 || yy - y < 3 || t - yy < 3 {
                        out.put_pixel(xx, yy, ink);
                    }
                }
            }
        }
        Edit::Arrow => {
            let mut line = |a: (f64, f64), b: (f64, f64)| {
                let steps = (a.0 - b.0).abs().max((a.1 - b.1).abs()).ceil().max(1.) as u32;
                for i in 0..=steps {
                    let f = i as f64 / steps as f64;
                    let xx = (a.0 + (b.0 - a.0) * f).round() as i64;
                    let yy = (a.1 + (b.1 - a.1) * f).round() as i64;
                    for dy in -1..=1 {
                        for dx in -1..=1 {
                            let (px, py) = (xx + dx, yy + dy);
                            if px >= 0
                                && py >= 0
                                && px < out.width() as i64
                                && py < out.height() as i64
                            {
                                out.put_pixel(px as u32, py as u32, ink);
                            }
                        }
                    }
                }
            };
            let start = (a.0 as f64, a.1 as f64);
            let end = (b.0 as f64, b.1 as f64);
            line(start, end);
            let angle = (end.1 - start.1).atan2(end.0 - start.0);
            for delta in [-0.55, 0.55] {
                let h = angle + delta;
                line(end, (end.0 - 18. * h.cos(), end.1 - 18. * h.sin()));
            }
        }
        Edit::Blur => {
            let cropped = img
                .crop_imm(x, y, r - x + 1, t - y + 1)
                .blur(12.0)
                .to_rgba8();
            for (xx, yy, pixel) in cropped.enumerate_pixels() {
                out.put_pixel(x + xx, y + yy, *pixel);
            }
        }
        Edit::Crop => unreachable!(),
    }
    Ok(DynamicImage::ImageRgba8(out))
}
pub fn text(img: &DynamicImage, origin: (u32, u32), text: &str) -> Result<DynamicImage> {
    use font8x8::UnicodeFonts;
    ensure!(
        !text.is_empty() && text.chars().count() <= 120,
        "Enter 1–120 characters"
    );
    let mut out = img.to_rgba8();
    let mut x = origin.0;
    for ch in text.chars() {
        let glyph = font8x8::BASIC_FONTS
            .get(ch)
            .context("Unsupported text character")?;
        ensure!(
            x.checked_add(16).is_some_and(|v| v <= out.width())
                && origin.1.checked_add(16).is_some_and(|v| v <= out.height()),
            "Text exceeds image"
        );
        for (row, bits) in glyph.iter().enumerate() {
            for col in 0..8u32 {
                if bits & (1u8 << col) != 0 {
                    for dy in 0..2 {
                        for dx in 0..2 {
                            out.put_pixel(
                                x + col * 2 + dx,
                                origin.1 + row as u32 * 2 + dy,
                                Rgba([220, 45, 55, 255]),
                            );
                        }
                    }
                }
            }
        }
        x += 16;
    }
    Ok(DynamicImage::ImageRgba8(out))
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn crop_and_redact() {
        let img = DynamicImage::ImageRgba8(image::RgbaImage::from_pixel(
            12,
            12,
            Rgba([255, 255, 255, 255]),
        ));
        assert_eq!(apply(&img, Edit::Crop, (2, 2), (5, 5)).unwrap().width(), 4);
        let red = apply(&img, Edit::Redact, (2, 2), (5, 5))
            .unwrap()
            .to_rgba8();
        assert_eq!(*red.get_pixel(2, 2), Rgba([0, 0, 0, 255]));
        assert_eq!(*red.get_pixel(1, 1), Rgba([255, 255, 255, 255]));
        assert!(apply(&img, Edit::Crop, (0, 0), (99, 99)).is_err());
    }
    #[test]
    fn arrows_can_be_straight() {
        let img = DynamicImage::ImageRgba8(image::RgbaImage::from_pixel(
            40,
            40,
            Rgba([255, 255, 255, 255]),
        ));
        for (a, b) in [((5, 20), (35, 20)), ((20, 35), (20, 5))] {
            let out = apply(&img, Edit::Arrow, a, b).unwrap().to_rgba8();
            assert_eq!(*out.get_pixel(20, 20), Rgba([220, 45, 55, 255]));
        }
        assert!(apply(&img, Edit::Arrow, (5, 5), (5, 5)).is_err());
        assert!(apply(&img, Edit::Crop, (5, 20), (35, 20)).is_err());
    }
}
