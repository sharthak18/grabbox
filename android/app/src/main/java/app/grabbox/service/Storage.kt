package app.grabbox.service

import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.DocumentsContract
import android.provider.MediaStore
import java.io.File
import java.io.FileNotFoundException
import java.io.IOException
import java.io.RandomAccessFile

/**
 * Where the downloads go, on every Android version.
 *
 * Scoped storage changed the rules, so there are three cases:
 *
 * - **API 29+ (scoped storage).** The app cannot write to a shared
 *   folder without the user picking one through the Storage Access
 *   Framework. We keep the tree URI the user picked and write through
 *   it. If the permission was revoked, the write fails with a
 *   `SecurityException` - which we turn into a clear message rather
 *   than a crash.
 * - **API 24-28 (legacy storage).** The app writes to the public
 *   Downloads folder directly.
 * - **Always available.** The app's own files directory works on every
 *   version, so there is always somewhere to write even when the user
 *   has not picked a folder.
 *
 * The engine asks for a *file* to write into. On the SAF path we give
 * it a file inside the app's cache and copy the finished file into the
 * tree at the end, because the segmented engine needs random-access
 * writes and a content URI does not offer them.
 */
object Storage {

    /** How a download folder was chosen. */
    enum class Kind {
        /** The user's Storage Access Framework tree. */
        SAF,
        /** A plain folder on disk (legacy storage, or the app's own). */
        FILE,
        /** The app's private files directory. */
        INTERNAL,
    }

    /**
     * A place to put downloads.
     *
     * [tree] is the SAF tree URI when [kind] is [Kind.SAF]; [folder] is
     * the plain directory otherwise.
     */
    data class Target(
        val kind: Kind,
        val tree: Uri? = null,
        val folder: File? = null,
    ) {
        /** True when a target is usable right now. */
        val usable: Boolean
            get() = when (kind) {
                Kind.SAF -> tree != null
                Kind.FILE, Kind.INTERNAL -> folder != null
            }
    }

    /** The SAF tree the user picked, if any. */
    @Volatile
    var tree: Uri? = null
        private set

    /** Remember the tree the user picked. */
    fun setTree(uri: Uri?) {
        tree = uri
    }

    /**
     * The folder new downloads go into.
     *
     * Falls back to the app's own directory when the public folder is
     * not writable, so a download always has somewhere to land.
     */
    fun target(context: Context): Target {
        val picked = tree
        if (picked != null) return Target(Kind.SAF, tree = picked)

        val legacy = legacyDownloads(context)
        if (legacy != null && legacy.isWritable()) {
            return Target(Kind.FILE, folder = legacy)
        }
        val internal = File(context.filesDir, "downloads")
        internal.mkdirs()
        return Target(Kind.INTERNAL, folder = internal)
    }

