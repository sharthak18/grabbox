package app.grabbox.ui

import android.annotation.SuppressLint
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.JavascriptInterface
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowBack
import androidx.compose.material.icons.filled.ArrowForward
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView

/**
 * The VidMate move: browse inside the app, and when a page holds something
 * downloadable — a <video>, a media file, a download link — the Grab button
 * lights up and hands the URL to the normal probe-and-pick flow. Nothing
 * here downloads by itself; it only *finds*, the engine does the rest.
 */
private val MEDIA_EXTS = listOf(
    ".mp4", ".webm", ".mkv", ".mov", ".mp3", ".m4a", ".opus", ".ogg",
    ".flac", ".wav", ".m3u8", ".mpd", ".zip", ".apk",
)

private fun isMediaUrl(url: String): Boolean {
    val path = url.lowercase().substringBefore("?").substringBefore("#")
    return MEDIA_EXTS.any { path.endsWith(it) }
}

/**
 * The floating download icon, injected into the page.
 *
 * This is the same idea as the browser extension's hover button: find
 * the element the user is touching, work out what it points at, and put
 * a small download button right on top of it. A tap on the button hands
 * the URL to [onGrab], which starts the normal probe-and-pick flow.
 *
 * The script is deliberately self-contained and defensive. It runs in
 * pages we do not control, so every step assumes the DOM may be
 * hostile: no globals are assumed, every lookup is guarded, and the
 * button is removed when the page navigates away.
 */
private const val GRAB_OVERLAY_JS = """
(function () {
  if (window.__grabboxOverlay) { window.__grabboxOverlay.refresh(); return; }
  var EXT_LIST = "mp4|mkv|webm|mov|avi|m4v|flv|ts|mpg|mpeg|3gp|wmv|mp3|m4a|aac|opus|ogg|oga|flac|wav|wma|aiff|jpg|jpeg|png|gif|webp|bmp|svg|avif|exe|msi|apk|dmg|pkg|deb|rpm|appimage|zip|rar|7z|tar|gz|tgz|bz2|xz|iso|pdf|epub";
  var FILE_EXT = new RegExp("\\.(" + EXT_LIST + ")([?#]|" + String.fromCharCode(36) + ")", "i");
  var btn = null, target = null;

  function srcOf(el) {
    if (!el) return null;
    if (el.tagName === "SOURCE") return el.currentSrc || el.getAttribute("src");
    return el.currentSrc || el.src || el.getAttribute("src");
  }
  function usable(u) {
    return !!u && typeof u === "string" && u.indexOf("http") === 0 && u.indexOf("blob:") !== 0;
  }
  function findTarget(node) {
    var path = [];
    try { path = (node && node.composedPath) ? node.composedPath() : [node]; } catch (e) { path = [node]; }
    for (var i = 0; i < path.length; i++) {
      var el = path[i];
      if (!el || el.nodeType !== 1) continue;
      var tag = el.tagName;
      if (tag === "VIDEO" || tag === "AUDIO") {
        var u = srcOf(el);
        if (usable(u)) return { url: u, el: el };
      }
      if (tag === "IMG") {
        var w = el.naturalWidth || el.width || 0;
        var h = el.naturalHeight || el.height || 0;
        if (w >= 80 && h >= 60) return { url: el.currentSrc || el.src, el: el };
      }
      if (tag === "A" && el.href && FILE_EXT.test(el.href)) {
        return { url: el.href, el: el };
      }
    }
    return null;
  }
  function place(el) {
    var r = el.getBoundingClientRect();
    if (!r || (r.width === 0 && r.height === 0)) { hide(); return; }
    var x = Math.min(window.innerWidth - 46, Math.max(4, r.left + r.width - 30));
    var y = Math.min(window.innerHeight - 46, Math.max(4, r.top + 6));
    btn.style.left = x + "px";
    btn.style.top = y + "px";
    btn.style.display = "flex";
  }
  function hide() { if (btn) btn.style.display = "none"; target = null; }
  function makeBtn() {
    btn = document.createElement("div");
    btn.textContent = "⤓";
    btn.setAttribute("aria-label", "Download with GrabBox");
    btn.style.cssText = [
      "position:fixed", "display:none", "align-items:center",
      "justify-content:center", "width:38px", "height:38px",
      "border-radius:12px", "z-index:2147483647",
      "background:rgba(23,26,33,.92)", "color:#7aa2ff",
      "border:1px solid rgba(120,160,255,.55)", "font-size:20px",
      "font-family:system-ui,sans-serif", "cursor:pointer",
      "box-shadow:0 4px 16px rgba(0,0,0,.45)", "backdrop-filter:blur(6px)"
    ].join(";");
    btn.addEventListener("click", function (e) {
      e.preventDefault(); e.stopPropagation();
      var url = target && target.url;
      hide();
      if (url) {
        try {
          if (window.GrabBoxAndroid && window.GrabBoxAndroid.onGrab) {
            window.GrabBoxAndroid.onGrab(url);
          } else {
            window.location.href = url;
          }
        } catch (err) {}
      }
    });
    (document.body || document.documentElement).appendChild(btn);
  }
  function onOver(e) {
    var hit = findTarget(e.target);
    if (!hit) { hide(); return; }
    if (!btn) makeBtn();
    target = hit;
    place(hit.el);
  }
  function onTouch(e) {
    var t = e.target;
    var hit = findTarget(t);
    if (!hit) { hide(); return; }
    if (!btn) makeBtn();
    target = hit;
    place(hit.el);
    // A long press is the touch equivalent of a hover.
    if (e.cancelable) e.preventDefault();
  }
  function refresh() {
    // Re-anchor the button after the page moves under it.
    if (target && target.el && target.el.isConnected) place(target.el);
    else hide();
  }
  document.addEventListener("mouseover", onOver, true);
  document.addEventListener("touchstart", onTouch, true);
  document.addEventListener("scroll", refresh, { passive: true });
  window.addEventListener("blur", hide);
  window.addEventListener("pagehide", hide);
  window.__grabboxOverlay = { refresh: refresh, hide: hide };
})();
"""

