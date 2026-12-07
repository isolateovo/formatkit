# FormatKit 工坊版（小黑盒小程序）

FormatKit 桌面工具的伴生小程序：把**能在客户端本地跑完**的格式转换都做齐，
重活（PDF→Word、Office→PDF）交给桌面版，并在「电脑版」页给出下载入口。

- 小程序 ID：`01a24f5d-4df3-7321-97c5-c6bb8e2bfa0d`
- SDK：`@heybox/hb-sdk` 0.10.1
- 打包体积：约 3.5 MiB（12 个待上传文件，重库按需动态加载）

## 能做什么（11 个工具，全部本地完成）

| 分类 | 能力 |
|---|---|
| 图片 | 图片 → PDF（原尺寸 / A4）、PNG/JPG/WebP 互转、按最长边压缩、批量打包 |
| Word | Word → Markdown、Word → HTML、Markdown → Word(.docx) |
| PDF | PDF → Markdown（按页提取文字层）、PDF → PNG 图片、合并、按页码范围拆分 |
| 表格 | Excel(.xlsx/.xls) → CSV（多工作表打包 zip） |
| 文本 | Markdown / TXT → HTML |

## 边界：为什么不是桌面版的完整移植

桌面版依赖 Python、PyMuPDF/pdf2docx、LibreOffice、Office COM，这些在小程序沙箱里都不存在，
也不能带本地 HTTP 服务。所以下面这些只能留在桌面版：

- PDF → Word（版面重建需要 pdf2docx）
- PDF → Excel（表格结构识别）
- Word / Excel / PPT → PDF（需要 Office COM 或 LibreOffice）

## 目录

```
index.html            页面结构（转换 / 电脑版 / 关于）
src/main.js           UI 逻辑、SDK 调用、错误映射
src/converters.js     图片→PDF（自写 PDF 写入器）、Word→Markdown/HTML、Markdown→HTML
src/pdf-tools.js      PDF→Markdown/图片（pdfjs）、合并/拆分（pdf-lib）
src/more-tools.js     Excel→CSV（SheetJS）、Markdown→Word（docx）、图片互转
src/zip.js            极简 ZIP 写入器（仅存储），用于多文件打包
selftest.mjs          Node 侧自测：zip、页码解析、合并拆分、Excel、Markdown→Word
assets/               icon-200.png、cover-510x272.png
```

## 权限

只声明两项，都不需要平台审批：

- `filesystem`：用户主动选文件、保存转换结果
- `clipboard`：复制电脑版下载地址

**没有**声明 `network`：不做任何网络请求，转换全在本机完成。

## 本地开发

```bash
npm install
npm run dev        # 需先 npx hb-sdk login 并 remote create/bind
npm run build
npx hb-sdk remote deploy --release-note "版本说明"
node selftest.mjs  # 纯 Node 自测，不需要客户端
```

## 已知限制

- 调试台的 Browser Fake 宿主不提供通用文件能力，`pickFiles` / `saveFile` 会返回
  `METHOD_FORBIDDEN`；文件选择与保存必须在**真实 PC 客户端**验收。
- PDF → Markdown 只对**有文字层**的 PDF 有效；扫描件会明确报错提示，不会输出空文件。
- PDF → 图片按 2 倍像素渲染，页数很多时内存占用较高。
- 图片经 canvas 重新编码：PNG 保持无损，JPG/WebP 有质量损失。
- Word → Markdown 时图片以「（图片未导出）」占位。

## 提审资料

见 `SUBMISSION.md`。

- 图标：`assets/icon-200.png`（200×200）
- 封面：`assets/cover-510x272.png`（510×272）