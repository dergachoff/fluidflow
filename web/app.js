const DEFAULT_DETECTION = {
  exactDupThreshold: 0.5,
  cutThreshold: 50,
  colorCutThreshold: 0.25,
  colorCutJump: 2.5,
  residualCutThreshold: 20,
  residualCutJump: 4.0,
  taktWindow: 8,
  taktCleanThreshold: 0.25,
  snapThreshold: 0.25,
  freezeLength: 3,
  protectFreezes: true,
};

const DEFAULT_EXPORT = {
  engine: 'auto',
  codec: 'auto',
  quality: 'auto',
  preserve10Bit: true,
  audioMode: 'passthrough',
  suffix: '_flow',
  outputDir: '',
  rifePath: '',
};

const EXPORT_STORAGE_KEY = 'fluidflow_export_options_v1';

function loadExportOptions() {
  try {
    const raw = localStorage.getItem(EXPORT_STORAGE_KEY);
    if (raw) return { ...DEFAULT_EXPORT, ...JSON.parse(raw) };
  } catch {
    // ignore
  }
  return { ...DEFAULT_EXPORT };
}

function saveExportOptions(opts) {
  try {
    localStorage.setItem(EXPORT_STORAGE_KEY, JSON.stringify(opts));
  } catch {
    // ignore
  }
}

