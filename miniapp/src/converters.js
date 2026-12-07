import TurndownService from 'turndown';
import mammoth from 'mammoth/mammoth.browser.js';
import { marked } from 'marked';

/* ------------------------------------------------------------------ *
 * 图片 → PDF
 * 自写最小 PDF 写入器：JPEG 直接以 DCTDecode 嵌入，PNG/WebP 先经
 * canvas 转成 JPEG。不依赖任何 PDF 库，产物可在所有阅读器打开。
 * ------------------------------------------------------------------ */

const A4 = { width: 595.28, height: 841.89 };
const MARGIN = 24;

function utf8(text) {
  return new TextEncoder().encode(text);
}

function concatBytes(chunks) {
  const total = chunks.reduce((sum, chunk) => sum + chunk.length, 0);
  const out = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    out.set(chunk, offset);
    offset += chunk.length;
  }
  return out;
}

// 大多数 webview 的 canvas 单边上限在 16384 附近，超过会直接抛错
const MAX_CANVAS_SIDE = 12000;

const MIME_BY_EXT = {
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  png: 'image/png',
  webp: 'image/webp',
  bmp: 'image/bmp',
  gif: 'image/gif',
  heic: 'image/heic',
  heif: 'image/heif',
  avif: 'image/avif',
};

export function imageMimeFromName(name) {
  const ext = String(name || '').toLowerCase().split('.').pop();
  return MIME_BY_EXT[ext] || '';
}

/**
 * 把文件字节解成可绘制对象。
 *
 * 手机客户端上 createImageBitmap 经常解不了（例如拿到的是 BMP/GIF，或 Blob 的
 * MIME 不被接受），所以这里保留 <img> 解码兜底 —— 浏览器显示图片的能力比
 * createImageBitmap 宽容得多。
 *
 * @returns {{width: number, height: number, source: any, release: () => void}}
 */
export async function decodeImageSource(bytes, fileName) {
  const mime = imageMimeFromName(fileName);
  let bitmapError = null;

  try {
    const bitmap = await createImageBitmap(new Blob([bytes], { type: mime }));
    return {
      width: bitmap.width,
      height: bitmap.height,
      source: bitmap,
      release: () => bitmap.close?.(),
    };
  } catch (error) {
    bitmapError = error;
  }

  const url = URL.createObjectURL(new Blob([bytes], { type: mime }));
  try {
    const element = await new Promise((resolve, reject) => {
      const image = new Image();
      image.onload = () => resolve(image);
      image.onerror = () =>
        reject(
          Object.assign(
            new Error(
              `无法解析这个图片（${fileName || '未知格式'}），请换成 JPG / PNG 再试`,
            ),
            { code: 'IMAGE_DECODE_FAILED', cause: bitmapError },
          ),
        );
      image.src = url;
    });

    return {
      width: element.naturalWidth || element.width,
      height: element.naturalHeight || element.height,
      source: element,
      release: () => URL.revokeObjectURL(url),
    };
  } catch (error) {
    URL.revokeObjectURL(url);
    throw error;
  }
}

async function imageToJpeg(decoded) {
  let width = decoded.width;
  let height = decoded.height;
  const longest = Math.max(width, height);
  if (longest > MAX_CANVAS_SIDE) {
    const ratio = MAX_CANVAS_SIDE / longest;
    width = Math.max(1, Math.round(width * ratio));
    height = Math.max(1, Math.round(height * ratio));
  }

  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext('2d');
  context.fillStyle = '#ffffff';
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.imageSmoothingQuality = 'high';
  context.drawImage(decoded.source, 0, 0, width, height);
  const blob = await new Promise((resolve) =>
    canvas.toBlob(resolve, 'image/jpeg', 0.92),
  );
  if (!blob) throw new Error('这个图片无法转换成 JPEG，请换成 JPG / PNG 再试');
  const data = new Uint8Array(await blob.arrayBuffer());
  return { data, width, height };
}

/**
 * @param {{data: Uint8Array, width: number, height: number}[]} images
 * @param {{pageSize: 'a4' | 'original'}} options
 */