/**
 * The bridge between the injected overlay script and the app.
 *
 * The page runs in a WebView, so it cannot call Kotlin directly. This
 * object is exposed to the page as `window.GrabBoxAndroid`, and the
 * only thing it can do is hand a URL back.
 */
private class GrabBridge(private val onGrab: (String) -> Unit) {
    @JavascriptInterface
    fun onGrab(url: String) {
        if (url.isNotBlank()) onGrab(url)
    }
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
fun BrowserScreen(onGrab: (String) -> Unit) {
    var urlText by remember { mutableStateOf("https://m.youtube.com") }
    var currentUrl by remember { mutableStateOf("https://m.youtube.com") }
    var detected by remember { mutableStateOf<String?>(null) }
    var progress by remember { mutableStateOf(0) }
    var webView by remember { mutableStateOf<WebView?>(null) }

    fun navigate(raw: String) {
        var u = raw.trim()
        if (u.isEmpty()) return
        if (!u.startsWith("http://") && !u.startsWith("https://")) {
            u = if (u.contains(".") && !u.contains(" ")) {
                "https://$u"
            } else {
                "https://duckduckgo.com/?q=" + android.net.Uri.encode(u)
            }
        }
        detected = null
        webView?.loadUrl(u)
    }

    Column(Modifier.fillMaxSize()) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(4.dp),
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 8.dp, vertical = 6.dp),
        ) {
            IconButton(onClick = { if (webView?.canGoBack() == true) webView?.goBack() }) {
                Icon(Icons.Default.ArrowBack, contentDescription = "Back")
            }
            IconButton(onClick = { if (webView?.canGoForward() == true) webView?.goForward() }) {
                Icon(Icons.Default.ArrowForward, contentDescription = "Forward")
            }
            OutlinedTextField(
                value = urlText,
                onValueChange = { urlText = it },
                modifier = Modifier.weight(1f),
                singleLine = true,
                shape = RoundedCornerShape(16.dp),
                placeholder = { Text("Search or paste an address") },
            )
            IconButton(onClick = { navigate(urlText) }) {
                Icon(Icons.Default.PlayArrow, contentDescription = "Go")
            }
            IconButton(onClick = { webView?.reload() }) {
                Icon(Icons.Default.Refresh, contentDescription = "Reload")
            }
        }

        if (progress in 1..99) {
            LinearProgressIndicator(
                progress = { progress / 100f },
                modifier = Modifier.fillMaxWidth(),
            )
        }

        Box(Modifier.weight(1f).fillMaxWidth()) {
            AndroidView(
                modifier = Modifier.fillMaxSize(),
                factory = { ctx ->
                    WebView(ctx).apply {
                        settings.javaScriptEnabled = true
                        settings.domStorageEnabled = true
                        settings.mediaPlaybackRequiresUserGesture = false
                        webViewClient = object : WebViewClient() {
                            override fun shouldInterceptRequest(
                                view: WebView?,
                                request: WebResourceRequest?,
                            ): WebResourceResponse? {
                                val u = request?.url?.toString().orEmpty()
                                if (u.isNotEmpty() && isMediaUrl(u)) detected = u
                                return null
                            }

                            override fun onPageStarted(
                                view: WebView?,
                                url: String?,
                                favicon: android.graphics.Bitmap?,
                            ) {
                                if (url != null) {
                                    currentUrl = url
                                    urlText = url
                                }
                                detected = null
                            }

                            override fun onPageFinished(view: WebView?, url: String?) {
                                if (url != null) {
                                    currentUrl = url
                                    urlText = url
                                }
                                // Put the floating download icon on the
                                // page. It finds the element the user
                                // touches and offers to grab it.
                                view?.evaluateJavascript(GRAB_OVERLAY_JS, null)
                                // Ask the page itself what is playing.
                                view?.evaluateJavascript(
                                    "(function(){var v=document.querySelector('video');" +
                                        "return v?(v.currentSrc||v.src||''):'';})()"
                                ) { result ->
                                    val u = result.trim().trim('"')
                                    if (u.startsWith("http")) detected = u
                                }
                            }
                        }
                        webChromeClient = object : WebChromeClient() {
                            override fun onProgressChanged(view: WebView?, newProgress: Int) {
                                progress = newProgress
                            }
                        }
                        // A tapped download link *is* the grab gesture
                        // (this is how VidMate/Snaptube feel instant).
                        setDownloadListener { url, _, _, _, _ -> onGrab(url) }
                        // The floating download icon. The page tells us
                        // what the user touched; we hand the URL back to
                        // the normal probe-and-pick flow.
                        addJavascriptInterface(GrabBridge(onGrab), "GrabBoxAndroid")
                        loadUrl(currentUrl)
                        webView = this
                    }
                },
                update = { webView = it },
            )

            detected?.let { media ->
                Surface(
                    color = MaterialTheme.colorScheme.secondaryContainer,
                    shape = RoundedCornerShape(12.dp),
                    modifier = Modifier
                        .align(Alignment.TopCenter)
                        .padding(10.dp),
                ) {
                    Text(
                        "🎬 Found: ${media.substringAfterLast('/').ifBlank { media }}",
                        style = MaterialTheme.typography.bodySmall,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                    )
                }
            }

            ExtendedFloatingActionButton(
                onClick = { onGrab(detected ?: currentUrl) },
                icon = { Icon(Icons.Default.PlayArrow, contentDescription = null) },
                text = { Text(if (detected != null) "Grab this media 🐎" else "Grab this page") },
                modifier = Modifier
                    .align(Alignment.BottomEnd)
                    .padding(16.dp),
            )
        }
    }
}
