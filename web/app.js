const state = {
  token: "",
  target: "pdf",
  files: [],
  jobs: [],
  polling: null,
  busy: false,
  status: null,
  packs: [],
  packPolling: null,
};

const elements = {
  engineBar: document.querySelector("#engine-bar"),
  dropZone: document.querySelector("#drop-zone"),
  fileInput: document.querySelector("#file-input"),
  uploadStatus: document.querySelector("#upload-status"),
  filePanel: document.querySelector("#file-panel"),
  fileList: document.querySelector("#file-list"),
  fileCount: document.querySelector("#file-count"),
  clearFiles: document.querySelector("#clear-files"),
  exitButton: document.querySelector("#exit-button"),
  targetPicker: document.querySelector("#target-picker"),
  startButton: document.querySelector("#start-button"),
  openOutput: document.querySelector("#open-output"),
  jobList: document.querySelector("#job-list"),
  emptyResults: document.querySelector("#empty-results"),
  outputPath: document.querySelector("#output-path"),
  reportDialog: document.querySelector("#report-dialog"),
  reportTitle: document.querySelector("#report-title"),
  reportContent: document.querySelector("#report-content"),
  toast: document.querySelector("#toast"),
  packsDialog: document.querySelector("#packs-dialog"),
  packList: document.querySelector("#pack-list"),
  packsStatus: document.querySelector("#packs-status"),
  packFile: document.querySelector("#pack-file"),
  shortcutButton: document.querySelector("#shortcut-button"),
  appVersion: document.querySelector("#app-version"),
};

function captureToken() {
  const url = new URL(window.location.href);
  const token = url.searchParams.get("token") || sessionStorage.getItem("formatkit_token");
  if (!token) {
    throw new Error("缺少本地访问令牌，请从启动窗口重新打开 FormatKit。");
  }
  sessionStorage.setItem("formatkit_token", token);
  if (url.searchParams.has("token")) {
    url.searchParams.delete("token");
    history.replaceState({}, "", `${url.pathname}${url.search}${url.hash}`);
  }
  state.token = token;
}

async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  headers.set("X-FormatKit-Token", state.token);
  if (options.body && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(path, { ...options, headers });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload.error || `请求失败（${response.status}）`);
  }
  return payload;
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function extensionLabel(extension) {
  return (extension || "文件").replace(".", "").toUpperCase();
}

function showToast(message, isError = false) {
  elements.toast.textContent = message;
  elements.toast.classList.toggle("error", isError);
  elements.toast.classList.add("show");
  window.clearTimeout(showToast.timer);
  showToast.timer = window.setTimeout(() => {
    elements.toast.classList.remove("show");
  }, 3300);
}

function setUploadStatus(message, isError = false) {
  elements.uploadStatus.hidden = !message;
  elements.uploadStatus.textContent = message;
  elements.uploadStatus.classList.toggle("error", isError);
}

async function initialize() {
  try {
    captureToken();
    const status = await api("/api/status");
    state.status = status;
    renderEngines(status.engines);
    elements.appVersion.textContent = status.version || "0.2.1";
    elements.outputPath.textContent = `输出到：${status.output_dir}`;
    elements.outputPath.title = status.output_dir;
    if (status.portable) {
      elements.shortcutButton.hidden = false;
    }
    state.packs = status.packs || [];
    const jobs = await api("/api/jobs");
    state.jobs = jobs.jobs || [];
    renderJobs();
    startPolling();
  } catch (error) {
    elements.engineBar.innerHTML = `<span class="engine-chip">服务连接失败</span>`;
    showToast(error.message, true);
  }
}

function renderEngines(engines) {
  state.engines = engines || [];
  elements.engineBar.innerHTML = state.engines.map((engine) => {
    const missing = !engine.available && engine.pack;
    if (missing) {
      return `<button type="button" class="engine-chip missing" data-open-packs="${escapeHtml(engine.pack)}"
        title="${escapeHtml(engine.detail)}">${escapeHtml(engine.name)} · 装一下</button>`;
    }
    return `<span class="engine-chip ${engine.available ? "available" : ""}"
      title="${escapeHtml(engine.detail)}">
      ${escapeHtml(engine.name)}
    </span>`;
  }).join("");
}

