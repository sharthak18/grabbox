package app.grabbox.work

/**
 * File categories, mirroring `grabbox/engine/categorize.py` and the
 * Rust `categorize.rs`.
 *
 * A finished file is sorted into a subfolder under the download root:
 * archives, video, audio, documents, programs or other. The extension
 * decides, because that is what the user recognises; the content type
 * is the fallback for a link with no useful name.
 */
object Categorize {

    /** Extension to category. */
    val EXT_CATEGORIES: Map<String, String> = mapOf(
        // archives
        "zip" to "archives", "rar" to "archives", "7z" to "archives",
        "tar" to "archives", "gz" to "archives", "tgz" to "archives",
        "bz2" to "archives", "xz" to "archives", "zst" to "archives",
        "iso" to "archives", "cab" to "archives", "arj" to "archives",
        // video
        "mp4" to "video", "mkv" to "video", "webm" to "video",
        "mov" to "video", "avi" to "video", "m4v" to "video",
        "flv" to "video", "ts" to "video", "mpg" to "video",
        "mpeg" to "video", "3gp" to "video", "wmv" to "video",
        "m2ts" to "video",
        // audio
        "mp3" to "audio", "m4a" to "audio", "aac" to "audio",
        "opus" to "audio", "ogg" to "audio", "oga" to "audio",
        "flac" to "audio", "wav" to "audio", "wma" to "audio",
        "aiff" to "audio", "m4b" to "audio",
        // documents
        "pdf" to "documents", "epub" to "documents", "mobi" to "documents",
        "txt" to "documents", "md" to "documents", "csv" to "documents",
        "rtf" to "documents", "doc" to "documents", "docx" to "documents",
        "xls" to "documents", "xlsx" to "documents", "ppt" to "documents",
        "pptx" to "documents", "odt" to "documents", "ods" to "documents",
        "json" to "documents", "xml" to "documents", "srt" to "documents",
        "vtt" to "documents",
        // programs
        "exe" to "programs", "msi" to "programs", "apk" to "programs",
        "dmg" to "programs", "pkg" to "programs", "deb" to "programs",
        "rpm" to "programs", "appimage" to "programs", "jar" to "programs",
        "ipa" to "programs", "snap" to "programs", "flatpakref" to "programs",
        "run" to "programs", "bin" to "programs",
    )

    /** Content type to category, for a link with no useful extension. */
    val TYPE_CATEGORIES: Map<String, String> = mapOf(
        "video" to "video",
        "audio" to "audio",
        "image" to "other",
        "text" to "documents",
        "application/pdf" to "documents",
        "application/epub" to "documents",
        "application/zip" to "archives",
        "application/x-7z-compressed" to "archives",
        "application/x-rar-compressed" to "archives",
        "application/gzip" to "archives",
        "application/x-tar" to "archives",
        "application/x-iso9660-image" to "archives",
        "application/vnd.android.package-archive" to "programs",
        "application/x-msdownload" to "programs",
        "application/x-apple-diskimage" to "programs",
        "application/java-archive" to "programs",
    )

    /** The category a file belongs to. */
    fun of(filename: String?, contentType: String? = null): String {
        val ext = filename?.substringAfterLast('.', "")?.lowercase().orEmpty()
        EXT_CATEGORIES[ext]?.let { return it }
        val type = contentType?.substringBefore(';')?.trim()?.lowercase().orEmpty()
        if (type.isEmpty()) return "other"
        TYPE_CATEGORIES[type]?.let { return it }
        return when {
            type.startsWith("video/") -> "video"
            type.startsWith("audio/") -> "audio"
            type.startsWith("text/") -> "documents"
            else -> "other"
        }
    }

    /** The subfolder a category belongs in. */
    fun folderFor(root: String, category: String, group: String? = null): String {
        val base = java.io.File(root, category)
        val clean = group?.replace(Regex("[\\\\/:*?\"<>|]"), "_")?.trim('.', ' ')
        return if (clean.isNullOrBlank()) base.path else java.io.File(base, clean).path
    }

    /** Human label for a category. */
    fun label(category: String?): String = Spec.categoryLabel(category)
}
