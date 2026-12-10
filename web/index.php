<?php
declare(strict_types=1);
?><!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="dark">
  <title>Fluidflow — Fix Video Cadence</title>
  <link rel="stylesheet" href="style.css">
</head>
<body>
  <div id="app" class="app-shell">
    <header class="topbar">
      <div class="topbar-brand">
        <svg class="topbar-logo" viewBox="0 0 28 28" fill="none" aria-hidden="true">
          <rect x="2" y="4" width="24" height="20" rx="5" stroke="currentColor" stroke-width="1.8" opacity="0.85"/>
          <path d="M6 16c2.5-5 4.5-5 7 0s4.5 5 7 0 2-3 2-3" stroke="#ff7a1a" stroke-width="2" stroke-linecap="round"/>
        </svg>
        <span class="brand-sep"></span>
        <span class="brand-title">Fluidflow</span>
        <span class="brand-badge">Linux</span>
      </div>
      <div class="topbar-actions" id="topbarActions">
        <button type="button" class="btn btn-sm hidden" id="btnToggleQueue">Queue (<span id="queueCountTop">0</span>)</button>
        <button type="button" class="btn btn-sm hidden" id="btnTopAdd">+ Add Clips</button>
        <button type="button" class="btn btn-sm hidden" id="btnTopBrowse">Browse Local</button>
        <button type="button" class="btn btn-sm" id="btnOpenExport">Export Settings</button>
      </div>
    </header>

    <main id="mainRegion" class="workspace-root">
      <div class="empty-zone" id="emptyZone">
        <div class="drop-card" id="dropCard">
          <svg class="empty-logo" viewBox="0 0 64 64" fill="none" aria-hidden="true">
            <rect x="6" y="10" width="52" height="44" rx="12" stroke="currentColor" stroke-width="2.4" opacity="0.85"/>
            <path d="M14 36c5.5-11 10.5-11 16 0s10.5 11 16 0 4-6 4-6" stroke="#ff7a1a" stroke-width="3.2" stroke-linecap="round"/>
          </svg>
          <h1 class="drop-title">Drop your clips here</h1>
          <p class="drop-subtitle">Turn choppy HappyWan material into a fluid glide. 100% local.</p>
          <div class="drop-actions">
            <button type="button" class="btn btn-primary" id="btnEmptyUpload">Upload Clips</button>
            <button type="button" class="btn hidden" id="btnEmptyBrowse">Browse Server Files</button>
          </div>
        </div>
        <div class="empty-footnote">
          <span class="dot dot-ok"></span>
          <span id="capFootnote">Initializing engine…</span>
        </div>
      </div>

      <div class="workspace hidden" id="workspace">
        <aside class="sidebar hidden" id="sidebar">
          <div class="sidebar-header">
            <span class="sidebar-title">Queue · <span id="queueCountSide">0</span></span>
            <div class="sidebar-header-actions">
              <button type="button" class="btn btn-icon btn-ghost" id="btnSideUpload" title="Upload clips">+</button>
              <button type="button" class="btn btn-icon btn-ghost hidden" id="btnSideBrowse" title="Browse local files">📁</button>
            </div>
          </div>
          <div class="sidebar-list" id="queueList"></div>
          <div class="sidebar-footer" id="sidebarFooter"></div>
        </aside>

        <section class="detail-pane" id="detailPane"></section>
      </div>
    </main>

    <div class="drag-overlay hidden" id="dragOverlay">
      <strong>Drop clips to upload &amp; analyze</strong>
      <span>MP4, MOV, MKV, WebM, AVI</span>
    </div>

    <input
      type="file"
      id="fileInput"
      class="hidden"
      multiple
      accept="video/*,.mp4,.mov,.m4v,.mkv,.webm,.avi"
    >

    <dialog id="exportDialog" class="modal-dialog">
      <div class="modal-panel">
        <div class="modal-header">
          <strong>Export Settings</strong>
          <button type="button" class="btn btn-icon btn-ghost" id="btnCloseExport" aria-label="Close">✕</button>
        </div>
        <div class="modal-body">
          <div class="form-row">
            <label for="expEngine">Interpolation Engine</label>
            <select id="expEngine">
              <option value="auto">Automatic (best available on Linux)</option>
              <option value="ffmpeg-mci">FFmpeg Optical Flow (minterpolate MCI)</option>
              <option value="rife">RIFE GPU (rife-ncnn-vulkan)</option>
            </select>
          </div>
          <div class="form-grid-2">
            <div class="form-row">
              <label for="expCodec">Codec</label>
              <select id="expCodec">
                <option value="auto">Auto (match source / HEVC 10-bit)</option>
                <option value="h264">H.264 (.mp4)</option>
                <option value="hevc">HEVC / H.265 (.mp4)</option>
                <option value="prores">ProRes 422 HQ (.mov)</option>
              </select>
            </div>
            <div class="form-row">
              <label for="expQuality">Quality</label>
              <select id="expQuality">
                <option value="auto">Standard (1.6× bitrate)</option>
                <option value="balanced">Balanced</option>
                <option value="high">High (2.0× bitrate)</option>
                <option value="lossless-like">Archive (3.2× bitrate)</option>
              </select>
            </div>
          </div>
          <div class="form-grid-2">
            <div class="form-row">
              <label for="expAudio">Audio</label>
              <select id="expAudio">
                <option value="passthrough">Passthrough</option>
                <option value="aac">AAC 192 kbps</option>
                <option value="none">No audio</option>
              </select>
            </div>
            <div class="form-row">
              <label for="expSuffix">Filename Suffix</label>
              <input type="text" id="expSuffix" placeholder="_flow">
            </div>
          </div>
          <label class="checkbox-row">
            <input type="checkbox" id="expPreserve10Bit">
            <span>Preserve 10-bit depth &amp; HDR metadata</span>
          </label>
          <div class="form-row">
            <label for="expOutputDir">Output Folder (optional; local clips default next to original)</label>
            <input type="text" id="expOutputDir" placeholder="Leave blank for default">
          </div>
          <div class="form-row">
            <label for="expRifePath">Optional: RIFE Binary Path (rife-ncnn-vulkan)</label>
            <div class="inline-row">
              <input type="text" id="expRifePath" placeholder="Auto-detect from PATH">
              <button type="button" class="btn btn-sm" id="btnRefreshCaps">Check</button>
            </div>
          </div>
          <div class="caps-box mono" id="capsSummary">Checking capabilities…</div>
        </div>
        <div class="modal-footer">
          <button type="button" class="btn btn-primary" id="btnDoneExport">Done</button>
        </div>
      </div>
    </dialog>

    <dialog id="browseDialog" class="modal-dialog modal-dialog-wide">
      <div class="modal-panel">
        <div class="modal-header">
          <strong>Browse Server Files</strong>
          <button type="button" class="btn btn-icon btn-ghost" id="btnCloseBrowse" aria-label="Close">✕</button>
        </div>
        <div class="modal-body">
          <div class="browse-roots" id="browseRoots"></div>
          <div class="browse-path-bar">
            <button type="button" class="btn btn-sm" id="btnBrowseUp">↑ Up</button>
            <input type="text" id="browseCurrentDir" readonly class="mono">
            <button type="button" class="btn btn-sm" id="btnBrowseImportFolder">Import Folder</button>
          </div>
          <div class="browse-list" id="browseList"></div>
        </div>
        <div class="modal-footer">
          <span class="browse-count" id="browseSelectedCount">0 selected</span>
          <button type="button" class="btn" id="btnCancelBrowse">Cancel</button>
          <button type="button" class="btn btn-primary" id="btnImportSelected" disabled>Import Selected</button>
        </div>
      </div>
    </dialog>
  </div>

  <script type="module" src="app.js"></script>
</body>
</html>
