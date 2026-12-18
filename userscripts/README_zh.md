[English](./README.md) | [简体中文](./README_zh.md)

# 浏览器用户脚本（Userscripts）

本目录包含可选的 **Tampermonkey / Violentmonkey** 浏览器用户脚本，用于优化 Open WebUI 网页端在编辑代码、填充追问建议与上传低分辨率参考图时的操作体验。

## 文件索引

| 文件 | 名称与版本 | 核心功能 | 关键备注 |
| --- | --- | --- | --- |
| [`open-webui-code-editor-beautify.user.js`](./open-webui-code-editor-beautify.user.js) | Open WebUI Code Editor Beautify (`1.0`) | 放大 Open WebUI 中 `.cm-editor` CodeMirror 编辑器的字体（`15px`），并应用等宽字体栈（`Cascadia Code`、`JetBrains Mono`、`Fira Code`、`Consolas`）与 `line-height: 1.55`。 | `@grant none`。默认 `@match`：`http://localhost:3000/*`、`http://127.0.0.1:8080/*`。 |
| [`open-webui-follow-up-fill-only.user.js`](./open-webui-follow-up-fill-only.user.js) | Open WebUI Follow-up Alt-Click Fill (`2.1`) | 拦截对追问建议按钮的 `Alt + 左键点击`，仅将文本填入当前可见的聊天输入框（`#chat-input` / ProseMirror）而不直接发送。 | `@grant none`。默认 `@match`：`http://localhost:3000/*`、`http://127.0.0.1:8080/*`。 |
| [`open-webui-low-res-image-upload.user.js`](./open-webui-low-res-image-upload.user.js) | Open WebUI Low-Res Image Upload (`2.1`) | 通过 `Ctrl + Alt + V`（剪贴板）或 `Alt + 拖拽` 将图片缩放至 `MAX_SIDE = 768`（`JPEG_QUALITY = 0.8`，`*_lowres.jpg`）后附加到当前聊天输入框。 | `@grant none`。默认 `@match`：`http://localhost:3000/*`、`http://127.0.0.1:8080/*`。剪贴板读取（`navigator.clipboard.read`）需在 HTTPS 或 `localhost` 下并授予剪贴板权限。 |

## 使用提示

- 在浏览器中安装 **Tampermonkey** 或 **Violentmonkey**（Chromium 内核浏览器需在扩展设置中开启 **允许用户脚本（Allow User Scripts）** 并允许访问你的 Open WebUI 站点），新建脚本并粘贴 `.user.js` 内容即可。
- 所有脚本默认仅对 `http://localhost:3000/*` 与 `http://127.0.0.1:8080/*` 生效；若你的 Open WebUI 使用其他地址或端口，请在脚本头部补充一条 `// @match`。

[← 返回根目录 README](../README_zh.md)
