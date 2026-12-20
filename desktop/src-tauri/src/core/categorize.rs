//! File categories, mirroring `grabbox/engine/categorize.py` and the
//! Kotlin `Categorize.kt`.
//!
//! A finished file is sorted into a subfolder under the download root:
//! archives, video, audio, documents, programs or other. The extension
//! decides, because that is what the user recognises; the content type
//! is the fallback for a link with no useful name.

use std::path::{Path, PathBuf};

/// Extension to category.
pub const EXT_CATEGORIES: &[(&str, &str)] = &[
    // archives
    ("zip", "archives"),
    ("rar", "archives"),
    ("7z", "archives"),
    ("tar", "archives"),
    ("gz", "archives"),
    ("tgz", "archives"),
    ("bz2", "archives"),
    ("xz", "archives"),
    ("zst", "archives"),
    ("iso", "archives"),
    ("cab", "archives"),
    ("arj", "archives"),
    // video
    ("mp4", "video"),
    ("mkv", "video"),
    ("webm", "video"),
    ("mov", "video"),
    ("avi", "video"),
    ("m4v", "video"),
    ("flv", "video"),
    ("ts", "video"),
    ("mpg", "video"),
    ("mpeg", "video"),
    ("3gp", "video"),
    ("wmv", "video"),
    ("m2ts", "video"),
    // audio
    ("mp3", "audio"),
    ("m4a", "audio"),
    ("aac", "audio"),
    ("opus", "audio"),
    ("ogg", "audio"),
    ("oga", "audio"),
    ("flac", "audio"),
    ("wav", "audio"),
    ("wma", "audio"),
    ("aiff", "audio"),
    ("m4b", "audio"),
    // documents
    ("pdf", "documents"),
    ("epub", "documents"),
    ("mobi", "documents"),
    ("txt", "documents"),
    ("md", "documents"),
    ("csv", "documents"),
    ("rtf", "documents"),
    ("doc", "documents"),
    ("docx", "documents"),
    ("xls", "documents"),
    ("xlsx", "documents"),
    ("ppt", "documents"),
    ("pptx", "documents"),
    ("odt", "documents"),
    ("ods", "documents"),
    ("json", "documents"),
    ("xml", "documents"),
    ("srt", "documents"),
    ("vtt", "documents"),
    // programs
    ("exe", "programs"),
    ("msi", "programs"),
    ("apk", "programs"),
    ("dmg", "programs"),
    ("pkg", "programs"),
    ("deb", "programs"),
    ("rpm", "programs"),
    ("appimage", "programs"),
    ("jar", "programs"),
    ("ipa", "programs"),
    ("snap", "programs"),
    ("flatpakref", "programs"),
    ("run", "programs"),
    ("bin", "programs"),
];

/// Content type to category, for a link with no useful extension.
pub const TYPE_CATEGORIES: &[(&str, &str)] = &[
    ("video", "video"),
    ("audio", "audio"),
    ("image", "other"),
    ("text", "documents"),
    ("application/pdf", "documents"),
    ("application/epub", "documents"),
    ("application/zip", "archives"),
    ("application/x-7z-compressed", "archives"),
    ("application/x-rar-compressed", "archives"),
    ("application/gzip", "archives"),
    ("application/x-tar", "archives"),
    ("application/x-iso9660-image", "archives"),
    ("application/vnd.android.package-archive", "programs"),
    ("application/x-msdownload", "programs"),
    ("application/x-apple-diskimage", "programs"),
    ("application/java-archive", "programs"),
];

/// The category a file belongs to.
///
/// The extension wins when it is one we know; otherwise the content
/// type decides; otherwise it is `other`.
pub fn of(filename: Option<&str>, content_type: Option<&str>) -> &'static str {
    if let Some(name) = filename {
        let ext = Path::new(name)
            .extension()
            .and_then(|e| e.to_str())
            .unwrap_or("")
            .to_ascii_lowercase();
        if let Some((_, category)) = EXT_CATEGORIES.iter().find(|(e, _)| *e == ext) {
            return category;
        }
    }
    let ctype = content_type
        .map(|c| c.split(';').next().unwrap_or("").trim().to_ascii_lowercase())
        .unwrap_or_default();
    if ctype.is_empty() {
        return "other";
    }
    if let Some((_, category)) = TYPE_CATEGORIES.iter().find(|(t, _)| *t == ctype) {
        return category;
    }
    if ctype.starts_with("video/") {
        "video"
    } else if ctype.starts_with("audio/") {
        "audio"
    } else if ctype.starts_with("text/") {
        "documents"
    } else {
        "other"
    }
}

/// The directory a file of this category belongs in.
///
/// A `group` from a batch list is a subfolder of the category, so a
/// list of course downloads can land in `video/course-name/` without
/// disturbing the rest.
pub fn folder_for(root: &Path, category: &str, group: Option<&str>) -> PathBuf {
    let mut path = root.join(category);
    if let Some(name) = group {
        let safe: String = name
            .chars()
            .map(|c| match c {
                '\\' | '/' | ':' | '*' | '?' | '"' | '<' | '>' | '|' => '_',
                other => other,
            })
            .collect();
        let safe = safe.trim().trim_matches('.').to_string();
        if !safe.is_empty() {
            path = path.join(safe);
        }
    }
    path
}

/// Human label for a category.
pub fn label(category: &str) -> &'static str {
    crate::spec::category_label(category)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn extensions_map_to_categories() {
        assert_eq!(of(Some("archive.zip"), None), "archives");
        assert_eq!(of(Some("movie.mkv"), None), "video");
        assert_eq!(of(Some("song.mp3"), None), "audio");
        assert_eq!(of(Some("book.pdf"), None), "documents");
        assert_eq!(of(Some("setup.exe"), None), "programs");
        assert_eq!(of(Some("unknown.xyz"), None), "other");
    }

    #[test]
    fn the_content_type_is_the_fallback() {
        assert_eq!(of(Some("noextension"), Some("video/mp4")), "video");
        assert_eq!(of(Some("noextension"), Some("application/zip")), "archives");
    }

    #[test]
    fn the_extension_wins_over_the_content_type() {
        assert_eq!(of(Some("song.mp3"), Some("video/mp4")), "audio");
    }

    #[test]
    fn a_group_cannot_escape_its_folder() {
        let root = Path::new("/downloads");
        let path = folder_for(root, "video", Some("../../etc"));
        assert!(path.starts_with(root.join("video")));
    }
}
