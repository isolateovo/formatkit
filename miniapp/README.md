# FormatKit 工坊版（小黑盒小程序）

FormatKit 桌面工具的伴生小程序：把**能在客户端本地跑完**的格式转换都做齐，
重活（PDF→Word、Office→PDF）交给桌面版，并在「电脑版」页给出下载入口。

- 小程序 ID：`01a24f5d-4df3-7321-97c5-c6bb8e2bfa0d`
- 线上版本：**0.1.4**（released）
- SDK：`@heybox/hb-sdk` 0.10.1
- 打包体积：约 3.5 MiB（12 个待上传文件，重库按需动态加载）

## 能做什么（11 个工具，全部本地完成）

| 分类 | 能力 |
|---|---|
| 图片 | 图片 → PDF（原尺寸 / A4）、PNG/JPG/WebP 互转、按最长边压缩、批量打包；
  手机端可从文件或**系统相册**选图 |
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

## 保存与跨端策略

不同客户端对文件能力支持差异很大，保存按三层降级，并把真实落点告诉用户：

1. `files.saveFile()` —— 系统保存对话框（理想路径）
2. `files.pickDirectory({mode:'readwrite'})` 再写入 —— 部分客户端只实现了目录授权
3. `files.sandbox` 私有目录 —— 一定能写，但用户看不到，作为最后兜底并明确提示

另有两条手机端补充路径：

- **长按保存**：PDF → 图片、图片互转（PNG/JPG/WebP 均支持预览）的结果会内联预览，
  移动端可直接长按存相册
- **复制文本**：Markdown / HTML / CSV 结果提供「复制文本」按钮（上限 10000 字符）

所有宿主调用都带超时（用户操作 180s、纯写入 60s）；即使客户端既不 resolve 也不 reject，
界面也会在 200 秒后自动解除忙碌状态，不会把 11 个按钮永久锁死。

移动端会自动降低 PDF 渲染倍率（2× → 1.5×），页数超过 40 时给出分批提示。

## 权限

三项，都不需要平台审批：

- `filesystem`：用户主动选文件、保存转换结果
- `clipboard`：复制电脑版下载地址
- `media`：在手机端从系统相册选图（`media.pick`）。

相册入口只在 android / ios / ohos 显示，PC 端没有 `media.pick`，会自动隐藏该按钮。
客户端要求见官方文档：android / ios ≥ 1.3.398，ohos ≥ 1.3.396。

**没有**声明 `network`：不做任何网络请求，转换全在本机完成。

## 本地开发

```bash
npm install
npm run dev        # 需先 npx hb-sdk login 并 remote create/bind
npm run build
npx hb-sdk remote deploy --release-note "版本说明"
node selftest.mjs       # 转换逻辑自测
node selftest-save.mjs  # 保存降级链自测
```

## 已知限制

- 调试台的 Browser Fake 宿主不提供通用文件能力，`pickFiles` / `saveFile` 会返回
  `METHOD_FORBIDDEN`；文件选择与保存必须在**真实客户端**验收。
- 手机端保存是否成功取决于客户端是否实现 `saveFile` / `pickDirectory`；
  都不支持时会降到小程序私有目录，并提示改用长按保存或复制文本。
- PDF → Markdown 只对**有文字层**的 PDF 有效；扫描件会明确报错提示，不会输出空文件。
- PDF → 图片在手机端按 1.5 倍渲染，页数很多时内存占用仍然较高。
- 图片经 canvas 重新编码：PNG 保持无损，JPG/WebP 有质量损失。
- Word → Markdown 时图片以「（图片未导出）」占位。
- 调试时可加 `?platform=android` 模拟手机布局（仅影响提示与渲染倍率）。

## 提审资料

见 `SUBMISSION.md`。

- 图标：`assets/icon-200.png`（200×200）
- 封面：`assets/cover-510x272.png`（510×272）