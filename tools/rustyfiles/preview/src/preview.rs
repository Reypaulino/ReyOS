//! What the preview pane shows of one file. Read-only and bounded: nothing is started,
//! fetched or written, and every limit below ends in a message instead of a wait.
//! Pictures are decoded by memory-safe Rust code; PDF pages are drawn by Poppler in a
//! sandbox without network or files, which only gets the already opened file.
use crate::operations;
use gtk::{gio, glib};
use image::{DynamicImage, ImageDecoder, ImageFormat, ImageReader, Limits, imageops::FilterType};
use std::{
    fs::File,
    io::{self, BufReader, Read, Seek},
    os::unix::fs::{MetadataExt, OpenOptionsExt},
    path::Path,
    process::{Command, Stdio},
    sync::atomic::{AtomicBool, Ordering},
    time::{Duration, Instant},
};

const PICTURE_BYTES: u64 = 100 * 1024 * 1024;
const PICTURE_MEMORY: u64 = 400 * 1024 * 1024;
const PICTURE_SIDE: u32 = 30_000;
/// The longest side of what is shown.
const SHOWN_SIDE: u32 = 2000;
const PDF_TIME: Duration = Duration::from_secs(15);

pub struct Pixels {
    pub width: u32,
    pub height: u32,
    pub rgba: Vec<u8>,
}

pub enum Content {
    Text {
        text: String,
        cut: bool,
    },
    Picture(Pixels),
    Page {
        pixels: Pixels,
        page: u32,
        pages: u32,
    },
    /// Why there is nothing to see.
    Nothing(String),
}

pub struct Preview {
    /// "PDF document"
    pub kind: String,
    pub size: u64,
    /// "2026-12-28 01:02"
    pub modified: String,
    /// A picture's own size.
    pub dimensions: Option<(u32, u32)>,
    pub content: Content,
}

/// `page` counts from 1. `stop` ends it early; the result is then of no use.
pub fn load(path: &Path, page: u32, stop: &AtomicBool) -> Result<Preview, String> {
    // Without O_NONBLOCK, opening a pipe would wait for its other end.
    let mut file = std::fs::OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NONBLOCK | libc::O_NOCTTY)
        .open(path)
        .map_err(|e| match e.kind() {
            io::ErrorKind::NotFound => "This file is no longer there.".to_string(),
            io::ErrorKind::PermissionDenied => "You may not read this file.".to_string(),
            _ => format!("Cannot read this file: {e}"),
        })?;
    let meta = file.metadata().map_err(|e| e.to_string())?;
    let modified = glib::DateTime::from_unix_local(meta.mtime())
        .and_then(|t| t.format("%Y-%m-%d %H:%M"))
        .map(|t| t.to_string())
        .unwrap_or_default();
    if !meta.is_file() {
        let (kind, text) = if meta.is_dir() {
            ("Folder", "Double-click to open this folder.")
        } else {
            ("Special file", "This is not a normal file.")
        };
        return Ok(Preview {
            kind: kind.into(),
            size: 0,
            modified,
            dimensions: None,
            content: Content::Nothing(text.into()),
        });
    }
    let mut head = Vec::new();
    (&file)
        .take(4096)
        .read_to_end(&mut head)
        .and_then(|_| file.rewind())
        .map_err(|e| format!("Cannot read this file: {e}"))?;
    let (kind, _) = gio::content_type_guess(path.file_name().map(Path::new), Some(&head[..]));
    let mut kind = gio::content_type_get_description(&kind).to_string();
    let mut dimensions = None;
    // By content, not by name: that is what would be read.
    let content = if head.is_empty() {
        Content::Nothing("This file is empty.".into())
    } else if is_pdf(path, &head) {
        kind = "PDF document".into();
        pdf(&file, page, stop).unwrap_or_else(Content::Nothing)
    } else if let Some(format) = picture_format(&head) {
        kind = format!("{} picture", format.extensions_str()[0].to_uppercase());
        match picture(file, meta.len(), format) {
            Ok((pixels, own)) => {
                dimensions = Some(own);
                Content::Picture(pixels)
            }
            Err(e) => Content::Nothing(e),
        }
    } else {
        match operations::text_of(file) {
            Ok((text, cut)) => Content::Text { text, cut },
            Err(_) => Content::Nothing(
                "No preview for this kind of file yet. Open shows it in its own app.".into(),
            ),
        }
    };
    Ok(Preview {
        kind,
        size: meta.len(),
        modified,
        dimensions,
        content,
    })
}

