# 更新日志

## 小黑盒小程序 0.1.x

与桌面版独立发布，通过小黑盒小程序工坊上线（不是 GitHub Release 资产）。

- **0.1.4**（线上）：手机端新增「从相册选」（`media.pick`），图片转 PDF 与图片互转都能直接从相册取图；
  修正窄屏按钮挤压
- **0.1.3**：修复手机端图片解码失败——`createImageBitmap` 不可用时改用 `<img>` 兜底；
  未知扩展名按 MIME 补齐；损坏图片给出可读提示
- **0.1.2**：修复 PDF 引擎 worker 加载失败（改为打包主线程 worker）；
  保存改三层降级（保存对话框 → 目录授权 → 沙箱）并支持长按保存图片、复制文本；
  所有宿主调用加超时，避免客户端静默挂起后按钮永久锁死；
  修正图片 → PDF 的 xref 偏移（严格解析器不再报损坏）；
  PDF → 图片加进度/取消/尺寸上限；表格转 Markdown 补 GFM 表头分隔行
- **0.1.1**：首版上线（已知问题：PDF 工具不可用、图片选择无反馈）
- **0.1.0**：内部版本，已撤回

新增 11 个本地转换工具：图片 ↔ PDF、图片互转压缩、Word ↔ Markdown/HTML、
PDF → Markdown/图片、PDF 合并拆页、Excel → CSV、Markdown/TXT → HTML。

## 0.2.3

- 依赖升级并通过发布门禁（冒烟 + 39 项 QA）：Pillow 13、pdf2docx 0.5.13、openpyxl 3.1.5+、beautifulsoup4 4.15+、pywin32 312+
- CI 升级：`actions/checkout` v7、`actions/setup-python` v7
- 仓库配套：SECURITY / CONTRIBUTING、Dependabot、Bug Issue 模板、README 徽章；`main` 禁止删除与 force push
- Release 说明模板：下载指引、SmartScreen、哈希校验

## 0.2.2

- 启动日志兼容非 UTF-8 控制台（修复 CI 冒烟里 cp1252 导致的启动崩溃）
- 引擎目录写入 `VERSION.txt`（LibreOffice/Pandoc 构建版本），便于回溯
- 不再依赖已废弃的 `cgi`：改为流式 multipart 解析，200MB 文件不整段进内存，兼容 Python 3.13
- 离线导入引擎包改为后台执行，界面显示导入进度，不再假死
- PDF 预检改为非阻塞：上传即后台预热，接口立即返回 pending，界面自动轮询
- PDF→Word 接入 pdf2docx 逐页日志，进度为真实解析进度
- 上传与任务记录回收：保留最近 200 条，闲置上传 6 小时后清理，支持「移除记录」
- 桌面快捷方式、窗口与网页图标换成随包的 `FormatKit.ico`
- 修复发布链路：build.ps1 缺少 `-Repo` 时直接报错，release.yml 补装构建依赖
- 删除运行中任务改为拒绝；取消 Story 排版与 PDF→Word 能真正中断
- 提交转换不再在 HTTP 线程里等预检；记录裁掉时同步回收上传副本
- 在线下载引擎包强制要求 SHA256 清单；Windows 保留设备名不再写出异常文件
- multipart 中途异常清理半截临时文件，字段超过 1 MB 直接报错
- COM 看门狗拿不到 Hwnd 时按进程名差集兜底；超时环境变量为空回退 120 秒
- Markdown 图片改为相对路径；带图 Markdown 下载时打包成 zip
- 图片转换应用 EXIF 方向，多帧 TIFF/动图每帧一页并给出提示
- tasklist 按系统代码页解码（修复中文 Windows 下 PID 兜底失效）
- 引擎包安装改为加锁 + 备份回滚，失败不再破坏旧版本
- 新增「退出程序」按钮、待转文件删除/清空接口；混合扫描页与部分预检会给出提示
- 上传显示百分比进度；下载支持 Range；引擎包下载可断点续传
- HTML/Markdown 引用本地图片时给出「不会自动打包」警告
- 构建前强制依赖自检；Release 流水线增加打包产物冒烟 + QA 矩阵门禁
- multipart 边界按 CRLF 匹配、读超时 60 秒、boundary 限 70 字符；Range 的 `bytes=-` 返回 416
- 删除任务连带清理 `_media` 与打包 zip；失败任务清理半截媒体目录
- 引擎包哈希写入 config，`pack_base` 只允许环境变量覆盖；requirements 补 beautifulsoup4；`.cmd` 改 CRLF

## 0.2.1

- 修复并发重名覆盖：输出路径改为 `O_CREAT|O_EXCL` 原子占位，失败自动释放，不再静默丢产物
- 修复 Office COM 挂起：打开文档时抑制确认/编码对话框，并加看门狗线程按超时强杀本次 Office 实例
- 修复 Story 排版死循环：单个不可拆分元素比页面还高时，最多 2000 页即报错，不再写满磁盘
- 扫描件判定改为「有文字页占比」，不再把文字稀疏的真 PDF 误判成扫描件；大 PDF 预检提前退出
- 引擎包下载增加 SHA256 校验（发布页 `SHA256SUMS-engines.txt`），并加解压体积上限防 zip bomb
- 字体子集化失败不再静默：缺少 fontTools 或子集失败会在转换说明里给出警告；fontTools 显式声明依赖
- DOCX 中文字体补 `w:eastAsia`；TXT/Markdown 的段内换行不再丢失
- 子进程超时按文件体积放宽，超时杀整棵进程树（soffice.bin 不再残留）；LibreOffice 临时目录移出输出目录
- 失败任务自动清理占位/半成品；启动时清理三天前的临时目录
- 上传改为逐文件提交，避免多文件整批超过 500MB 被拒；界面显示「正在添加 2/5」
- Story 排版按真实页数回报进度；任务产出为空时判失败而不是显示完成
- 新增取消任务：排队任务立即取消，运行中的任务在页边界/子进程检查点停止并清理半成品
- 版本号统一为 0.2.1；README 体积描述修正，并补充「安装与副作用」说明

## 0.2.0

- 新增引擎包机制：精简包解压即用，LibreOffice / Pandoc 可在界面里一键安装或本地 zip 导入，装完立即生效
- 新增 PDF → Excel（表格抽取，无表格时导出分页文字）
- PDF → Markdown 升级为带标题层级、表格与插图导出（`_media` 目录）
- 新增 Markdown / HTML → PDF，DOCX → PDF 的内置排版兜底
- Office → PDF 支持直接调用本机 Office/WPS（COM），速度更快、保真更高，且不需要额外体积
- 不装 Pandoc 时，DOCX / Markdown / HTML 互转改用内置解析器，功能不再依赖外部引擎
- 中文 PDF 只嵌入用到的字形子集，单页产物从约 3.5 MB 降到几十 KB
- 转换并发从 2 提升到「一半 CPU 核心」，PDF 预检结果缓存
- 输出目录优先落在程序旁，不可写时自动退到「文档」目录
- 新增「创建桌面快捷方式」按钮
- 固定构建脚本：`-Mode lite|full`、`-Repo`、`-Version`，自动生成 SHA256 校验
- 新增 GitHub Actions：推送跑测试，打 tag 自动构建并发布 Release 资产
- 补齐 MIT 许可证与分发说明

## 0.1.0

- 首个可用版本：Office→PDF、PDF→Word/Markdown/TXT、图片→PDF、Markdown/DOCX/HTML 语义转换
- 本机 127.0.0.1 服务、随机令牌、预检与保真度报告