function escapeHtml(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function fmtTime(sec, withUnit = true) {
  if (!Number.isFinite(sec) || sec < 0) return withUnit ? '0.0s' : '0.0';
  if (sec >= 60) {
    const m = Math.floor(sec / 60);
    const rem = sec - m * 60;
    return `${m}:${rem.toFixed(1).padStart(4, '0')}`;
  }
  const s = sec.toFixed(sec < 10 ? 2 : 1);
  return withUnit ? `${s}s` : s;
}

function fmtFps(fps) {
  const r = Math.round(fps);
  return Math.abs(fps - r) < 0.05 ? `${r} fps` : `${fps.toFixed(2)} fps`;
}

function fmtBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function fmtTakt(profile) {
  return profile ? `[${profile.map((x) => x.toFixed(2)).join(' ')}]` : 'static';
}

const state = {
  jobs: [],
  uploads: [],
  selectedId: null,
  capabilities: null,
  ui: { allowLocalBrowse: false, chunkSize: 786432, browseRoots: [] },
  exportOptions: loadExportOptions(),
  sidebarOpen: false,
  drawerTab: 'none', // 'none' | 'adjust' | 'markers'
  inspectorTab: 'shots', // 'shots' | 'frames'
  currentFrame: 0,
  viewMode: 'before', // 'before' | 'after' | 'split'
  splitPct: 50,
  isPlaying: false,
  batchRunning: false,
  batchCancelled: false,
  pollTimer: null,
  recomputeTimer: null,
  browseDir: '',
  browseSelected: new Set(),
};

const els = {
  emptyZone: document.getElementById('emptyZone'),
  dropCard: document.getElementById('dropCard'),
  capFootnote: document.getElementById('capFootnote'),
  workspace: document.getElementById('workspace'),
  sidebar: document.getElementById('sidebar'),
  queueList: document.getElementById('queueList'),
  sidebarFooter: document.getElementById('sidebarFooter'),
  detailPane: document.getElementById('detailPane'),
  btnToggleQueue: document.getElementById('btnToggleQueue'),
  queueCountTop: document.getElementById('queueCountTop'),
  queueCountSide: document.getElementById('queueCountSide'),
  btnTopAdd: document.getElementById('btnTopAdd'),
  btnTopBrowse: document.getElementById('btnTopBrowse'),
  btnOpenExport: document.getElementById('btnOpenExport'),
  btnEmptyUpload: document.getElementById('btnEmptyUpload'),
  btnEmptyBrowse: document.getElementById('btnEmptyBrowse'),
  btnSideUpload: document.getElementById('btnSideUpload'),
  btnSideBrowse: document.getElementById('btnSideBrowse'),
  fileInput: document.getElementById('fileInput'),
  dragOverlay: document.getElementById('dragOverlay'),
  exportDialog: document.getElementById('exportDialog'),
  browseDialog: document.getElementById('browseDialog'),
};

async function apiGet(action, params = {}) {
  const qs = new URLSearchParams({ action, ...params });
  const res = await fetch(`api.php?${qs.toString()}`);
  const data = await res.json();
  if (!res.ok || !data.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

async function apiPost(action, body = {}) {
  const res = await fetch(`api.php?action=${encodeURIComponent(action)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok || !data.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function mediaUrl(jobId, variant, download = false) {
  const qs = new URLSearchParams({ jobId, variant });
  if (download) qs.set('download', '1');
  return `media.php?${qs.toString()}`;
}

function allQueueItems() {
  return [...state.jobs, ...state.uploads];
}

function selectedItem() {
  const items = allQueueItems();
  return items.find((j) => j.id === state.selectedId) || items[0] || null;
}

async function loadCapabilities() {
  try {
    const data = await apiGet('capabilities', {
      rifePath: state.exportOptions.rifePath || '',
    });
    state.capabilities = data.capabilities;
    state.ui = data.ui;
    const allow = Boolean(data.ui.allowLocalBrowse);
    els.btnEmptyBrowse.classList.toggle('hidden', !allow);
    els.btnSideBrowse.classList.toggle('hidden', !allow);
    els.btnTopBrowse.classList.toggle('hidden', !(allow && allQueueItems().length > 0));
    els.capFootnote.textContent = data.capabilities.rifePath
      ? 'RIFE GPU + FFmpeg Optical Flow · Local'
      : 'FFmpeg Optical Flow · Local';
    renderExportDialogFields();
  } catch (err) {
    els.capFootnote.textContent = `Engine check failed: ${err.message}`;
  }
}

async function loadJobs() {
  const data = await apiGet('jobs');
  state.jobs = data.jobs || [];
  if (!state.selectedId && state.jobs.length > 0) {
    state.selectedId = state.jobs[0].id;
  }
  if (state.jobs.length > 1) state.sidebarOpen = true;
  renderAll();
  ensurePolling();
}

function hasActiveJobs() {
  return state.jobs.some((j) => j.status === 'analyzing' || j.status === 'rendering');
}

function ensurePolling() {
  if (hasActiveJobs() && !state.pollTimer) {
    state.pollTimer = setInterval(async () => {
      try {
        const active = state.jobs.filter((j) => j.status === 'analyzing' || j.status === 'rendering');
        if (active.length === 0) {
          clearInterval(state.pollTimer);
          state.pollTimer = null;
          return;
        }
        for (const j of active) {
          const prevStatus = j.status;
          const res = await apiGet('job', { id: j.id });
          const idx = state.jobs.findIndex((x) => x.id === j.id);
          if (idx >= 0) {
            state.jobs[idx] = res.job;
            if (j.id === state.selectedId) {
              if (prevStatus !== res.job.status && (res.job.status === 'ready' || res.job.status === 'done')) {
                if (res.job.status === 'done') state.viewMode = 'split';
                renderDetail();
              } else {
                updateLiveProgressDOM(res.job);
              }
            }
          }
        }
        renderQueue();
      } catch {
        // retry on next tick
      }
    }, 350);
  } else if (!hasActiveJobs() && state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
}

function updateLiveProgressDOM(job) {
  const pct = Math.max(3, Math.round((job.progress || 0) * 100));
  const detailEl = document.getElementById('liveProgressDetail');
  const pctEl = document.getElementById('liveProgressPct');
  const barEl = document.getElementById('liveProgressFill');
  if (detailEl) detailEl.textContent = job.progressDetail || 'Processing…';
  if (pctEl) pctEl.textContent = `${pct}%`;
  if (barEl) barEl.style.width = `${pct}%`;
}

async function uploadFiles(fileList) {
  const files = Array.from(fileList || []);
  if (files.length === 0) return;

  for (const file of files) {
    const tempId = `up-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    const upItem = {
      id: tempId,
      fileName: file.name,
      path: file.name,
      status: 'uploading',
      progress: 0,
      progressDetail: 'Starting upload…',
      analysis: null,
      verification: null,
      error: null,
    };
    state.uploads.push(upItem);
    state.selectedId = tempId;
    if (allQueueItems().length > 1) state.sidebarOpen = true;
    renderAll();

    try {
      const init = await apiPost('upload_init', {
        fileName: file.name,
        fileSize: file.size,
      });
      const chunkSize = init.chunkSize || state.ui.chunkSize || 786432;
      let offset = 0;
      while (offset < file.size) {
        const slice = file.slice(offset, offset + chunkSize);
        const res = await fetch(
          `api.php?action=upload_chunk&uploadId=${encodeURIComponent(init.uploadId)}&offset=${offset}`,
          { method: 'POST', body: slice }
        );
        const chunkData = await res.json();
        if (!res.ok || !chunkData.ok) {
          throw new Error(chunkData.error || 'Chunk upload failed');
        }
        offset += slice.size;
        upItem.progress = file.size > 0 ? offset / file.size : 1;
        upItem.progressDetail = `Uploading ${fmtBytes(offset)} / ${fmtBytes(file.size)}`;
        if (state.selectedId === tempId) updateLiveProgressDOM(upItem);
        renderQueue();
      }
      const done = await apiPost('upload_complete', { uploadId: init.uploadId });
      state.uploads = state.uploads.filter((u) => u.id !== tempId);
      state.jobs.push(done.job);
      if (state.selectedId === tempId) state.selectedId = done.job.id;
      renderAll();
      ensurePolling();
    } catch (err) {
      upItem.status = 'error';
      upItem.error = err.message;
      renderAll();
    }
  }
}

function renderAll() {
  const items = allQueueItems();
  const hasItems = items.length > 0;

  els.emptyZone.classList.toggle('hidden', hasItems);
  els.workspace.classList.toggle('hidden', !hasItems);
  els.btnToggleQueue.classList.toggle('hidden', !hasItems);
  els.btnTopAdd.classList.toggle('hidden', !hasItems);
  els.btnTopBrowse.classList.toggle('hidden', !(hasItems && state.ui.allowLocalBrowse));

  els.queueCountTop.textContent = String(items.length);
  els.queueCountSide.textContent = String(items.length);
  els.btnToggleQueue.classList.toggle('btn-active', state.sidebarOpen);
  els.sidebar.classList.toggle('hidden', !state.sidebarOpen);

  renderQueue();
  renderDetail();
}

function renderQueue() {
  const items = allQueueItems();
  const curId = selectedItem()?.id || null;
  els.queueCountTop.textContent = String(items.length);
  els.queueCountSide.textContent = String(items.length);

  els.queueList.innerHTML = items
    .map((j) => {
      const selected = j.id === curId ? 'selected' : '';
      const targets = j.analysis?.targets?.length ?? 0;
      const metaLeft = j.analysis
        ? `${fmtTime(j.analysis.info.duration)} · ${fmtFps(j.analysis.info.fps)}`
        : j.status === 'uploading'
          ? 'Uploading…'
          : j.status === 'analyzing'
            ? 'Analyzing…'
            : 'Queued';

      let metaRight = '';
      if (j.status === 'uploading' || j.status === 'analyzing' || j.status === 'rendering') {
        metaRight = `<span class="mono">${Math.round((j.progress || 0) * 100)}%</span>`;
      } else if (j.status === 'done') {
        metaRight = `<span style="color:var(--ok)"><span class="dot dot-ok"></span> Done</span>`;
      } else if (j.status === 'error') {
        metaRight = `<span style="color:var(--danger)"><span class="dot dot-danger"></span> Error</span>`;
      } else if (j.status === 'cancelled') {
        metaRight = `<span>Cancelled</span>`;
      } else if (j.analysis) {
        metaRight =
          targets > 0
            ? `<span style="color:var(--text)"><span class="dot dot-accent"></span> ${targets}</span>`
            : `<span><span class="dot dot-ok"></span> Clean</span>`;
      }

      const showBar = j.status === 'uploading' || j.status === 'analyzing' || j.status === 'rendering';
      const pct = Math.max(4, Math.round((j.progress || 0) * 100));

      return `
        <div class="queue-item ${selected}" data-job-select="${escapeHtml(j.id)}">
          <div class="queue-item-top">
            <span class="queue-item-name" title="${escapeHtml(j.path)}">${escapeHtml(j.fileName)}</span>
            <button type="button" class="btn btn-icon btn-ghost" style="width:20px;height:20px" data-job-remove="${escapeHtml(j.id)}" title="Remove">✕</button>
          </div>
          <div class="queue-item-meta">
            <span class="mono">${metaLeft}</span>
            ${metaRight}
          </div>
          ${showBar ? `<div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>` : ''}
        </div>
      `;
    })
    .join('');

  const readyCount = state.jobs.filter((j) => j.status === 'ready' && (j.analysis?.targets?.length ?? 0) > 0).length;
  els.sidebarFooter.innerHTML = state.batchRunning
    ? `<button type="button" class="btn btn-danger" style="width:100%" id="btnCancelBatch">Stop Batch</button>`
    : `<button type="button" class="btn btn-primary" style="width:100%" id="btnFlowAll" ${readyCount === 0 ? 'disabled' : ''}>Flow All (${readyCount})</button>`;
}

let activeRaf = 0;
let timelineResizeObserver = null;

function stopPlaybackLoop() {
  if (activeRaf) {
    cancelAnimationFrame(activeRaf);
    activeRaf = 0;
  }
  state.isPlaying = false;
}

function renderDetail() {
  stopPlaybackLoop();
  if (timelineResizeObserver) {
    timelineResizeObserver.disconnect();
    timelineResizeObserver = null;
  }

  const job = selectedItem();
  if (!job) {
    els.detailPane.innerHTML = '';
    return;
  }

  const a = job.analysis;
  const v = job.verification;
  const isBusy = job.status === 'uploading' || job.status === 'analyzing' || job.status === 'rendering';

  let specsHtml = `<div class="clip-specs">${escapeHtml(job.progressDetail || 'Queued…')}</div>`;
  if (a) {
    const bitBadge = a.info.color.bitDepth >= 10 ? `<span>·</span><span>${a.info.color.bitDepth}-bit${a.info.color.isHDR ? ' HDR' : ''}</span>` : '';
    const statusChip =
      a.targets.length > 0
        ? `<span class="stat-chip"><span class="dot dot-accent"></span><strong>${a.targets.length}</strong> frames to retime${a.totalHitches > 0 ? ` · ${a.totalHitches} ${a.totalHitches === 1 ? 'hitch' : 'hitches'}` : ''}</span>`
        : `<span class="stat-chip"><span class="dot dot-ok"></span>Fluid cadence</span>`;
    specsHtml = `
      <div class="clip-specs mono">
        <span>${a.info.width}×${a.info.height}</span>
        <span>·</span>
        <span>${fmtFps(a.info.fps)}</span>
        <span>·</span>
        <span>${fmtTime(a.info.duration)}</span>
        ${bitBadge}
        <span>·</span>
        ${statusChip}
      </div>
    `;
  }

  let ctaHtml = '';
  if (job.status === 'analyzing' || job.status === 'rendering') {
    ctaHtml += `<button type="button" class="btn btn-danger" id="btnCancelJob">Cancel</button>`;
  }
  if ((job.status === 'error' || job.status === 'cancelled') && job.status !== 'uploading') {
    ctaHtml += `<button type="button" class="btn" id="btnRetryJob">Retry</button>`;
  }
  if (v) {
    ctaHtml += `<a class="btn" href="${escapeHtml(mediaUrl(job.id, 'output', true))}" download>Download</a>`;
  }
  if (a && !isBusy) {
    const disabled = a.targets.length === 0 || state.batchRunning ? 'disabled' : '';
    ctaHtml += `<button type="button" class="btn btn-primary" id="btnFlowJob" ${disabled}>${v ? 'Flow again' : 'Flow'}</button>`;
  }

  const progressHtml = isBusy
    ? `
      <div class="glass-card" style="display:flex;flex-direction:column;gap:8px">
        <div style="display:flex;justify-content:space-between;align-items:center">
          <span id="liveProgressDetail">${escapeHtml(job.progressDetail || 'Processing…')}</span>
          <span class="mono" id="liveProgressPct" style="color:var(--text-muted)">${Math.max(3, Math.round((job.progress || 0) * 100))}%</span>
        </div>
        <div class="progress-track"><div class="progress-fill" id="liveProgressFill" style="width:${Math.max(3, Math.round((job.progress || 0) * 100))}%"></div></div>
      </div>
    `
    : '';

  const errorHtml = job.error
    ? `<div class="glass-card error-banner">${escapeHtml(job.error)}</div>`
    : '';

  const verifHtml = v
    ? `
      <div class="verif-banner">
        <span style="display:flex;align-items:center;gap:8px">
          <span class="dot dot-ok"></span>
          <span class="mono">${escapeHtml(v.outputPath.split('/').pop())}</span>
          <span style="color:var(--text-muted)">(${fmtBytes(v.outputSizeBytes)})</span>
        </span>
        <span class="mono" style="color:var(--ok)">Hitches ${v.hitchesBefore} → ${v.hitchesAfter} · ${escapeHtml(v.engineUsed)}</span>
      </div>
    `
    : '';

  let analysisBodyHtml = '';
  if (a) {
    if (!v && state.viewMode !== 'before') state.viewMode = 'before';
    const lastFrame = Math.max(0, a.diffs.length - 1);
    const fps = Math.max(1, a.info.fps);
    const curFrame = Math.min(lastFrame, Math.max(0, state.currentFrame));
    state.currentFrame = curFrame;

    const srcUrl = mediaUrl(job.id, 'source');
    const outUrl = v ? mediaUrl(job.id, 'output') : null;

    analysisBodyHtml = `
      <div class="video-stage-wrap" id="videoStage">
        <div class="stage-overlay-top">
          <div class="floating-pill mono" id="stagePill"></div>
          ${
            outUrl
              ? `<div class="segmented" id="viewModeSeg">
                  <button type="button" data-view="before" class="${state.viewMode === 'before' ? 'active' : ''}">Before</button>
                  <button type="button" data-view="after" class="${state.viewMode === 'after' ? 'active' : ''}">After</button>
                  <button type="button" data-view="split" class="${state.viewMode === 'split' ? 'active' : ''}">Split</button>
                </div>`
              : ''
          }
        </div>

        <video id="vidBefore" src="${escapeHtml(srcUrl)}" preload="auto" playsinline></video>
        ${outUrl ? `<video id="vidAfter" src="${escapeHtml(outUrl)}" preload="auto" playsinline></video>` : ''}

        <div class="ab-divider ${state.viewMode === 'split' && outUrl ? '' : 'hidden'}" id="abDivider" style="left:${state.splitPct}%"></div>
        ${
          state.viewMode === 'split' && outUrl
            ? `<input type="range" class="ab-slider-overlay" id="abSlider" min="5" max="95" value="${state.splitPct}" title="Drag to compare Before / After">`
            : ''
        }

        <div class="stage-overlay-bottom">
          <button type="button" class="btn" id="btnPrevMarker" ${a.markers.length === 0 ? 'disabled' : ''} title="Previous retimed frame ([)">⏮</button>
          <button type="button" class="btn" id="btnStepBack" title="Step back (←)">◀</button>
          <button type="button" class="btn btn-play-glass" id="btnPlayPause" title="Play / Pause (Space)">Play</button>
          <button type="button" class="btn" id="btnStepFwd" title="Step forward (→)">▶</button>
          <button type="button" class="btn" id="btnNextMarker" ${a.markers.length === 0 ? 'disabled' : ''} title="Next retimed frame (])">⏭</button>
        </div>
      </div>

      <div class="timeline-section">
        <div class="strip-header">
          <span id="stripHoverReadout">Original</span>
          <span class="mono">${a.totalHitches} ${a.totalHitches === 1 ? 'hitch' : 'hitches'} · ${a.targets.length} to retime${a.cuts.length > 0 ? ` · ${a.cuts.length} ${a.cuts.length === 1 ? 'cut' : 'cuts'}` : ''}</span>
        </div>
        <div class="strip-canvas-wrap" id="origStripWrap"><canvas id="origCanvas"></canvas></div>
        ${
          v
            ? `<div class="strip-header" style="margin-top:2px">
                <span style="color:var(--ok)">Retimed</span>
                <span class="mono" style="color:var(--ok)">Hitches ${v.hitchesBefore} → ${v.hitchesAfter} · Jitter ${v.jitterBefore.toFixed(2)} → ${v.jitterAfter.toFixed(2)} · ${(v.renderMs / 1000).toFixed(1)}s</span>
              </div>
              <div class="strip-canvas-wrap compact" id="afterStripWrap"><canvas id="afterCanvas"></canvas></div>`
            : ''
        }
        <div class="time-axis mono">
          ${[0, 0.25, 0.5, 0.75, 1].map((p) => `<span>${fmtTime(a.info.duration * p)}</span>`).join('')}
        </div>
      </div>

      <div class="drawer-bar">
        <div class="drawer-toggles">
          <button type="button" class="btn btn-sm ${state.drawerTab === 'adjust' ? 'btn-active' : ''}" id="btnDrawerAdjust">Adjust</button>
          <button type="button" class="btn btn-sm ${state.drawerTab === 'markers' ? 'btn-active' : ''}" id="btnDrawerMarkers">Scenes (${a.shots.length})</button>
        </div>
        <span style="font-size:11px;color:var(--text-dim)">Space Play · ← → Step · [ ] Next Hitch</span>
      </div>

      ${state.drawerTab === 'adjust' ? renderAdjustPanel(job) : ''}
      ${state.drawerTab === 'markers' ? renderMarkersPanel(job, curFrame, fps) : ''}
    `;
  }

  els.detailPane.innerHTML = `
    <div class="detail-inner">
      <div class="clip-header">
        <div class="clip-title-group">
          <div class="clip-filename" title="${escapeHtml(job.path)}">${escapeHtml(job.fileName)}</div>
          ${specsHtml}
        </div>
        <div class="clip-cta-group">${ctaHtml}</div>
      </div>
      ${progressHtml}
      ${errorHtml}
      ${verifHtml}
      ${analysisBodyHtml}
    </div>
  `;

  bindDetailEvents(job);
}

function renderAdjustPanel(job) {
  const o = job.detectionOptions || DEFAULT_DETECTION;
  const ov = job.overrides || { disabledShotIds: [], disabledFrameIndices: [] };
  const hasOverrides = ov.disabledShotIds.length > 0 || ov.disabledFrameIndices.length > 0;
  return `
    <div class="glass-card">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px">
        <span style="font-size:12px;font-weight:500">Cadence Retiming &amp; Cut Sensitivity</span>
        <div style="display:flex;gap:6px">
          ${hasOverrides ? `<button type="button" class="btn btn-sm btn-ghost" id="btnClearOverrides">Clear Overrides</button>` : ''}
          <button type="button" class="btn btn-sm btn-ghost" id="btnResetDetection">Reset</button>
        </div>
      </div>
      <div class="controls-grid">
        <div class="control-field">
          <div class="control-label"><span>Cadence Tolerance</span><strong class="mono" id="valTaktClean">${Number(o.taktCleanThreshold).toFixed(2)}</strong></div>
          <input type="range" min="0.1" max="0.5" step="0.05" value="${o.taktCleanThreshold}" data-opt="taktCleanThreshold">
        </div>
        <div class="control-field">
          <div class="control-label"><span>Grid Snap</span><strong class="mono" id="valSnap">${Number(o.snapThreshold).toFixed(2)}</strong></div>
          <input type="range" min="0.1" max="0.4" step="0.05" value="${o.snapThreshold}" data-opt="snapThreshold">
        </div>
        <div class="control-field">
          <div class="control-label"><span>Color Cut</span><strong class="mono" id="valColorCut">${Number(o.colorCutThreshold).toFixed(2)}</strong></div>
          <input type="range" min="0.12" max="0.5" step="0.02" value="${o.colorCutThreshold}" data-opt="colorCutThreshold">
        </div>
        <div class="control-field">
          <div class="control-label"><span>Hard Cut (MAD)</span><strong class="mono" id="valHardCut">${Number(o.cutThreshold).toFixed(0)}</strong></div>
          <input type="range" min="25" max="80" step="5" value="${o.cutThreshold}" data-opt="cutThreshold">
        </div>
      </div>
      <div style="margin-top:14px">
        <label class="checkbox-row">
          <input type="checkbox" id="chkProtectFreezes" ${o.protectFreezes ? 'checked' : ''}>
          <span>Preserve intentional freeze frames (${o.freezeLength}+ identical)</span>
        </label>
      </div>
    </div>
  `;
}

function renderMarkersPanel(job, curFrame, fps) {
  const a = job.analysis;
  const v = job.verification;
  const statMap = new Map((v?.shotStats || []).map((s) => [s.shotId, s]));

  let tableHtml = '';
  if (state.inspectorTab === 'shots') {
    const rows = a.shots
      .map((s) => {
        const active = curFrame >= s.start && curFrame < s.end ? 'row-active' : '';
        const disabled = !s.enabled && !s.isFreeze ? 'row-disabled' : '';
        const st = statMap.get(s.id);
        const cadence = s.isFreeze
          ? `<span style="color:var(--text-dim)">freeze</span>`
          : `<span>${fmtTakt(s.taktProfile)}</span>${st?.afterTaktProfile && s.mixCount > 0 ? `<span style="color:var(--ok);margin-left:6px">→ ${fmtTakt(st.afterTaktProfile)}</span>` : ''}`;
        const jitter = `${s.jitter.toFixed(2)}${st && s.mixCount > 0 ? `<span style="color:var(--ok)"> → ${st.afterJitter.toFixed(2)}</span>` : ''}`;
        const hitches = `${s.hitchCount}${st && s.mixCount > 0 ? `<span style="color:var(--ok)"> → ${st.afterHitches}</span>` : ''}`;
        const frames = s.isFreeze ? '–' : s.mixCount > 0 ? String(s.mixCount) : 'clean';
        const actionBtn =
          !s.isFreeze && (s.mixCount > 0 || !s.enabled)
            ? `<button type="button" class="btn btn-sm" data-toggle-shot="${s.id}">${s.enabled ? 'Disable' : 'Enable'}</button>`
            : '';

        return `
          <tr class="${disabled} ${active}" data-seek-frame="${s.start}" style="cursor:pointer">
            <td class="mono">#${s.id + 1}</td>
            <td class="mono">${fmtTime(s.start / fps, false)} – ${fmtTime(s.end / fps, false)}</td>
            <td class="mono" style="font-size:11px">${cadence}</td>
            <td class="mono">${jitter}</td>
            <td class="mono">${hitches}</td>
            <td class="mono">${frames}</td>
            <td style="text-align:right">${actionBtn}</td>
          </tr>
        `;
      })
      .join('');

    tableHtml = `
      <div class="table-wrap">
        <table>
          <thead><tr><th>Scene</th><th>Range</th><th>4-Beat Cadence</th><th>Jitter</th><th>Hitches</th><th>Frames</th><th style="text-align:right">Action</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
    `;
  } else if (a.markers.length === 0) {
    tableHtml = `<div class="table-wrap"><div style="padding:18px;text-align:center;color:var(--text-dim)">No frames scheduled for retiming.</div></div>`;
  } else {
    const rows = a.markers
      .slice(0, 300)
      .map((m) => {
        const active = m.outIndex === curFrame ? 'row-active' : '';
        const disabled = m.enabled ? '' : 'row-disabled';
        return `
          <tr class="${disabled} ${active}">
            <td><input type="checkbox" data-toggle-frame="${m.outIndex}" ${m.enabled ? 'checked' : ''} style="accent-color:#d4ff00;cursor:pointer"></td>
            <td class="mono">#${m.outIndex} · ${fmtTime(m.outIndex / fps)}</td>
            <td class="mono" style="color:var(--text-muted)">#${m.a} → #${m.b}</td>
            <td class="mono" style="color:var(--accent)">${m.phase.toFixed(2)}</td>
            <td style="text-align:right"><button type="button" class="btn btn-sm btn-ghost" data-seek-frame="${m.outIndex}">Jump</button></td>
          </tr>
        `;
      })
      .join('');
    tableHtml = `
      <div class="table-wrap">
        <table>
          <thead><tr><th style="width:32px">On</th><th>Frame / Time</th><th>Source Pair</th><th>Phase (φ)</th><th style="text-align:right">Inspect</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
    `;
  }

  return `
    <div class="glass-card">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px">
        <div class="segmented">
          <button type="button" id="btnTabShots" class="${state.inspectorTab === 'shots' ? 'active' : ''}">Scenes (${a.shots.length})</button>
          <button type="button" id="btnTabFrames" class="${state.inspectorTab === 'frames' ? 'active' : ''}">Retimed Frames (${a.markers.length})</button>
        </div>
        <span style="font-size:11.5px;color:var(--text-dim)">4-beat cadence · [1.00 1.00 1.00 1.00] = fluid</span>
      </div>
      ${tableHtml}
    </div>
  `;
}

function bindDetailEvents(job) {
  document.getElementById('btnCancelJob')?.addEventListener('click', () => cancelJob(job.id));
  document.getElementById('btnRetryJob')?.addEventListener('click', () => retryJob(job.id));
  document.getElementById('btnFlowJob')?.addEventListener('click', () => renderJob(job.id));

  const a = job.analysis;
  if (!a) return;

  const vidBefore = document.getElementById('vidBefore');
  const vidAfter = document.getElementById('vidAfter');
  const btnPlay = document.getElementById('btnPlayPause');
  const stagePill = document.getElementById('stagePill');
  const fps = Math.max(1, a.info.fps);
  const frameDur = 1 / fps;
  const lastFrame = Math.max(0, a.diffs.length - 1);

  const syncVideoAppearance = () => {
    if (!vidBefore) return;
    vidBefore.style.opacity = state.viewMode === 'after' ? '0' : '1';
    vidBefore.style.zIndex = '2';
    vidBefore.muted = state.viewMode === 'after';
    if (vidAfter) {
      vidAfter.style.opacity = state.viewMode === 'before' ? '0' : '1';
      vidAfter.style.zIndex = '3';
      vidAfter.muted = state.viewMode !== 'after';
      vidAfter.style.clipPath = state.viewMode === 'split' ? `inset(0 0 0 ${state.splitPct}%)` : '';
    }
  };

  const updateStagePill = (frameIdx) => {
    if (!stagePill) return;
    const plan = a.plan[frameIdx];
    const isMix = plan && plan.kind === 'mix' && plan.enabled;
    const isHitch = a.hitchFrames.includes(frameIdx);
    const isCut = a.cuts.includes(frameIdx);
    const dotCls = isMix || isHitch ? 'dot-accent' : isCut ? 'dot-muted' : 'dot-ok';
    let extra = '';
    if (isMix) extra += `<span style="color:var(--text-dim)">·</span><span style="color:var(--accent)">retime φ ${plan.phase.toFixed(2)}</span>`;
    if (isCut) extra += `<span style="color:var(--text-dim)">·</span><span>cut</span>`;
    stagePill.innerHTML = `
      <span class="dot ${dotCls}"></span>
      <span>${frameIdx} / ${lastFrame}</span>
      <span style="color:var(--text-dim)">·</span>
      <span>${fmtTime(frameIdx / fps)}</span>
      ${extra}
    `;
  };

  const seekToFrame = (idx) => {
    const clamped = Math.min(lastFrame, Math.max(0, Math.round(idx)));
    state.currentFrame = clamped;
    const t = Math.min(Math.max(0, a.info.duration - 0.002), clamped * frameDur + frameDur * 0.15);
    if (vidBefore && Math.abs(vidBefore.currentTime - t) > frameDur * 0.35) vidBefore.currentTime = t;
    if (vidAfter && Math.abs(vidAfter.currentTime - t) > frameDur * 0.35) vidAfter.currentTime = t;
    updateStagePill(clamped);
    drawTimelines(job);
  };

  const togglePlay = () => {
    const activeVid = state.viewMode === 'after' && vidAfter ? vidAfter : vidBefore;
    if (!activeVid) return;
    if (state.isPlaying) {
      vidBefore?.pause();
      vidAfter?.pause();
      stopPlaybackLoop();
      if (btnPlay) btnPlay.textContent = 'Play';
      return;
    }
    const atEnd = activeVid.currentTime >= a.info.duration - frameDur;
    const startT = atEnd ? 0 : activeVid.currentTime;
    if (atEnd) {
      if (vidBefore) vidBefore.currentTime = 0;
      if (vidAfter) vidAfter.currentTime = 0;
    }
    if (state.viewMode === 'after' && vidAfter) {
      vidBefore?.pause();
      vidAfter.play().catch(() => {});
    } else if (state.viewMode === 'split' && vidBefore && vidAfter) {
      if (Math.abs(vidAfter.currentTime - startT) > 0.04) vidAfter.currentTime = startT;
      vidBefore.play().catch(() => {});
      vidAfter.play().catch(() => {});
    } else if (vidBefore) {
      vidAfter?.pause();
      vidBefore.play().catch(() => {});
    }
    state.isPlaying = true;
    if (btnPlay) btnPlay.textContent = 'Pause';

    const tick = () => {
      if (!state.isPlaying) return;
      const master = state.viewMode === 'after' && vidAfter ? vidAfter : vidBefore;
      if (master) {
        const f = Math.min(lastFrame, Math.max(0, Math.floor(master.currentTime * fps + 0.001)));
        if (f !== state.currentFrame) {
          state.currentFrame = f;
          updateStagePill(f);
          drawTimelines(job);
        }
        if (state.viewMode === 'split' && vidBefore && vidAfter && Math.abs(vidBefore.currentTime - vidAfter.currentTime) > 0.12) {
          vidAfter.currentTime = vidBefore.currentTime;
        }
      }
      activeRaf = requestAnimationFrame(tick);
    };
    activeRaf = requestAnimationFrame(tick);
  };

  const stepFrame = (delta) => {
    vidBefore?.pause();
    vidAfter?.pause();
    stopPlaybackLoop();
    if (btnPlay) btnPlay.textContent = 'Play';
    seekToFrame(state.currentFrame + delta);
  };

  const jumpMarker = (dir) => {
    const list = a.hitchFrames.length > 0 ? a.hitchFrames : a.targets;
    if (list.length === 0) return;
    if (dir > 0) {
      const nxt = list.find((x) => x > state.currentFrame) ?? list[0];
      stepFrame(nxt - state.currentFrame);
    } else {
      const prev = [...list].reverse().find((x) => x < state.currentFrame) ?? list[list.length - 1];
      stepFrame(prev - state.currentFrame);
    }
  };

  syncVideoAppearance();
  updateStagePill(state.currentFrame);

  vidBefore?.addEventListener('ended', () => {
    vidAfter?.pause();
    stopPlaybackLoop();
    if (btnPlay) btnPlay.textContent = 'Play';
  });
  vidAfter?.addEventListener('ended', () => {
    vidBefore?.pause();
    stopPlaybackLoop();
    if (btnPlay) btnPlay.textContent = 'Play';
  });

  document.getElementById('viewModeSeg')?.addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-view]');
    if (!btn) return;
    const next = btn.dataset.view;
    const master = state.viewMode === 'after' && vidAfter ? vidAfter : vidBefore;
    const t = master ? master.currentTime : state.currentFrame * frameDur;
    state.viewMode = next;
    for (const b of document.querySelectorAll('#viewModeSeg button')) {
      b.classList.toggle('active', b.dataset.view === next);
    }
    syncVideoAppearance();
    if (vidBefore && Math.abs(vidBefore.currentTime - t) > frameDur) vidBefore.currentTime = t;
    if (vidAfter && Math.abs(vidAfter.currentTime - t) > frameDur) vidAfter.currentTime = t;
    if (state.isPlaying) {
      state.isPlaying = false;
      togglePlay();
    }
    document.getElementById('abDivider')?.classList.toggle('hidden', next !== 'split' || !vidAfter);
    const slider = document.getElementById('abSlider');
    if (slider) slider.classList.toggle('hidden', next !== 'split' || !vidAfter);
  });

  document.getElementById('abSlider')?.addEventListener('input', (e) => {
    state.splitPct = Number(e.target.value);
    const div = document.getElementById('abDivider');
    if (div) div.style.left = `${state.splitPct}%`;
    if (vidAfter && state.viewMode === 'split') {
      vidAfter.style.clipPath = `inset(0 0 0 ${state.splitPct}%)`;
    }
  });

  document.getElementById('btnPlayPause')?.addEventListener('click', togglePlay);
  document.getElementById('btnStepBack')?.addEventListener('click', () => stepFrame(-1));
  document.getElementById('btnStepFwd')?.addEventListener('click', () => stepFrame(1));
  document.getElementById('btnPrevMarker')?.addEventListener('click', () => jumpMarker(-1));
  document.getElementById('btnNextMarker')?.addEventListener('click', () => jumpMarker(1));

  // Keyboard shortcuts
  window._fluidflowKeyHandler && window.removeEventListener('keydown', window._fluidflowKeyHandler);
  window._fluidflowKeyHandler = (e) => {
    const tag = e.target?.tagName;
    if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return;
    if (els.exportDialog.open || els.browseDialog.open) return;
    if (e.code === 'Space') {
      e.preventDefault();
      togglePlay();
    } else if (e.key === 'ArrowLeft') {
      e.preventDefault();
      stepFrame(-1);
    } else if (e.key === 'ArrowRight') {
      e.preventDefault();
      stepFrame(1);
    } else if (e.key === '[') {
      e.preventDefault();
      jumpMarker(-1);
    } else if (e.key === ']') {
      e.preventDefault();
      jumpMarker(1);
    }
  };
  window.addEventListener('keydown', window._fluidflowKeyHandler);

  // Canvas timelines
  const origWrap = document.getElementById('origStripWrap');
  const hoverEl = document.getElementById('stripHoverReadout');
  const frameFromEvent = (ev, el) => {
    const rect = el.getBoundingClientRect();
    const frac = Math.min(1, Math.max(0, (ev.clientX - rect.left) / Math.max(1, rect.width)));
    return Math.min(lastFrame, Math.max(0, Math.round(frac * lastFrame)));
  };
  origWrap?.addEventListener('click', (ev) => stepFrame(frameFromEvent(ev, origWrap) - state.currentFrame));
  origWrap?.addEventListener('mousemove', (ev) => {
    const f = frameFromEvent(ev, origWrap);
    if (hoverEl) {
      hoverEl.innerHTML = `<span class="mono">Frame #${f} · ${fmtTime(f / fps)} · step ${(a.steps[f] ?? 0).toFixed(2)} px</span>`;
    }
    if (ev.buttons === 1) stepFrame(f - state.currentFrame);
  });
  origWrap?.addEventListener('mouseleave', () => {
    if (hoverEl) hoverEl.textContent = 'Original';
  });
  document.getElementById('afterStripWrap')?.addEventListener('click', (ev) => {
    const wrap = ev.currentTarget;
    stepFrame(frameFromEvent(ev, wrap) - state.currentFrame);
  });

  drawTimelines(job);
  if (origWrap && typeof ResizeObserver !== 'undefined') {
    timelineResizeObserver = new ResizeObserver(() => drawTimelines(job));
    timelineResizeObserver.observe(origWrap);
  }

  // Drawer toggles
  document.getElementById('btnDrawerAdjust')?.addEventListener('click', () => {
    state.drawerTab = state.drawerTab === 'adjust' ? 'none' : 'adjust';
    renderDetail();
  });
  document.getElementById('btnDrawerMarkers')?.addEventListener('click', () => {
    state.drawerTab = state.drawerTab === 'markers' ? 'none' : 'markers';
    renderDetail();
  });

  // Adjust controls
  for (const inp of document.querySelectorAll('input[data-opt]')) {
    inp.addEventListener('input', (e) => {
      const key = e.target.dataset.opt;
      const val = Number(e.target.value);
      const nextOpts = { ...(job.detectionOptions || DEFAULT_DETECTION), [key]: val };
      job.detectionOptions = nextOpts;
      const lblMap = {
        taktCleanThreshold: ['valTaktClean', 2],
        snapThreshold: ['valSnap', 2],
        colorCutThreshold: ['valColorCut', 2],
        cutThreshold: ['valHardCut', 0],
      };
      const [id, dec] = lblMap[key] || [];
      if (id) {
        const el = document.getElementById(id);
        if (el) el.textContent = val.toFixed(dec);
      }
      scheduleRecompute(job, nextOpts, job.overrides);
    });
  }
  document.getElementById('chkProtectFreezes')?.addEventListener('change', (e) => {
    const nextOpts = { ...(job.detectionOptions || DEFAULT_DETECTION), protectFreezes: e.target.checked };
    job.detectionOptions = nextOpts;
    scheduleRecompute(job, nextOpts, job.overrides);
  });
  document.getElementById('btnResetDetection')?.addEventListener('click', () => {
    recomputeNow(job, { ...DEFAULT_DETECTION }, job.overrides);
  });
  document.getElementById('btnClearOverrides')?.addEventListener('click', () => {
    recomputeNow(job, job.detectionOptions || { ...DEFAULT_DETECTION }, {
      disabledShotIds: [],
      disabledFrameIndices: [],
    });
  });

  // Inspector tabs & toggles
  document.getElementById('btnTabShots')?.addEventListener('click', () => {
    state.inspectorTab = 'shots';
    renderDetail();
  });
  document.getElementById('btnTabFrames')?.addEventListener('click', () => {
    state.inspectorTab = 'frames';
    renderDetail();
  });
  for (const el of document.querySelectorAll('[data-seek-frame]')) {
    el.addEventListener('click', (e) => {
      if (e.target.closest('[data-toggle-shot]') || e.target.closest('[data-toggle-frame]')) return;
      stepFrame(Number(el.dataset.seekFrame) - state.currentFrame);
    });
  }
  for (const btn of document.querySelectorAll('[data-toggle-shot]')) {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const shotId = Number(btn.dataset.toggleShot);
      const set = new Set(job.overrides?.disabledShotIds || []);
      set.has(shotId) ? set.delete(shotId) : set.add(shotId);
      recomputeNow(job, job.detectionOptions || DEFAULT_DETECTION, {
        ...(job.overrides || { disabledShotIds: [], disabledFrameIndices: [] }),
        disabledShotIds: [...set],
      });
    });
  }
  for (const chk of document.querySelectorAll('[data-toggle-frame]')) {
    chk.addEventListener('change', () => {
      const idx = Number(chk.dataset.toggleFrame);
      const set = new Set(job.overrides?.disabledFrameIndices || []);
      set.has(idx) ? set.delete(idx) : set.add(idx);
      recomputeNow(job, job.detectionOptions || DEFAULT_DETECTION, {
        ...(job.overrides || { disabledShotIds: [], disabledFrameIndices: [] }),
        disabledFrameIndices: [...set],
      });
    });
  }
}

