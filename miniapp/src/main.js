import hbSDK from '@heybox/hb-sdk';
import './styles.css';
import iconUrl from '../assets/icon-200.png';
import {
  buildPdf,
  docxToHtml,
  docxToMarkdown,
  markdownToHtml,
  pickImageFiles,
  textToHtml,
} from './converters.js';
import { mergePdfs, pdfToImages, pdfToMarkdown, splitPdf } from './pdf-tools.js';
import { convertImages, markdownToDocx, spreadsheetToCsv } from './more-tools.js';
import { zipStore } from './zip.js';
import {
  canPickFromAlbum,
  copyText,
  detectPlatform,
  isMobilePlatform,
  isUnsupported,
  pickFilesWithFallback,
  pickFromAlbum,
  saveOutput,
} from './save.js';

const REPO_URL = 'github.com/isolateovo/formatkit/releases/latest';

const statusEl = document.querySelector('[data-testid="status"]');
const resultEl = document.querySelector('[data-testid="result"]');
const resultName = document.querySelector('[data-testid="result-name"]');
const resultMeta = document.querySelector('[data-testid="result-meta"]');
const saveButton = document.querySelector('[data-testid="save-button"]');
const copyButton = document.querySelector('[data-testid="copy-text-button"]');
const previewEl = document.querySelector('[data-testid="preview"]');
const previewHint = document.querySelector('[data-testid="preview-hint"]');
const mobileBanner = document.querySelector('[data-testid="mobile-banner"]');

// ?platform=android 仅在调试时用于模拟手机形态，线上不传就按真实系统判断
const platformOverride = new URLSearchParams(location.search).get('platform');
const platform = platformOverride || detectPlatform(hbSDK);
const mobile = isMobilePlatform(platform);
// 相册选择只有 android / ios / ohos 客户端支持，PC 端不显示入口
const albumSupported = mobile && canPickFromAlbum(hbSDK);
// 本次点击的来源：文件选择器 or 系统相册
let pendingSource = 'files';

let pending = null;
let busy = false;
let previewUrls = [];

function setStatus(text, tone = '') {
  statusEl.textContent = text;
  statusEl.dataset.tone = tone;
}

const BUSY_WATCHDOG_MS = 200000;
let busyTimer = null;

function renderBusy() {
  for (const button of document.querySelectorAll('button.run')) {
    button.disabled = busy;
    button.setAttribute('aria-busy', String(busy));
  }
}

function setBusy(value) {
  busy = value;
  clearTimeout(busyTimer);

  if (value) {
    // 兜底：某些客户端会既不 resolve 也不 reject，没有看门狗会永远卡在忙碌态
    busyTimer = setTimeout(() => {
      if (!busy) return;
      busy = false;
      renderBusy();
      reportError('这一步超时了，已恢复操作，可以重试');
    }, BUSY_WATCHDOG_MS);
  }

  renderBusy();
}

function clearPreview() {
  for (const url of previewUrls) URL.revokeObjectURL(url);
  previewUrls = [];
  if (previewEl) {
    previewEl.innerHTML = '';
    previewEl.hidden = true;
  }
  if (previewHint) previewHint.hidden = true;
}

function renderPreview(images) {
  clearPreview();
  if (!previewEl || !images || images.length === 0) return;

  const max = mobile ? 6 : 9;
  const shown = images.slice(0, max);
  for (const image of shown) {
    const url = URL.createObjectURL(new Blob([image.bytes], { type: image.mime || 'image/png' }));
    previewUrls.push(url);
    const figure = document.createElement('figure');
    const img = document.createElement('img');
    img.src = url;
    img.alt = image.name;
    img.loading = 'lazy';
    figure.append(img);
    previewEl.append(figure);
  }
  previewEl.hidden = false;

  if (previewHint) {
    const extra = images.length > shown.length ? `，仅显示前 ${shown.length} 张` : '';
    previewHint.textContent = mobile
      ? `长按图片可保存到相册${extra}`
      : `预览前 ${shown.length} 张${extra}`;
    previewHint.hidden = false;
  }
}

function showResult(name, bytes, extras = {}) {
  pending = { name, bytes, text: extras.text || null };
  resultName.textContent = name;
  const size =
    bytes.length >= 1024 * 1024
      ? `${(bytes.length / 1024 / 1024).toFixed(1)} MB`
      : `${Math.max(1, Math.round(bytes.length / 1024))} KB`;
  resultMeta.textContent = `${size} · 已生成，尚未保存`;
  resultEl.hidden = false;

  if (copyButton) copyButton.hidden = !extras.text;
  renderPreview(extras.images);
}

