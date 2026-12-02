# FormatKit 项目约定

面向 Windows 的本地格式转换工具。界面在 `web/`，HTTP 服务在 `server.py`，
任务与保真逻辑在 `core.py`，引擎探测在 `engines.py`，不依赖外部程序的转换在
`lightconvert.py`，增强引擎包的下载/导入在 `packs.py`。

## 产品边界

- 支持：Office/ODF→PDF、PDF→Word/Excel/Markdown/TXT、图片→PDF、
  Markdown/TXT/HTML↔DOCX/HTML、Markdown/TXT/HTML→PDF。
- 扫描 PDF 转 Word 与 OCR 明确不支持，必须在预检阶段拦住。
- 不生成虚假的“无损”“100% 还原”文案。PDF→Word 只能尽力重建版面。
- 保真度分为版面、内容、可编辑性三个维度，禁止把路线上限描述成每份文件的保证。
- 文档（README、使用说明、界面文案）必须与真实行为一致：没实现的功能写进路线图，
  不写进能力列表。

## 三层引擎

1. 内置引擎（随包）：PyMuPDF、Pillow、pdf2docx、pymupdf4llm、openpyxl、
   python-docx、mammoth、markdownify、markdown。
2. 本机程序：Office/WPS 的 COM 导出，缺失时 DOCX 走内置排版兜底。
3. 增强引擎包：LibreOffice（Office/ODF→PDF）、Pandoc（语义互转），
   放在 `engines/`，可在界面里一键下载或导入 zip。

## 运行与安全

- 服务只绑定 `127.0.0.1`，API 必须校验每次启动生成的随机令牌。
- 不向互联网上传文件（唯一联网动作是下载引擎包，且只下压缩包本身）。
- 不写死绝对路径，不覆盖用户源文件；输出重名自动加序号。
- 引擎包安装必须校验 zip 路径，拒绝 `..`、绝对路径和盘符。
- 上传文件仅保存在临时目录，应用退出后清理。

## 改动纪律

- 每次只修改任务指定的部分，不重写无关文件。
- 转换在后台线程执行，HTTP 处理线程不得被长任务阻塞。
- 改完必须运行 `py -3.12 -m unittest discover -s tests -v`。
- 新增转换方向要同步补 `tests/` 和 `tools/qa_matrix.py` 的用例。
- 未实际运行过的转换方向不能声称已测试。

## 构建与发布

- `.\build.ps1 -Mode lite|full -Repo "user/repo" -Version x.y.z`，产物在 `release/`。
- 精简包不内置 LibreOffice/Pandoc；完整包内置。
- 打包脚本会剔除用不到的模型/开发文件/视频编解码器，改动后要重新核对体积。
- PowerShell 脚本必须保存为 UTF-8 with BOM，否则 Windows PowerShell 5.1 会乱码报错。