function drawTimelines(job) {
  const a = job.analysis;
  const v = job.verification;
  if (!a) return;

  const total = Math.max(1, a.steps.length);
  const sorted = [...a.steps].sort((x, y) => x - y);
  const p95 = sorted.length > 0 ? sorted[Math.floor((sorted.length - 1) * 0.95)] : 4;
  const yMax = Math.max(1.5, p95 * 1.25);

  const orig = document.getElementById('origCanvas');
  if (orig) {
    const dpr = window.devicePixelRatio || 1;
    const rect = orig.getBoundingClientRect();
    const w = Math.max(100, Math.floor(rect.width));
    const h = Math.max(24, Math.floor(rect.height));
    orig.width = w * dpr;
    orig.height = h * dpr;
    const ctx = orig.getContext('2d');
    if (ctx) {
      ctx.scale(dpr, dpr);
      ctx.fillStyle = '#0e0f09';
      ctx.fillRect(0, 0, w, h);

      ctx.fillStyle = 'rgba(255, 255, 255, 0.16)';
      const stride = Math.max(1, Math.floor(total / w));
      for (let i = 0; i < total; i += stride) {
        const x = (i / total) * w;
        const bw = Math.max(1, (stride / total) * w);
        const norm = Math.min(1, a.steps[i] / yMax);
        const bh = Math.max(1, norm * (h - 8));
        ctx.fillRect(x, h - bh, bw, bh);
      }

      for (const m of a.markers) {
        const x = (m.outIndex / total) * w;
        if (m.enabled) {
          ctx.fillStyle = 'rgba(212, 255, 0, 0.55)';
          ctx.fillRect(x, 0, Math.max(1.5, w / total), h);
        } else {
          ctx.fillStyle = 'rgba(255, 255, 255, 0.15)';
          ctx.fillRect(x, h * 0.55, 1.5, h * 0.45);
        }
      }

      ctx.fillStyle = '#d4ff00';
      for (const hf of a.hitchFrames) {
        ctx.fillRect((hf / total) * w, 0, 2, h);
      }

      ctx.fillStyle = 'rgba(255, 255, 255, 0.55)';
      for (const c of a.cuts) {
        ctx.fillRect(Math.round((c / total) * w), 0, 1.25, h);
      }

      const px = Math.min(w - 1, Math.max(0, (state.currentFrame / total) * w));
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(px - 0.75, 0, 1.5, h);
    }
  }

  const after = document.getElementById('afterCanvas');
  if (after && v) {
    const dpr = window.devicePixelRatio || 1;
    const rect = after.getBoundingClientRect();
    const w = Math.max(100, Math.floor(rect.width));
    const h = Math.max(20, Math.floor(rect.height));
    after.width = w * dpr;
    after.height = h * dpr;
    const ctx = after.getContext('2d');
    if (ctx) {
      ctx.scale(dpr, dpr);
      ctx.fillStyle = '#0e0f09';
      ctx.fillRect(0, 0, w, h);

      const steps = v.afterSteps || [];
      const n = Math.max(1, steps.length);
      ctx.fillStyle = 'rgba(34, 197, 94, 0.34)';
      const stride = Math.max(1, Math.floor(n / w));
      for (let i = 0; i < n; i += stride) {
        const x = (i / n) * w;
        const bw = Math.max(1, (stride / n) * w);
        const norm = Math.min(1, steps[i] / yMax);
        const bh = Math.max(1, norm * (h - 5));
        ctx.fillRect(x, h - bh, bw, bh);
      }

      ctx.fillStyle = 'rgba(255, 255, 255, 0.45)';
      for (const c of a.cuts) {
        ctx.fillRect(Math.round((c / n) * w), 0, 1, h);
      }

      const px = Math.min(w - 1, Math.max(0, (state.currentFrame / n) * w));
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(px - 0.75, 0, 1.5, h);
    }
  }
}

