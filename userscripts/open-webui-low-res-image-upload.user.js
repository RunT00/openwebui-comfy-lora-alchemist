// ==UserScript==
// @name         Open WebUI Low-Res Image Upload
// @namespace    https://github.com/RunT00/openwebui-comfy-lora-alchemist
// @homepageURL  https://github.com/RunT00/openwebui-comfy-lora-alchemist
// @supportURL   https://github.com/RunT00/openwebui-comfy-lora-alchemist/issues
// @version      2.1
// @description  Compress images pasted with Ctrl+Alt+V or dropped with Alt into the visible chat input.
// @match        http://localhost:3000/*
// @match        http://127.0.0.1:8080/*
// @grant        none
// @author       RunT00
// @license      MIT
// ==/UserScript==

// Add another @match line above if your Open WebUI uses a different URL.

(function () {
    'use strict';

    const MAX_SIDE = 768;
    const JPEG_QUALITY = 0.8;

    function isElementVisible(el) {
        if (!el) return false;
        const style = window.getComputedStyle(el);
        if (style.display === 'none' || style.visibility === 'hidden') return false;
        return el.getClientRects().length > 0;
    }

    function getVisibleChatInput() {
        const selectors = [
            '#chat-input',
            'div[contenteditable="true"].ProseMirror',
            'textarea#chat-input',
        ];
        for (const sel of selectors) {
            const visible = Array.from(document.querySelectorAll(sel)).filter(
                (el) => isElementVisible(el) && !el.closest('[role="dialog"]')
            );
            if (visible.length > 0) {
                return visible[visible.length - 1];
            }
        }
        return null;
    }

    async function downscaleBlobToFile(blob, origName = 'image.png') {
        const bitmap = await createImageBitmap(blob);
        const maxDim = Math.max(bitmap.width, bitmap.height);
        const scale = maxDim > MAX_SIDE ? MAX_SIDE / maxDim : 1;

        const canvas = document.createElement('canvas');
        canvas.width = Math.round(bitmap.width * scale);
        canvas.height = Math.round(bitmap.height * scale);
        canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);

        const outBlob = await new Promise((resolve) =>
            canvas.toBlob(resolve, 'image/jpeg', JPEG_QUALITY)
        );
        const newName = origName.replace(/\.[^.]+$/, '') + '_lowres.jpg';
        return new File([outBlob], newName, { type: 'image/jpeg' });
    }

    function attachImageToActiveChat(file) {
        const targetInput = getVisibleChatInput();
        const dt = new DataTransfer();
        dt.items.add(file);

        if (targetInput) {
            targetInput.focus();
            const pasteEvent = new ClipboardEvent('paste', {
                bubbles: true,
                cancelable: true,
                clipboardData: dt,
            });
            const notCanceled = targetInput.dispatchEvent(pasteEvent);

            // If the frontend ignores the synthetic paste, use the file input scoped to this chat form.
            if (notCanceled) {
                const scopedForm =
                    targetInput.closest('form') || targetInput.parentElement?.parentElement;
                const scopedFileInput = scopedForm?.querySelector('input[type="file"]');
                if (scopedFileInput) {
                    scopedFileInput.files = dt.files;
                    scopedFileInput.dispatchEvent(new Event('change', { bubbles: true }));
                }
            }
        }
    }

    // 1. Paste an image from the clipboard with Ctrl + Alt + V.
    document.addEventListener(
        'keydown',
        async function (e) {
            if (!(e.ctrlKey && e.altKey && e.code === 'KeyV')) return;
            e.preventDefault();
            e.stopPropagation();

            if (!navigator.clipboard || !navigator.clipboard.read) {
                alert('Clipboard access is unavailable for this page. Use HTTPS or localhost and grant clipboard permission.');
                return;
            }

            try {
                const items = await navigator.clipboard.read();
                for (const item of items) {
                    const imgType = item.types.find((t) => t.startsWith('image/'));
                    if (imgType) {
                        const rawBlob = await item.getType(imgType);
                        const compressedFile = await downscaleBlobToFile(rawBlob, 'clipboard.png');
                        attachImageToActiveChat(compressedFile);
                        return;
                    }
                }
            } catch (err) {
                console.error('[Low-Res Upload] Could not read the clipboard:', err);
            }
        },
        true
    );

    // 2. Drop image files while holding Alt.
    document.addEventListener(
        'drop',
        async function (e) {
            if (!e.altKey || !e.dataTransfer || !e.dataTransfer.files?.length) return;
            const imgFiles = Array.from(e.dataTransfer.files).filter((f) =>
                f.type.startsWith('image/')
            );
            if (!imgFiles.length) return;

            e.preventDefault();
            e.stopPropagation();
            e.stopImmediatePropagation();

            for (const f of imgFiles) {
                const compressedFile = await downscaleBlobToFile(f, f.name);
                attachImageToActiveChat(compressedFile);
            }
        },
        true
    );
})();
