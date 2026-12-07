import { writeFileSync } from 'node:fs';
import { zipStore } from './src/zip.js';
import { parsePageRanges, mergePdfs, splitPdf } from './src/pdf-tools.js';
import { spreadsheetToCsv, markdownToDocx } from './src/more-tools.js';
import { PDFDocument } from 'pdf-lib';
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
check('zipStore 生成文件', zipBytes.length > 100, `${zipBytes.length} 字节`);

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
check('markdownToDocx 生成', docxBytes.length > 1000, `${docxBytes.length} 字节`);
writeFileSync(out + 'note.docx', docxBytes);

console.log(failures === 0 ? '\n全部通过' : `\n失败 ${failures} 项`);
process.exit(failures === 0 ? 0 : 1);