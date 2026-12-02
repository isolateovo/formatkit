# FormatKit

本机运行的格式转换工具：浏览器界面、拖文件即转、转换全程不上传。
解压即用，不需要装 Python、LibreOffice 或 Pandoc。

## 下载哪个包

| 包 | 体积（压缩后） | 适合谁 | 说明 |
|---|---|---|---|
| `FormatKit-<版本>-lite-win64.zip` | 约 90 MB | 大多数人 | 自带 PDF 转换与文档互转；Office→PDF 优先用本机 Office/WPS，Word 文档没有 Office 时用内置排版；缺的两类增强能力可一键安装 |
| `FormatKit-<版本>-full-win64.zip` | 约 400 MB | 没有 Office/WPS、又不想联网装引擎 | 连 LibreOffice 与 Pandoc 一起打包，任何功能都不依赖本机环境 |
| `engines-*.zip` | 640 MB / 230 MB | 精简包用户 | 单独下载后导入，等于把精简包升级成完整能力 |

> 两个包的功能完全一致，差别只在于增强引擎是「在包里」还是「点一下装」。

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

## 隐私

- 服务只监听 `127.0.0.1`，每次启动生成随机访问令牌；
- 不上传文件，不写注册表（安装增强引擎除外），不覆盖源文件，重名自动加序号；
- 临时文件在程序退出后清理；
- 唯一会联网的动作是「下载增强引擎」，且只下载引擎压缩包本身，不涉及你的文档。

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