function scheduleRecompute(job, opts, ovrs) {
  clearTimeout(state.recomputeTimer);
  state.recomputeTimer = setTimeout(() => recomputeNow(job, opts, ovrs), 180);
}

async function recomputeNow(job, opts, ovrs) {
  try {
    const res = await apiPost('recompute', {
      jobId: job.id,
      detectionOptions: opts,
      overrides: ovrs,
    });
    const idx = state.jobs.findIndex((j) => j.id === job.id);
    if (idx >= 0) state.jobs[idx] = res.job;
    renderQueue();
    renderDetail();
  } catch (err) {
    alert(`Recompute failed: ${err.message}`);
  }
}

async function renderJob(jobId) {
  try {
    const res = await apiPost('render', {
      jobId,
      exportOptions: {
        ...state.exportOptions,
        outputDir: state.exportOptions.outputDir?.trim() || null,
        rifePath: state.exportOptions.rifePath?.trim() || null,
      },
    });
    const idx = state.jobs.findIndex((j) => j.id === jobId);
    if (idx >= 0) state.jobs[idx] = res.job;
    renderQueue();
    renderDetail();
    ensurePolling();
  } catch (err) {
    alert(`Render failed: ${err.message}`);
  }
}

async function waitForJobCompletion(jobId) {
  while (true) {
    await new Promise((r) => setTimeout(r, 400));
    const res = await apiGet('job', { id: jobId });
    const idx = state.jobs.findIndex((j) => j.id === jobId);
    if (idx >= 0) state.jobs[idx] = res.job;
    if (res.job.status !== 'rendering' && res.job.status !== 'analyzing') {
      return res.job;
    }
  }
}

