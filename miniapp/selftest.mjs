import { writeFileSync } from 'node:fs';
import zlib from 'node:zlib';
import { zipStore } from './src/zip.js';
import { parsePageRanges, mergePdfs, splitPdf } from './src/pdf-tools.js';
import { spreadsheetToCsv, markdownToDocx } from './src/more-tools.js';
import { PDFDocument } from 'pdf-lib';
import TurndownService from 'turndown';

const turndownForTest = new TurndownService({
  headingStyle: 'atx',
  codeBlockStyle: 'fenced',
  bulletListMarker: '-',
});
turndownForTest.addRule('table', {
  filter: 'table',
  replacement(content) {
    const rows = content
      .split('\n')
      .map((line) => line.trim())
      .filter((line) => line.startsWith('|'));
    if (rows.length === 0) return content;
    const columns = Math.max(...rows.map((row) => row.split('|').filter((c) => c.trim()).length));
    const separator = `| ${Array.from({ length: columns }, () => '---').join(' | ')} |`;
    const [head, ...rest] = rows;
    return `\n\n${[head, separator, ...rest].join('\n')}\n\n`;
  },
});
import * as XLSX from 'xlsx';

const out = 'C:\\Users\\归园\\Desktop\\dsh\\miniapp-selftest\\';
import { mkdirSync } from 'node:fs';
mkdirSync(out, { recursive: true });

function fakeFile(name, bytes) {
  return { name, readBytes: async () => bytes, readText: async () => new TextDecoder().decode(bytes) };
}