/* ---------------- 增强引擎包 ---------------- */

function openPacksDialog(focusPackId = "") {
  renderPacks();
  elements.packsStatus.textContent = "";
  if (focusPackId) {
    const card = elements.packList.querySelector(`[data-pack-card="${CSS.escape(focusPackId)}"]`);
    card?.scrollIntoView({ block: "nearest" });
  }
  if (!elements.packsDialog.open) elements.packsDialog.showModal();
}

function renderPacks(progress = {}) {
  const downloadAvailable = state.status?.pack_download_available;
  elements.packList.innerHTML = (state.packs || []).map((pack) => {
    const job = progress[pack.id] || {};
    const active = ["downloading", "installing"].includes(job.status);
    const installed = pack.installed || job.status === "done";
    const percent = job.percent ?? 0;
    const statusText = installed
      ? "已安装"
      : active
        ? job.status === "installing" ? "正在安装…" : `正在下载 ${percent}%`
        : job.status === "failed"
          ? `安装失败：${job.error || ""}`
          : "未安装";
    const action = installed
      ? `<span class="pack-badge ready">${pack.system ? "本机已装" : "已可用"}</span>`
      : active
        ? `<span class="pack-badge">${escapeHtml(statusText)}</span>`
        : `<button class="mini-button primary-mini" type="button" data-install-pack="${escapeHtml(pack.id)}"
             ${downloadAvailable ? "" : "disabled"}>
             ${downloadAvailable ? "一键安装" : "请用下方 zip 导入"}
           </button>`;
    const bar = active ? `
      <div class="progress-track pack-progress"><div class="progress-fill" style="width:${Math.max(4, percent)}%"></div></div>
    ` : "";
    return `
      <div class="pack-card" data-pack-card="${escapeHtml(pack.id)}">
        <div class="pack-head">
          <div>
            <strong>${escapeHtml(pack.name)}</strong>
            <span class="quiet">安装后约 ${pack.size_mb} MB</span>
          </div>
          ${action}
        </div>
        <ul class="pack-provides">${(pack.provides || []).map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>
        <p class="pack-note">${escapeHtml(pack.note || "")}</p>
        ${bar}
        ${job.status === "failed" ? `<div class="job-error">${escapeHtml(job.message || "")}</div>` : ""}
      </div>
    `;
  }).join("");
}

async function installPack(packId) {
  try {
    elements.packsStatus.textContent = "已开始安装，下载期间可以继续用其它功能。";
    await api("/api/packs/download", {
      method: "POST",
      body: JSON.stringify({ id: packId }),
    });
    startPackPolling();
  } catch (error) {
    elements.packsStatus.textContent = error.message;
  }
}

function startPackPolling() {
  if (state.packPolling) return;
  state.packPolling = window.setInterval(async () => {
    try {
      const result = await api("/api/packs/progress");
      const jobs = result.jobs || {};
      renderPacks(jobs);
      if (result.engines) renderEngines(result.engines);
      const importJob = jobs["__import__"];
      if (importJob) {
        elements.packsStatus.textContent = importJob.status === "failed"
          ? `导入失败：${importJob.error || ""}`
          : importJob.message || "";
      }
      const active = Object.values(jobs).some((job) =>
        ["downloading", "installing"].includes(job.status));
      if (!active) {
        window.clearInterval(state.packPolling);
        state.packPolling = null;
        await refreshStatus();
        if (state.files.length) {
          state.files.forEach((file) => { file.checking = true; });
          renderFiles();
          await refreshPreflight();
        }
        if (importJob && importJob.status === "done") {
          showToast("引擎包导入完成，能力已生效");
        }
      }
    } catch (error) {
      window.clearInterval(state.packPolling);
      state.packPolling = null;
    }
  }, 900);
}

