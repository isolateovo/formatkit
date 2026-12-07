/**
 * 其余本地转换：Excel → CSV、Markdown → Word、图片互转与压缩。
 * 全部在浏览器内完成，不联网。
 */

import { decodeImageSource } from './converters.js';

/* ---------------- Excel → CSV ---------------- */

export async function spreadsheetToCsv(file) {
  const XLSX = await import('xlsx');
  const bytes = await file.readBytes();
  const workbook = XLSX.read(bytes, { type: 'array' });
  const baseName = file.name.replace(/\.[^.]+$/, '');

  const sheets = workbook.SheetNames.map((name) => ({
    name,
    csv: XLSX.utils.sheet_to_csv(workbook.Sheets[name]),
  }));

  if (sheets.length === 0) throw new Error('这个表格里没有工作表');

  return {
    baseName,
    sheets,
    single: sheets.length === 1,
  };
}

/* ---------------- Markdown → Word ---------------- */

function inlineRuns(token) {
  const runs = [];
  const walk = (nodes, style = {}) => {
    for (const node of nodes || []) {
      if (node.type === 'strong') walk(node.tokens, { ...style, bold: true });
      else if (node.type === 'em') walk(node.tokens, { ...style, italics: true });
      else if (node.type === 'del') walk(node.tokens, { ...style, strike: true });
      else if (node.type === 'codespan') runs.push({ text: node.text, style: { ...style, font: 'Consolas' } });
      else if (node.type === 'link') walk(node.tokens, { ...style });
      else if (node.type === 'text' || node.type === 'escape') runs.push({ text: node.text, style });
      else if (node.type === 'br') runs.push({ text: '', style, break: true });
      else if (node.text) runs.push({ text: node.text, style });
    }
  };
  walk(token.tokens);
  return runs;
}

export async function markdownToDocx(file) {
  const { marked } = await import('marked');
  const { Document, Packer, Paragraph, TextRun, HeadingLevel, AlignmentType } = await import('docx');

  const source = await file.readText();
  const tokens = marked.lexer(source);
  const children = [];

  const pushRuns = (runs, extra = {}) => {
    children.push(
      new Paragraph({
        ...extra,
        children: runs.map(
          (run) =>
            new TextRun({
              text: run.text,
              bold: run.style.bold,
              italics: run.style.italics,
              strike: run.style.strike,
              font: run.style.font,
              break: run.break ? 1 : undefined,
            }),
        ),
      }),
    );
  };

  const headingLevel = (depth) =>
    [HeadingLevel.HEADING_1, HeadingLevel.HEADING_2, HeadingLevel.HEADING_3, HeadingLevel.HEADING_4][
      Math.min(depth, 4) - 1
    ] || HeadingLevel.HEADING_4;

  for (const token of tokens) {
    if (token.type === 'heading') {
      pushRuns(inlineRuns(token), { heading: headingLevel(token.depth), spacing: { before: 240, after: 120 } });
    } else if (token.type === 'paragraph') {
      pushRuns(inlineRuns(token), { spacing: { after: 120 } });
    } else if (token.type === 'list') {
      for (const item of token.items) {
        pushRuns(inlineRuns(item), {
          bullet: token.ordered ? undefined : { level: 0 },
          numbering: token.ordered ? { reference: 'num', level: 0 } : undefined,
          spacing: { after: 60 },
        });
      }
    } else if (token.type === 'code') {
      for (const line of token.text.split('\n')) {
        children.push(
          new Paragraph({
            children: [new TextRun({ text: line, font: 'Consolas', size: 20 })],
            spacing: { after: 0 },
          }),
        );
      }
      children.push(new Paragraph({ text: '', spacing: { after: 80 } }));
    } else if (token.type === 'blockquote') {
      const runs = token.tokens?.flatMap((inner) => inlineRuns(inner)) || [{ text: token.text, style: {} }];
      pushRuns(runs, { indent: { left: 480 }, spacing: { after: 120 } });
    } else if (token.type === 'hr') {
      children.push(new Paragraph({ text: '———', alignment: AlignmentType.CENTER }));
    } else if (token.type === 'table') {
      const rows = [token.header, ...token.rows];
      for (const row of rows) {
        children.push(
          new Paragraph({
            children: row.flatMap((cell, index) => {
              const text = new TextRun({ text: cell.text, bold: row === token.header });
              return index === 0 ? [text] : [new TextRun({ text: ' | ' }), text];
            }),
            spacing: { after: 40 },
          }),
        );
      }
      children.push(new Paragraph({ text: '', spacing: { after: 80 } }));
    }
  }

  if (children.length === 0) children.push(new Paragraph({ text: '' }));

  const document = new Document({
    numbering: {
      config: [
        {
          reference: 'num',
          levels: [
            {
              level: 0,
              format: 'decimal',
              text: '%1.',
              alignment: AlignmentType.START,
            },
          ],
        },
      ],
    },
    sections: [{ children }],
  });

  const blob = await Packer.toBlob(document);
  return new Uint8Array(await blob.arrayBuffer());
}

/* ---------------- 图片互转 / 压缩 ---------------- */

const MIME = {
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  png: 'image/png',
  webp: 'image/webp',
};

export async function convertImages(files, options = {}) {
  const format = MIME[options.format] ? options.format : 'jpg';
  const mime = MIME[format];
  const quality = typeof options.quality === 'number' ? options.quality : 0.9;
  const maxSide = Number(options.maxSide) || 0;
  const results = [];

  for (const file of files) {
    const bytes = await file.readBytes();
    const decoded = await decodeImageSource(bytes, file.name);

    let width = decoded.width;
    let height = decoded.height;
    if (maxSide > 0) {
      const ratio = Math.min(1, maxSide / Math.max(width, height));
      width = Math.max(1, Math.round(width * ratio));
      height = Math.max(1, Math.round(height * ratio));
    }

    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext('2d');
    if (mime === 'image/jpeg') {
      context.fillStyle = '#ffffff';
      context.fillRect(0, 0, width, height);
    }
    context.imageSmoothingQuality = 'high';
    context.drawImage(decoded.source, 0, 0, width, height);
    decoded.release();

    const blob = await new Promise((resolve) =>
      canvas.toBlob(resolve, mime, mime === 'image/png' ? undefined : quality),
    );
    if (!blob) throw new Error(`无法输出 ${file.name}`);

    const outBytes = new Uint8Array(await blob.arrayBuffer());
    results.push({
      name: `${file.name.replace(/\.[^.]+$/, '')}.${format === 'jpeg' ? 'jpg' : format}`,
      bytes: outBytes,
      originalBytes: bytes.length,
      width,
      height,
    });
  }

  return results;
}