async function runBatch() {
  const ready = state.jobs.filter((j) => j.status === 'ready' && (j.analysis?.targets?.length ?? 0) > 0);
  if (ready.length === 0) return;
  state.batchRunning = true;
  state.batchCancelled = false;
  renderQueue();
  renderDetail();
  try {
    for (const j of ready) {
      if (state.batchCancelled) break;
      state.selectedId = j.id;
      await renderJob(j.id);
      await waitForJobCompletion(j.id);
      renderAll();
    }
  } finally {
    state.batchRunning = false;
    renderAll();
  }
}

async function cancelJob(jobId) {
  try {
    await apiPost('cancel', { jobId });
  } catch {
    // ignore
  }
}

async function retryJob(jobId) {
  try {
    const res = await apiPost('analyze', { jobId });
    const idx = state.jobs.findIndex((j) => j.id === jobId);
    if (idx >= 0) state.jobs[idx] = res.job;
    renderAll();
    ensurePolling();
  } catch (err) {
    alert(`Retry failed: ${err.message}`);
  }
}

async function removeJob(jobId) {
  if (jobId.startsWith('up-')) {
    state.uploads = state.uploads.filter((u) => u.id !== jobId);
    if (state.selectedId === jobId) state.selectedId = allQueueItems()[0]?.id || null;
    renderAll();
    return;
  }
  try {
    await apiPost('remove', { jobId });
    state.jobs = state.jobs.filter((j) => j.id !== jobId);
    if (state.selectedId === jobId) state.selectedId = allQueueItems()[0]?.id || null;
    renderAll();
  } catch (err) {
    alert(`Remove failed: ${err.message}`);
  }
}