/// Some PDFs have a few bytes before their mark; a text about PDFs has it too.
fn is_pdf(path: &Path, head: &[u8]) -> bool {
    head.starts_with(b"%PDF-")
        || path
            .extension()
            .is_some_and(|e| e.eq_ignore_ascii_case("pdf"))
            && head[..head.len().min(1024)]
                .windows(5)
                .any(|w| w == b"%PDF-")
}

fn picture_format(head: &[u8]) -> Option<ImageFormat> {
    image::guess_format(head).ok().filter(|f| {
        matches!(
            f,
            ImageFormat::Png
                | ImageFormat::Jpeg
                | ImageFormat::WebP
                | ImageFormat::Gif
                | ImageFormat::Bmp
        )
    })
}

fn picture(file: File, size: u64, format: ImageFormat) -> Result<(Pixels, (u32, u32)), String> {
    let large = || "This picture is too large to preview.".to_string();
    let explain = |e: image::ImageError| match e {
        image::ImageError::Limits(_) => large(),
        _ => "This picture is damaged or of an unknown kind.".to_string(),
    };
    if size > PICTURE_BYTES {
        return Err(large());
    }
    // It may still grow while it is read.
    let mut limits = Limits::default();
    limits.max_image_width = Some(PICTURE_SIDE);
    limits.max_image_height = Some(PICTURE_SIDE);
    limits.max_alloc = Some(PICTURE_MEMORY);
    let mut reader = ImageReader::with_format(BufReader::new(file), format);
    reader.limits(limits);
    let mut decoder = reader.into_decoder().map_err(explain)?;
    if decoder.total_bytes() > PICTURE_MEMORY {
        return Err(large());
    }
    // Phones store photos sideways and say so.
    let turn = decoder
        .orientation()
        .unwrap_or(image::metadata::Orientation::NoTransforms);
    let mut picture = DynamicImage::from_decoder(decoder).map_err(explain)?;
    // Smaller first: turning needs a second copy.
    let own = (picture.width(), picture.height());
    if own.0.max(own.1) > SHOWN_SIDE {
        picture = picture.resize(SHOWN_SIDE, SHOWN_SIDE, FilterType::Triangle);
    }
    picture.apply_orientation(turn);
    let turned = (picture.width() > picture.height()) != (own.0 > own.1);
    let own = if turned && own.0 != own.1 {
        (own.1, own.0)
    } else {
        own
    };
    Ok((pixels(picture), own))
}

fn pixels(picture: DynamicImage) -> Pixels {
    let rgba = picture.into_rgba8();
    Pixels {
        width: rgba.width(),
        height: rgba.height(),
        rgba: rgba.into_raw(),
    }
}

fn pdf(file: &File, page: u32, stop: &AtomicBool) -> Result<Content, String> {
    let info = sandboxed(&["pdfinfo", "/proc/self/fd/0"], file, 64 * 1024, stop)?;
    let pages = String::from_utf8_lossy(&info)
        .lines()
        .find_map(|line| line.strip_prefix("Pages:")?.trim().parse::<u32>().ok())
        .filter(|&n| n > 0)
        .ok_or("This PDF has no pages.")?;
    let page = page.clamp(1, pages);
    let (number, side) = (page.to_string(), SHOWN_SIDE.to_string());
    let drawn = sandboxed(
        &[
            "pdftoppm",
            "-f",
            &number,
            "-l",
            &number,
            "-cropbox",
            "-scale-to",
            &side,
            "/proc/self/fd/0",
        ],
        file,
        u64::from(SHOWN_SIDE) * u64::from(SHOWN_SIDE) * 3 + 1024,
        stop,
    )?;
    let picture = image::load_from_memory_with_format(&drawn, ImageFormat::Pnm)
        .map_err(|_| "This page can't be shown.")?;
    Ok(Content::Page {
        pixels: pixels(picture),
        page,
        pages,
    })
}