function clearResult() {
  pending = null;
  resultEl.hidden = true;
  clearPreview();
}

function describeError(error) {
  const code = error?.code || error?.name || '';
  if (code === 'FILE_PICKER_CANCELLED') return '已取消选择';
  if (code === 'NO_TEXT_LAYER') return '这份 PDF 没有文字层，可能是扫描件；可改用「PDF → 图片」';
  if (code === 'PDF_ENGINE_UNAVAILABLE') return 'PDF 引擎加载失败，请更新客户端后重试';
  if (code === 'MEDIA_UNSUPPORTED' || (isUnsupported(error) && pendingSource === 'album')) {
    return '这个客户端不支持从相册选择，请改用「选择文件」';
  }
  if (code === 'NO_SAVE_PATH') {
    return mobile
      ? '当前客户端没有可用的保存位置；可长按图片保存，或复制文本'
      : '当前客户端没有可用的保存位置，请更新客户端后重试';
  }
  if (code === 'TEXT_TOO_LONG') return '内容太长，无法一次复制；请改用保存文件';
  if (isUnsupported(error)) {
    return mobile
      ? '当前客户端版本不支持这个文件操作，请更新客户端；图片可以长按保存'
      : '当前客户端不支持文件操作，请更新到最新的电脑客户端';
  }
  if (code === 'FILE_ALREADY_EXISTS') return '同名文件已存在，请换个名字保存';
  return error?.message ? `出错了：${error.message}` : '出错了，请重试';
}

async function pickFiles(options) {
  if (pendingSource === 'album') {
    return pickFromAlbum(hbSDK, { maxCount: options.multiple ? 20 : 1 });
  }
  return pickFilesWithFallback(hbSDK, options);
}

function reportError(text) {
  setStatus(text, 'error');
  hbSDK.ui.showToast({ message: text.slice(0, 60), status: 'error' }).catch(() => {});
}

async function savePicked() {
  if (!pending || busy) return;
  saveButton.disabled = true;
  const name = pending.name;
  try {
    const result = await saveOutput(hbSDK, { name, bytes: pending.bytes });
    if (result.where === 'save-dialog') {
      resultMeta.textContent = '已保存';
      setStatus('保存完成', 'ok');
    } else if (result.where === 'directory') {
      resultMeta.textContent = `已保存到 ${result.path || '所选目录'}`;
      setStatus('保存完成', 'ok');
    } else {
      resultMeta.textContent = '已存到小程序私有目录';
      setStatus('当前客户端不支持导出到你的文件夹，已暂存到小程序私有目录', 'error');
    }
    hbSDK.ui.showToast({ message: '已保存', status: 'success' }).catch(() => {});
  } catch (error) {
    console.error(error);
    reportError(describeError(error));
  } finally {
    saveButton.disabled = false;
  }
}

async function copyPickedText() {
  if (!pending?.text) return;
  try {
    await copyText(hbSDK, pending.text);
    setStatus('已复制到剪贴板，可直接粘贴到笔记或聊天里', 'ok');
    hbSDK.ui.showToast({ message: '已复制', status: 'success' }).catch(() => {});
  } catch (error) {
    console.error(error);
    reportError(describeError(error));
  }
}

