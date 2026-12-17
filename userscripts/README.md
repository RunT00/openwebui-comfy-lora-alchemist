[English](./README.md) | [Chinese](./README_ZH.md)

# Browser Userscripts

This directory contains optional **Tampermonkey / Violentmonkey** browser userscripts that improve the Open WebUI web interface experience during prompt crafting, code editing, and reference image uploads.

## Files

| File | Name & Version | Core Function | Notes |
| --- | --- | --- | --- |
| [`open-webui-code-editor-beautify.user.js`](./open-webui-code-editor-beautify.user.js) | Open WebUI Code Editor Beautify (`1.0`) | Enlarges font size (`15px`) and sets a monospace font stack (`Cascadia Code`, `JetBrains Mono`, `Fira Code`, `Consolas`) with `line-height: 1.55` for Open WebUI's `.cm-editor` CodeMirror editor. | `@grant none`. Default `@match`: `http://localhost:3000/*`, `http://127.0.0.1:8080/*`. |
| [`open-webui-follow-up-fill-only.user.js`](./open-webui-follow-up-fill-only.user.js) | Open WebUI Follow-up Alt-Click Fill (`2.1`) | Intercepts `Alt + Left-Click` on follow-up suggestion buttons and fills the visible chat input (`#chat-input` / ProseMirror) without sending the message. | `@grant none`. Default `@match`: `http://localhost:3000/*`, `http://127.0.0.1:8080/*`. |
| [`open-webui-low-res-image-upload.user.js`](./open-webui-low-res-image-upload.user.js) | Open WebUI Low-Res Image Upload (`2.1`) | Downscales images to `MAX_SIDE = 768` (`JPEG_QUALITY = 0.8`, `*_lowres.jpg`) and attaches them to the active chat input via `Ctrl + Alt + V` (clipboard) or `Alt + Drop`. | `@grant none`. Default `@match`: `http://localhost:3000/*`, `http://127.0.0.1:8080/*`. Clipboard read (`navigator.clipboard.read`) requires HTTPS or `localhost` and clipboard permission. |

## Usage Tips

- Install **Tampermonkey** or **Violentmonkey** in your browser (on Chromium-based browsers, enable **Allow User Scripts** in extension settings and allow access to your Open WebUI site), then create a new userscript and paste the `.user.js` contents.
- By default, all scripts only run on `http://localhost:3000/*` and `http://127.0.0.1:8080/*`. Add another `// @match` line in the script header if your Open WebUI runs on a different URL or port.

[← Back to root README](../README.md)