// Export dialog
function renderExportDialogFields() {
  const o = state.exportOptions;
  document.getElementById('expEngine').value = o.engine;
  document.getElementById('expCodec').value = o.codec;
  document.getElementById('expQuality').value = o.quality;
  document.getElementById('expAudio').value = o.audioMode;
  document.getElementById('expSuffix').value = o.suffix;
  document.getElementById('expPreserve10Bit').checked = Boolean(o.preserve10Bit);
  document.getElementById('expOutputDir').value = o.outputDir || '';
  document.getElementById('expRifePath').value = o.rifePath || '';

  const caps = state.capabilities;
  const rifeOpt = document.querySelector('#expEngine option[value="rife"]');
  if (rifeOpt && caps) {
    rifeOpt.disabled = !caps.rifePath && !o.rifePath;
  }
  const capsEl = document.getElementById('capsSummary');
  if (capsEl && caps) {
    const encs = [...(caps.hwEncoders?.h264 || []), ...(caps.hwEncoders?.hevc || [])].join(', ') || 'software';
    capsEl.textContent = `${caps.platform} (${caps.arch}) · encoders: ${encs}${caps.rifePath ? ' · RIFE ready' : ''}`;
  }
}

function bindExportDialog() {
  const syncAndSave = () => {
    state.exportOptions = {
      engine: document.getElementById('expEngine').value,
      codec: document.getElementById('expCodec').value,
      quality: document.getElementById('expQuality').value,
      audioMode: document.getElementById('expAudio').value,
      suffix: document.getElementById('expSuffix').value || '_flow',
      preserve10Bit: document.getElementById('expPreserve10Bit').checked,
      outputDir: document.getElementById('expOutputDir').value,
      rifePath: document.getElementById('expRifePath').value,
    };
    saveExportOptions(state.exportOptions);
  };
  for (const id of ['expEngine', 'expCodec', 'expQuality', 'expAudio', 'expSuffix', 'expPreserve10Bit', 'expOutputDir', 'expRifePath']) {
    document.getElementById(id).addEventListener('change', syncAndSave);
  }
  document.getElementById('btnOpenExport').addEventListener('click', () => {
    renderExportDialogFields();
    els.exportDialog.showModal();
  });
  document.getElementById('btnCloseExport').addEventListener('click', () => els.exportDialog.close());
  document.getElementById('btnDoneExport').addEventListener('click', () => {
    syncAndSave();
    els.exportDialog.close();
  });
  document.getElementById('btnRefreshCaps').addEventListener('click', () => {
    syncAndSave();
    loadCapabilities();
  });
  els.exportDialog.addEventListener('click', (e) => {
    if (e.target === els.exportDialog) els.exportDialog.close();
  });
}

