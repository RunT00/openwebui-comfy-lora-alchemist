// ==UserScript==
// @name         Open WebUI Code Editor Beautify
// @namespace    https://github.com/RunT00/openwebui-comfy-lora-alchemist
// @homepageURL  https://github.com/RunT00/openwebui-comfy-lora-alchemist
// @supportURL   https://github.com/RunT00/openwebui-comfy-lora-alchemist/issues
// @version      1.0
// @description  Enlarge font size and improve font stack for Open WebUI's CodeMirror editor.
// @match        http://localhost:3000/*
// @match        http://127.0.0.1:8080/*
// @grant        none
// @author       RunT00
// @license      MIT
// ==/UserScript==

// Add another @match line above if your Open WebUI uses a different URL.

(function () {
    'use strict';
    const css = `
        .cm-editor,
        .cm-editor .cm-content,
        .cm-editor .cm-gutters {
            font-size: 15px !important;
        }
        .cm-editor .cm-scroller,
        .cm-editor .cm-content,
        .cm-editor .cm-gutters {
            font-family: "Cascadia Code", "JetBrains Mono", "Fira Code", Consolas, monospace !important;
            line-height: 1.55 !important;
        }
    `;
    const style = document.createElement('style');
    style.textContent = css;
    document.head.appendChild(style);
})();