async function refreshStatus() {
  try {
    const status = await api("/api/status");
    state.status = status;
    state.packs = status.packs || [];
    renderEngines(status.engines);
    renderPacks();
  } catch (error) {
    /* 状态刷新失败不打断当前操作 */
  }
}

async function importPack(file) {
  if (!file) return;
  elements.packsStatus.textContent = "正在上传引擎包…";
  const form = new FormData();
  form.append("archive", file, file.name);
  try {
    const result = await api("/api/packs/import", { method: "POST", body: form });
    elements.packsStatus.textContent = result.message || "已在后台导入，请稍候…";
    startPackPolling();
  } catch (error) {
    elements.packsStatus.textContent = error.message;
  } finally {
    elements.packFile.value = "";
  }
}

async function createShortcut() {
  try {
    const result = await api("/api/shortcut", { method: "POST", body: "{}" });
    showToast(`已创建桌面快捷方式：${result.path}`);
  } catch (error) {
    showToast(error.message, true);
  }
}

function inferTarget(extension) {
  if (extension === ".pdf") return "docx";
  if ([".md", ".markdown", ".txt", ".html", ".htm"].includes(extension)) return "html";
  return "pdf";
}

function uploadFileWithProgress(form, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/upload");
    xhr.setRequestHeader("X-FormatKit-Token", state.token);
    xhr.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable) onProgress(event.loaded, event.total);
    });
    xhr.addEventListener("load", () => {
      let payload = {};
      try {
        payload = JSON.parse(xhr.responseText || "{}");
      } catch (error) {
        payload = {};
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(payload);
      } else {
        reject(new Error(payload.error || `上传失败：${xhr.status}`));
      }
    });
    xhr.addEventListener("error", () => reject(new Error("上传失败，请检查连接")));
    xhr.send(form);
  });
}

async function uploadFiles(fileList) {
  const files = [...fileList];
  if (!files.length) return;
  if (state.files.length + files.length > 50) {
    showToast("一次最多处理 50 个文件", true);
    return;
  }
  state.busy = true;
  updateStartButton();
  setUploadStatus(`正在添加 ${files.length} 个文件…`);
  const wasEmpty = state.files.length === 0;
  try {
    // 逐文件上传：单个文件上限 200MB，整批一次传会被 500MB 请求上限整批拒绝，
    // 而且用户看不到到底传到第几个。逐个传还能显示“正在添加 2/5”。
    for (let index = 0; index < files.length; index += 1) {
      const file = files[index];
      setUploadStatus(`正在添加 ${index + 1}/${files.length}：${file.name}`);
      const form = new FormData();
      form.append("files", file, file.name);
      const result = await uploadFileWithProgress(form, (loaded, total) => {
        const percent = total ? Math.round((loaded * 100) / total) : 0;
        setUploadStatus(
          `正在上传 ${index + 1}/${files.length}：${file.name} ${percent}%`,
        );
      });
      for (const item of result.files) {
        state.files.push({
          ...item,
          preflight: null,
          checking: true,
          error: "",
        });
      }
      if (wasEmpty && index === 0 && result.files.length) {
        const inferred = inferTarget(result.files[0].extension);
        setTarget(inferred, false);
      }
    }
    setUploadStatus("");
    renderFiles();
    await refreshPreflight();
  } catch (error) {
    setUploadStatus(error.message, true);
    renderFiles();
  } finally {
    state.busy = false;
    updateStartButton();
    elements.fileInput.value = "";
  }
}

function setTarget(target, refresh = true) {
  state.target = target;
  for (const button of elements.targetPicker.querySelectorAll("button")) {
    button.setAttribute("aria-checked", String(button.dataset.target === target));
  }
  if (refresh) {
    state.files.forEach((file) => {
      file.preflight = null;
      file.checking = true;
    });
    renderFiles();
    refreshPreflight();
  }
}

