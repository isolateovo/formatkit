# 安全策略

## 报告安全问题

如果你发现了安全漏洞（例如本地服务越权、路径穿越、恶意文件导致代码执行等），**不要在公开 Issue 里贴利用细节**。

请使用 GitHub 的私密漏洞报告：

https://github.com/isolateovo/formatkit/security/advisories/new

报告里请尽量写清：

- 受影响的版本（界面右下角或 Release 页）
- Windows 版本与是否安装 Office/WPS/LibreOffice/Pandoc
- 复现步骤、期望结果、实际结果
- 相关日志或最小样本文件（注意先脱敏）

## 支持范围

- 只为最新 Release 提供安全修复；旧版本请先升级。
- FormatKit 只监听 `127.0.0.1`，每次启动生成随机令牌；如果你发现任何绕过令牌或来源校验的路径，请按上面的方式私密报告。

## 已知边界（不是漏洞）

- 程序未签名，首次运行会出现 SmartScreen 提示。
- 引擎包从本项目 Release 下载并校验 SHA256；本地导入的 zip 由用户自行负责来源。
- 扫描件 OCR、复杂排版的 100% 还原不在当前能力范围内。