const tools = {
  'image-pdf': async () => {
    const pageSize = document.querySelector('select[data-for="image-pdf"]').value;
    setStatus('请选择图片（可多选，按选择顺序排版）…');
    const files = await pickFiles({
      accept: ['.jpg', '.jpeg', '.png', '.webp', '.bmp', '.gif'],
      multiple: true,
    });
    setStatus(`正在处理 ${files.length} 张图片…`);
    const images = await pickImageFiles(files);
    const pdf = buildPdf(images, { pageSize });
    const first = files[0].name.replace(/\.[^.]+$/, '');
    const name = files.length > 1 ? `${first} 等${files.length}张.pdf` : `${first}.pdf`;
    showResult(name, pdf);
    setStatus(`已合成 ${files.length} 页 PDF，点「保存文件」选择位置`, 'ok');
  },

  'img-convert': async () => {
    const format = document.querySelector('select[data-for="img-format"]').value;
    const maxSide = Number(document.querySelector('select[data-for="img-maxside"]').value);
    setStatus('请选择图片（可多选）…');
    const files = await pickFiles({
      accept: ['.jpg', '.jpeg', '.png', '.webp', '.bmp', '.gif'],
      multiple: true,
    });
    setStatus(`正在处理 ${files.length} 张图片…`);
    const results = await convertImages(files, { format, maxSide });
    const saved = results.reduce((sum, item) => sum + (item.originalBytes - item.bytes.length), 0);
    const mime =
      format === 'png' ? 'image/png' : format === 'webp' ? 'image/webp' : 'image/jpeg';
    const previewable = results.map((item) => ({ ...item, mime }));

    if (results.length === 1) {
      showResult(results[0].name, results[0].bytes, { images: previewable });
    } else {
      const zip = zipStore(results.map((item) => ({ name: item.name, bytes: item.bytes })));
      showResult(`图片转换 ${results.length} 张.zip`, zip, { images: previewable });
    }
    const detail =
      saved > 0
        ? `已转换 ${results.length} 张，体积减少约 ${Math.round(saved / 1024)} KB`
        : `已转换 ${results.length} 张`;
    setStatus(`${detail}，点「保存文件」选择位置`, 'ok');
  },

  'docx-md': async () => {
    setStatus('请选择 Word 文档…');
    const [file] = await pickFiles({ accept: ['.docx'] });
    setStatus('正在解析文档…');
    const markdown = await docxToMarkdown(file);
    const name = `${file.name.replace(/\.docx$/i, '')}.md`;
    showResult(name, new TextEncoder().encode(markdown), { text: markdown });
    setStatus('已转换为 Markdown，可保存文件或复制文本', 'ok');
  },

  'docx-html': async () => {
    setStatus('请选择 Word 文档…');
    const [file] = await pickFiles({ accept: ['.docx'] });
    setStatus('正在解析文档…');
    const { html } = await docxToHtml(file);
    const name = `${file.name.replace(/\.docx$/i, '')}.html`;
    showResult(name, new TextEncoder().encode(html), { text: html });
    setStatus('已转换为 HTML，可保存文件或复制文本', 'ok');
  },

  'md-docx': async () => {
    setStatus('请选择 Markdown 文件…');
    const [file] = await pickFiles({ accept: ['.md', '.markdown'] });
    setStatus('正在生成 Word 文档…');
    const bytes = await markdownToDocx(file);
    showResult(`${file.name.replace(/\.[^.]+$/, '')}.docx`, bytes);
    setStatus('已生成 .docx，点「保存文件」选择位置', 'ok');
  },

  'md-html': async () => {
    setStatus('请选择 Markdown 或文本文件…');
    const [file] = await pickFiles({ accept: ['.md', '.markdown', '.txt'] });
    setStatus('正在排版…');
    const isText = /\.txt$/i.test(file.name);
    const html = isText ? await textToHtml(file) : await markdownToHtml(file);
    const name = `${file.name.replace(/\.[^.]+$/, '')}.html`;
    showResult(name, new TextEncoder().encode(html), { text: html });
    setStatus('已转换为 HTML，可保存文件或复制文本', 'ok');
  },

  'pdf-md': async () => {
    setStatus('请选择 PDF…');
    const [file] = await pickFiles({ accept: ['.pdf'] });
    setStatus('正在提取文字层，页数多时需要一点时间…');
    const result = await pdfToMarkdown(file);
    showResult(`${file.name.replace(/\.pdf$/i, '')}.md`, new TextEncoder().encode(result.markdown), {
      text: result.markdown,
    });
    setStatus(`已提取 ${result.pages} 页文字，可保存或复制`, 'ok');
  },

  'pdf-img': async () => {
    setStatus('请选择 PDF…');
    const [file] = await pickFiles({ accept: ['.pdf'] });
    const scale = mobile ? 1.5 : 2;
    setStatus('正在渲染页面…');
    const { entries, pages } = await pdfToImages(file, {
      scale,
      onProgress: (done, total) => {
        if (done === 0) return;
        setStatus(`正在渲染第 ${done} / ${total} 页…`);
      },
    });
    const zip = zipStore(entries);
    showResult(`${file.name.replace(/\.pdf$/i, '')}-图片.zip`, zip, {
      images: entries.map((entry) => ({ name: entry.name, bytes: entry.bytes })),
    });
    const extra = pages > 40 && mobile ? '（页数较多，手机上建议分批处理）' : '';
    setStatus(`已导出 ${pages} 页 PNG${extra}`, pages > 40 ? 'error' : 'ok');
  },

  'pdf-merge': async () => {
    setStatus('请选择要合并的 PDF（按选择顺序拼接）…');
    const files = await pickFiles({ accept: ['.pdf'], multiple: true });
    if (files.length < 2) throw new Error('至少选择两个 PDF 才能合并');
    setStatus(`正在合并 ${files.length} 个文件…`);
    const { bytes, pages } = await mergePdfs(files);
    showResult('合并结果.pdf', bytes);
    setStatus(`已合并为 ${pages} 页，点「保存文件」选择位置`, 'ok');
  },

  'pdf-split': async () => {
    const input = document.querySelector('input[data-for="pdf-split"]');
    const rangeText = (input?.value || '').trim();
    if (!rangeText) {
      reportError('请先填写页码，例如 1-3,5');
      input?.focus();
      return;
    }
    setStatus('请选择 PDF…');
    const [file] = await pickFiles({ accept: ['.pdf'] });
    setStatus('正在拆分…');
    const { entries, total, ranges } = await splitPdf(file, rangeText);
    const zip = zipStore(entries);
    showResult(`${file.name.replace(/\.pdf$/i, '')}-拆分.zip`, zip);
    setStatus(`已按 ${ranges.length} 段拆出（原文件共 ${total} 页），点「保存文件」选择位置`, 'ok');
  },

  'sheet-csv': async () => {
    setStatus('请选择表格文件…');
    const [file] = await pickFiles({ accept: ['.xlsx', '.xls', '.csv'] });
    setStatus('正在读取工作表…');
    const { baseName, sheets, single } = await spreadsheetToCsv(file);
    if (single) {
      showResult(`${baseName}.csv`, new TextEncoder().encode(sheets[0].csv), {
        text: sheets[0].csv,
      });
      setStatus('已转换为 CSV，可保存或复制', 'ok');
    } else {
      const zip = zipStore(
        sheets.map((sheet, index) => ({
          name: `${baseName}-${String(index + 1).padStart(2, '0')}-${sheet.name.replace(/[\\/:*?"<>|]/g, '_')}.csv`,
          bytes: new TextEncoder().encode(sheet.csv),
        })),
      );
      showResult(`${baseName}-CSV.zip`, zip);
      setStatus(`已导出 ${sheets.length} 个工作表，点「保存文件」选择位置`, 'ok');
    }
  },
};