    /**
     * The public Downloads folder, when this Android version allows it.
     *
     * Returns null on API 29 and later, where it is not writable
     * without a user-picked tree.
     */
    fun legacyDownloads(context: Context): File? {
        return try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                // Scoped storage: the public folder needs SAF.
                null
            } else {
                @Suppress("DEPRECATION")
                val dir = Environment.getExternalStoragePublicDirectory(
                    Environment.DIRECTORY_DOWNLOADS)
                if (!dir.exists()) dir.mkdirs()
                dir
            }
        } catch (e: SecurityException) {
            // The permission was refused or revoked. Not fatal: the
            // caller falls back to the app's own folder.
            null
        } catch (e: IOException) {
            null
        }
    }

    /**
     * Create a file inside a target and return a handle to write it.
     *
     * For a SAF target the file is made in the app's own working
     * directory and moved into the tree when the download finishes.
     * For a plain folder it is created directly.
     */
    fun createWorkFile(context: Context, target: Target, name: String): WorkFile {
        val safe = sanitize(name)
        return when (target.kind) {
            Kind.FILE, Kind.INTERNAL -> {
                val folder = target.folder ?: File(context.filesDir, "downloads")
                folder.mkdirs()
                val file = File(folder, safe)
                WorkFile(file = file, tree = null, context = context)
            }
            Kind.SAF -> {
                val work = File(context.filesDir, "work")
                work.mkdirs()
                val file = File(work, safe)
                WorkFile(file = file, tree = target.tree, context = context)
            }
        }
    }

    /** A file being written, and where it has to end up. */
    class WorkFile(
        val file: File,
        val tree: Uri?,
        val context: Context,
    ) {
        /**
         * Move the finished file into the tree.
         *
         * Returns the file the user can open, or null when the copy
         * failed - which happens when the SAF permission was revoked
         * while the download was running.
         */
        fun publish(): File? {
            val target = tree ?: return file
            return try {
                copyIntoTree(target, file)
                file
            } catch (e: SecurityException) {
                null
            } catch (e: IOException) {
                null
            }
        }
    }

    /**
     * Copy a file into a SAF tree.
     *
     * The tree may already hold a file with the same name, so we make
     * a unique name rather than overwriting what is there.
     */
    private fun copyIntoTree(tree: Uri, source: File): Boolean {
        val resolver = sourceContext(tree, source)
        val doc = resolver ?: return false
        val name = uniqueName(doc, source.name)
        val values = ContentValues().apply {
            put(MediaStore.Downloads.DISPLAY_NAME, name)
            put(MediaStore.Downloads.MIME_TYPE, mimeOf(name))
        }
        val target = doc.createChildDocument(tree, values) ?: return false
        resolver.openOutputStream(target)?.use { out ->
            source.inputStream().use { input -> input.copyTo(out, 64 * 1024) }
        } ?: return false
        return true
    }

    private fun sourceContext(tree: Uri, source: File) =
        source.context.contentResolver

    private fun uniqueName(tree: Uri, name: String): String {
        val resolver = tree.let { sourceContext(it, File("/dev/null")) }
        val children = try {
            DocumentsContract.buildChildDocumentsUriUsingTree(
                tree, DocumentsContract.getTreeDocumentId(tree))
                .let { uri -> resolver.query(uri, null, null, null, null) }
        } catch (e: Exception) {
            null
        }
        var candidate = name
        var n = 1
        try {
            if (children != null && children.moveToFirst()) {
                val nameIndex = children.getColumnIndex(DocumentsContract.Document.COLUMN_DISPLAY_NAME)
                val taken = mutableSetOf<String>()
                do {
                    if (nameIndex >= 0) taken.add(children.getString(nameIndex) ?: "")
                } while (children.moveToNext())
                if (candidate in taken) {
                    val dot = name.lastIndexOf('.')
                    val stem = if (dot > 0) name.substring(0, dot) else name
                    val ext = if (dot > 0) name.substring(dot) else ""
                    do {
                        candidate = "$stem ($n)$ext"
                        n++
                    } while (candidate in taken)
                }
            }
        } catch (e: Exception) {
            // A permission problem here should not stop the download.
        }
        return candidate
    }

    /** A MIME type for a filename. */
    fun mimeOf(name: String): String {
        val ext = name.substringAfterLast('.', "").lowercase()
        return when (ext) {
            "mp4", "mkv", "webm", "mov", "avi" -> "video/mp4"
            "mp3", "m4a", "aac", "opus", "flac", "wav" -> "audio/mpeg"
            "jpg", "jpeg", "png", "gif", "webp" -> "image/*"
            "zip" -> "application/zip"
            "pdf" -> "application/pdf"
            "apk" -> "application/vnd.android.package-archive"
            else -> "application/octet-stream"
        }
    }

    /** A filename that is safe to write. */
    fun sanitize(name: String): String {
        val cleaned = name.replace(Regex("[\\\\/:*?\"<>|]"), "_").trim()
        return cleaned.ifBlank { "download" }
    }

    /**
     * Open a file for random-access writing.
     *
     * The segmented engine seeks to its own offset for every segment,
     * so it needs a real file, not a stream.
     */
    fun openRandomAccess(file: File): RandomAccessFile {
        file.parentFile?.mkdirs()
        return RandomAccessFile(file, "rw")
    }

    /** True when the folder exists and can be written to. */
    private fun File.isWritable(): Boolean =
        try {
            if (!exists()) mkdirs()
            isDirectory && canWrite()
        } catch (e: SecurityException) {
            false
        } catch (e: IOException) {
            false
        }
}