async function refreshPreflight() {
  if (!state.files.length) {
    renderFiles();
    return;
  }
  const currentTarget = state.target;
  let pending = false;
  await Promise.all(state.files.map(async (file) => {
    file.checking = true;
    file.error = "";
    try {
      const result = await api("/api/preflight", {
        method: "POST",
        body: JSON.stringify({ file_id: file.id, target: currentTarget }),
      });
      if (state.target === currentTarget) {
        file.preflight = result;
        if (result.pending) {
          pending = true;
        }
      }
    } catch (error) {
      file.error = error.message;
    } finally {
      if (!file.preflight || !file.preflight.pending) {
        file.checking = false;
      }
    }
  }));
  renderFiles();
  if (pending && state.target === currentTarget) {
    // 预检还在后台跑：不阻塞请求，400ms 后再问一次
    window.clearTimeout(refreshPreflight.timer);
    refreshPreflight.timer = window.setTimeout(refreshPreflight, 400);
  }
}

function statusFor(file) {
  if (file.checking) return { className: "", label: "正在预检" };
  if (file.error) return { className: "failed", label: "预检失败" };
  if (!file.preflight) return { className: "", label: "等待预检" };
  if (file.preflight.can_convert) {
    return { className: "ready", label: "可以转换" };
  }
  if (file.preflight.status === "skip") {
    return { className: "warning", label: "格式相同" };
  }
  if (file.preflight.status === "scan_unsupported") {
    return { className: "blocked", label: "扫描件不支持" };
  }
  return { className: "warning", label: "当前不可用" };
}

function renderFiles() {
  elements.filePanel.hidden = state.files.length === 0;
  elements.fileCount.textContent = String(state.files.length);
  elements.fileList.innerHTML = state.files.map((file) => {
    const status = statusFor(file);
    const warning = file.error || file.preflight?.warnings?.[0] || "";
    return `
      <div class="file-row" data-file-id="${escapeHtml(file.id)}">
        <div class="file-identity">
          <div class="file-name" title="${escapeHtml(file.name)}">${escapeHtml(file.name)}</div>
          <div class="file-meta">
            ${escapeHtml(extensionLabel(file.extension))} · ${formatBytes(file.size)}
            ${warning ? ` · ${escapeHtml(warning)}` : ""}
          </div>
        </div>
        <span class="status-pill ${status.className}">${escapeHtml(status.label)}</span>
        <button class="remove-button" type="button" aria-label="移除 ${escapeHtml(file.name)}" data-remove="${escapeHtml(file.id)}">×</button>
      </div>
    `;
  }).join("");
  updateStartButton();
}

function validFiles() {
  return state.files.filter((file) => file.preflight?.can_convert && !file.checking);
}

function updateStartButton() {
  const count = validFiles().length;
  elements.startButton.disabled = state.busy || count === 0;
  elements.startButton.querySelector("span").textContent = count
    ? `开始转换 ${count} 个文件`
    : "开始转换";
}

async function startConversion() {
  const ready = validFiles();
  if (!ready.length) return;
  state.busy = true;
  updateStartButton();
  try {
    const skipped = state.files.length - ready.length;
    const result = await api("/api/jobs", {
      method: "POST",
      body: JSON.stringify({
        file_ids: ready.map((file) => file.id),
        target: state.target,
      }),
    });
    if (skipped > 0) {
      showToast(`已提交 ${result.job_ids.length} 个文件，跳过 ${skipped} 个不可转换文件`);
    } else {
      showToast(`已提交 ${result.job_ids.length} 个转换任务`);
    }
    await fetchJobs();
    startPolling();
  } catch (error) {
    showToast(error.message, true);
  } finally {
    state.busy = false;
    updateStartButton();
  }
}

async function fetchJobs() {
  try {
    const result = await api("/api/jobs");
    state.jobs = result.jobs || [];
    renderJobs();
  } catch (error) {
    if (!String(error.message).includes("令牌")) {
      console.error(error);
    }
  }
}

function startPolling() {
  if (state.polling) return;
  state.polling = window.setInterval(async () => {
    await fetchJobs();
    const active = state.jobs.some((job) => ["queued", "running"].includes(job.status));
    if (!active && state.polling) {
      window.clearInterval(state.polling);
      state.polling = null;
    }
  }, 900);
}

