/* Download categorisation shared by the service worker and tests.
 * Mirrors ~/Downloads/{Videos,Music,Images,Files,Apps} from docs/ARCHITECTURE.md §6. */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.LumenCategorize = api;
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  // Single-file installers F4CTi0N understands (docs/PACKAGE-FORMAT.md).
  const APP_EXT = ["faction", "flatpak", "flatpakref", "apk"];
  // .zip may be an app bundle; it is inspected, but sorted as a file until confirmed.
  const MAYBE_APP_EXT = ["zip"];
  const VIDEO_EXT = ["mp4", "m4v", "mkv", "webm", "mov", "avi", "wmv", "flv", "mpg", "mpeg", "ts", "m2ts", "3gp", "ogv"];
  const AUDIO_EXT = ["mp3", "m4a", "aac", "flac", "wav", "ogg", "oga", "opus", "wma", "alac", "aiff", "aif", "mka"];
  const IMAGE_EXT = ["jpg", "jpeg", "png", "gif", "webp", "avif", "heic", "heif", "bmp", "tif", "tiff", "svg"];

  function extOf(name) {
    const base = String(name || "").split(/[\\/]/).pop();
    const i = base.lastIndexOf(".");
    return i > 0 ? base.slice(i + 1).toLowerCase() : "";
  }

  function basename(name) {
    return String(name || "").split(/[\\/]/).pop();
  }

  /** Category folder for a download: Apps | Videos | Music | Images | Files. */
  function category(filename, mime) {
    const ext = extOf(filename);
    const m = String(mime || "").toLowerCase();
    if (APP_EXT.includes(ext) || m === "application/vnd.android.package-archive" ||
        m === "application/vnd.flatpak" || m === "application/vnd.flatpak.ref") return "Apps";
    if (VIDEO_EXT.includes(ext)) return "Videos";
    if (AUDIO_EXT.includes(ext)) return "Music";
    if (IMAGE_EXT.includes(ext)) return "Images";
    if (!ext && m) {
      if (m.startsWith("video/")) return "Videos";
      if (m.startsWith("audio/")) return "Music";
      if (m.startsWith("image/")) return "Images";
    }
    return "Files";
  }

  /** True if the file could be an installable app and should be inspected. */
  function maybeInstallable(filename) {
    const ext = extOf(filename);
    return APP_EXT.includes(ext) || MAYBE_APP_EXT.includes(ext);
  }

  /** Path relative to the download dir that Chromium should save to.
   *  Leaves files the site already put in a sub-folder alone. */
  function suggestPath(filename, mime) {
    const raw = String(filename || "");
    if (/[\\/]/.test(raw)) return raw;
    const name = basename(raw) || "download";
    return category(name, mime) + "/" + name;
  }

  return { category, maybeInstallable, suggestPath, extOf, basename, APP_EXT, MAYBE_APP_EXT };
});