/// Runs one of Poppler's tools on `file` (its standard input) and returns its output.
/// It sees /usr and the fonts, nothing of the user's, and has no network.
fn sandboxed(tool: &[&str], file: &File, limit: u64, stop: &AtomicBool) -> Result<Vec<u8>, String> {
    let failed = |e: io::Error| format!("PDF previews don't work here: {e}");
    let mut child = Command::new("/usr/bin/bwrap")
        .args([
            "--unshare-all",
            "--die-with-parent",
            "--new-session",
            "--clearenv",
        ])
        .args([
            "--setenv", "PATH", "/usr/bin", "--setenv", "LC_ALL", "C.UTF-8",
        ])
        .args(["--ro-bind", "/usr", "/usr"])
        .args([
            "--symlink",
            "usr/lib",
            "/lib",
            "--symlink",
            "usr/lib",
            "/lib64",
        ])
        .args(["--ro-bind-try", "/etc/fonts", "/etc/fonts"])
        .args([
            "--ro-bind-try",
            "/var/cache/fontconfig",
            "/var/cache/fontconfig",
        ])
        .args([
            "--proc", "/proc", "--dev", "/dev", "--size", "67108864", "--tmpfs", "/tmp",
        ])
        .args([
            "--",
            "/usr/bin/prlimit",
            "--as=2147483648",
            "--cpu=15",
            "--core=0",
            "--",
        ])
        .args(tool)
        .stdin(Stdio::from(file.try_clone().map_err(failed)?))
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(failed)?;
    let (out, err) = (child.stdout.take(), child.stderr.take());
    let read = |pipe: Option<Box<dyn Read + Send>>, limit: u64| {
        std::thread::spawn(move || {
            let mut data = Vec::new();
            if let Some(pipe) = pipe {
                let _ = pipe.take(limit).read_to_end(&mut data);
            }
            data
        })
    };
    let out = read(out.map(|p| Box::new(p) as _), limit + 1);
    let err = read(err.map(|p| Box::new(p) as _), 16 * 1024);
    let start = Instant::now();
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break Some(status),
            Ok(None) if start.elapsed() < PDF_TIME && !stop.load(Ordering::Relaxed) => {
                std::thread::sleep(Duration::from_millis(10));
            }
            // Its sandbox ends with it.
            _ => {
                let _ = child.kill();
                let _ = child.wait();
                break None;
            }
        }
    };
    let out = out.join().unwrap_or_default();
    let err = err.join().unwrap_or_default();
    let err = String::from_utf8_lossy(&err);
    match status {
        None => Err("This PDF takes too long to show.".into()),
        Some(status) if status.success() && out.len() as u64 <= limit => Ok(out),
        _ if err.contains("Incorrect password") => {
            Err("This PDF is locked with a password.".into())
        }
        _ if err.starts_with("bwrap:") => {
            Err("PDF previews don't work here: the sandbox can't start.".into())
        }
        _ => Err("This PDF can't be shown. It may be damaged.".into()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{fs, path::PathBuf};

    struct Dir(PathBuf);
    impl Dir {
        fn new(name: &str) -> Self {
            let dir = std::env::temp_dir().join(format!("reyfx-pv-{name}-{}", std::process::id()));
            fs::create_dir(&dir).unwrap();
            Self(dir)
        }
        fn file(&self, name: &str, data: &[u8]) -> PathBuf {
            fs::write(self.0.join(name), data).unwrap();
            self.0.join(name)
        }
    }
    impl Drop for Dir {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    fn see(path: &Path, page: u32) -> Preview {
        load(path, page, &AtomicBool::new(false)).unwrap()
    }
    fn nothing(path: &Path) -> String {
        match see(path, 1).content {
            Content::Nothing(why) => why,
            _ => panic!("{} has a preview", path.display()),
        }
    }

    #[test]
    fn text_by_content_not_name() {
        let d = Dir::new("text");
        let p = d.file("notes.pdf", "hé\n".as_bytes());
        let seen = see(&p, 1);
        assert!(matches!(seen.content, Content::Text { ref text, cut: false } if text == "hé\n"));
        assert_eq!(seen.size, 4);
        let long = d.file("long.txt", &vec![b'a'; 100_000]);
        assert!(matches!(
            see(&long, 1).content,
            Content::Text { cut: true, .. }
        ));
        assert!(nothing(&d.file("x.docx", b"PK\x03\x04\0\0")).contains("No preview"));
        assert!(nothing(&d.file("empty", b"")).contains("empty"));
        assert!(load(&d.0.join("gone"), 1, &AtomicBool::new(false)).is_err());
    }

    #[test]
    fn special_files_do_not_block() {
        let d = Dir::new("special");
        let pipe = d.0.join("pipe");
        rustix::fs::mknodat(
            rustix::fs::CWD,
            &pipe,
            rustix::fs::FileType::Fifo,
            0o600.into(),
            0,
        )
        .unwrap();
        assert!(nothing(&pipe).contains("not a normal"));
        assert_eq!(see(&d.0, 1).kind, "Folder");
    }

    #[test]
    fn pictures_are_made_smaller_and_damage_is_reported() {
        let d = Dir::new("picture");
        for (name, format) in [("a.png", ImageFormat::Png), ("a.jpg", ImageFormat::Jpeg)] {
            let path = d.0.join(name);
            image::RgbImage::from_pixel(2400, 1200, image::Rgb([200, 0, 0]))
                .save_with_format(&path, format)
                .unwrap();
            let seen = see(&path, 1);
            assert_eq!(seen.dimensions, Some((2400, 1200)));
            let Content::Picture(p) = seen.content else {
                panic!("{name}")
            };
            assert_eq!((p.width, p.height), (2000, 1000));
            assert_eq!(p.rgba.len(), 2000 * 1000 * 4);
            assert!(p.rgba[0] > 190 && p.rgba[1] < 10);
            let mut data = fs::read(&path).unwrap();
            data.truncate(60);
            assert!(nothing(&d.file("cut", &data)).contains("damaged"));
        }
    }

    #[test]
    fn a_huge_picture_is_refused_before_it_is_decoded() {
        let d = Dir::new("bomb");
        // A BMP header that claims 29000 x 29000 pixels.
        let mut data = b"BM\0\0\0\0\0\0\0\0\x36\0\0\0\x28\0\0\0".to_vec();
        data.extend(29_000u32.to_le_bytes());
        data.extend(29_000u32.to_le_bytes());
        data.extend(b"\x01\0\x18\0");
        data.extend([0; 24]);
        assert!(nothing(&d.file("bomb.bmp", &data)).contains("too large"));
    }

    #[test]
    fn a_text_about_pdf_is_text() {
        let d = Dir::new("pdf-text");
        let path = d.file("notes.txt", b"A PDF starts with %PDF-1.7\n");
        assert!(matches!(see(&path, 1).content, Content::Text { .. }));
    }

    fn two_pages() -> Vec<u8> {
        let mut pdf = String::from(
            "%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n\
             2 0 obj<</Type/Pages/Count 2/Kids[3 0 R 5 0 R]>>endobj\n",
        );
        for (n, color) in [(3, "1 0 0"), (5, "0 0 1")] {
            let draw = format!("{color} rg 0 0 200 100 re f");
            pdf += &format!(
                "{n} 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 100]/Contents {} 0 R>>endobj\n\
                 {} 0 obj<</Length {}>>stream\n{draw}\nendstream endobj\n",
                n + 1,
                n + 1,
                draw.len()
            );
        }
        (pdf + "trailer<</Root 1 0 R/Size 7>>\n%%EOF\n").into_bytes()
    }

    #[test]
    fn pdf_pages() {
        let d = Dir::new("pdf");
        let path = d.file("no-extension", &two_pages());
        if let Content::Nothing(why) = see(&path, 1).content {
            // Building a package in a container: no sandbox, so also no PDF.
            assert!(why.contains("don't work here"), "{why}");
            eprintln!("SKIPPED: PDF pages, {why}");
            return;
        }
        for (ask, get, color) in [
            (1, 1, [255, 0, 0]),
            (2, 2, [0, 0, 255]),
            (9, 2, [0, 0, 255]),
        ] {
            let Content::Page {
                pixels,
                page,
                pages,
            } = see(&path, ask).content
            else {
                panic!("page {ask}")
            };
            assert_eq!((page, pages), (get, 2));
            assert_eq!((pixels.width, pixels.height), (2000, 1000));
            assert_eq!(pixels.rgba[..3], color);
        }
        // Something before the mark: only a PDF by its name too.
        let mut late = b"junk\n".to_vec();
        late.extend(two_pages());
        assert!(matches!(
            see(&d.file("late.PDF", &late), 1).content,
            Content::Page { .. }
        ));
        assert!(nothing(&d.file("bad.pdf", b"%PDF-1.4\nnothing here")).contains("damaged"));
        let start = Instant::now();
        let _ = load(&path, 1, &AtomicBool::new(true));
        assert!(start.elapsed() < Duration::from_secs(2));
        // The sandbox has no network and none of the user's files.
        let f = File::open(&path).unwrap();
        let run = |tool: &[&str]| sandboxed(tool, &f, 4096, &AtomicBool::new(false));
        let seen =
            String::from_utf8(run(&["ls", "/", "/home", "/etc"]).unwrap_or_default()).unwrap();
        assert!(!seen.contains("home"), "{seen}");
        let net = String::from_utf8(run(&["cat", "/proc/net/dev"]).unwrap()).unwrap();
        assert_eq!(net.lines().filter(|l| l.contains(':')).count(), 1, "{net}");
    }
}
