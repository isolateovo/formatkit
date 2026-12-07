/**
 * PDF 相关能力。
 * - 提取文字 / Markdown：pdfjs 逐页取文本
 * - 转图片：pdfjs 渲染到 canvas，打包成 zip
 * - 合并 / 拆分：pdf-lib 复制页面
 *
 * 注意：文字提取只对“有文字层”的 PDF 有效，扫描件得到的是空文本，
 * 这一点会和桌面版预检一样给出提示，而不是假装成功。
 */

let pdfjsPromise = null;
let workerPromise = null;

/**
 * pdf.js 默认会去 fetch 独立的 .mjs worker 文件，宿主资源服务器取不到，
 * 于是必然失败。这里改为打包好的 .js chunk，并挂到 globalThis.pdfjsWorker，
 * 让 pdf.js 直接在主线程解析，不再发起 worker 请求。
 */
async function ensurePdfWorker() {
  if (globalThis.pdfjsWorker) return;
  if (!workerPromise) {
    workerPromise = import('./pdf-worker.js').then((module) => {
      globalThis.pdfjsWorker = module.default || module;
    });
  }
  await workerPromise;
}

async function loadPdfjs() {
  if (!pdfjsPromise) {
    pdfjsPromise = (async () => {
      const [pdfjs] = await Promise.all([import('pdfjs-dist/build/pdf.mjs'), ensurePdfWorker()]).catch(
        (error) => {
          const failure = new Error(`PDF 引擎加载失败：${error?.message || error}`);
          failure.code = 'PDF_ENGINE_UNAVAILABLE';
          throw failure;
        },
      );
      return pdfjs;
    })();
  }
  return pdfjsPromise;
}

async function openDocument(bytes) {
  const pdfjs = await loadPdfjs();
  // pdfjs 会接管这段 buffer，这里给一份独立拷贝，避免后续写入被污染
  const loadingTask = pdfjs.getDocument({ data: bytes.slice() });
  const doc = await loadingTask.promise;
  const dispose = async () => {
    try {
      await loadingTask.destroy();
    } catch {
      // 已销毁或宿主不支持时忽略
    }
  };
  return { doc, dispose };
}

export async function pdfToMarkdown(file) {
  const bytes = await file.readBytes();
  const { doc, dispose } = await openDocument(bytes);
  const totalPages = doc.numPages;
  const parts = [];
  let emptyPages = 0;

  for (let index = 1; index <= totalPages; index += 1) {
    const page = await doc.getPage(index);
    const content = await page.getTextContent();
    let text = '';
    for (const item of content.items) {
      if (typeof item.str !== 'string') continue;
      text += item.str;
      if (item.hasEOL) text += '\n';
    }
    text = text.trim();
    if (!text) {
      emptyPages += 1;
      continue;
    }
    parts.push(`## 第 ${index} 页\n\n${text}`);
  }

  await dispose();

  if (parts.length === 0) {
    const error = new Error('这份 PDF 没有文字层，可能是扫描件');
    error.code = 'NO_TEXT_LAYER';
    throw error;
  }

  const warning =
    emptyPages > 0 ? `\n\n> 提示：共 ${emptyPages} 页没有文字层（可能是扫描页），已跳过。` : '';
  return {
    markdown: `# ${file.name.replace(/\.pdf$/i, '')}\n\n${parts.join('\n\n')}${warning}\n`,
    pages: totalPages,
    emptyPages,
  };
}

export async function pdfToImages(file, options = {}) {
  const scale = options.scale || 2;
  const bytes = await file.readBytes();
  const { doc, dispose } = await openDocument(bytes);
  const totalPages = doc.numPages;
  const baseName = file.name.replace(/\.pdf$/i, '');
  const entries = [];

  for (let index = 1; index <= totalPages; index += 1) {
    const page = await doc.getPage(index);
    const viewport = page.getViewport({ scale });
    const canvas = document.createElement('canvas');
    canvas.width = Math.ceil(viewport.width);
    canvas.height = Math.ceil(viewport.height);
    const context = canvas.getContext('2d');
    context.fillStyle = '#ffffff';
    context.fillRect(0, 0, canvas.width, canvas.height);
    await page.render({ canvas, canvasContext: context, viewport }).promise;
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
    entries.push({
      name: `${baseName}-${String(index).padStart(2, '0')}.png`,
      bytes: new Uint8Array(await blob.arrayBuffer()),
    });
    page.cleanup();
  }

  await dispose();
  return { entries, pages: totalPages };
}

export async function mergePdfs(files) {
  const { PDFDocument } = await import('pdf-lib');
  const merged = await PDFDocument.create();

  for (const file of files) {
    const source = await PDFDocument.load(await file.readBytes());
    const pages = await merged.copyPages(source, source.getPageIndices());
    for (const page of pages) merged.addPage(page);
  }

  return {
    bytes: await merged.save(),
    pages: merged.getPageCount(),
  };
}

/** 解析 "1-3,5,7-9" 这类页码范围 */
export function parsePageRanges(text, totalPages) {
  const ranges = [];
  for (const chunk of text.split(/[,，\s]+/)) {
    if (!chunk) continue;
    const match = chunk.match(/^(\d+)(?:\s*[-~]\s*(\d+))?$/);
    if (!match) throw new Error(`页码格式看不懂：${chunk}`);
    const start = Number(match[1]);
    const end = match[2] ? Number(match[2]) : start;
    if (start < 1 || end < start) throw new Error(`页码范围不合法：${chunk}`);
    if (end > totalPages) throw new Error(`页码超出范围：${chunk}（共 ${totalPages} 页）`);
    ranges.push([start, end]);
  }
  if (ranges.length === 0) throw new Error('请填写要拆出的页码，例如 1-3,5');
  return ranges;
}

export async function splitPdf(file, rangeText) {
  const { PDFDocument } = await import('pdf-lib');
  const source = await PDFDocument.load(await file.readBytes());
  const total = source.getPageCount();
  const ranges = parsePageRanges(rangeText, total);
  const baseName = file.name.replace(/\.pdf$/i, '');
  const entries = [];

  for (const [start, end] of ranges) {
    const target = await PDFDocument.create();
    const indices = [];
    for (let page = start; page <= end; page += 1) indices.push(page - 1);
    const pages = await target.copyPages(source, indices);
    for (const page of pages) target.addPage(page);
    const label = start === end ? `${start}` : `${start}-${end}`;
    entries.push({
      name: `${baseName}-${label}.pdf`,
      bytes: await target.save(),
    });
  }

  return { entries, total, ranges };
}