// Local server file browser dialog
async function loadBrowseDir(dir = '') {
  const data = await apiGet('browse', dir ? { dir } : {});
  state.browseDir = data.dir;
  state.browseSelected.clear();
  document.getElementById('browseCurrentDir').value = data.dir;
  document.getElementById('btnBrowseUp').disabled = !data.parent;
  document.getElementById('btnBrowseUp').dataset.parent = data.parent || '';

  document.getElementById('browseRoots').innerHTML = (data.roots || [])
    .map((r) => `<button type="button" class="btn btn-sm" data-browse-dir="${escapeHtml(r)}">${escapeHtml(r)}</button>`)
    .join('');

  const dirsHtml = (data.dirs || [])
    .map(
      (d) => `
      <div class="browse-row" data-browse-dir="${escapeHtml(d.path)}">
        <div class="browse-row-left"><span>📁</span><span class="browse-row-name">${escapeHtml(d.name)}</span></div>
        <span style="color:var(--text-dim)">Folder</span>
      </div>`
    )
    .join('');

  const filesHtml = (data.files || [])
    .map(
      (f) => `
      <label class="browse-row">
        <div class="browse-row-left">
          <input type="checkbox" data-browse-file="${escapeHtml(f.path)}">
          <span class="browse-row-name">${escapeHtml(f.name)}</span>
        </div>
        <span class="mono" style="color:var(--text-muted);font-size:11px">${fmtBytes(f.size)}</span>
      </label>`
    )
    .join('');

  document.getElementById('browseList').innerHTML =
    dirsHtml + filesHtml || `<div style="padding:18px;text-align:center;color:var(--text-dim)">No video files or subfolders here.</div>`;
  updateBrowseSelectionUI();
}