function jobStatus(job) {
  return {
    queued: "排队中",
    running: "转换中",
    done: "已完成",
    failed: "转换失败",
    skipped: "已跳过",
    cancelled: "已取消",
  }[job.status] || job.status;
}

function targetLabel(target) {
  return {
    pdf: "PDF",
    docx: "Word",
    xlsx: "Excel",
    md: "Markdown",
    txt: "TXT",
    html: "HTML",
  }[target] || target.toUpperCase();
}

function renderJobs() {
  elements.emptyResults.hidden = state.jobs.length > 0;
  elements.jobList.innerHTML = state.jobs.map((job) => {
    const active = ["queued", "running"].includes(job.status);
    const done = job.status === "done";
    const progress = Number(job.progress || 0);
    const download = done ? `
      <a class="mini-button"
        href="/api/download/${encodeURIComponent(job.id)}?token=${encodeURIComponent(state.token)}">
        ${job.has_media ? "下载 Markdown 包" : "下载产物"}
      </a>
    ` : "";
    const report = job.report?.fidelity || job.report?.warnings?.length ? `
      <button class="mini-button" type="button" data-report="${escapeHtml(job.id)}">查看说明</button>
    ` : "";
    const statusClass = job.status === "failed" || job.status === "skipped"
      ? "blocked"
      : done ? "ready" : "";
    return `
      <div class="job-row">
        <div>
          <div class="job-name">
            <span title="${escapeHtml(job.name)}">${escapeHtml(job.name)}</span>
            <span class="status-pill ${statusClass}">${jobStatus(job)}</span>
          </div>
          <div class="job-detail">
            <span>目标：${targetLabel(job.target)}</span>
            ${job.engine ? `<span>引擎：${escapeHtml(job.engine)}</span>` : ""}
            ${job.elapsed ? `<span>耗时：${job.elapsed} 秒</span>` : ""}
            ${job.output_name ? `<span>输出：${escapeHtml(job.output_name)}</span>` : ""}
          </div>
          ${active ? `
            <div class="progress-track" aria-label="转换进度 ${progress}%">
              <div class="progress-fill" style="width:${Math.max(8, progress)}%"></div>
            </div>
          ` : ""}
          ${job.error ? `<div class="job-error">${escapeHtml(job.error)}</div>` : ""}
        </div>
        <div class="job-actions">
          ${active ? `<button class="mini-button" type="button" data-cancel="${escapeHtml(job.id)}">取消</button>` : ""}
          ${active ? "" : `<button class="mini-button" type="button" data-remove="${escapeHtml(job.id)}">移除记录</button>`}
          ${report}
          ${download}
        </div>
      </div>
    `;
  }).join("");
}

async function removeJob(jobId) {
  try {
    await api("/api/jobs/delete", {
      method: "POST",
      body: JSON.stringify({ id: jobId }),
    });
    state.jobs = state.jobs.filter((job) => job.id !== jobId);
    renderJobs();
  } catch (error) {
    showToast(error.message, true);
  }
}

async function cancelJob(jobId) {
  try {
    const result = await api("/api/jobs/cancel", {
      method: "POST",
      body: JSON.stringify({ id: jobId }),
    });
    showToast(result.status === "cancelled" ? "已取消" : "正在停止当前任务…");
    const jobs = await api("/api/jobs");
    state.jobs = jobs.jobs || [];
    renderJobs();
  } catch (error) {
    showToast(error.message, true);
  }
}

function showReport(jobId) {
  const job = state.jobs.find((item) => item.id === jobId);
  if (!job) return;
  const report = job.report || {};
  const fidelityData = report.fidelity;
  elements.reportTitle.textContent = job.name;
  const grades = fidelityData ? `
    <div class="fidelity-grid">
      <div class="fidelity-item"><span>版面保真</span><strong>${escapeHtml(fidelityData.labels.layout)}</strong></div>
      <div class="fidelity-item"><span>内容完整</span><strong>${escapeHtml(fidelityData.labels.content)}</strong></div>
      <div class="fidelity-item"><span>可编辑性</span><strong>${escapeHtml(fidelityData.labels.editable)}</strong></div>
    </div>
    <p class="report-summary">${escapeHtml(fidelityData.summary)}</p>
  ` : "";
  const section = (title, items, className = "") => {
    if (!items?.length) return "";
    return `
      <div class="report-block ${className}">
        <h3>${escapeHtml(title)}</h3>
        <ul>${items.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>
      </div>
    `;
  };
  elements.reportContent.innerHTML = [
    grades,
    section("本路线尝试保留", report.kept),
    section("可能丢失或需要校对", report.lost),
    section("提示与警告", report.warnings, "warning"),
  ].join("");
  elements.reportDialog.showModal();
}