document.addEventListener('click', async (event) => {
  const albumButton = event.target.closest('button[data-album]');
  const runButton = event.target.closest('button[data-run]');

  if ((albumButton || runButton) && !busy) {
    const tool = (albumButton || runButton).dataset.album || (albumButton || runButton).dataset.run;
    pendingSource = albumButton ? 'album' : 'files';
    clearResult();
    setBusy(true);
    try {
      await tools[tool]();
    } catch (error) {
      console.error(error);
      reportError(describeError(error));
    } finally {
      pendingSource = 'files';
      setBusy(false);
    }
    return;
  }

  if (event.target.closest('[data-testid="save-button"]')) {
    await savePicked();
    return;
  }

  if (event.target.closest('[data-testid="copy-text-button"]')) {
    await copyPickedText();
    return;
  }

  if (event.target.closest('[data-testid="copy-link"]')) {
    try {
      await hbSDK.device.setClipboard({ text: REPO_URL });
      setStatus('已复制下载地址，在电脑浏览器里粘贴即可', 'ok');
      hbSDK.ui.showToast({ message: '已复制', status: 'success' }).catch(() => {});
    } catch (error) {
      console.error(error);
      setStatus('复制失败，请手动记下地址：' + REPO_URL, 'error');
    }
  }
});

// 标签切换
const tabs = [...document.querySelectorAll('.tab')];
const panels = [...document.querySelectorAll('.panel')];

for (const tab of tabs) {
  tab.addEventListener('click', () => {
    for (const item of tabs) {
      const active = item === tab;
      item.classList.toggle('is-active', active);
      item.setAttribute('aria-selected', String(active));
    }
    for (const panel of panels) {
      const active = panel.dataset.panel === tab.dataset.tab;
      panel.classList.toggle('is-active', active);
      panel.hidden = !active;
    }
  });
}

const brandIcon = document.querySelector('[data-testid="brand-icon"]');
if (brandIcon) brandIcon.src = iconUrl;

const versionEl = document.querySelector('[data-testid="app-version"]');
if (versionEl) versionEl.textContent = __APP_VERSION__;

// PC 端没有 media.pick，隐藏相册入口
for (const button of document.querySelectorAll('button[data-album]')) {
  button.hidden = !albumSupported;
}

if (mobile && mobileBanner) {
  mobileBanner.textContent =
    '手机端可用全部转换；保存若提示不支持，长按预览图可存到相册，文本类可点「复制文本」。';
  mobileBanner.hidden = false;
}
document.body.dataset.platform = platform;

function syncNavigationBar() {
  // 小程序界面固定是深色，导航栏始终用浅色文字，不跟随系统主题
  hbSDK.viewport.setNavigationBarStyle({ foregroundStyle: 'light' }).catch(() => {});
}

syncNavigationBar();
setStatus('');
