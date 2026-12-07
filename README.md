# FormatKit

[![CI](https://github.com/isolateovo/formatkit/actions/workflows/ci.yml/badge.svg)](https://github.com/isolateovo/formatkit/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/isolateovo/formatkit)](https://github.com/isolateovo/formatkit/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

> 安全问题请按 [SECURITY.md](SECURITY.md) 私密报告，不要发公开 Issue。

本机运行的格式转换工具：浏览器界面、拖文件即转、转换全程不上传。
解压即用，不需要装 Python；PDF 与文档互转不依赖任何外部程序，
Office（Word/Excel/PPT）→ PDF 优先调用本机 Office/WPS，没有时可安装引擎包。

## 下载哪个包

| 包 | 体积 | 适合谁 | 说明 |
|---|---|---|---|
| `FormatKit-<版本>-lite-win64.zip` | 约 90 MB | 大多数人 | 自带 PDF 转换与文档互转；Office→PDF 优先用本机 Office/WPS，Word 文档没有 Office 时用内置排版；缺的两类增强能力可一键安装 |
| `FormatKit-<版本>-full-win64.zip` | 约 400 MB | 没有 Office/WPS、又不想联网装引擎 | 连 LibreOffice 与 Pandoc 一起打包，任何功能都不依赖本机环境 |
| `engines-*.zip` | 下载约 270 / 41 MB（安装后 640 / 230 MB） | 精简包用户 | 单独下载后导入，等于把精简包升级成完整能力 |

> 装好增强引擎后两个包功能一致，差别只在于引擎是「在包里」还是「点一下装」。

## 三步用起来

1. 下载 zip，**整包解压**到一个你有写权限的目录（不要只把 exe 拖出来）。
2. 双击 `FormatKit.exe`，浏览器会自动打开界面。
3. 拖入文件 → 选目标格式 → 开始转换；产物在 `FormatKit_输出` 文件夹。

首次运行 Windows 可能提示 SmartScreen：点「更多信息 → 仍要运行」即可，程序没有签名。

想放到桌面：打开界面后点「创建桌面快捷方式」，或运行包里的 `安装到桌面.cmd`。

## 能做什么

**文档转换**

- Word / Excel / PowerPoint / ODF → PDF（Excel/PowerPoint 需要本机 Office/WPS 或 LibreOffice 引擎包）
- PDF → Word（版面重建）
- PDF → Excel（表格抽取，无表格时导出分页文字）
- PDF → Markdown（标题层级、表格、插图导出到 `_media`）
- PDF → TXT
- 图片 → PDF（逐张转换；多图合并成一份在路线图里）
- Markdown / TXT / HTML → PDF、DOCX
- DOCX → Markdown / HTML
- HTML → Markdown

**保真度说明**

每条转换都会在结果里给出「版面 / 内容 / 可编辑性」三项评级和丢失项清单。
PDF 不保存 Word 的段落结构，PDF→Word 是按版面重建，不承诺 100% 还原；
扫描件（没有文字层）会被预检拦下。这些限制会写在界面上，不做夸大宣传。

## 增强引擎

精简包缺少两类大体积能力，点右上角灰色引擎标签即可安装：

| 引擎 | 体积 | 提供 |
|---|---|---|
| LibreOffice | 下载约 270 MB / 安装后 640 MB | Office/ODF → PDF 的稳定高保真路线、ODF 支持 |
| Pandoc | 下载约 41 MB / 安装后 230 MB | DOCX / Markdown / HTML 之间的高保真互转 |

安装方式两种：界面里一键下载（来自本仓库 Release），或者下载 `engines-*.zip` 后用「从本地 zip 导入」。
装完立刻生效，不需要重启；文件只在本机解压，不上传。

## 体积是怎么控制的

- 运行时不捆绑 LibreOffice / Pandoc，只留 PyMuPDF、Pillow、pdf2docx 等必要组件，并剔除了用不到的布局模型与视频编解码器；
- 中文 PDF 只嵌入**实际用到的字**（字体子集），一页文档约几十 KB，而不是整份字体几 MB；
- Office→PDF 优先走本机 Office/WPS 的 COM 接口，零额外体积、保真最高；
- 没有 Office 时，DOCX 走「HTML 还原 + 排版引擎」，文字、表格、图片都不丢。

## 安装与副作用（先说清楚再动手）

### 需要安装什么

- **便携包不需要安装任何东西**：解压 → 双击 `FormatKit.exe` → 浏览器打开。
  不需要 Python、LibreOffice、Pandoc，不写注册表，不需要管理员权限。
- **增强引擎包**（可选）：在界面右上角点“一键安装”，或导入 `engines-*.zip`。
  它们只是解压到程序旁的 `engines/` 目录，不安装系统服务、不改 PATH。
- **桌面快捷方式**（可选）：界面里的“创建桌面快捷方式”，或运行 `安装到桌面.cmd`
  （会复制到 `%LOCALAPPDATA%\Programs\FormatKit` 并创建桌面/开始菜单快捷方式；
  卸载就是删掉这个目录和两个快捷方式）。

### 退出程序

- 界面右上角有「退出程序」按钮；点了之后服务会立即关闭，页面显示“已退出”。
- 直接关掉浏览器标签**不会**退出：程序还在本机等下一次访问。需要彻底退出时用上面的按钮。
- 转换进行中退出会中断当前任务；排队中的任务不会保留。

### 会写入哪些位置

| 位置 | 内容 | 说明 |
|---|---|---|
| 程序旁的 `FormatKit_输出` | 转换产物 | 程序目录不可写时自动退到“文档\FormatKit_输出” |
| `%TEMP%\formatkit-*`、`soffice-*` | 上传副本、转换中间文件 | 退出时清理；崩溃残留超过 3 天自动清 |
| 程序旁的 `engines\` | 增强引擎（可选） | 约 640 MB（LibreOffice）/ 230 MB（Pandoc） |
| 程序旁的 `FormatKit.config.json` | 版本号、更新仓库地址 | 构建时生成，不含任何凭据 |
| 桌面 / 开始菜单 `FormatKit.lnk` | 快捷方式 | 仅在你主动创建时写入 |

**不会**修改你的源文件：所有产物都是新文件，重名自动加序号，源文件只读打开。

### 桌面图标与素材出处

- 桌面/开始菜单快捷方式、窗口和浏览器标签页统一使用随包的 `web/FormatKit.ico`
  （打包后在 `FormatKit\_internal\web\` 下；源码目录是 `web/`）
  （含 16–256 多尺寸）；`web/icon.png` 供网页图标使用。
- 图标原图由用户提供，出处：
  > 2.58 复制打开抖音，看看【李敬业的图文作品】上杉绘梨衣大头照来啦。# 龙族 # 上杉绘梨衣
  > https://v.douyin.com/U4tGZPPtNuw/
- 版权归原作者所有，这里仅作个人使用与非商业展示。该图标**不在 MIT 授权范围内**，
  完整说明见 [ICON_NOTICE.md](ICON_NOTICE.md)。若要商用或再分发，
  请自行替换 `web/FormatKit.ico`、`web/icon.png`、`web/favicon.ico`，
  并遵守原作者的授权要求；仓库不再另行主张该图像的版权。

### 运行期数据保留多久

- 转换记录只保留最近 200 条，界面上的「移除记录」可随时手动删除单条；
  删除记录不会删除已经生成的产物文件。
- 上传副本在任务结束后仍会保留一段时间，闲置超过 6 小时的自动清理。

### 会调用你电脑上的什么

- **本机 Office / WPS**：转 Office 文档时会通过 COM 启动一个**独立的隐藏实例**导出 PDF。
  影响：短暂占用 CPU/内存；Office 首次运行或未激活时可能弹它自己的提示；
  转换超时（默认 120 秒）会强杀**这一次启动的实例**，不影响你手动打开着的 Word/Excel 窗口。
- **LibreOffice / Pandoc**：只有装了引擎包或系统里已有才会用，同样是独立子进程，
  超时会连同 `soffice.bin` 一起结束。

### 联网与隐私

- 只有两个动作会联网：下载增强引擎包、下载它的 `SHA256SUMS-engines.txt` 校验清单。
- 引擎目录里的 `VERSION.txt` 记录构建时的 LibreOffice/Pandoc 版本，便于回溯。
- 在线下载**必须**有校验值：构建时会把 `SHA256SUMS-engines.txt` 写进 `FormatKit.config.json`，
  下载后优先用包内校验值比对；包内没有该引擎时才回退到发布页清单。
- 发布 Release 时仍要上传 `SHA256SUMS-engines.txt`；漏传只影响「包内没有记录」的旧引擎。
- `pack_base` 只允许通过环境变量覆盖（开发/镜像用），配置文件里的同名项不再生效。
- **不上传、不上报、不遥测**；文档内容始终在本机。
- 下载只接受 HTTPS；有校验清单时比对 SHA256，不匹配拒绝安装；解压有 4 GB 上限防 zip bomb。

### 输出文件的两种形态

- 普通产物直接下载原文件。
- **带图片的 Markdown**（PDF→Markdown、Word→Markdown）会打成一个 zip 下载，
  里面是 `.md` 和同名 `_media/` 目录；解压后两者要放在同一目录，图片链接才是相对路径。
- 多帧 TIFF / 动图会按每帧一页写入 PDF，任务说明里会提示帧数。
- HTML/Markdown 里引用**本地图片**时，转换不会自动打包这些图片，任务说明会明确提示；
  需要图片请改用带 _media 的方案（PDF/Word 转 Markdown）。

### 可能遇到的提示（都属正常）

- **SmartScreen**：exe 没有代码签名，首次运行显示“Windows 已保护你的电脑”，
  点“更多信息 → 仍要运行”。
- **杀毒软件误报**：PyInstaller 打包的程序常见误报，可添加信任或自行源码构建。
- **Office 安全提示**：个别安全软件会对 COM 自动化询问一次，允许即可。
- **磁盘占用**：精简包解压约 213 MB，完整包约 1.1 GB；再装引擎包另加 640/230 MB。

### 系统要求与边界

- Windows 10/11 x64；不需要 Python。源码运行需要 Python 3.12 + `requirements.txt`。
- 不做 OCR、不做扫描件转 Word、不做云同步；PDF→Word 是按版面重建，不承诺 100% 还原。
- 学校/单位电脑若有软件安装策略，便携包同样可能被策略拦截，这属于环境限制。

### 取消任务

- 排队任务立即取消；Markdown/TXT/HTML→PDF 在页边界停止；LibreOffice/Pandoc 直接结束子进程。
- **Office（Word/Excel/PPT）→ PDF** 依赖本机 COM 调用，取消会在当前调用返回后生效，
  大文档可能等几秒；界面会先显示“取消中”。超时看门狗只是兜底，不会误杀你手动打开的 Office。

## 隐私

- 服务只监听 `127.0.0.1`，每次启动生成随机访问令牌；
- 不上传文件，不写注册表，不覆盖源文件，重名自动加序号；
- 临时文件在程序退出后清理；
- 唯一会联网的动作是「下载增强引擎」，且只下载引擎压缩包本身，不涉及你的文档。

## 小黑盒小程序（工坊版）

桌面版之外还有一个跑在小黑盒客户端里的小程序，**已上线 0.1.4**，源码在 [`miniapp/`](miniapp/)。

入口：小黑盒 PC 客户端「我的电脑」→ 往下滚点「小程序工坊」；手机端在小程序工坊里搜 FormatKit。

11 个工具，全部在客户端本机完成，不联网、不上传：

- 图片：图片 → PDF（原尺寸 / A4）、PNG/JPG/WebP 互转与按最长边压缩；手机端可从文件或**系统相册**选图
- Word：Word → Markdown、Word → HTML、Markdown → Word
- PDF：PDF → Markdown、PDF → 图片、合并、按页码范围拆页
- 表格：Excel → CSV　　文本：Markdown / TXT → HTML
- PDF → Word / Excel、Office → PDF 这类需要本地引擎的重能力，仍然由桌面版完成

权限只声明 `filesystem`、`clipboard`、`media` 三项，不申请网络权限。
相册选择只有 android / ios / ohos 客户端支持，要求客户端 ≥ 1.3.398；PC 端会自动隐藏该入口。

小程序 ID：`01a24f5d-4df3-7321-97c5-c6bb8e2bfa0d`。开发、保存降级策略与已知限制见 [`miniapp/README.md`](miniapp/README.md)。

## 从源码运行

```powershell
py -3.12 -m pip install -r requirements.txt
py -3.12 run.py
```

## 构建

```powershell
# 精简包（推荐，解压后约 215 MB）
.\build.ps1 -Mode lite -Repo "<你的GitHub用户名>/FormatKit" -Version "0.2.1"

# 完整包（需要本机装有 LibreOffice 与 Pandoc）
.\build.ps1 -Mode full -Repo "<你的GitHub用户名>/FormatKit" -Version "0.2.1"
```

产物在 `release\`，同时生成 `SHA256SUMS-*.txt`。

构建引擎包（发布时放到 Release，供精简包一键安装）：

```powershell
.\tools\build-engine-packs.ps1
```

## 测试

```powershell
py -3.12 -m pip install -r requirements-dev.txt
py -3.12 -m unittest discover -s tests -v
```

## 路线图

- PDF 工具箱：合并、拆分、压缩、旋转、页面提取、加密/解密、PDF→图片
- 可选中英文翻译（走用户自备的 API，默认关闭）
- 简繁转换与 OCR（可选引擎包）

## 许可

MIT。随包分发的 LibreOffice 与 Pandoc 各自遵循其许可证，详见包内说明。