async function openOutput() {
  try {
    await api("/api/open-output", { method: "POST", body: "{}" });
    showToast("已打开输出目录");
  } catch (error) {
    showToast(error.message, true);
  }
}

elements.dropZone.addEventListener("click", () => elements.fileInput.click());
elements.fileInput.addEventListener("change", () => uploadFiles(elements.fileInput.files));
elements.dropZone.addEventListener("dragenter", (event) => {
  event.preventDefault();
  elements.dropZone.classList.add("dragging");
});
elements.dropZone.addEventListener("dragover", (event) => {
  event.preventDefault();
  elements.dropZone.classList.add("dragging");
});
elements.dropZone.addEventListener("dragleave", (event) => {
  if (!elements.dropZone.contains(event.relatedTarget)) {
    elements.dropZone.classList.remove("dragging");
  }
});
elements.dropZone.addEventListener("drop", (event) => {
  event.preventDefault();
  elements.dropZone.classList.remove("dragging");
  uploadFiles(event.dataTransfer.files);
});

elements.targetPicker.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-target]");
  if (button) setTarget(button.dataset.target);
});

elements.fileList.addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-remove]");
  if (!button) return;
  try {
    await api("/api/uploads/delete", {
      method: "POST",
      body: JSON.stringify({ id: button.dataset.remove }),
    });
  } catch (error) {
    showToast(error.message, true);
    return;
  }
  state.files = state.files.filter((file) => file.id !== button.dataset.remove);
  renderFiles();
});

elements.clearFiles.addEventListener("click", async () => {
  try {
    await api("/api/uploads/clear", { method: "POST", body: "{}" });
  } catch (error) {
    showToast(error.message, true);
    return;
  }
  state.files = [];
  renderFiles();
});

elements.exitButton.addEventListener("click", async () => {
  if (!window.confirm("退出 FormatKit？正在进行的转换会被中断。")) return;
  try {
    await api("/api/shutdown", { method: "POST", body: "{}" });
  } catch (error) {
    // 服务已关闭时请求本身可能失败，忽略
  }
  state.jobs = [];
  renderJobs();
  document.body.innerHTML =
    '<main style="max-width:520px;margin:16vh auto;font-family:system-ui,sans-serif;line-height:1.7">'
    + '<h2>FormatKit 已退出</h2><p>可以关闭这个页面了。再次使用请双击 FormatKit.exe。</p></main>';
});

elements.startButton.addEventListener("click", startConversion);
elements.openOutput.addEventListener("click", openOutput);
elements.shortcutButton.addEventListener("click", createShortcut);
elements.jobList.addEventListener("click", (event) => {
  const cancel = event.target.closest("button[data-cancel]");
  if (cancel) {
    cancelJob(cancel.dataset.cancel);
    return;
  }
  const remove = event.target.closest("button[data-remove]");
  if (remove) {
    removeJob(remove.dataset.remove);
    return;
  }
  const button = event.target.closest("button[data-report]");
  if (button) showReport(button.dataset.report);
});

elements.engineBar.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-open-packs]");
  if (button) openPacksDialog(button.dataset.openPacks);
});
elements.packList.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-install-pack]");
  if (button) installPack(button.dataset.installPack);
});
elements.packsDialog.addEventListener("click", (event) => {
  if (event.target.closest("[data-close-packs]")) elements.packsDialog.close();
});
elements.packFile.addEventListener("change", () => importPack(elements.packFile.files[0]));

initialize();