let failures = 0;
const check = (label, ok, detail = '') => {
  if (!ok) failures += 1;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${label}${detail ? '  ' + detail : ''}`);
};

/* 1. zip 写入器 */
const zipBytes = zipStore([
  { name: 'a.txt', bytes: new TextEncoder().encode('hello 世界') },
  { name: 'b/c.txt', bytes: new Uint8Array([1, 2, 3, 4, 5]) },
]);
writeFileSync(out + 'test.zip', zipBytes);

/**
 * 极简 zip 读取：按中央目录取每项，支持 store(0) 与 deflate(8)。
 * 用来验证 zipStore 的产物（CRC 用 zlib 独立算）以及 docx 解包内容。
 */
function readZip(bytes) {
  const buf = Buffer.from(bytes);
  const view = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  const eocd = buf.lastIndexOf(Buffer.from([0x50, 0x4b, 0x05, 0x06]));
  const count = view.getUint16(eocd + 10, true);
  const cdOffset = view.getUint32(eocd + 16, true);

  const entries = [];
  let cursor = cdOffset;
  for (let i = 0; i < count; i += 1) {
    const method = view.getUint16(cursor + 10, true);
    const crc = view.getUint32(cursor + 16, true);
    const compressedSize = view.getUint32(cursor + 20, true);
    const uncompressedSize = view.getUint32(cursor + 24, true);
    const nameLen = view.getUint16(cursor + 28, true);
    const extraLen = view.getUint16(cursor + 30, true);
    const commentLen = view.getUint16(cursor + 32, true);
    const localOffset = view.getUint32(cursor + 42, true);
    const name = buf.slice(cursor + 46, cursor + 46 + nameLen).toString('utf8');

    const localNameLen = view.getUint16(localOffset + 26, true);
    const localExtraLen = view.getUint16(localOffset + 28, true);
    const dataStart = localOffset + 30 + localNameLen + localExtraLen;
    const raw = buf.slice(dataStart, dataStart + compressedSize);

    let data = raw;
    if (method === 8) {
      data = zlib.inflateRawSync(raw);
    } else if (method !== 0) {
      throw new Error(`不支持的压缩方式: ${method}`);
    }
    if (data.length !== uncompressedSize) {
      throw new Error(`${name} 解压后长度不符: ${data.length} != ${uncompressedSize}`);
    }

    entries.push({ name, crc, data });
    cursor += 46 + nameLen + extraLen + commentLen;
  }
  return entries;
}

{
  const entries = readZip(zipBytes);
  const expected = new Map([
    ['a.txt', Buffer.from('hello 世界', 'utf8')],
    ['b/c.txt', Buffer.from([1, 2, 3, 4, 5])],
  ]);

  check('zip 条目数与名称正确', entries.length === 2 && entries.every((e) => expected.has(e.name)),
    entries.map((e) => e.name).join(','));

  let crcOk = true;
  let dataOk = true;
  for (const entry of entries) {
    const want = expected.get(entry.name);
    if (!entry.data.equals(want)) dataOk = false;
    const actualCrc = zlib.crc32 ? zlib.crc32(entry.data) : null;
    if (actualCrc !== null && actualCrc !== entry.crc) crcOk = false;
  }
  check('zip 内容逐字节一致', dataOk);
  check('zip CRC32 与 zlib 一致', crcOk);
}

/* 2. 页码范围解析 */
const ranges = parsePageRanges('1-3,5,7-9', 10);
check('parsePageRanges 正常用例', JSON.stringify(ranges) === '[[1,3],[5,5],[7,9]]', JSON.stringify(ranges));
let threw = false;
try {
  parsePageRanges('12', 10);
} catch {
  threw = true;
}
check('parsePageRanges 越界报错', threw);
threw = false;
try {
  parsePageRanges('3-1', 10);
} catch {
  threw = true;
}
check('parsePageRanges 倒序报错', threw);

/* 3. PDF 合并 / 拆分 */
async function makePdf(pages) {
  const doc = await PDFDocument.create();
  for (let i = 0; i < pages; i += 1) doc.addPage([595, 842]);
  return new Uint8Array(await doc.save());
}

const pdf1 = await makePdf(3);
const pdf2 = await makePdf(2);
const merged = await mergePdfs([fakeFile('one.pdf', pdf1), fakeFile('two.pdf', pdf2)]);
check('mergePdfs 页数', merged.pages === 5, `${merged.pages} 页`);
writeFileSync(out + 'merged.pdf', merged.bytes);

const split = await splitPdf(fakeFile('doc.pdf', merged.bytes), '1-2,4');
check('splitPdf 段数', split.entries.length === 2, `${split.entries.length} 段`);
const part1 = await PDFDocument.load(split.entries[0].bytes);
const part2 = await PDFDocument.load(split.entries[1].bytes);
check(
  'splitPdf 各段页数',
  part1.getPageCount() === 2 && part2.getPageCount() === 1,
  `${part1.getPageCount()} + ${part2.getPageCount()}`,
);
writeFileSync(out + 'split-part1.pdf', split.entries[0].bytes);

/* 4. Excel → CSV */
const wb = XLSX.utils.book_new();
XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet([['姓名', '分数'], ['张三', 90]]), '成绩');
XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet([['a', 'b'], [1, 2]]), 'Sheet2');
const xlsxBytes = new Uint8Array(XLSX.write(wb, { type: 'array', bookType: 'xlsx' }));
const sheetResult = await spreadsheetToCsv(fakeFile('数据.xlsx', xlsxBytes));
check('spreadsheetToCsv 工作表数', sheetResult.sheets.length === 2, `${sheetResult.sheets.length}`);
check(
  'spreadsheetToCsv 内容',
  sheetResult.sheets[0].csv.includes('张三') && sheetResult.sheets[0].csv.includes('90'),
  sheetResult.sheets[0].csv.split('\n')[1],
);

/* 5. Markdown → Word */
const md = '# 标题\n\n这是**加粗**和*斜体*。\n\n- 第一项\n- 第二项\n\n```\ncode\n```\n';
const docxBytes = await markdownToDocx(fakeFile('note.md', new TextEncoder().encode(md)));
writeFileSync(out + 'note.docx', docxBytes);
{
  const entries = readZip(docxBytes);
  const names = entries.map((e) => e.name);
  const documentEntry = entries.find((e) => e.name === 'word/document.xml');
  const xml = documentEntry ? documentEntry.data.toString('utf8') : '';
  check('docx 是合法 zip 且含 document.xml', Boolean(documentEntry), names.slice(0, 4).join(','));
  check('docx 含标题文字', xml.includes('标题'), xml.length + ' 字节');
  check('docx 含列表文字', xml.includes('第一项') && xml.includes('第二项'));
  check('docx 含加粗标记', xml.includes('<w:b/>') || xml.includes('<w:b '));
}

/* 6. 页码重叠必须被拦下 */
{
  let overlapBlocked = false;
  try {
    parsePageRanges('1-3,2-5', 10);
  } catch (error) {
    overlapBlocked = /重叠/.test(error.message);
  }
  check('parsePageRanges 拒绝重叠区间', overlapBlocked);
}

console.log(failures === 0 ? '\n全部通过' : `\n失败 ${failures} 项`);
process.exit(failures === 0 ? 0 : 1);