# 参与贡献

感谢愿意帮忙。这个项目优先保证「解压即用、本地处理、边界说清楚」，改动请尽量不破坏这三条。

## 提 Issue

- Bug 请用仓库的 Issue 模板，写清版本、Windows 版本、转换方向、复现步骤和报错原文。
- 安全漏洞不要发公开 Issue，按 [SECURITY.md](SECURITY.md) 私密报告。

## 提 PR

1. Fork 后从 `main` 开分支。
2. 本地先跑测试：

   ```powershell
   python -m unittest discover -s tests -v
   python -m pyflakes core.py server.py packs.py multipart.py lightconvert.py
   ```

3. 改了转换行为就补测试；改了界面就在浏览器里点一遍。
4. 不要提交 `dist*/`、`release/`、`__pycache__` 或任何产物/密钥。
5. PR 里说明：改了什么、为什么、怎么验证的；涉及保真度时不要用“无损/100% 还原”这类承诺。

## 构建

见 [README](README.md) 的构建章节；发布包由 GitHub Actions 在 `v*` 标签上自动构建。
