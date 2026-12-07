# FormatKit 工坊版（小黑盒小程序）

FormatKit 桌面工具的轻量伴生小程序：能在客户端内直接完成几类**纯前端、离线**的转换，
同时作为电脑完整版的下载入口。

- 小程序 ID：`01a24f5d-4df3-7321-97c5-c6bb8e2bfa0d`
- SDK：`@heybox/hb-sdk` 0.10.1
- 打包体积：约 831 KiB（6 个待上传文件）

## 为什么不是桌面版的完整移植

桌面版依赖 Python、PyMuPDF/pdf2docx、LibreOffice、Office COM，这些在小程序沙箱里都不存在，
也不能带本地 HTTP 服务。所以工坊版只做浏览器里能可靠完成的部分：

| 能力 | 工坊版 | 桌面版 |
|---|---|---|
| 图片 → PDF | ✅ | ✅ |
| Word → Markdown / HTML | ✅ | ✅ |
| Markdown / TXT → HTML | ✅ | ✅ |
| PDF → Word / Excel | — | ✅ |
| Office → PDF | — | ✅（COM / LibreOffice） |

## 目录

```
index.html            页面结构（三个标签：转换 / 电脑版 / 关于）
src/main.js           UI 逻辑、SDK 调用、错误映射
src/converters.js     转换实现（自写 PDF 写入器 + mammoth + turndown + marked）
src/styles.css        样式
assets/icon-200.png   小程序图标（200×200）
assets/cover-510x272.png  小程序封面（510×272）
```

## 权限

只声明两项，都不需要平台审批：

- `filesystem`：用户主动选文件、保存转换结果
- `clipboard`：复制电脑版下载地址

**没有**声明 `network`：不做任何网络请求，转换全在本机完成。

## 本地开发

```bash
npm install
npm run dev        # 需要已登录：npx hb-sdk login，并已 remote create/bind
npm run build
npm run deploy     # 提交审核版本
```

## 已知限制

- 调试台的 Browser Fake 宿主不提供通用文件能力，`pickFiles` / `saveFile` 会返回
  `METHOD_FORBIDDEN`；文件选择与保存必须在**真实 PC 客户端**里验收。
- 图片会先经 canvas 重新编码为 JPEG（质量 0.92），不保留原始 PNG 无损数据。
- Word 转 Markdown 时图片以「（图片未导出）」占位。

## 提审资料

- 版本名称：`0.1.0`
- 版本说明：见 `SUBMISSION.md`
- 图标：`assets/icon-200.png`（200×200）
- 封面：`assets/cover-510x272.png`（510×272）