export function buildPdf(images, options = {}) {
  const pageSize = options.pageSize === 'original' ? 'original' : 'a4';
  const objects = [];

  const pageIds = images.map((_, index) => 3 + index * 3);

  // 1: Catalog, 2: Pages
  objects.push('<< /Type /Catalog /Pages 2 0 R >>');
  objects.push(
    `<< /Type /Pages /Kids [${pageIds.map((id) => `${id} 0 R`).join(' ')}] /Count ${images.length} >>`,
  );

  images.forEach((image, index) => {
    const pageId = 3 + index * 3;
    const contentId = pageId + 1;
    const imageId = pageId + 2;

    let pageWidth;
    let pageHeight;
    let drawWidth;
    let drawHeight;
    let offsetX;
    let offsetY;

    if (pageSize === 'a4') {
      pageWidth = A4.width;
      pageHeight = A4.height;
      const scale = Math.min(
        (pageWidth - MARGIN * 2) / image.width,
        (pageHeight - MARGIN * 2) / image.height,
      );
      drawWidth = image.width * scale;
      drawHeight = image.height * scale;
      offsetX = (pageWidth - drawWidth) / 2;
      offsetY = (pageHeight - drawHeight) / 2;
    } else {
      pageWidth = image.width * 0.75;
      pageHeight = image.height * 0.75;
      drawWidth = pageWidth;
      drawHeight = pageHeight;
      offsetX = 0;
      offsetY = 0;
    }

    const content = `q\n${drawWidth.toFixed(2)} 0 0 ${drawHeight.toFixed(2)} ${offsetX.toFixed(2)} ${offsetY.toFixed(2)} cm\n/Im0 Do\nQ\n`;
    const contentBytes = utf8(content);

    objects.push(
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${pageWidth.toFixed(2)} ${pageHeight.toFixed(2)}] ` +
        `/Resources << /XObject << /Im0 ${imageId} 0 R >> >> /Contents ${contentId} 0 R >>`,
    );
    objects.push(
      [`<< /Length ${contentBytes.length} >>`, 'stream', content, 'endstream'],
    );
    objects.push({
      dict:
        `<< /Type /XObject /Subtype /Image /Width ${image.width} /Height ${image.height} ` +
        `/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${image.data.length} >>`,
      stream: image.data,
    });
  });

  const chunks = [utf8('%PDF-1.4\n%\u00e2\u00e3\u00cf\u00d3\n')];
  let length = chunks[0].length;
  const offsets = [];

  objects.forEach((body, index) => {
    const id = index + 1;
    const header = utf8(`${id} 0 obj\n`);
    // 偏移要指向 "N 0 obj" 的第一个字节（header 之前），否则严格解析器会报损坏
    offsets.push(length);
    chunks.push(header);
    length += header.length;

    if (typeof body === 'string') {
      const payload = utf8(`${body}\nendobj\n`);
      chunks.push(payload);
      length += payload.length;
    } else if (Array.isArray(body)) {
      // 内容流：<< /Length n >> stream ... endstream
      const [dict, streamKeyword, content, endKeyword] = body;
      const dictBytes = utf8(`${dict}\n${streamKeyword}\n`);
      const contentBytes = utf8(content);
      const endBytes = utf8(`\n${endKeyword}\nendobj\n`);
      chunks.push(dictBytes, contentBytes, endBytes);
      length += dictBytes.length + contentBytes.length + endBytes.length;
    } else {
      const dictBytes = utf8(`${body.dict}\nstream\n`);
      chunks.push(dictBytes, body.stream, utf8('\nendstream\nendobj\n'));
      length += dictBytes.length + body.stream.length + '\nendstream\nendobj\n'.length;
    }
  });

  const xrefStart = length;
  let xref = `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  for (const offset of offsets) {
    xref += `${String(offset).padStart(10, '0')} 00000 n \n`;
  }
  xref += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefStart}\n%%EOF\n`;
  chunks.push(utf8(xref));

  return concatBytes(chunks);
}

export async function pickImageFiles(files) {
  const prepared = [];
  for (const file of files) {
    const bytes = await file.readBytes();
    const decoded = await decodeImageSource(bytes, file.name);
    try {
      prepared.push(await imageToJpeg(decoded));
    } finally {
      decoded.release();
    }
  }
  return prepared;
}

/* ------------------------------------------------------------------ *
 * DOCX → Markdown / HTML
 * ------------------------------------------------------------------ */

const turndown = new TurndownService({
  headingStyle: 'atx',
  codeBlockStyle: 'fenced',
  bulletListMarker: '-',
});

turndown.addRule('tableCellBreak', {
  filter: ['td', 'th'],
  replacement(content) {
    return `${content.replace(/\n+/g, ' ').trim()} | `;
  },
});

// turndown 默认把 table 拍平成普通文本，缺少 GFM 的表头分隔行。
// 这里直接读 DOM 重建表格：第一行当表头，紧跟一行 |---|---|。
turndown.addRule('table', {
  filter: 'table',
  replacement(content, node) {
    if (!node || typeof node.querySelectorAll !== 'function') return content;
    const rows = Array.from(node.querySelectorAll('tr'));
    if (rows.length === 0) return content;

    const readRow = (row) =>
      Array.from(row.children).map((cell) =>
        (cell.textContent || '').replace(/\s+/g, ' ').trim(),
      );

    const matrix = rows.map(readRow);
    const columns = Math.max(...matrix.map((cells) => cells.length), 1);
    const pad = (cells) => {
      const copy = [...cells];
      while (copy.length < columns) copy.push('');
      return `| ${copy.join(' | ')} |`;
    };

    const [head, ...body] = matrix;
    const separator = `| ${Array.from({ length: columns }, () => '---').join(' | ')} |`;
    return `\n\n${[pad(head), separator, ...body.map(pad)].join('\n')}\n\n`;
  },
});

const IMAGE_TOKEN = '\u0000IMG\u0000';

turndown.addRule('skipImages', {
  filter: 'img',
  replacement() {
    return IMAGE_TOKEN;
  },
});

export async function docxToHtml(file) {
  const bytes = await file.readBytes();
  const result = await mammoth.convertToHtml({ arrayBuffer: bytes.buffer });
  const errorCount = result.messages.filter((message) => message.type === 'error').length;
  return { html: result.value, warnings: errorCount };
}

/** 把 HTML 转成 Markdown（表格会补 GFM 表头分隔行） */
export function htmlToMarkdown(html) {
  return turndown.turndown(html);
}

export async function docxToMarkdown(file) {
  const { html } = await docxToHtml(file);
  let markdown = turndown.turndown(html);
  markdown = markdown.replaceAll(IMAGE_TOKEN, '（图片未导出）');
  markdown = markdown.replace(/\n{3,}/g, '\n\n').trim();
  return `${markdown}\n`;
}

/* ------------------------------------------------------------------ *
 * Markdown / TXT → HTML
 * ------------------------------------------------------------------ */

export async function markdownToHtml(file) {
  const source = await file.readText();
  const body = marked.parse(source, { gfm: true, breaks: true });
  return wrapHtml(file.name.replace(/\.[^.]+$/, '') || '文档', body);
}

export async function textToHtml(file) {
  const source = await file.readText();
  const escaped = source
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;');
  const paragraphs = escaped
    .split(/\n{2,}/)
    .map((block) => `<p>${block.replaceAll('\n', '<br>')}</p>`)
    .join('\n');
  return wrapHtml(file.name.replace(/\.[^.]+$/, '') || '文本', paragraphs);
}

function wrapHtml(title, body) {
  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${title.replace(/[<>&]/g, '')}</title>
<style>
  body { margin: 0 auto; max-width: 46rem; padding: 40px 24px 72px; color: #1c2024;
         background: #fff; font: 16px/1.75 -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif; }
  h1, h2, h3 { line-height: 1.3; margin: 1.6em 0 .6em; }
  h1 { font-size: 1.75rem; } h2 { font-size: 1.4rem; } h3 { font-size: 1.15rem; }
  p, li { word-break: break-word; }
  pre { background: #f6f8fa; padding: 14px 16px; border-radius: 8px; overflow: auto; }
  code { background: #f2f4f6; padding: .1em .35em; border-radius: 4px; font-size: .92em; }
  pre code { background: none; padding: 0; }
  blockquote { margin: 1em 0; padding: .2em 1em; border-left: 3px solid #d6dade; color: #545b63; }
  table { border-collapse: collapse; width: 100%; margin: 1.2em 0; }
  th, td { border: 1px solid #d9dee3; padding: 8px 10px; text-align: left; }
  th { background: #f5f7f9; }
  img { max-width: 100%; height: auto; }
  hr { border: none; border-top: 1px solid #e3e7ea; margin: 2em 0; }
</style>
</head>
<body>
${body}
</body>
</html>
`;
}