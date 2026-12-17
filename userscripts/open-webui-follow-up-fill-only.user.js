// ==UserScript==
// @name         Open WebUI Follow-up Alt-Click Fill
// @namespace    https://github.com/RunT00/openwebui-comfy-lora-alchemist
// @homepageURL  https://github.com/RunT00/openwebui-comfy-lora-alchemist
// @supportURL   https://github.com/RunT00/openwebui-comfy-lora-alchemist/issues
// @version      2.1
// @description  Alt-click a follow-up suggestion to fill the visible chat input without sending it.
// @match        http://localhost:3000/*
// @match        http://127.0.0.1:8080/*
// @grant        none
// @author       RunT00
// @license      MIT
// ==/UserScript==

// Add another @match line above if your Open WebUI uses a different URL.

(function () {
    'use strict';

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
                // When a Folder overview and chat both have visible inputs, use the lowest main chat input.
                return visible[visible.length - 1];
            }
        }
        return null;
    }

    function fillInputText(text) {
        const inputEl = getVisibleChatInput();
        if (!inputEl) return false;

        inputEl.focus();

        if (inputEl.tagName === 'TEXTAREA') {
            const setter = Object.getOwnPropertyDescriptor(
                window.HTMLTextAreaElement.prototype,
                'value'
            ).set;
            setter.call(inputEl, text);
            inputEl.dispatchEvent(new Event('input', { bubbles: true }));
            return true;
        }

        // For TipTap / ProseMirror, select and replace the current editor contents.
        const selection = window.getSelection();
        const range = document.createRange();
        range.selectNodeContents(inputEl);
        selection.removeAllRanges();
        selection.addRange(range);

        const inserted = document.execCommand('insertText', false, text);
        if (!inserted) {
            inputEl.textContent = text;
            inputEl.dispatchEvent(
                new InputEvent('input', {
                    bubbles: true,
                    inputType: 'insertText',
                    data: text,
                })
            );
        }
        return true;
    }

    function isFollowUpButton(btn) {
        if (!btn || !isElementVisible(btn)) return false;
        // Exclude buttons in input toolbars, sidebars, headers, and dialogs.
        if (btn.closest('form, nav, aside, #sidebar, header, [role="dialog"]')) {
            return false;
        }
        // Follow-up suggestions contain text; ignore icon-only action buttons.
        const text = (btn.innerText || '').trim();
        if (text.length < 4) return false;

        return Boolean(
            btn.closest('#messages-container') ||
            btn.closest('[role="log"]') ||
            btn.closest('main')
        );
    }

    ['pointerdown', 'mousedown', 'click'].forEach((eventType) => {
        document.addEventListener(
            eventType,
            function (e) {
                if (!e.altKey || e.button !== 0) return;
                const btn = e.target.closest('button');
                if (!isFollowUpButton(btn)) return;

                e.preventDefault();
                e.stopPropagation();
                e.stopImmediatePropagation();

                if (eventType === 'click') {
                    const text = (btn.innerText || '').trim();
                    if (text) fillInputText(text);
                }
            },
            true
        );
    });
})();