function updateBrowseSelectionUI() {
  const n = state.browseSelected.size;
  document.getElementById('browseSelectedCount').textContent = `${n} selected`;
  document.getElementById('btnImportSelected').disabled = n === 0;
}

async function importLocalPaths(paths) {
  if (!paths.length) return;
  try {
    const res = await apiPost('add_local', { paths });
    for (const j of res.jobs || []) {
      if (!state.jobs.some((x) => x.id === j.id)) state.jobs.push(j);
    }
    if (!state.selectedId && res.jobs?.[0]) state.selectedId = res.jobs[0].id;
    if (allQueueItems().length > 1) state.sidebarOpen = true;
    els.browseDialog.close();
    renderAll();
    ensurePolling();
  } catch (err) {
    alert(`Import failed: ${err.message}`);
  }
}

function bindBrowseDialog() {
  const openBrowse = async () => {
    try {
      await loadBrowseDir(state.browseDir);
      els.browseDialog.showModal();
    } catch (err) {
      alert(`Cannot browse local files: ${err.message}`);
    }
  };
  els.btnEmptyBrowse.addEventListener('click', openBrowse);
  els.btnSideBrowse.addEventListener('click', openBrowse);
  els.btnTopBrowse.addEventListener('click', openBrowse);
  document.getElementById('btnCloseBrowse').addEventListener('click', () => els.browseDialog.close());
  document.getElementById('btnCancelBrowse').addEventListener('click', () => els.browseDialog.close());
  els.browseDialog.addEventListener('click', (e) => {
    if (e.target === els.browseDialog) els.browseDialog.close();
  });

  document.getElementById('btnBrowseUp').addEventListener('click', (e) => {
    const p = e.currentTarget.dataset.parent;
    if (p) loadBrowseDir(p);
  });
  document.getElementById('btnBrowseImportFolder').addEventListener('click', () => {
    if (state.browseDir) importLocalPaths([state.browseDir]);
  });
  document.getElementById('btnImportSelected').addEventListener('click', () => {
    importLocalPaths([...state.browseSelected]);
  });

  document.getElementById('browseRoots').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-browse-dir]');
    if (btn) loadBrowseDir(btn.dataset.browseDir);
  });
  document.getElementById('browseList').addEventListener('click', (e) => {
    const dirRow = e.target.closest('[data-browse-dir]');
    if (dirRow) loadBrowseDir(dirRow.dataset.browseDir);
  });
  document.getElementById('browseList').addEventListener('change', (e) => {
    const chk = e.target.closest('input[data-browse-file]');
    if (!chk) return;
    if (chk.checked) state.browseSelected.add(chk.dataset.browseFile);
    else state.browseSelected.delete(chk.dataset.browseFile);
    updateBrowseSelectionUI();
  });
}

// Global event bindings
function init() {
  const triggerUpload = () => els.fileInput.click();
  els.btnEmptyUpload.addEventListener('click', triggerUpload);
  els.btnTopAdd.addEventListener('click', triggerUpload);
  els.btnSideUpload.addEventListener('click', triggerUpload);

  els.fileInput.addEventListener('change', (e) => {
    if (e.target.files?.length) uploadFiles(e.target.files);
    e.target.value = '';
  });

  els.btnToggleQueue.addEventListener('click', () => {
    state.sidebarOpen = !state.sidebarOpen;
    renderAll();
  });

  els.queueList.addEventListener('click', (e) => {
    const rm = e.target.closest('[data-job-remove]');
    if (rm) {
      e.stopPropagation();
      removeJob(rm.dataset.jobRemove);
      return;
    }
    const item = e.target.closest('[data-job-select]');
    if (item) {
      state.selectedId = item.dataset.jobSelect;
      state.currentFrame = 0;
      renderAll();
    }
  });

  els.sidebarFooter.addEventListener('click', (e) => {
    if (e.target.id === 'btnFlowAll') runBatch();
    if (e.target.id === 'btnCancelBatch') {
      state.batchCancelled = true;
      const active = state.jobs.find((j) => j.status === 'rendering');
      if (active) cancelJob(active.id);
    }
  });

  // Drag and drop anywhere
  const appEl = document.getElementById('app');
  appEl.addEventListener('dragover', (e) => {
    e.preventDefault();
    els.dropCard.classList.add('targeted');
    if (allQueueItems().length > 0) els.dragOverlay.classList.remove('hidden');
  });
  appEl.addEventListener('dragleave', (e) => {
    if (!appEl.contains(e.relatedTarget)) {
      els.dropCard.classList.remove('targeted');
      els.dragOverlay.classList.add('hidden');
    }
  });
  appEl.addEventListener('drop', (e) => {
    e.preventDefault();
    els.dropCard.classList.remove('targeted');
    els.dragOverlay.classList.add('hidden');
    if (e.dataTransfer?.files?.length) uploadFiles(e.dataTransfer.files);
  });

  bindExportDialog();
  bindBrowseDialog();
  loadCapabilities();
  loadJobs();
}

init();
