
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
