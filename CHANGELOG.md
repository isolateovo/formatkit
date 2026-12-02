# 更新日志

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
- 版本号统一为 0.2.1；README 体积描述修正

## 0.2.0

- 新增引擎包机制：精简包解压即用，LibreOffice / Pandoc 可在界面里一键安装或本地 zip 导入，装完立即生效
- 新增 PDF → Excel（表格抽取，无表格时导出分页文字）
- PDF → Markdown 升级为带标题层级、表格与插图导出（`_media` 目录）
- 新增 Markdown / HTML → PDF，DOCX → PDF 的内置排版兜底
- Office → PDF 支持直接调用本机 Office/WPS（COM），速度更快、保真更高，且不需要额外体积
- 不装 Pandoc 时，DOCX / Markdown / HTML 互转改用内置解析器，功能不再依赖外部引擎
- 中文 PDF 只嵌入用到的字形子集，单页产物从约 3.5 MB 降到几十 KB
- 转换并发从 2 提升到「一半 CPU 核心」，PDF 预检结果缓存，长文档 PDF→Word 在源码运行时启用多进程解析
- 输出目录优先落在程序旁，不可写时自动退到「文档」目录
- 新增「创建桌面快捷方式」按钮
- 固定构建脚本：`-Mode lite|full`、`-Repo`、`-Version`，自动生成 SHA256 校验
- 新增 GitHub Actions：推送跑测试，打 tag 自动构建并发布 Release 资产
- 补齐 MIT 许可证与分发说明

## 0.1.0

- 首个可用版本：Office→PDF、PDF→Word/Markdown/TXT、图片→PDF、Markdown/DOCX/HTML 语义转换
- 本机 127.0.0.1 服务、随机令牌、预检与保真度报告