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

const REPO_URL = 'github.com/isolateovo/formatkit/releases/latest';

const statusEl = document.querySelector('[data-testid="status"]');
const resultEl = document.querySelector('[data-testid="result"]');
const resultName = document.querySelector('[data-testid="result-name"]');
const resultMeta = document.querySelector('[data-testid="result-meta"]');
const saveButton = document.querySelector('[data-testid="save-button"]');

let pending = null;
let busy = false;

function setStatus(text, tone = '') {
  statusEl.textContent = text;
  statusEl.dataset.tone = tone;
}

function setBusy(value) {
  busy = value;
  for (const button of document.querySelectorAll('button.run')) {
    button.disabled = value;
    button.setAttribute('aria-busy', String(value));
  }
}

function showResult(name, bytes) {
  pending = { name, bytes };
  resultName.textContent = name;
  const size =
    bytes.length >= 1024 * 1024
      ? `${(bytes.length / 1024 / 1024).toFixed(1)} MB`
      : `${Math.max(1, Math.round(bytes.length / 1024))} KB`;
  resultMeta.textContent = `${size} · 已生成，尚未保存`;
  resultEl.hidden = false;
}

function clearResult() {
  pending = null;
  resultEl.hidden = true;
}

function describeError(error) {
  const code = error?.code || error?.name || '';
  if (code === 'FILE_PICKER_CANCELLED') return '已取消选择';
  if (code === 'METHOD_FORBIDDEN' || code === 'METHOD_NOT_FOUND') {
    return '当前客户端不支持文件操作，请在最新的电脑客户端里使用';
  }
  if (code === 'FILE_ALREADY_EXISTS') return '同名文件已存在，请换个名字保存';
  return error?.message ? `出错了：${error.message}` : '出错了，请重试';
}

async function pickFiles(options) {
  const files = await hbSDK.files.pickFiles(options);
  if (!files || files.length === 0) throw Object.assign(new Error('没有选中文件'), { code: 'FILE_PICKER_CANCELLED' });
  return files;
}

async function savePicked() {
  if (!pending || busy) return;
  saveButton.disabled = true;
  try {
    const target = await hbSDK.files.saveFile({ suggestedName: pending.name });
    await target.writeBytes(pending.bytes);
    resultMeta.textContent = '已保存';
    setStatus('保存完成', 'ok');
    await hbSDK.ui.showToast({ message: '已保存', status: 'success' }).catch(() => {});
  } catch (error) {
    console.error(error);
    setStatus(describeError(error), 'error');
  } finally {
    saveButton.disabled = false;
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

  'docx-md': async () => {
    setStatus('请选择 Word 文档…');
    const [file] = await pickFiles({ accept: ['.docx'] });
    setStatus('正在解析文档…');
    const markdown = await docxToMarkdown(file);
    const name = `${file.name.replace(/\.docx$/i, '')}.md`;
    showResult(name, new TextEncoder().encode(markdown));
    setStatus('已转换为 Markdown，点「保存文件」选择位置', 'ok');
  },

  'docx-html': async () => {
    setStatus('请选择 Word 文档…');
    const [file] = await pickFiles({ accept: ['.docx'] });
    setStatus('正在解析文档…');
    const { html } = await docxToHtml(file);
    const name = `${file.name.replace(/\.docx$/i, '')}.html`;
    showResult(name, new TextEncoder().encode(html));
    setStatus('已转换为 HTML，点「保存文件」选择位置', 'ok');
  },

  'md-html': async () => {
    setStatus('请选择 Markdown 或文本文件…');
    const [file] = await pickFiles({ accept: ['.md', '.markdown', '.txt'] });
    setStatus('正在排版…');
    const isText = /\.txt$/i.test(file.name);
    const html = isText ? await textToHtml(file) : await markdownToHtml(file);
    const name = `${file.name.replace(/\.[^.]+$/, '')}.html`;
    showResult(name, new TextEncoder().encode(html));
    setStatus('已转换为 HTML，点「保存文件」选择位置', 'ok');
  },
};

document.addEventListener('click', async (event) => {
  const runButton = event.target.closest('button[data-run]');
  if (runButton && !busy) {
    const tool = runButton.dataset.run;
    clearResult();
    setBusy(true);
    try {
      await tools[tool]();
    } catch (error) {
      console.error(error);
      setStatus(describeError(error), 'error');
    } finally {
      setBusy(false);
    }
    return;
  }

  if (event.target.closest('[data-testid="save-button"]')) {
    await savePicked();
    return;
  }

  if (event.target.closest('[data-testid="copy-link"]')) {
    try {
      await hbSDK.device.setClipboard({ text: REPO_URL });
      setStatus('已复制下载地址，在电脑浏览器里粘贴即可', 'ok');
      await hbSDK.ui.showToast({ message: '已复制', status: 'success' }).catch(() => {});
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

function syncNavigationBar() {
  const dark = window.matchMedia('(prefers-color-scheme: dark)').matches;
  hbSDK.viewport
    .setNavigationBarStyle({ foregroundStyle: dark ? 'light' : 'dark' })
    .catch(() => {});
}

const brandIcon = document.querySelector('[data-testid="brand-icon"]');
if (brandIcon) brandIcon.src = iconUrl;

syncNavigationBar();
setStatus('');