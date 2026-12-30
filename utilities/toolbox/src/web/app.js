(() => {
  "use strict";

  const state = {
    lang: "zh",
    theme: "dark",
    tab: "lora",
    mode: "repo",
    appInfo: {},
    paths: {},
    config: {},
    prefs: {},
    loraStatus: {},
    modelStatus: {},
    baseModels: { builtin: [], builtin_aliases: {}, builtin_meta: {}, custom: [], local_file: "" },
    loraPreview: [],
    loraFilter: "all",
    modelPreview: [],
    modelFilter: "all",
    rollback: { lora: null, model: null },
    rollbackFilter: { lora: "all", model: "all" },
    rollbackView: { lora: "tree", model: "tree" },
    trees: { lora: null, model: null },
    treeDistFilter: { lora: "", model: "" },
    treeSelected: { lora: new Set(), model: new Set() },
    treeExpanded: { lora: new Set(), model: new Set() },
    tasks: {
      lora: { id: null, cursor: 0, lines: [], timer: null, running: false, stopping: false, action: "" },
      model: { id: null, cursor: 0, lines: [], timer: null, running: false, stopping: false, action: "" },
    },
    wizard: {
      loaded: false,
      profiles: [],
      activeIndex: -1,
      previewMode: "current", // "current" | "all"
      candidates: null,
      posSelected: new Set(),
      negSelected: new Set(),
      posManual: [],
      negManual: [],
      latentSelected: new Set(),
      latentPins: {},
      latentManual: [],
      outputSelected: new Set(),
      outputManual: [],
      loadImageSelected: new Set(),
      loadImageManual: [],
      samplers: [],
      loras: [],
      extra_lines: [],
      loraRoutes: { folders: [], base_models: [] },
      renderTimer: null,
      lastBlock: "",
    },
    keyVisible: false,
    settingsDirty: false,
    detailAbsPath: "",
    detailKind: "",
    detailRelPath: "",
  };

  const $ = (id) => document.getElementById(id);
  const api = () => window.pywebview.api;

  function t(key, vars = {}) {
    const dict = window.I18N[state.lang] || window.I18N.en;
    let s = dict[key] ?? window.I18N.en[key] ?? key;
    for (const [k, v] of Object.entries(vars)) {
      s = s.replaceAll(`{${k}}`, String(v));
    }
    return s;
  }

  function esc(str) {
    return String(str ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  const ICONS = {
    chevronRight: `<polyline points="9 6 15 12 9 18"></polyline>`,
    folder: `<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"></path>`,
    folderOpen: `<path d="M5 19a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v1"></path><path d="M3 17l2-7h16l-2 7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"></path>`,
    file: `<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><polyline points="14 2 14 8 20 8"></polyline>`,
    layers: `<polygon points="12 2 2 7 12 12 22 7 12 2"></polygon><polyline points="2 17 12 22 22 17"></polyline><polyline points="2 12 12 17 22 12"></polyline>`,
    copy: `<rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path>`,
    check: `<polyline points="20 6 9 17 4 12"></polyline>`,
    trash: `<polyline points="3 6 5 6 21 6"></polyline><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"></path><path d="M10 11v6"></path><path d="M14 11v6"></path><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"></path>`,
    x: `<line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line>`,
    plus: `<line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line>`,
    eye: `<path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7S1 12 1 12z"></path><circle cx="12" cy="12" r="3"></circle>`,
    eyeOff: `<path d="M17.94 17.94A10.94 10.94 0 0 1 12 19c-7 0-11-7-11-7a21.8 21.8 0 0 1 5.06-5.94"></path><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 7 11 7a21.8 21.8 0 0 1-2.16 3.19"></path><path d="M14.12 14.12a3 3 0 1 1-4.24-4.24"></path><line x1="1" y1="1" x2="23" y2="23"></line>`,
    stop: `<rect x="6" y="6" width="12" height="12" rx="2"></rect>`,
  };

  function ico(name, cls = "") {
    return `<svg class="ico${cls ? ` ${cls}` : ""}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ""}</svg>`;
  }

  function flashCopied(btn) {
    if (!btn) return;
    const svg = btn.querySelector("svg");
    const prevInner = svg ? svg.innerHTML : null;
    btn.classList.add("is-copied");
    if (svg && prevInner !== null) svg.innerHTML = ICONS.check;
    clearTimeout(btn._copyTimer);
    btn._copyTimer = setTimeout(() => {
      btn.classList.remove("is-copied");
      if (svg && prevInner !== null) svg.innerHTML = prevInner;
    }, 1100);
  }

  function toast(msg, kind = "info") {
    const box = $("toastContainer");
    while (box.children.length >= 3) {
      box.firstElementChild.remove();
    }
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = msg;
    box.appendChild(el);
    const ms = kind === "err" ? 3800 : 2500;
    setTimeout(() => {
      el.classList.add("toast-out");
      setTimeout(() => el.remove(), 220);
    }, ms);
  }

  async function openFolderWithToast(pathStr) {
    const res = await api().open_in_explorer(pathStr || "");
    if (res && res.ok) toast(t("toast_folder_opened"), "info");
    else toast(t("toast_folder_open_fail", { err: (res && res.error) || t("err_path_not_found") }), "err");
  }

  function confirmDialog(title, body) {
    return new Promise((resolve) => {
      const modal = $("confirmModal");
      $("confirmTitle").textContent = title;
      $("confirmBody").textContent = body;
      modal.classList.add("open");

      const cleanup = (val) => {
        modal.classList.remove("open");
        $("confirmOkBtn").onclick = null;
        $("confirmCancelBtn").onclick = null;
        modal.onclick = null;
        resolve(val);
      };

      $("confirmOkBtn").onclick = () => cleanup(true);
      $("confirmCancelBtn").onclick = () => cleanup(false);
      modal.onclick = (e) => {
        if (e.target === modal) cleanup(false);
      };
    });
  }

  // ------------------------------------------------------------------
  // I18N & Theme
  // ------------------------------------------------------------------
  function renderKeyToggleIcon() {
    const btn = $("cfgToggleKeyBtn");
    if (!btn) return;
    const label = state.keyVisible ? t("settings_hide_key") : t("settings_show_key");
    btn.innerHTML = ico(state.keyVisible ? "eyeOff" : "eye");
    btn.title = label;
    btn.setAttribute("aria-label", label);
  }

  function applyI18n() {
    document.documentElement.lang = state.lang;
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      el.textContent = t(el.dataset.i18n);
    });
    document.querySelectorAll("[data-i18n-ph]").forEach((el) => {
      el.placeholder = t(el.dataset.i18nPh);
    });
    document.querySelectorAll("[data-i18n-title]").forEach((el) => {
      el.title = t(el.dataset.i18nTitle);
    });
    document.querySelectorAll("[data-i18n-aria]").forEach((el) => {
      el.setAttribute("aria-label", t(el.dataset.i18nAria));
    });
    document.querySelectorAll(".lang-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.lang === state.lang);
    });
    $("modeBadge").textContent = state.mode === "repo" ? t("mode_repo") : t("mode_standalone");
    renderKeyToggleIcon();
    const themeLbl = state.theme === "dark" ? t("nav_theme_dark") : t("nav_theme_light");
    $("themeToggleBtn").title = themeLbl;
    $("themeToggleBtn").setAttribute("aria-label", themeLbl);
    renderSidebarPills();
    renderLoraStatus();
    renderModelStatus();
    renderLoraPreview();
    renderModelPreview();
    renderRollbackPreview("lora");
    renderRollbackPreview("model");
    renderTree("lora");
    renderTree("model");
    renderBaseModels();
    renderInfoGrid();
    refreshSettingsDirtyState();
    renderLogs("lora");
    renderLogs("model");
    if (state.wizard.loaded) {
      renderWizardLists();
      updatePreviewDisplay();
    }
  }

  function applyTheme() {
    document.documentElement.setAttribute("data-theme", state.theme);
    const icon = $("themeIcon");
    if (state.theme === "dark") {
      icon.innerHTML = `<circle cx="12" cy="12" r="5"></circle>
        <line x1="12" y1="1" x2="12" y2="3"></line><line x1="12" y1="21" x2="12" y2="23"></line>
        <line x1="4.22" y1="4.22" x2="5.64" y2="5.64"></line><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"></line>
        <line x1="1" y1="12" x2="3" y2="12"></line><line x1="21" y1="12" x2="23" y2="12"></line>
        <line x1="4.22" y1="19.78" x2="5.64" y2="18.36"></line><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"></line>`;
    } else {
      icon.innerHTML = `<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"></path>`;
    }
    const themeLbl = state.theme === "dark" ? t("nav_theme_dark") : t("nav_theme_light");
    $("themeToggleBtn").title = themeLbl;
    $("themeToggleBtn").setAttribute("aria-label", themeLbl);
  }

  function switchTab(tabName, persist = true) {
    if (state.tab === "settings" && tabName !== "settings" && state.settingsDirty) {
      toast(t("settings_unsaved_toast"), "warn");
    }
    state.tab = tabName;
    document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
    document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${tabName}`));
    if (persist) {
      api().save_prefs({ last_tab: tabName }).catch(() => {});
    }
    if ((tabName === "lora" || tabName === "model") && !state.trees[tabName]) {
      const panel = $(`panel-${tabName}-tree`);
      if (panel && panel.classList.contains("active")) {
        loadTree(tabName);
      }
    }
  }

  function switchSubtab(target) {
    const [tool] = target.split("-");
    const view = $(`view-${tool}`);
    if (!view) return;
    view.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.subtab === target));
    view.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `panel-${target}`));
    if (target === "lora-tree" && !state.trees.lora) {
      loadTree("lora");
    } else if (target === "model-tree" && !state.trees.model) {
      loadTree("model");
    } else if (target === "lora-rollback") {
      loadRollbackPreview("lora");
    } else if (target === "model-rollback") {
      loadRollbackPreview("model");
    }
  }

  // ------------------------------------------------------------------
  // Render helpers
  // ------------------------------------------------------------------
  function setStatusTone(el, tone) {
    if (!el) return;
    el.classList.remove("status-ok", "status-warn", "status-err");
    if (tone === "ok" || tone === "warn" || tone === "err") {
      el.classList.add(`status-${tone}`);
    }
  }

  function renderSidebarPills() {
    const hasLlm = Boolean((state.config.LLM_URL || "").trim());
    const hasKey = Boolean((state.config.CIVITAI_API_KEY || "").trim());
    $("pillLlm").classList.toggle("ok", hasLlm);
    $("pillLlm").classList.toggle("warn", !hasLlm);
    $("pillLlmText").textContent = hasLlm ? t("nav_status_llm_ok") : t("nav_status_llm_off");
    $("pillKey").classList.toggle("ok", hasKey);
    $("pillKey").classList.toggle("warn", !hasKey);
    $("pillKeyText").textContent = hasKey ? t("nav_status_key_ok") : t("nav_status_key_off");
  }

  function syncBadgeHtml(dirOk, catalogExists, synced) {
    if (!dirOk || !catalogExists) {
      return `<span class="badge badge-warn">${esc(t("lora_status_unknown"))}</span>`;
    }
    return synced
      ? `<span class="badge badge-ok">${esc(t("lora_synced"))}</span>`
      : `<span class="badge badge-err">${esc(t("lora_unsynced"))}</span>`;
  }

  function renderChips(container, mapObj, kind = null) {
    const entries = Object.entries(mapObj || {});
    if (!entries.length) {
      container.innerHTML = "";
      return false;
    }
    const activeVal = kind ? (state.treeDistFilter[kind] || "") : "";
    if (!kind) {
      container.innerHTML = entries
        .map(([k, v]) => `<span class="chip">${esc(k)} <strong>${esc(v)}</strong></span>`)
        .join("");
      return true;
    }
    container.innerHTML = entries
      .map(([k, v]) => `<button type="button" class="chip chip-btn ${activeVal === k ? "active" : ""}" data-dist-val="${esc(k)}" title="${esc(t("common_tree_chip_tip"))}">${esc(k)} <strong>${esc(v)}</strong></button>`)
      .join("");
    container.querySelectorAll("[data-dist-val]").forEach((btn) => {
      btn.onclick = async () => {
        const val = btn.dataset.distVal;
        state.treeDistFilter[kind] = (state.treeDistFilter[kind] === val) ? "" : val;
        if (kind === "lora") renderLoraStatus();
        else renderModelStatus();
        switchSubtab(`${kind}-tree`);
        if (!state.trees[kind]) {
          await loadTree(kind);
        } else {
          renderTree(kind);
        }
      };
    });
    return true;
  }

  function renderLoraStatus() {
    const s = state.loraStatus || {};
    $("loraDirBanner").classList.toggle("hidden", Boolean(s.dir_ok));
    $("loraKpiCount").textContent = s.catalog_count ?? 0;
    $("loraKpiUpdated").textContent = s.catalog_updated || "—";
    $("loraKpiMirror").innerHTML = syncBadgeHtml(s.dir_ok, s.catalog_exists, s.mirror_synced);
    $("loraKpiCats").innerHTML = syncBadgeHtml(s.dir_ok, s.catalog_exists, s.categories_synced);
    $("loraKpiRollback").innerHTML = s.has_manifest
      ? `<span class="badge badge-info">${esc(t("lora_available"))}</span>`
      : `<span class="badge badge-muted">${esc(t("lora_none"))}</span>`;
    const hasDist = renderChips($("loraDistChips"), s.category_counts, "lora");
    $("loraDistCard").style.display = hasDist ? "block" : "none";
  }

  function renderModelStatus() {
    const s = state.modelStatus || {};
    $("modelDirBanner").classList.toggle("hidden", Boolean(s.dir_ok));
    $("modelKpiCount").textContent = s.catalog_count ?? 0;
    $("modelKpiUpdated").textContent = s.catalog_updated || "—";
    $("modelKpiMirror").innerHTML = syncBadgeHtml(s.dir_ok, s.catalog_exists, s.mirror_synced);
    $("modelKpiBases").textContent = Object.keys(s.base_counts || {}).length;
    $("modelKpiRollback").innerHTML = s.has_manifest
      ? `<span class="badge badge-info">${esc(t("lora_available"))}</span>`
      : `<span class="badge badge-muted">${esc(t("lora_none"))}</span>`;
    const hasDist = renderChips($("modelDistChips"), s.base_counts, "model");
    $("modelDistCard").style.display = hasDist ? "block" : "none";
  }

  function statusBadge(status) {
    const map = {
      move: ["badge-accent", "common_status_move"],
      same: ["badge-ok", "common_status_same"],
      restore: ["badge-accent", "rollback_status_restore"],
      already_at_src: ["badge-ok", "rollback_status_already"],
      conflict: ["badge-warn", "common_status_conflict"],
      missing: ["badge-err", "common_status_missing"],
      skipped: ["badge-muted", "common_status_skipped"],
    };
    const [cls, key] = map[status] || ["badge-muted", "common_no_data"];
    return `<span class="badge ${cls}">${esc(t(key))}</span>`;
  }

  // ------------------------------------------------------------------
  // Rollback Preview
  // ------------------------------------------------------------------
  async function loadRollbackPreview(kind) {
    const res = await api().preview_rollback(kind);
    if (!res || !res.ok) {
      state.rollback[kind] = null;
      renderRollbackPreview(kind);
      toast((res && res.error) || t("err_load_rollback"), "warn");
      return false;
    }
    state.rollback[kind] = res;
    renderRollbackPreview(kind);
    return true;
  }

  function filterRollbackTreeNodes(nodes, filterStatus, q) {
    if (filterStatus === "all" && !q) return nodes || [];
    const out = [];
    for (const n of nodes || []) {
      if (n.type === "dir") {
        const kids = filterRollbackTreeNodes(n.children, filterStatus, q);
        if (kids.length) {
          const fc = kids.reduce((acc, c) => acc + (c.type === "dir" ? (c._matched_count ?? c.file_count ?? 0) : 1), 0);
          out.push({ ...n, children: kids, _matched_count: fc });
        }
      } else {
        if (filterStatus !== "all" && n.status !== filterStatus) continue;
        if (q) {
          const sidecarHay = (n.sidecars || []).map((s) => `${s.name} ${s.src} ${s.dst}`).join(" ");
          const hay = `${n.name} ${n.src} ${n.dst} ${sidecarHay}`.toLowerCase();
          if (!hay.includes(q)) continue;
        }
        out.push(n);
      }
    }
    return out;
  }

  function renderRollbackTreeNodes(nodes, depth = 0) {
    return (nodes || []).map((n) => {
      const pad = 10 + depth * 18;
      if (n.type === "dir") {
        const count = n._matched_count ?? n.file_count ?? 0;
        const scText = n.sidecar_count ? ` · ${t("rollback_sidecar_badge", { n: n.sidecar_count })}` : "";
        return `<div class="tree-dir open">
          <div class="tree-row tree-dir-row" style="padding-left:${pad}px;">
            <span class="tree-caret">${ico("chevronRight")}</span>
            <span class="tree-icon tree-icon-dir">${ico("folder", "ico-sm")}</span>
            <span class="tree-name">${esc(n.name)}</span>
            <span class="tree-count">${count}${esc(scText)}</span>
          </div>
          <div class="tree-children">${renderRollbackTreeNodes(n.children, depth + 1)}</div>
        </div>`;
      }
      const scBadge = n.sidecar_count
        ? `<span class="badge badge-muted">${esc(t("rollback_sidecar_badge", { n: n.sidecar_count }))}</span>`
        : "";
      const tip = `${n.dst} -> ${n.src}`;
      return `<div class="tree-row" style="padding-left:${pad + 14}px;" title="${esc(tip)}">
        <span class="tree-icon">${ico(n.is_model ? "layers" : "file", "ico-sm")}</span>
        <span class="tree-name">${esc(n.name)}</span>
        <span class="rollback-from-hint mono">← ${esc(n.dst)}</span>
        ${scBadge}
        ${statusBadge(n.status)}
      </div>`;
    }).join("");
  }

  function renderRollbackPreview(kind) {
    const isLora = kind === "lora";
    const summaryEl = $(isLora ? "loraRollbackSummary" : "modelRollbackSummary");
    const box = $(isLora ? "loraRollbackContainer" : "modelRollbackContainer");
    const undoBtn = $(isLora ? "loraRollbackUndoBtn" : "modelRollbackUndoBtn");
    const searchInput = $(isLora ? "loraRollbackSearchInput" : "modelRollbackSearchInput");
    const data = state.rollback[kind];
    if (!data || !data.has_manifest) {
      if (summaryEl) summaryEl.innerHTML = "";
      if (undoBtn) undoBtn.disabled = true;
      if (box) box.innerHTML = `<div class="empty-state">${esc(t("rollback_empty"))}</div>`;
      return;
    }

    const st = data.stats || {};
    if (undoBtn) undoBtn.disabled = Boolean(state.tasks[kind] && state.tasks[kind].running);
    if (summaryEl) {
      const chips = [
        `<span class="badge badge-muted">${esc(t("rollback_summary_total", { n: st.total || 0 }))}</span>`,
        `<span class="badge badge-accent">${esc(t("rollback_status_restore"))} ${st.restore || 0}</span>`,
        `<span class="badge badge-ok">${esc(t("rollback_status_already"))} ${st.already_at_src || 0}</span>`,
      ];
      if (st.conflict) chips.push(`<span class="badge badge-warn">${esc(t("common_status_conflict"))} ${st.conflict}</span>`);
      if (st.missing) chips.push(`<span class="badge badge-err">${esc(t("common_status_missing"))} ${st.missing}</span>`);
      if (st.sidecar_files) chips.push(`<span class="badge badge-muted">${esc(t("rollback_summary_sidecars", { n: st.sidecar_files }))}</span>`);
      if (st.conflict || st.missing) {
        chips.push(`<div class="rollback-warn-banner">${esc(t("rollback_warn_notice"))}</div>`);
      }
      summaryEl.innerHTML = chips.join("");
    }

    const filterStatus = state.rollbackFilter[kind] || "all";
    const viewMode = state.rollbackView[kind] || "tree";
    const q = ((searchInput && searchInput.value) || "").trim().toLowerCase();

    if (viewMode === "tree") {
      const filteredTree = filterRollbackTreeNodes(data.tree || [], filterStatus, q);
      if (!filteredTree.length) {
        box.innerHTML = `<div class="empty-state">${esc(t("common_no_data"))}</div>`;
        return;
      }
      box.innerHTML = `<div class="tree-wrap">${renderRollbackTreeNodes(filteredTree)}</div>`;
      box.querySelectorAll(".tree-dir-row").forEach((row) => {
        row.onclick = () => row.parentElement.classList.toggle("open");
      });
      return;
    }

    const rows = (data.items || []).filter((it) => {
      if (filterStatus !== "all" && it.status !== filterStatus) return false;
      if (!q) return true;
      const scHay = (it.sidecars || []).map((s) => `${s.name} ${s.src} ${s.dst}`).join(" ");
      return `${it.src} ${it.dst} ${scHay}`.toLowerCase().includes(q);
    });
    if (!rows.length) {
      box.innerHTML = `<div class="empty-state">${esc(t("common_no_data"))}</div>`;
      return;
    }
    box.innerHTML = `<div class="table-wrap"><table>
      <thead><tr>
        <th>${esc(t("common_col_status"))}</th>
        <th>${esc(t("rollback_col_dst"))}</th>
        <th>${esc(t("rollback_col_src"))}</th>
        <th>${esc(t("common_col_sidecars"))}</th>
      </tr></thead>
      <tbody>${rows.map((it) => {
        const scList = it.sidecars || [];
        const scCell = scList.length
          ? `<details class="rollback-sidecar-details"><summary>${esc(t("rollback_sidecar_badge", { n: scList.length }))}</summary>${scList.map((s) => `<div class="rollback-sidecar-item mono">${esc(s.dst)} → ${esc(s.src)}</div>`).join("")}</details>`
          : "0";
        return `<tr>
          <td>${statusBadge(it.status)}</td>
          <td class="mono">${esc(it.dst)}</td>
          <td class="mono">${esc(it.src)}</td>
          <td>${scCell}</td>
        </tr>`;
      }).join("")}</tbody>
    </table></div>`;
  }

  function renderLoraPreview() {
    const box = $("loraPreviewContainer");
    if (!state.loraPreview.length) {
      box.innerHTML = `<div class="empty-state">${esc(t("lora_preview_empty"))}</div>`;
      return;
    }
    const q = ($("loraSearchInput").value || "").trim().toLowerCase();
    const rows = state.loraPreview.filter((it) => {
      if (state.loraFilter !== "all" && it.status !== state.loraFilter) return false;
      if (!q) return true;
      return `${it.src} ${it.dst} ${it.base_model} ${it.category}`.toLowerCase().includes(q);
    });
    if (!rows.length) {
      box.innerHTML = `<div class="empty-state">${esc(t("common_no_data"))}</div>`;
      return;
    }
    box.innerHTML = `<div class="table-wrap"><table>
      <thead><tr>
        <th>${esc(t("common_col_status"))}</th>
        <th>${esc(t("common_col_base"))}</th>
        <th>${esc(t("common_col_cat"))}</th>
        <th>${esc(t("common_col_src"))}</th>
        <th>${esc(t("common_col_dst"))}</th>
        <th>${esc(t("common_col_sidecars"))}</th>
      </tr></thead>
      <tbody>${rows.map((it) => `<tr>
        <td>${statusBadge(it.status)} ${it.is_nsfw ? `<span class="badge badge-err">NSFW</span>` : ""}</td>
        <td>${esc(it.base_model)}</td>
        <td>${esc(it.category)}</td>
        <td class="mono">${esc(it.src)}</td>
        <td class="mono">${esc(it.dst)}</td>
        <td>${esc(it.sidecars)}</td>
      </tr>`).join("")}</tbody>
    </table></div>`;
  }

  function renderModelPreview() {
    const box = $("modelPreviewContainer");
    if (!state.modelPreview.length) {
      box.innerHTML = `<div class="empty-state">${esc(t("model_preview_empty"))}</div>`;
      return;
    }
    const q = ($("modelSearchInput").value || "").trim().toLowerCase();
    const rows = state.modelPreview.filter((it) => {
      if (state.modelFilter !== "all" && it.status !== state.modelFilter) return false;
      if (!q) return true;
      return `${it.src} ${it.dst} ${it.base_model}`.toLowerCase().includes(q);
    });
    if (!rows.length) {
      box.innerHTML = `<div class="empty-state">${esc(t("common_no_data"))}</div>`;
      return;
    }
    box.innerHTML = `<div class="table-wrap"><table>
      <thead><tr>
        <th>${esc(t("common_col_status"))}</th>
        <th>${esc(t("common_col_base"))}</th>
        <th>${esc(t("common_col_src"))}</th>
        <th>${esc(t("common_col_dst"))}</th>
        <th>${esc(t("common_col_sidecars"))}</th>
      </tr></thead>
      <tbody>${rows.map((it) => `<tr>
        <td>${statusBadge(it.status)}</td>
        <td>${esc(it.base_model)}</td>
        <td class="mono">${esc(it.src)}</td>
        <td class="mono">${esc(it.dst)}</td>
        <td>${esc(it.sidecars)}</td>
      </tr>`).join("")}</tbody>
    </table></div>`;
  }

  // ------------------------------------------------------------------
  // Directory Tree
  // ------------------------------------------------------------------
  function formatBytes(bytes) {
    const n = Number(bytes || 0);
    if (n <= 0) return "0 B";
    const units = ["B", "KB", "MB", "GB", "TB"];
    const i = Math.min(units.length - 1, Math.floor(Math.log(n) / Math.log(1024)));
    const val = n / Math.pow(1024, i);
    return `${val >= 100 || i === 0 ? Math.round(val) : val.toFixed(1)} ${units[i]}`;
  }

  function filterTreeNodes(nodes, q, kind = "", distFilter = "") {
    if (!q && !distFilter) return nodes;
    const targetLower = distFilter.toLowerCase();
    const out = [];
    for (const n of nodes || []) {
      if (n.type === "dir") {
        // When filtering by category/base model tag, only keep folders that contain matching files.
        const selfHit = !distFilter && (n.name.toLowerCase().includes(q) || n.rel_path.toLowerCase().includes(q));
        const kids = selfHit ? n.children : filterTreeNodes(n.children, q, kind, distFilter);
        if (selfHit || kids.length) {
          const matchedCount = kids.reduce((acc, c) => acc + (c.type === "dir" ? (c._matched_count ?? c.file_count ?? 0) : 1), 0);
          out.push({ ...n, children: kids, _forceOpen: true, _matched_count: matchedCount });
        }
      } else {
        if (distFilter === "__unindexed__") {
          if (n.indexed) continue;
        } else if (distFilter) {
          const fieldVal = kind === "lora" ? String(n.category || "") : String(n.base_model || "");
          if (fieldVal.toLowerCase() !== targetLower) continue;
        }
        if (q) {
          const hay = `${n.name} ${n.rel_path} ${n.base_model || ""} ${n.category || ""}`.toLowerCase();
          if (!hay.includes(q)) continue;
        }
        out.push(n);
      }
    }
    return out;
  }

  function countTreeFiles(nodes) {
    let n = 0;
    for (const item of nodes || []) {
      if (item.type === "dir") n += countTreeFiles(item.children);
      else n += 1;
    }
    return n;
  }

  function collectTreeFilePaths(nodes) {
    const out = [];
    for (const n of nodes || []) {
      if (n.type === "dir") out.push(...collectTreeFilePaths(n.children || []));
      else if (n.rel_path) out.push(n.rel_path);
    }
    return out;
  }

  function collectTreeDirPaths(nodes) {
    const out = [];
    for (const n of nodes || []) {
      if (n.type === "dir") {
        if (n.rel_path) out.push(n.rel_path);
        out.push(...collectTreeDirPaths(n.children || []));
      }
    }
    return out;
  }

  function updateTreeSelectionBar(kind) {
    const bar = $(kind === "lora" ? "loraTreeSelectionBar" : "modelTreeSelectionBar");
    const cnt = $(kind === "lora" ? "loraTreeSelectionCount" : "modelTreeSelectionCount");
    const btn = $(kind === "lora" ? "loraTreeReindexBtn" : "modelTreeReindexBtn");
    if (!bar || !cnt || !btn) return;
    const n = state.treeSelected[kind].size;
    bar.classList.toggle("hidden", n === 0);
    if (n > 0) {
      cnt.textContent = t("common_tree_selected", { n });
      btn.textContent = t("common_tree_reindex_selected", { n });
      btn.disabled = Boolean(state.tasks[kind].running);
    }
  }

  function syncTreeCheckboxes(kind) {
    const box = $(kind === "lora" ? "loraTreeContainer" : "modelTreeContainer");
    if (!box) return;
    const sel = state.treeSelected[kind];
    box.querySelectorAll("[data-tree-file-chk]").forEach((chk) => {
      chk.checked = sel.has(chk.dataset.treeFileChk);
    });
    box.querySelectorAll(".tree-dir").forEach((dirEl) => {
      const dirChk = dirEl.querySelector(":scope > .tree-dir-row [data-tree-dir-chk]");
      if (!dirChk) return;
      const fileChks = Array.from(dirEl.querySelectorAll(".tree-children [data-tree-file-chk]"));
      if (!fileChks.length) {
        dirChk.checked = false;
        dirChk.indeterminate = false;
        dirChk.disabled = true;
        return;
      }
      dirChk.disabled = false;
      const checkedCount = fileChks.filter((c) => c.checked).length;
      dirChk.checked = checkedCount === fileChks.length;
      dirChk.indeterminate = checkedCount > 0 && checkedCount < fileChks.length;
    });
    updateTreeSelectionBar(kind);
  }

  async function triggerTargetedReindex(kind, relPaths) {
    const paths = Array.from(new Set((relPaths || []).filter(Boolean)));
    if (!paths.length) return;
    if (state.tasks[kind].running) {
      toast(t("common_running"), "warn");
      return;
    }
    const isLora = kind === "lora";
    const res = isLora
      ? await api().run_lora_index({
          lang: state.lang,
          target_paths: paths,
        })
      : await api().run_model_index({
          lang: state.lang,
          use_llm: $("modelUseLlmChk").checked,
          refresh_civitai: $("modelRefreshCivChk").checked,
          target_paths: paths,
        });
    if (!res || !res.ok) return toast((res && res.error) || t("toast_reindex_fail"), "err");
    state.treeSelected[kind].clear();
    syncTreeCheckboxes(kind);
    toast(t("toast_task_started", { action: t("common_tree_reindex_selected", { n: paths.length }) }), "info");
    startTaskPolling(kind, res.task_id, "reindex");
  }

  function renderTreeNodesHtml(nodes, kind, forceOpenAll) {
    const sel = state.treeSelected[kind];
    const expanded = state.treeExpanded[kind];
    return nodes.map((n) => {
      if (n.type === "dir") {
        const isOpen = forceOpenAll || n._forceOpen || expanded.has(n.rel_path);
        const inner = renderTreeNodesHtml(n.children || [], kind, forceOpenAll);
        return `<li class="tree-dir ${isOpen ? "open" : ""}" data-tree-dir="${esc(n.rel_path)}">
          <div class="tree-row tree-dir-row">
            <span class="tree-caret">${ico("chevronRight")}</span>
            <input type="checkbox" class="tree-chk" data-tree-dir-chk="1" />
            <span class="tree-icon tree-icon-dir">${ico("folder", "ico-sm")}</span>
            <span class="tree-name">${esc(n.name)}</span>
            <span class="badge badge-muted">${esc(n._matched_count ?? n.file_count ?? 0)}</span>
            <span class="tree-spacer"></span>
            <span class="tree-size">${esc(formatBytes(n.size))}</span>
          </div>
          <ul class="tree-children">${inner || `<li><div class="tree-row" style="color:var(--text-dim); font-size:11.5px;">(${esc(t("common_tree_dir_empty"))})</div></li>`}</ul>
        </li>`;
      }
      const bmBadge = n.base_model ? `<span class="badge badge-accent">${esc(n.base_model)}</span>` : "";
      const catBadge = (kind === "lora" && n.category) ? `<span class="badge badge-info">${esc(n.category)}</span>` : "";
      const nsfwBadge = (kind === "lora" && n.is_nsfw) ? `<span class="badge badge-err">NSFW</span>` : "";
      const idxBadge = n.indexed ? "" : `<span class="badge badge-warn">${esc(t("common_tree_unindexed"))}</span>`;
      const scTip = (n.sidecar_files && n.sidecar_files.length)
        ? `${t("common_tree_sidecars_tip", { n: n.sidecars })}\n${n.sidecar_files.map((f) => `• ${f}`).join("\n")}`
        : t("common_tree_sidecars_tip", { n: n.sidecars });
      const scBadge = n.sidecars
        ? `<span class="badge badge-muted" title="${esc(scTip)}">${esc(t("common_tree_sidecars_badge", { n: n.sidecars }))}</span>`
        : "";
      const checkedAttr = sel.has(n.rel_path) ? " checked" : "";
      return `<li class="tree-node">
        <div class="tree-row tree-file-row" data-tree-file="${esc(n.rel_path)}" title="${esc(t("common_tree_click_detail"))}">
          <span style="width:14px; flex-shrink:0;"></span>
          <input type="checkbox" class="tree-chk" data-tree-file-chk="${esc(n.rel_path)}"${checkedAttr} />
          <span class="tree-icon">${ico("layers", "ico-sm")}</span>
          <span class="tree-name">${esc(n.name)}</span>
          ${bmBadge}${catBadge}${nsfwBadge}${idxBadge}${scBadge}
          <span class="tree-spacer"></span>
          <span class="tree-size">${esc(formatBytes(n.size))}</span>
        </div>
      </li>`;
    }).join("");
  }

  function renderTree(kind) {
    const data = state.trees[kind];
    const box = $(kind === "lora" ? "loraTreeContainer" : "modelTreeContainer");
    const meta = $(kind === "lora" ? "loraTreeMeta" : "modelTreeMeta");
    if (!box || !meta) return;
    if (!data) {
      meta.textContent = "";
      setStatusTone(meta, null);
      box.innerHTML = `<div class="empty-state">${esc(t("common_tree_empty"))}</div>`;
      updateTreeSelectionBar(kind);
      return;
    }
    const s = data.stats || {};
    meta.textContent = t("common_tree_summary", {
      dirs: s.dirs ?? 0,
      files: s.files ?? 0,
      indexed: s.indexed ?? 0,
      size: formatBytes(s.total_bytes || 0),
    }) + (s.truncated ? t("common_tree_truncated") : "");
    if ((s.files ?? 0) === 0) setStatusTone(meta, "warn");
    else if ((s.indexed ?? 0) >= (s.files ?? 0)) setStatusTone(meta, "ok");
    else setStatusTone(meta, "warn");

    const searchEl = $(kind === "lora" ? "loraTreeSearchInput" : "modelTreeSearchInput");
    const q = (searchEl?.value || "").trim().toLowerCase();
    const distFilter = state.treeDistFilter[kind] || "";
    const filtered = filterTreeNodes(data.children || [], q, kind, distFilter);
    const matchedFiles = (q || distFilter) ? countTreeFiles(filtered) : (s.files ?? 0);
    const filterLabel = distFilter === "__unindexed__" ? t("kpi_unindexed_filter") : distFilter;
    const filterChipHtml = distFilter
      ? `<span class="tree-active-filter" style="margin-left:auto;">${esc(t("common_tree_filter_active", { val: filterLabel }))} · ${esc(t("common_tree_filter_matched", { n: matchedFiles }))}<button type="button" data-clear-dist="${esc(kind)}" title="${esc(t("common_tree_clear_filter"))}" aria-label="${esc(t("common_tree_clear_filter"))}">×</button></span>`
      : "";
    if (!filtered.length) {
      box.innerHTML = `<div class="tree-wrap">
        <div class="tree-root-label">${ico("folderOpen", "ico-sm")} ${esc(data.root || data.root_name)}${filterChipHtml}</div>
        <div class="empty-state" style="border:none;">${esc(t("common_tree_empty"))}</div>
      </div>`;
      const clr = box.querySelector("[data-clear-dist]");
      if (clr) {
        clr.onclick = () => {
          state.treeDistFilter[kind] = "";
          if (kind === "lora") renderLoraStatus();
          else renderModelStatus();
          renderTree(kind);
        };
      }
      updateTreeSelectionBar(kind);
      return;
    }
    box.innerHTML = `<div class="tree-wrap">
      <div class="tree-root-label">${ico("folderOpen", "ico-sm")} ${esc(data.root || data.root_name)}${filterChipHtml}</div>
      <ul class="tree-node">${renderTreeNodesHtml(filtered, kind, Boolean(q || distFilter))}</ul>
    </div>`;
    const clr = box.querySelector("[data-clear-dist]");
    if (clr) {
      clr.onclick = () => {
        state.treeDistFilter[kind] = "";
        if (kind === "lora") renderLoraStatus();
        else renderModelStatus();
        renderTree(kind);
      };
    }
    box.querySelectorAll(".tree-dir-row").forEach((row) => {
      row.onclick = () => {
        const dirEl = row.parentElement;
        const willOpen = dirEl.classList.toggle("open");
        const relPath = dirEl.dataset.treeDir;
        const isFiltered = Boolean(q || distFilter);
        if (relPath && !isFiltered) {
          if (willOpen) state.treeExpanded[kind].add(relPath);
          else state.treeExpanded[kind].delete(relPath);
        }
      };
    });
    box.querySelectorAll("[data-tree-dir-chk]").forEach((chk) => {
      chk.onclick = (e) => e.stopPropagation();
      chk.onchange = () => {
        const dirEl = chk.closest(".tree-dir");
        if (!dirEl) return;
        const sel = state.treeSelected[kind];
        dirEl.querySelectorAll(".tree-children [data-tree-file-chk]").forEach((fchk) => {
          const rp = fchk.dataset.treeFileChk;
          if (chk.checked) sel.add(rp);
          else sel.delete(rp);
        });
        syncTreeCheckboxes(kind);
      };
    });
    box.querySelectorAll("[data-tree-file-chk]").forEach((chk) => {
      chk.onclick = (e) => e.stopPropagation();
      chk.onchange = () => {
        const sel = state.treeSelected[kind];
        const rp = chk.dataset.treeFileChk;
        if (chk.checked) sel.add(rp);
        else sel.delete(rp);
        syncTreeCheckboxes(kind);
      };
    });
    box.querySelectorAll("[data-tree-file]").forEach((row) => {
      row.onclick = () => openEntryDetail(kind, row.dataset.treeFile);
    });
    syncTreeCheckboxes(kind);
  }

  async function openEntryDetail(kind, relPath) {
    const res = await api().get_entry_detail(kind, relPath);
    if (!res || !res.ok) {
      toast((res && res.error) || t("err_load_details"), "err");
      return;
    }
    state.detailAbsPath = res.abs_path || "";
    state.detailKind = kind;
    state.detailRelPath = res.rel_path || relPath;
    const reindexBtn = $("detailReindexBtn");
    if (reindexBtn) reindexBtn.disabled = Boolean(state.tasks[kind] && state.tasks[kind].running);
    $("detailKindLabel").textContent = kind === "lora" ? t("detail_title_lora") : t("detail_title_model");
    $("detailFilename").textContent = res.name || relPath;

    const badges = [];
    const card = res.card || {};
    if (card.base_model) badges.push(`<span class="badge badge-accent">${esc(card.base_model)}</span>`);
    if (kind === "lora" && card.category) badges.push(`<span class="badge badge-info">${esc(card.category)}</span>`);
    if (kind === "lora" && card.is_nsfw) badges.push(`<span class="badge badge-err">NSFW</span>`);
    if (!res.indexed) badges.push(`<span class="badge badge-warn">${esc(t("common_tree_unindexed"))}</span>`);
    $("detailBadges").innerHTML = badges.join("");

    const parts = [];
    if (!res.indexed) {
      parts.push(`<div class="alert-banner" style="margin:6px 0 10px;">${esc(t("detail_unindexed_hint"))}</div>`);
    }
    if (card.summary) {
      parts.push(`<div class="detail-section"><div class="detail-section-label">${esc(t("detail_summary"))}</div><div class="detail-text">${esc(card.summary)}</div></div>`);
    }
    if (card.triggers && card.triggers.length) {
      parts.push(`<div class="detail-section"><div class="detail-section-label">${esc(t("detail_triggers"))}</div><div class="chip-row">${card.triggers.map((tw) => `<button type="button" class="chip chip-btn" data-copy-trigger="${esc(tw)}">${esc(tw)}</button>`).join("")}</div></div>`);
    }
    if (card.notes) {
      parts.push(`<div class="detail-section"><div class="detail-section-label">${esc(t("detail_notes"))}</div><div class="detail-text">${esc(card.notes)}</div></div>`);
    }
    const kvRows = [
      [t("detail_path"), res.abs_path],
      [t("detail_size"), formatBytes(res.size)],
      [t("detail_mtime"), res.mtime || "—"],
    ];
    if (card.recommended_weight) kvRows.push([t("detail_weight"), card.recommended_weight]);
    if (card.weight_range) kvRows.push([t("detail_weight_range"), card.weight_range]);
    if (res.meta_source) kvRows.push([t("detail_source"), res.meta_source]);
    if (res.sidecars && res.sidecars.length) kvRows.push([t("detail_sidecars"), res.sidecars.join(", ")]);
    if (res.sha256) kvRows.push([t("detail_sha256"), res.sha256]);
    if (res.semantic_hash) kvRows.push([t("detail_semantic"), res.semantic_hash]);
    if (res.civitai && (res.civitai.model_name || res.civitai.version_name)) {
      kvRows.push([t("detail_civitai"), [res.civitai.model_name, res.civitai.version_name].filter(Boolean).join(" / ")]);
    }
    parts.push(`<div class="detail-section"><div class="detail-kv">${kvRows.map(([k, v]) => `<div class="dk">${esc(k)}</div><div class="dv">${esc(v)}</div>`).join("")}</div></div>`);

    const body = $("detailBody");
    body.innerHTML = parts.join("");
    body.querySelectorAll("[data-copy-trigger]").forEach((btn) => {
      btn.onclick = async () => {
        const ok = await api().copy_to_clipboard(btn.dataset.copyTrigger);
        if (ok && ok.ok) toast(t("common_copied"), "ok");
      };
    });
    $("detailModal").classList.add("open");
  }

  function closeDetailModal() {
    $("detailModal").classList.remove("open");
  }

  function closeKpiModal() {
    $("kpiModal").classList.remove("open");
  }

  function openKpiModal({ title, subtitle = "", badgesHtml = "", bodyHtml = "", actionsHtml = "", onBind = null }) {
    $("kpiModalTitle").textContent = title || "";
    $("kpiModalSubtitle").textContent = subtitle || "";
    $("kpiModalBadges").innerHTML = badgesHtml || "";
    const bodyEl = $("kpiModalBody");
    const actionsEl = $("kpiModalActions");
    bodyEl.innerHTML = bodyHtml || "";
    actionsEl.innerHTML = actionsHtml || "";
    if (typeof onBind === "function") onBind(bodyEl, actionsEl);
    $("kpiModal").classList.add("open");
  }

  async function revealPathWithToast(pathStr) {
    if (!pathStr) return;
    const res = await api().reveal_in_explorer(pathStr);
    if (res && res.ok) toast(t("toast_folder_opened"), "info");
    else toast(t("toast_folder_open_fail", { err: (res && res.error) || t("err_path_not_found") }), "err");
  }

  async function filterTreeByValue(kind, filterVal) {
    state.treeDistFilter[kind] = filterVal || "";
    if (kind === "lora") renderLoraStatus();
    else renderModelStatus();
    closeKpiModal();
    switchSubtab(`${kind}-tree`);
    if (!state.trees[kind]) {
      await loadTree(kind);
    } else {
      renderTree(kind);
    }
  }

  function renderMirrorCompareHtml(ms) {
    const ws = ms.workspace || {};
    const mr = ms.mirror || {};
    const diff = ms.diff || {};
    const sideCard = (label, info, isMirror) => `
      <div class="mirror-side-card">
        <div class="mirror-side-title">
          <span>${esc(label)}</span>
          <span class="badge ${info.exists ? "badge-ok" : "badge-err"}">${esc(info.exists ? t("kpi_exists_yes") : t("kpi_exists_no"))}</span>
        </div>
        <div class="detail-kv" style="grid-template-columns:72px 1fr; font-size:11.5px;">
          <div class="dk">${esc(t("kpi_field_entries"))}</div><div class="dv">${esc(info.exists ? info.count : "—")}</div>
          <div class="dk">${esc(t("kpi_field_size"))}</div><div class="dv">${esc(info.exists ? formatBytes(info.size) : "—")}</div>
          <div class="dk">${esc(t("kpi_field_mtime"))}</div><div class="dv">${esc(info.mtime || "—")}</div>
          <div class="dk">${esc(t("kpi_field_path"))}</div><div class="dv">${esc(info.path || "—")}</div>
        </div>
        ${info.exists ? `<button type="button" class="btn btn-icon btn-sm" style="margin-top:4px; align-self:flex-start;" data-reveal-path="${esc(info.path)}" title="${esc(isMirror ? t("kpi_btn_reveal_mirror") : t("kpi_btn_reveal_ws"))}" aria-label="${esc(isMirror ? t("kpi_btn_reveal_mirror") : t("kpi_btn_reveal_ws"))}">${ico("folderOpen", "ico-sm")}</button>` : ""}
      </div>`;
    let diffHtml = "";
    if (ms.synced) {
      diffHtml = `<div class="detail-section"><div class="badge badge-ok">${esc(t("kpi_diff_synced"))}</div></div>`;
    } else if (ws.exists || mr.exists) {
      const chips = [
        `<span class="chip">${esc(t("kpi_diff_only_ws"))} <strong>${esc(diff.only_workspace ?? 0)}</strong></span>`,
        `<span class="chip">${esc(t("kpi_diff_only_mirror"))} <strong>${esc(diff.only_mirror ?? 0)}</strong></span>`,
        `<span class="chip">${esc(t("kpi_diff_changed"))} <strong>${esc(diff.changed ?? 0)}</strong></span>`,
      ].join("");
      const samples = [
        ...(diff.sample_only_workspace || []).map((k) => `+ ${k}`),
        ...(diff.sample_only_mirror || []).map((k) => `- ${k}`),
        ...(diff.sample_changed || []).map((k) => `~ ${k}`),
      ].slice(0, 20);
      diffHtml = `
        <div class="detail-section">
          <div class="detail-section-label">${esc(t("kpi_diff_title"))}</div>
          <div class="chip-row" style="margin-bottom:${samples.length ? "8px" : "0"};">${chips}</div>
          ${samples.length ? `<div class="kpi-list-box">${samples.map((x) => `<div>${esc(x)}</div>`).join("")}</div>` : ""}
        </div>`;
    }
    return `<div class="mirror-compare-grid">${sideCard(t("kpi_side_workspace"), ws, false)}${sideCard(t("kpi_side_mirror"), mr, true)}</div>${diffHtml}`;
  }

  async function openIndexSummaryModal(kind) {
    const res = await api().get_index_summary(kind);
    if (!res || !res.ok) return toast((res && res.error) || t("err_load_summary"), "err");
    const title = kind === "lora" ? t("kpi_modal_index_title_lora") : t("kpi_modal_index_title_model");
    const badges = [];
    if (res.unindexed_count > 0) badges.push(`<span class="badge badge-warn">${esc(t("kpi_stat_unindexed"))}: ${res.unindexed_count}</span>`);
    if (res.stale_count > 0) badges.push(`<span class="badge badge-err">${esc(t("kpi_stat_stale"))}: ${res.stale_count}</span>`);
    if (res.dir_ok && res.unindexed_count === 0 && res.stale_count === 0) badges.push(`<span class="badge badge-ok">OK</span>`);

    const srcEntries = Object.entries(res.meta_source_counts || {});
    const srcHtml = srcEntries.length
      ? `<div class="detail-section"><div class="detail-section-label">${esc(t("kpi_meta_sources"))}</div><div class="chip-row">${srcEntries.map(([k, v]) => `<span class="chip">${esc(k)} <strong>${esc(v)}</strong></span>`).join("")}</div></div>`
      : "";
    const unidxHtml = (res.unindexed_sample || []).length
      ? `<div class="detail-section"><div class="detail-section-label">${esc(t("kpi_unindexed_list"))}</div><div class="kpi-list-box">${res.unindexed_sample.map((p) => `<div>${esc(p)}</div>`).join("")}</div></div>`
      : "";
    const staleHtml = (res.stale_sample || []).length
      ? `<div class="detail-section"><div class="detail-section-label">${esc(t("kpi_stale_list"))}</div><div class="kpi-list-box">${res.stale_sample.map((p) => `<div>${esc(p)}</div>`).join("")}</div></div>`
      : "";
    const bodyHtml = `
      <div class="kpi-stat-grid">
        <div class="kpi-stat-box"><span class="ks-label">${esc(t("kpi_stat_disk"))}</span><span class="ks-val">${esc(res.disk_total)}</span></div>
        <div class="kpi-stat-box"><span class="ks-label">${esc(t("kpi_stat_indexed"))}</span><span class="ks-val">${esc(res.indexed_count)}</span></div>
        <div class="kpi-stat-box"><span class="ks-label">${esc(t("kpi_stat_unindexed"))}</span><span class="ks-val" style="color:${res.unindexed_count ? "var(--warn)" : "var(--ok)"};">${esc(res.unindexed_count)}</span></div>
        <div class="kpi-stat-box"><span class="ks-label">${esc(t("kpi_stat_stale"))}</span><span class="ks-val" style="color:${res.stale_count ? "var(--err)" : "var(--text)"};">${esc(res.stale_count)}</span></div>
      </div>
      <div class="detail-kv" style="margin-bottom:4px;">
        <div class="dk">${esc(t("kpi_field_path"))}</div><div class="dv">${esc(res.catalog_path || "—")}</div>
        <div class="dk">${esc(t("kpi_field_size"))}</div><div class="dv">${esc(res.catalog_exists ? formatBytes(res.catalog_size) : "—")} · ${esc(formatBytes(res.disk_total_bytes || 0))}</div>
        <div class="dk">${esc(t("kpi_field_mtime"))}</div><div class="dv">${esc(res.catalog_updated || "—")}</div>
      </div>
      ${srcHtml}${unidxHtml}${staleHtml}`;
    const actionsHtml = `
      ${res.unindexed_count > 0 ? `<button type="button" class="btn" id="kpiFilterUnidxBtn">${esc(t("kpi_btn_filter_unindexed"))}</button>` : ""}
      ${res.catalog_exists ? `<button type="button" class="btn" id="kpiRevealCatalogBtn">${esc(t("kpi_btn_reveal_catalog"))}</button>` : ""}
      <button type="button" class="btn" id="kpiRunIndexBtn">${esc(t("kpi_btn_update_index"))}</button>`;
    openKpiModal({
      title,
      subtitle: res.root || "",
      badgesHtml: badges.join(""),
      bodyHtml,
      actionsHtml,
      onBind: (_body, actions) => {
        const fBtn = actions.querySelector("#kpiFilterUnidxBtn");
        if (fBtn) fBtn.onclick = () => filterTreeByValue(kind, "__unindexed__");
        const rBtn = actions.querySelector("#kpiRevealCatalogBtn");
        if (rBtn) rBtn.onclick = () => revealPathWithToast(res.catalog_path);
        const iBtn = actions.querySelector("#kpiRunIndexBtn");
        if (iBtn) {
          iBtn.onclick = () => {
            closeKpiModal();
            $(kind === "lora" ? "loraIndexBtn" : "modelIndexBtn").click();
          };
        }
      },
    });
  }

  async function openMirrorModal(kind, target = "catalog") {
    const res = await api().get_mirror_status(kind, target);
    if (!res || !res.ok) return toast((res && res.error) || t("err_load_mirror"), "err");
    const title = kind === "lora" ? t("kpi_modal_mirror_title_lora") : t("kpi_modal_mirror_title_model");
    const badge = syncBadgeHtml(res.dir_ok, res.workspace && res.workspace.exists, res.synced);
    const canSync = Boolean(res.dir_ok && res.workspace && res.workspace.exists && !res.synced);
    const actionsHtml = canSync ? `<button type="button" class="btn" id="kpiSyncMirrorBtn">${esc(t("kpi_btn_sync_mirror"))}</button>` : "";
    openKpiModal({
      title,
      subtitle: kind === "lora" ? ".pairing_catalog.json" : ".model_catalog.json",
      badgesHtml: badge,
      bodyHtml: renderMirrorCompareHtml(res),
      actionsHtml,
      onBind: (body, actions) => {
        body.querySelectorAll("[data-reveal-path]").forEach((btn) => {
          btn.onclick = () => revealPathWithToast(btn.dataset.revealPath);
        });
        const sBtn = actions.querySelector("#kpiSyncMirrorBtn");
        if (sBtn) {
          sBtn.onclick = async () => {
            const sr = await api().sync_mirror_file(kind, target);
            if (!sr || !sr.ok) return toast(t("kpi_sync_fail", { err: (sr && sr.error) || t("err_unknown") }), "err");
            if (sr.lora_status) { state.loraStatus = sr.lora_status; renderLoraStatus(); }
            if (sr.model_status) { state.modelStatus = sr.model_status; renderModelStatus(); }
            toast(t("kpi_sync_ok", { path: sr.path }), "ok");
            await openMirrorModal(kind, target);
          };
        }
      },
    });
  }

  async function openCategoriesModal() {
    const res = await api().get_categories_overview();
    if (!res || !res.ok) return toast((res && res.error) || t("err_load_categories"), "err");
    const ms = res.mirror_status || {};
    const badge = syncBadgeHtml(ms.dir_ok, ms.workspace && ms.workspace.exists, ms.synced);
    const catRows = (res.categories || []).map((c) => `
      <button type="button" class="cat-rule-row" data-cat-filter="${esc(c.key)}">
        <div class="cat-rule-head">
          <span class="badge badge-info">${esc(c.key)}</span>
          ${c.is_fallback ? `<span class="badge badge-muted">${esc(t("kpi_cats_fallback"))}</span>` : ""}
          <span class="badge badge-accent" style="margin-left:auto;">${esc(c.count)}</span>
        </div>
        <div class="cat-rule-desc">${esc(c.description || "—")}</div>
      </button>`).join("");
    const bodyHtml = `
      ${renderMirrorCompareHtml(ms)}
      <div class="detail-section">
        <div class="detail-section-label">${esc(t("kpi_cats_list_title"))}</div>
        <div class="cat-rule-list">${catRows || `<div class="empty-state">${esc(t("common_no_data"))}</div>`}</div>
      </div>`;
    const canSync = Boolean(ms.dir_ok && ms.workspace && ms.workspace.exists && !ms.synced);
    const actionsHtml = canSync ? `<button type="button" class="btn" id="kpiSyncCatsBtn">${esc(t("kpi_btn_sync_mirror"))}</button>` : "";
    openKpiModal({
      title: t("kpi_modal_cats_title"),
      subtitle: ".categories.json",
      badgesHtml: badge,
      bodyHtml,
      actionsHtml,
      onBind: (body, actions) => {
        body.querySelectorAll("[data-reveal-path]").forEach((btn) => {
          btn.onclick = () => revealPathWithToast(btn.dataset.revealPath);
        });
        body.querySelectorAll("[data-cat-filter]").forEach((btn) => {
          btn.onclick = () => filterTreeByValue("lora", btn.dataset.catFilter);
        });
        const sBtn = actions.querySelector("#kpiSyncCatsBtn");
        if (sBtn) {
          sBtn.onclick = async () => {
            const sr = await api().sync_mirror_file("lora", "categories");
            if (!sr || !sr.ok) return toast(t("kpi_sync_fail", { err: (sr && sr.error) || t("err_unknown") }), "err");
            if (sr.lora_status) { state.loraStatus = sr.lora_status; renderLoraStatus(); }
            toast(t("kpi_sync_ok", { path: sr.path }), "ok");
            await openCategoriesModal();
          };
        }
      },
    });
  }

  async function openModelBasesModal() {
    const res = await api().get_model_base_breakdown();
    if (!res || !res.ok) return toast((res && res.error) || t("err_load_base_models"), "err");
    const items = res.items || [];
    const rowsHtml = items.map((it) => `
      <button type="button" class="cat-rule-row" data-base-filter="${esc(it.base_model)}">
        <div class="cat-rule-head">
          <span class="badge badge-accent">${esc(it.base_model)}</span>
          <span class="mono" style="font-size:11.8px; color:var(--text-muted);">${esc(it.count)} (${esc(it.pct)}%)</span>
          <span class="mono" style="margin-left:auto; font-size:11.8px; color:var(--text-dim);">${esc(formatBytes(it.bytes))}</span>
        </div>
        <div class="bm-bar-track"><div class="bm-bar-fill" style="width:${Math.max(2, it.pct)}%;"></div></div>
      </button>`).join("");
    openKpiModal({
      title: t("kpi_modal_bases_title"),
      subtitle: t("kpi_bases_summary", { bases: items.length, count: res.total_count || 0, size: formatBytes(res.total_bytes || 0) }),
      bodyHtml: `<div class="field-hint" style="margin-bottom:8px;">${esc(t("kpi_bases_hint"))}</div><div class="cat-rule-list" style="max-height:360px;">${rowsHtml || `<div class="empty-state">${esc(t("common_no_data"))}</div>`}</div>`,
      onBind: (body) => {
        body.querySelectorAll("[data-base-filter]").forEach((btn) => {
          btn.onclick = () => filterTreeByValue("model", btn.dataset.baseFilter);
        });
      },
    });
  }

  async function loadTree(kind) {
    const res = await api().get_directory_tree(kind);
    if (!res.ok) {
      state.trees[kind] = null;
      renderTree(kind);
      toast(res.error || t("err_load_tree"), "warn");
      return false;
    }
    state.trees[kind] = res;
    const validRels = new Set(collectTreeFilePaths(res.children || []));
    for (const rp of Array.from(state.treeSelected[kind])) {
      if (!validRels.has(rp)) state.treeSelected[kind].delete(rp);
    }
    const validDirs = new Set(collectTreeDirPaths(res.children || []));
    for (const dp of Array.from(state.treeExpanded[kind])) {
      if (!validDirs.has(dp)) state.treeExpanded[kind].delete(dp);
    }
    renderTree(kind);
    return true;
  }

  async function refreshToolView(kind) {
    const isLora = kind === "lora";
    const btn = $(isLora ? "loraRefreshBtn" : "modelRefreshBtn");
    if (btn && btn.disabled) return;
    if (btn) {
      btn.disabled = true;
      btn.classList.add("is-spinning");
    }
    try {
      const rollbackPanel = $(isLora ? "panel-lora-rollback" : "panel-model-rollback");
      const shouldRefreshRollback = Boolean(
        state.rollback[kind] || (rollbackPanel && rollbackPanel.classList.contains("active"))
      );
      const tasks = [
        api().refresh_statuses(),
        loadTree(kind),
      ];
      if (shouldRefreshRollback) {
        tasks.push(loadRollbackPreview(kind));
      }
      const [statusRes, treeOk, rollbackOk = true] = await Promise.all(tasks);
      if (statusRes && statusRes.ok) {
        if (isLora) {
          state.loraStatus = statusRes.lora_status;
          renderLoraStatus();
        } else {
          state.modelStatus = statusRes.model_status;
          renderModelStatus();
        }
        if (treeOk && rollbackOk) {
          toast(t("toast_refreshed"), "ok");
        }
      } else {
        toast((statusRes && statusRes.error) || t("err_refresh_failed"), "err");
      }
    } catch (err) {
      toast(String(err || t("err_refresh_failed")), "err");
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.classList.remove("is-spinning");
      }
    }
  }

  function setAllTreeDirs(kind, open) {
    const box = $(kind === "lora" ? "loraTreeContainer" : "modelTreeContainer");
    if (!box) return;
    const expanded = state.treeExpanded[kind];
    box.querySelectorAll(".tree-dir").forEach((el) => {
      el.classList.toggle("open", open);
      const relPath = el.dataset.treeDir;
      if (!relPath) return;
      if (open) expanded.add(relPath);
      else expanded.delete(relPath);
    });
  }

  // ------------------------------------------------------------------
  // Logs & Background Task Polling
  // ------------------------------------------------------------------
  function classifyLogLine(line) {
    if (/\[(Error|Failed|Conflict|Missing|SHA-256 Changed|Semantic Changed|异常|错误)\]/i.test(line)) return "log-line-err";
    if (/\[(Warning|Skipped|Skip|Fallback|Stopped|Stop Requested|Changed|提示|警告)\]/i.test(line)) return "log-line-warn";
    if (/\[(Done|Moved|OK|Synced|Open WebUI|Mirror|Status|完成|成功)\]|^Done\./i.test(line)) return "log-line-ok";
    if (/\[(Indexing|Hashing|Scanning|Duplicate|Fast|Verify|Dry-Run)\]/i.test(line)) return "log-line-info";
    return "";
  }

  function renderLogs(tool) {
    const tState = state.tasks[tool];
    const box = $(tool === "lora" ? "loraLogBox" : "modelLogBox");
    if (!box) return;
    if (!tState.lines.length) {
      box.innerHTML = `<span class="log-line-dim">${esc(t("common_log_empty"))}</span>`;
      return;
    }
    const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
    box.innerHTML = tState.lines
      .map((line) => {
        const cls = classifyLogLine(line);
        return cls ? `<div class="${cls}">${esc(line)}</div>` : `<div>${esc(line)}</div>`;
      })
      .join("");
    if (atBottom) box.scrollTop = box.scrollHeight;
  }

  function setToolBusy(tool, running, stopping = false, elapsed = null) {
    const tState = state.tasks[tool];
    tState.running = running;
    tState.stopping = stopping;
    const isLora = tool === "lora";
    $(isLora ? "navDotLora" : "navDotModel").classList.toggle("running", running);
    const badge = $(isLora ? "loraRunningBadge" : "modelRunningBadge");
    const stopBtn = $(isLora ? "loraStopBtn" : "modelStopBtn");
    const actionIds = isLora
      ? ["loraIndexBtn", "loraPreviewBtn", "loraOrganizeBtn", "loraRollbackUndoBtn"]
      : ["modelIndexBtn", "modelVerifyBtn", "modelPreviewBtn", "modelOrganizeBtn", "modelRollbackUndoBtn"];
    actionIds.forEach((id) => {
      const el = $(id);
      if (!el) return;
      if (id.endsWith("RollbackUndoBtn") && !running) {
        const rb = state.rollback[tool];
        el.disabled = !rb || !rb.has_manifest;
      } else {
        el.disabled = running;
      }
    });
    const treeReindexBtn = $(isLora ? "loraTreeReindexBtn" : "modelTreeReindexBtn");
    if (treeReindexBtn) treeReindexBtn.disabled = running;
    const detailReindexBtn = $("detailReindexBtn");
    if (detailReindexBtn && state.detailKind === tool) detailReindexBtn.disabled = running;
    stopBtn.classList.toggle("hidden", !running);
    stopBtn.disabled = stopping;
    stopBtn.innerHTML = `${ico("stop", "ico-sm")}<span>${esc(stopping ? t("common_stopping") : t("common_stop"))}</span>`;
    if (running) {
      badge.classList.remove("hidden", "badge-info", "badge-warn");
      badge.classList.add(stopping ? "badge-warn" : "badge-info");
      badge.textContent = `${stopping ? t("common_stopping") : t("common_running")}${elapsed != null ? ` · ${elapsed}s` : ""}`;
    } else {
      badge.classList.add("hidden");
      badge.textContent = "";
    }
  }

  function updateProgressUI(tool, running, progress = null, finishedStatus = "") {
    const isLora = tool === "lora";
    const wrap = $(isLora ? "loraProgressWrap" : "modelProgressWrap");
    const label = $(isLora ? "loraProgressLabel" : "modelProgressLabel");
    const pctEl = $(isLora ? "loraProgressPct" : "modelProgressPct");
    const fill = $(isLora ? "loraProgressFill" : "modelProgressFill");
    if (!wrap || !label || !pctEl || !fill) return;
    if (!running && !finishedStatus) {
      wrap.classList.add("hidden");
      return;
    }
    wrap.classList.remove("hidden");
    const p = progress || {};
    const total = Number(p.total || 0);
    const cur = Number(p.current || 0);
    if (!running) {
      fill.classList.remove("indeterminate");
      fill.style.width = finishedStatus === "done" ? "100%" : `${total > 0 ? Math.round((cur / total) * 100) : 0}%`;
      if (finishedStatus === "done" && total > 0) {
        label.textContent = t("common_progress_done", { total });
        pctEl.textContent = "100%";
      } else if (finishedStatus === "stopped") {
        label.textContent = t("common_task_stopped");
        pctEl.textContent = total > 0 ? `${Math.round((cur / total) * 100)}%` : "";
      } else {
        wrap.classList.add("hidden");
      }
      return;
    }
    if (total > 0) {
      const pct = Math.max(0, Math.min(100, Math.round((cur / total) * 100)));
      fill.classList.remove("indeterminate");
      fill.style.width = `${pct}%`;
      label.textContent = t("common_progress_item", { cur, total, item: p.item || "…" });
      pctEl.textContent = `${pct}%`;
    } else {
      fill.classList.add("indeterminate");
      label.textContent = t("common_progress_preparing");
      pctEl.textContent = "";
    }
  }

  function startTaskPolling(tool, taskId, action) {
    const tState = state.tasks[tool];
    if (tState.timer) clearInterval(tState.timer);
    tState.id = taskId;
    tState.cursor = 0;
    tState.action = action;
    tState.lines = [];
    renderLogs(tool);
    switchSubtab(`${tool}-log`);
    setToolBusy(tool, true, false, 0);
    updateProgressUI(tool, true, null);

    const metaEl = $(tool === "lora" ? "loraLogMeta" : "modelLogMeta");
    let pollInFlight = false;
    const poll = async () => {
      if (pollInFlight || tState.id !== taskId) return;
      pollInFlight = true;
      try {
        const res = await api().poll_task(taskId, tState.cursor);
        if (!res.ok || tState.id !== taskId) return;
        if (typeof res.cursor === "number" && res.cursor < tState.cursor) return;
        if (res.lines && res.lines.length) {
          tState.lines.push(...res.lines);
          if (tState.lines.length > 3000) tState.lines.splice(0, tState.lines.length - 3000);
          tState.cursor = res.cursor;
          renderLogs(tool);
        }
        metaEl.textContent = `${action} · ${t("common_elapsed")} ${res.elapsed}s`;
        if (res.status === "running") {
          setToolBusy(tool, true, res.stopping, res.elapsed);
          updateProgressUI(tool, true, res.progress);
          return;
        }
        clearInterval(tState.timer);
        tState.timer = null;
        setToolBusy(tool, false);
        updateProgressUI(tool, false, res.progress, res.status);

        if (res.result && res.result.lora_status) {
          state.loraStatus = res.result.lora_status;
          renderLoraStatus();
          if (state.trees.lora) loadTree("lora");
          if (action === "organize" || action === "undo" || state.rollback.lora) loadRollbackPreview("lora");
        }
        if (res.result && res.result.model_status) {
          state.modelStatus = res.result.model_status;
          renderModelStatus();
          if (state.trees.model) loadTree("model");
          if (action === "organize" || action === "undo" || state.rollback.model) loadRollbackPreview("model");
        }
        if (res.result && res.result.report) {
          const r = res.result.report;
          toast(t("model_verify_summary", {
            ok: r.ok.length,
            miss: r.missing_on_disk.length,
            unidx: r.unindexed_on_disk.length,
            sha: r.sha256_changed.length,
            sem: r.semantic_changed.length,
          }), (r.sha256_changed.length || r.semantic_changed.length || r.missing_on_disk.length) ? "warn" : "ok");
        } else if (res.status === "done") {
          toast(t("common_task_done"), "ok");
        } else if (res.status === "stopped") {
          toast(t("common_task_stopped"), "warn");
        } else if (res.status === "error") {
          toast(`${t("common_task_error")}: ${res.error}`, "err");
        }
      } catch (_err) {
        // Keep polling on transient UI errors
      } finally {
        pollInFlight = false;
      }
    };
    poll();
    tState.timer = setInterval(poll, 260);
  }

  // ------------------------------------------------------------------
  // Settings & Base Models
  // ------------------------------------------------------------------
  const CFG_FIELD_MAP = [
    ["LORA_DIR", "cfgLoraDir"],
    ["MODEL_DIR", "cfgModelDir"],
    ["LLM_URL", "cfgLlmUrl"],
    ["LLM_MODEL", "cfgLlmModel"],
    ["LLM_TIMEOUT_SEC", "cfgLlmTimeout"],
    ["CIVITAI_API_KEY", "cfgCivitaiKey"],
  ];

  function refreshSettingsDirtyState() {
    let dirtyCount = 0;
    for (const [key, inputId] of CFG_FIELD_MAP) {
      const inp = $(inputId);
      const saved = String(state.config[key] || "").trim();
      const cur = inp ? inp.value.trim() : "";
      const isDirty = cur !== saved;
      if (isDirty) dirtyCount += 1;
      if (inp) inp.classList.toggle("input-dirty", isDirty);
      const tag = document.querySelector(`[data-dirty-tag="${key}"]`);
      if (tag) tag.classList.toggle("hidden", !isDirty);
    }
    state.settingsDirty = dirtyCount > 0;
    const badge = $("cfgUnsavedBadge");
    const saveBtn = $("cfgSaveBtn");
    const revertBtn = $("cfgRevertBtn");
    if (badge) {
      badge.classList.toggle("hidden", dirtyCount === 0);
      if (dirtyCount > 0) badge.textContent = t("settings_unsaved_badge", { n: dirtyCount });
    }
    if (saveBtn) saveBtn.classList.toggle("btn-dirty", dirtyCount > 0);
    if (revertBtn) revertBtn.classList.toggle("hidden", dirtyCount === 0);
  }

  function populateSettings() {
    $("cfgLoraDir").value = state.config.LORA_DIR || "";
    $("cfgModelDir").value = state.config.MODEL_DIR || "";
    $("cfgLlmUrl").value = state.config.LLM_URL || "";
    $("cfgLlmModel").value = state.config.LLM_MODEL || "";
    $("cfgLlmTimeout").value = state.config.LLM_TIMEOUT_SEC || "";
    $("cfgCivitaiKey").value = state.config.CIVITAI_API_KEY || "";
    if (!$("wizLoraDir").value) $("wizLoraDir").value = state.config.LORA_DIR || "";
    refreshSettingsDirtyState();
    renderSidebarPills();
    renderBaseModels();
    renderInfoGrid();
  }

  function renderBaseModels() {
    const customBox = $("bmCustomList");
    const custom = state.baseModels.custom || [];
    if (!custom.length) {
      customBox.innerHTML = `<div class="field-hint">${esc(t("settings_base_empty"))}</div>`;
    } else {
      customBox.innerHTML = custom.map((item) => {
        const alText = (item.aliases || []).length ? ` <span class="badge badge-muted">${esc(item.aliases.join(", "))}</span>` : "";
        return `<div class="bm-row">
          <div><strong>${esc(item.name)}</strong>${alText}</div>
          <button type="button" class="btn btn-icon btn-sm btn-ghost btn-ghost-danger" data-remove-bm="${esc(item.name)}" title="${esc(t("settings_base_remove"))}" aria-label="${esc(t("settings_base_remove"))}">${ico("trash", "ico-sm")}</button>
        </div>`;
      }).join("");
      customBox.querySelectorAll("[data-remove-bm]").forEach((btn) => {
        btn.onclick = async () => {
          const name = btn.dataset.removeBm;
          const res = await api().remove_custom_base_model(name);
          if (res.ok) {
            state.baseModels = res.base_models;
            renderBaseModels();
            toast(t("settings_base_removed", { name }), "ok");
          } else {
            toast(res.error || t("err_generic"), "err");
          }
        };
      });
    }
    const builtins = state.baseModels.builtin || [];
    const metaMap = state.baseModels.builtin_meta || {};
    const box = $("bmBuiltinChips");
    box.innerHTML = builtins
      .map((b) => {
        const isMod = Boolean(metaMap[b] && metaMap[b].overridden);
        return `<button type="button" class="chip chip-btn ${isMod ? "input-dirty" : ""}" data-builtin-bm="${esc(b)}" title="${esc(t("settings_base_builtin_tip"))}">${esc(b)}${isMod ? " *" : ""}</button>`;
      })
      .join("");
    box.querySelectorAll("[data-builtin-bm]").forEach((btn) => {
      btn.onclick = () => openBuiltinBaseModelModal(btn.dataset.builtinBm);
    });
  }

  function formatBmApiError(res) {
    if (!res) return t("err_generic");
    switch (res.error_code) {
      case "empty_name":
        return t("settings_base_builtin_err_empty_name");
      case "empty_alias":
        return t("settings_base_builtin_err_empty_alias");
      case "dup_name":
        return t("settings_base_builtin_err_dup_name", { val: res.value || "", target: res.conflict_with || "" });
      case "dup_alias_self":
        return t("settings_base_builtin_err_dup_self", { val: res.value || "" });
      case "dup_alias_other":
        return t("settings_base_builtin_err_dup_other", { val: res.value || "", target: res.conflict_with || "" });
      default:
        return res.error || t("err_generic");
    }
  }

  function collectOtherBaseModelMaps(currentName) {
    const curLow = String(currentName || "").toLowerCase();
    const otherNames = new Map();
    const otherAliases = new Map();
    for (const b of state.baseModels.builtin || []) {
      if (b.toLowerCase() === curLow) continue;
      otherNames.set(b.toLowerCase(), b);
      for (const a of (state.baseModels.builtin_aliases || {})[b] || []) {
        if (!otherAliases.has(a.toLowerCase())) otherAliases.set(a.toLowerCase(), b);
      }
    }
    for (const c of state.baseModels.custom || []) {
      const cname = String((c && c.name) || "").trim();
      if (!cname) continue;
      otherNames.set(cname.toLowerCase(), cname);
      if (!otherAliases.has(cname.toLowerCase())) otherAliases.set(cname.toLowerCase(), cname);
      for (const a of (c && c.aliases) || []) {
        const clean = String(a || "").trim().toLowerCase();
        if (clean && !otherAliases.has(clean)) otherAliases.set(clean, cname);
      }
    }
    return { otherNames, otherAliases };
  }

  function openBuiltinBaseModelModal(name) {
    const aliasesMap = state.baseModels.builtin_aliases || {};
    const meta = (state.baseModels.builtin_meta || {})[name] || {};
    const draftAliases = [...(Array.isArray(aliasesMap[name]) ? aliasesMap[name] : [])];
    const { otherNames, otherAliases } = collectOtherBaseModelMaps(name);

    const isMod = Boolean(meta.overridden);
    const badgesHtml = `<span class="badge badge-accent" id="bmModalCountBadge">${esc(t("settings_base_builtin_alias_count", { n: draftAliases.length }))}</span>` +
      (isMod ? `<span class="badge badge-warn">${esc(t("settings_base_builtin_overridden"))}</span>` : "");

    const bodyHtml = `
      <div class="field" style="margin-bottom:10px;">
        <label class="field-label">${esc(t("settings_base_builtin_name"))}</label>
        <div class="input-row">
          <input class="input mono" id="bmEditNameInput" value="${esc(name)}" spellcheck="false" autocomplete="off" />
          <button type="button" class="btn btn-icon btn-sm" id="bmModalCopyNameBtn" title="${esc(t("settings_base_builtin_copy_name"))}" aria-label="${esc(t("settings_base_builtin_copy_name"))}">${ico("copy", "ico-sm")}</button>
        </div>
      </div>
      <div class="detail-section">
        <div class="detail-section-label">${esc(t("settings_base_builtin_aliases_label"))}</div>
        <div class="bm-alias-edit-list" id="bmAliasEditList"></div>
      </div>
      <div class="detail-section">
        <div class="detail-section-label">${esc(t("settings_base_builtin_add_label"))}</div>
        <div class="input-row">
          <input class="input mono" id="bmAddAliasInput" placeholder="${esc(t("settings_base_builtin_add_ph"))}" spellcheck="false" autocomplete="off" />
          <button type="button" class="btn btn-icon btn-sm" id="bmAddAliasBtn" title="${esc(t("settings_base_builtin_add_btn"))}" aria-label="${esc(t("settings_base_builtin_add_btn"))}">${ico("plus", "ico-sm")}</button>
        </div>
      </div>
      <div class="bm-validation-err hidden" id="bmModalError"></div>`;

    const actionsHtml =
      (isMod ? `<button type="button" class="btn btn-danger" id="bmModalResetBtn">${esc(t("settings_base_builtin_reset"))}</button>` : "") +
      `<button type="button" class="btn btn-primary" id="bmModalSaveBtn">${esc(t("settings_base_builtin_save"))}</button>`;

    openKpiModal({
      title: name,
      subtitle: t("settings_base_builtin_modal_sub"),
      badgesHtml,
      bodyHtml,
      actionsHtml,
      onBind: (body, actions) => {
        const nameInput = body.querySelector("#bmEditNameInput");
        const listEl = body.querySelector("#bmAliasEditList");
        const addInput = body.querySelector("#bmAddAliasInput");
        const addBtn = body.querySelector("#bmAddAliasBtn");
        const errBox = body.querySelector("#bmModalError");
        const countBadge = $("bmModalCountBadge");
        const saveBtn = actions.querySelector("#bmModalSaveBtn");
        const resetBtn = actions.querySelector("#bmModalResetBtn");
        const copyNameBtn = body.querySelector("#bmModalCopyNameBtn");

        const showErr = (msg) => {
          if (!msg) {
            errBox.textContent = "";
            errBox.classList.add("hidden");
          } else {
            errBox.textContent = msg;
            errBox.classList.remove("hidden");
          }
        };

        const validateDraft = (candidateName, candidateAliases) => {
          const cleanName = String(candidateName || "").trim();
          if (!cleanName) return t("settings_base_builtin_err_empty_name");
          if (otherNames.has(cleanName.toLowerCase())) {
            return t("settings_base_builtin_err_dup_name", { val: cleanName, target: otherNames.get(cleanName.toLowerCase()) });
          }
          const seen = new Set();
          for (const rawA of candidateAliases) {
            const a = String(rawA || "").trim();
            if (!a) return t("settings_base_builtin_err_empty_alias");
            const low = a.toLowerCase();
            if (seen.has(low)) return t("settings_base_builtin_err_dup_self", { val: a });
            seen.add(low);
            if (otherAliases.has(low)) {
              return t("settings_base_builtin_err_dup_other", { val: a, target: otherAliases.get(low) });
            }
          }
          return "";
        };

        const renderAliasRows = () => {
          if (countBadge) {
            countBadge.textContent = t("settings_base_builtin_alias_count", { n: draftAliases.length });
          }
          if (!draftAliases.length) {
            listEl.innerHTML = `<div class="field-hint">${esc(t("settings_base_builtin_aliases_empty"))}</div>`;
            return;
          }
          listEl.innerHTML = draftAliases.map((a, idx) => `
            <div class="bm-alias-edit-row">
              <input class="input mono" data-bm-alias-idx="${idx}" value="${esc(a)}" spellcheck="false" autocomplete="off" />
              <button type="button" class="btn btn-icon btn-sm btn-ghost" data-bm-alias-copy="${idx}" title="${esc(t("common_copy"))}" aria-label="${esc(t("common_copy"))}">${ico("copy", "ico-sm")}</button>
              <button type="button" class="btn btn-icon btn-sm btn-ghost btn-ghost-danger" data-bm-alias-rm="${idx}" title="${esc(t("settings_base_remove"))}" aria-label="${esc(t("settings_base_remove"))}">${ico("trash", "ico-sm")}</button>
            </div>`).join("");

          listEl.querySelectorAll("[data-bm-alias-idx]").forEach((inp) => {
            inp.oninput = () => {
              const i = Number(inp.dataset.bmAliasIdx);
              draftAliases[i] = inp.value;
              showErr(validateDraft(nameInput.value, draftAliases));
            };
          });
          listEl.querySelectorAll("[data-bm-alias-copy]").forEach((btn) => {
            btn.onclick = async () => {
              const val = String(draftAliases[Number(btn.dataset.bmAliasCopy)] || "").trim();
              if (!val) return;
              const res = await api().copy_to_clipboard(val);
              if (res && res.ok) { flashCopied(btn); toast(t("common_copied"), "ok"); }
              else toast(t("toast_copy_fail"), "err");
            };
          });
          listEl.querySelectorAll("[data-bm-alias-rm]").forEach((btn) => {
            btn.onclick = () => {
              draftAliases.splice(Number(btn.dataset.bmAliasRm), 1);
              renderAliasRows();
              showErr(validateDraft(nameInput.value, draftAliases));
            };
          });
        };

        const addNewAliasesFromInput = () => {
          const raw = (addInput.value || "").replaceAll("，", ",");
          const parts = raw.split(",").map((s) => s.trim()).filter(Boolean);
          if (!parts.length) {
            toast(t("toast_input_empty"), "warn");
            return;
          }
          const testList = [...draftAliases];
          for (const p of parts) {
            const dupMsg = validateDraft(nameInput.value || name, [...testList, p]);
            if (dupMsg) {
              showErr(dupMsg);
              return;
            }
            testList.push(p);
          }
          draftAliases.splice(0, draftAliases.length, ...testList);
          addInput.value = "";
          renderAliasRows();
          showErr(validateDraft(nameInput.value, draftAliases));
          listEl.scrollTop = listEl.scrollHeight;
        };

        if (copyNameBtn) {
          copyNameBtn.onclick = async () => {
            const val = (nameInput.value || "").trim() || name;
            const res = await api().copy_to_clipboard(val);
            if (res && res.ok) { flashCopied(copyNameBtn); toast(t("common_copied"), "ok"); }
            else toast(t("toast_copy_fail"), "err");
          };
        }
        nameInput.oninput = () => showErr(validateDraft(nameInput.value, draftAliases));
        addBtn.onclick = addNewAliasesFromInput;
        addInput.onkeydown = (e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            addNewAliasesFromInput();
          }
        };

        saveBtn.onclick = async () => {
          // If the user typed a pending alias without clicking Add, validate and include it.
          const pendingRaw = (addInput.value || "").replaceAll("，", ",");
          const pendingParts = pendingRaw.split(",").map((s) => s.trim()).filter(Boolean);
          const finalAliases = [...draftAliases.map((s) => String(s || "").trim()), ...pendingParts];
          const finalName = String(nameInput.value || "").trim();
          const localErr = validateDraft(finalName, finalAliases);
          if (localErr) {
            showErr(localErr);
            return;
          }
          saveBtn.disabled = true;
          try {
            const res = await api().save_builtin_base_model(name, finalName, finalAliases);
            if (!res || !res.ok) {
              showErr(formatBmApiError(res));
              return;
            }
            state.baseModels = res.base_models;
            renderBaseModels();
            toast(t("settings_base_builtin_saved", { name: res.saved_name || finalName }), "ok");
            closeKpiModal();
          } finally {
            saveBtn.disabled = false;
          }
        };

        if (resetBtn) {
          resetBtn.onclick = async () => {
            const ok = await confirmDialog(
              t("settings_base_builtin_reset_title"),
              t("settings_base_builtin_reset_body", { name })
            );
            if (!ok) return;
            const res = await api().reset_builtin_base_model(name);
            if (!res || !res.ok) {
              showErr(formatBmApiError(res));
              return;
            }
            state.baseModels = res.base_models;
            renderBaseModels();
            toast(t("settings_base_builtin_reset_done", { name: res.restored_name || name }), "ok");
            closeKpiModal();
          };
        }

        renderAliasRows();
      },
    });
  }

  function renderInfoGrid() {
    const p = state.paths || {};
    const info = state.appInfo || {};
    const schemaText = (info.lora_schema_version || info.model_schema_version)
      ? `LoRA v${info.lora_schema_version || "?"} / Model v${info.model_schema_version || "?"}`
      : "—";
    const rows = [
      [t("settings_info_version"), info.version ? `v${info.version}` : "—", null],
      [t("settings_info_schema"), schemaText, null],
      [t("settings_info_mode"), state.mode === "repo" ? t("mode_repo") : t("mode_standalone"), null],
      [t("settings_info_app"), p.app_dir, p.app_dir],
      [t("settings_info_cfg"), p.shared_config, p.config_dir],
      [t("settings_info_lora_ws"), p.lora_workspace, p.lora_workspace],
      [t("settings_info_model_ws"), p.model_workspace, p.model_workspace],
      [t("settings_info_wiz_ws"), p.wizard_workspace, p.wizard_workspace],
      [t("settings_info_repo"), info.repo_url, null],
    ];
    $("settingsInfoGrid").innerHTML = rows.map(([k, v, openPath]) => `
      <div class="info-key">${esc(k)}</div>
      <div class="info-val">${esc(v || "—")}</div>
      <div>${openPath ? `<button type="button" class="btn btn-icon btn-sm btn-ghost" data-open-path="${esc(openPath)}" title="${esc(t("common_open_dir"))}" aria-label="${esc(t("common_open_dir"))}">${ico("folderOpen", "ico-sm")}</button>` : ""}</div>
    `).join("");
    $("settingsInfoGrid").querySelectorAll("[data-open-path]").forEach((btn) => {
      btn.onclick = () => openFolderWithToast(btn.dataset.openPath);
    });
  }

  // ------------------------------------------------------------------
  // Workflow Profile Wizard
  // ------------------------------------------------------------------
  function updateLoraRouteSuggestions() {
    const dl = $("wizLoraRouteSuggestions");
    const opts = new Set(["*"]);
    (state.wizard.loraRoutes.base_models || []).forEach((b) => opts.add(b));
    (state.wizard.loraRoutes.folders || []).forEach((f) => opts.add(f));
    dl.innerHTML = Array.from(opts).map((v) => `<option value="${esc(v)}"></option>`).join("");
  }

  function normTok(s) {
    return String(s || "").toLowerCase().replace(/[^a-z0-9]/g, "");
  }

  function routeMatchesUpstream(upstream, route) {
    const u = normTok(upstream);
    const r = normTok(route);
    return Boolean(u && r && (u.includes(r) || r.includes(u)));
  }

  function guessDefaultRoute(lora) {
    const baseModels = state.wizard.loraRoutes.base_models || [];
    const folders = state.wizard.loraRoutes.folders || [];
    if (lora.upstream_model) {
      const bmHit = baseModels.find((b) => routeMatchesUpstream(lora.upstream_model, b));
      if (bmHit) return bmHit;
      const fldHit = folders.find((f) => routeMatchesUpstream(lora.upstream_model, f));
      if (fldHit) return fldHit;
    }
    if (lora.lora_folder) return lora.lora_folder;
    return "";
  }

  function snapshotCurrentProfile() {
    const c = state.wizard.candidates || { load_model: [], load_clip: [], load_vae: [] };
    return {
      profile_name: $("wizProfileName").value,
      desc: $("wizDesc").value,
      workflow_path: $("wizContainerPath").value,
      candidates: state.wizard.candidates,
      posSelected: new Set(state.wizard.posSelected),
      negSelected: new Set(state.wizard.negSelected),
      posManual: [...state.wizard.posManual],
      negManual: [...state.wizard.negManual],
      latentSelected: new Set(state.wizard.latentSelected),
      latentPins: JSON.parse(JSON.stringify(state.wizard.latentPins || {})),
      latentManual: [...state.wizard.latentManual],
      outputSelected: new Set(state.wizard.outputSelected),
      outputManual: [...state.wizard.outputManual],
      loadImageSelected: new Set(state.wizard.loadImageSelected),
      loadImageManual: [...state.wizard.loadImageManual],
      samplers: JSON.parse(JSON.stringify(state.wizard.samplers || [])),
      loras: JSON.parse(JSON.stringify(state.wizard.loras || [])),
      load_model: JSON.parse(JSON.stringify(c.load_model || [])),
      load_clip: JSON.parse(JSON.stringify(c.load_clip || [])),
      load_vae: JSON.parse(JSON.stringify(c.load_vae || [])),
      include_loaders: $("wizIncludeLoadersChk").checked,
      extra_lines: [...(state.wizard.extra_lines || [])],
      renderedBlock: state.wizard.lastBlock || "",
    };
  }

  function loadProfileIntoEditor(p) {
    state.wizard.loaded = true;
    state.wizard.candidates = p.candidates || {
      positive: [], negative: [], other_prompts: [],
      latents: [], outputs: [], load_images: [],
      samplers: [], loras: [],
      load_model: p.load_model || [],
      load_clip: p.load_clip || [],
      load_vae: p.load_vae || [],
    };
    state.wizard.posSelected = new Set(p.posSelected || []);
    state.wizard.negSelected = new Set(p.negSelected || []);
    state.wizard.posManual = [...(p.posManual || [])];
    state.wizard.negManual = [...(p.negManual || [])];
    state.wizard.latentSelected = new Set(p.latentSelected || []);
    state.wizard.latentPins = JSON.parse(JSON.stringify(p.latentPins || {}));
    state.wizard.latentManual = [...(p.latentManual || [])];
    state.wizard.outputSelected = new Set(p.outputSelected || []);
    state.wizard.outputManual = [...(p.outputManual || [])];
    state.wizard.loadImageSelected = new Set(p.loadImageSelected || []);
    state.wizard.loadImageManual = [...(p.loadImageManual || [])];
    state.wizard.samplers = JSON.parse(JSON.stringify(p.samplers || []));
    state.wizard.loras = JSON.parse(JSON.stringify(p.loras || []));
    state.wizard.extra_lines = [...(p.extra_lines || [])];
    state.wizard.lastBlock = p.renderedBlock || "";

    $("wizProfileName").value = p.profile_name || "";
    $("wizDesc").value = p.desc || "";
    $("wizContainerPath").value = p.workflow_path || "";
    $("wizIncludeLoadersChk").checked = Boolean(p.include_loaders);

    const extraNote = $("wizExtraLinesNote");
    if (extraNote) {
      if (state.wizard.extra_lines.length) {
        extraNote.textContent = t("wizard_extra_lines_note", { n: state.wizard.extra_lines.length });
        extraNote.classList.remove("hidden");
      } else {
        extraNote.classList.add("hidden");
      }
    }

    $("wizEmptyState").style.display = "none";
    $("wizEditorBody").style.display = "block";
    renderWizardLists();
  }

  function buildPayloadFromProfile(p) {
    const latentTokens = Array.from(p.latentSelected || []).map((nid) => {
      const pin = (p.latentPins || {})[nid];
      if (pin && pin.enabled && pin.w && pin.h) return `${nid}:${pin.w}x${pin.h}`;
      return nid;
    });
    const c = p.candidates || {};
    return {
      profile_name: p.profile_name,
      desc: p.desc,
      workflow_path: p.workflow_path,
      positive_entries: [...Array.from(p.posSelected || []), ...(p.posManual || [])],
      negative_entries: [...Array.from(p.negSelected || []), ...(p.negManual || [])],
      latent_id: [...latentTokens, ...(p.latentManual || [])].join(", "),
      output_ids: [...Array.from(p.outputSelected || []), ...(p.outputManual || [])],
      load_image_ids: [...Array.from(p.loadImageSelected || []), ...(p.loadImageManual || [])],
      sampler_entries: (p.samplers || []).filter((s) => s.enabled).map((s) => ({
        node_id: s.node_id,
        alias: s.alias,
        desc: s.desc,
        params: s.params || {},
      })),
      lora_entries: (p.loras || []).filter((l) => l.enabled && (l.route || "").trim()),
      load_model: c.load_model || p.load_model || [],
      load_clip: c.load_clip || p.load_clip || [],
      load_vae: c.load_vae || p.load_vae || [],
      include_loaders: Boolean(p.include_loaders),
      extra_lines: p.extra_lines || [],
    };
  }

  function getAllRenderedText() {
    return state.wizard.profiles
      .map((p) => p.renderedBlock || "")
      .filter(Boolean)
      .join("\n\n");
  }

  function highlightProfileValue(val) {
    if (!val) return "";
    // Split inline "| note" tail first so comments stay cleanly colored.
    const pipeIdx = val.indexOf("|");
    let main = pipeIdx >= 0 ? val.slice(0, pipeIdx) : val;
    const note = pipeIdx >= 0 ? val.slice(pipeIdx) : "";

    let mainHtml = esc(main);
    // Highlight parenthesized sampler parameters: (steps=8, cfg=1.0)
    mainHtml = mainHtml.replace(/\(([^)]+)\)/g, (_m, inner) => {
      const coloredInner = inner.replace(
        /([A-Za-z_][A-Za-z0-9_]*)(=)([^,;]+)/g,
        `<span class="hl-key">$1</span><span class="hl-eq">$2</span><span class="hl-param">$3</span>`
      );
      return `<span class="hl-punct">(</span>${coloredInner}<span class="hl-punct">)</span>`;
    });
    // Highlight node_id:key tokens like "818:text_a" or "197:1024x1568"
    mainHtml = mainHtml.replace(
      /(^|\s|, )([0-9]+)(:)([A-Za-z_][A-Za-z0-9_]*|[0-9]+x[0-9]+)/g,
      `$1<span class="hl-param">$2</span><span class="hl-punct">$3</span><span class="hl-route">$4</span>`
    );
    // Highlight route/alias:node_id tokens like "Krea2/:870" or "main:8"
    mainHtml = mainHtml.replace(
      /(^|\s|, )([^,:()\s]+)(:)([0-9]+(?:\.[A-Za-z0-9_]+|x[0-9]+)?)/g,
      `$1<span class="hl-route">$2</span><span class="hl-punct">$3</span><span class="hl-param">$4</span>`
    );

    const noteHtml = note ? `<span class="hl-note">${esc(note)}</span>` : "";
    return `${mainHtml}${noteHtml}`;
  }

  function highlightProfileBlock(text) {
    if (!text) return "";
    return String(text).split(/\r?\n/).map((line) => {
      const trimmed = line.trim();
      if (!trimmed) return "";
      const low = trimmed.toLowerCase();
      if (low === "=== start ===" || low === "=== end ===") {
        return `<span class="hl-marker">${esc(line)}</span>`;
      }
      if (/^\[[^\[\]]+\]$/.test(trimmed)) {
        return `<span class="hl-section">${esc(line)}</span>`;
      }
      if (trimmed.startsWith("#") || trimmed.startsWith(";")) {
        return `<span class="hl-comment">${esc(line)}</span>`;
      }
      const eqIdx = line.indexOf("=");
      if (eqIdx > 0) {
        const keyPart = line.slice(0, eqIdx);
        const valPart = line.slice(eqIdx + 1);
        return `<span class="hl-key">${esc(keyPart)}</span><span class="hl-eq">=</span><span class="hl-val">${highlightProfileValue(valPart)}</span>`;
      }
      return esc(line);
    }).join("\n");
  }

  function updatePreviewDisplay() {
    const multi = state.wizard.profiles.length > 1;
    $("wizPreviewSwitch").style.display = multi ? "inline-grid" : "none";
    document.querySelectorAll("[data-pmode]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.pmode === state.wizard.previewMode);
    });
    const showAll = multi && state.wizard.previewMode === "all";
    const rawText = showAll
      ? (getAllRenderedText() || "=== start ===\n...\n=== end ===")
      : (state.wizard.lastBlock || "=== start ===\n...\n=== end ===");
    $("wizPreviewBlock").innerHTML = highlightProfileBlock(rawText);
    const hasBlock = showAll ? Boolean(getAllRenderedText()) : Boolean(state.wizard.lastBlock);
    $("wizCopyBtn").disabled = !hasBlock;
    $("wizSaveBtn").disabled = !hasBlock;
  }

  async function deleteWizardProfile(idx) {
    if (idx < 0 || idx >= state.wizard.profiles.length) return;
    const targetName = state.wizard.profiles[idx].profile_name || `Profile_${idx + 1}`;
    const ok = await confirmDialog(
      t("wizard_profile_del_title"),
      t("wizard_profile_del_body", { name: targetName })
    );
    if (!ok) return;

    const wasActive = idx === state.wizard.activeIndex;
    if (!wasActive && state.wizard.activeIndex >= 0 && state.wizard.loaded) {
      state.wizard.profiles[state.wizard.activeIndex] = snapshotCurrentProfile();
    }
    const removed = state.wizard.profiles.splice(idx, 1)[0];
    if (!state.wizard.profiles.length) {
      state.wizard.activeIndex = -1;
      state.wizard.loaded = false;
      state.wizard.lastBlock = "";
      state.wizard.previewMode = "current";
      $("wizEmptyState").style.display = "block";
      $("wizEditorBody").style.display = "none";
      renderProfileBar();
      updatePreviewDisplay();
    } else if (wasActive) {
      state.wizard.activeIndex = Math.min(idx, state.wizard.profiles.length - 1);
      if (state.wizard.profiles.length <= 1) state.wizard.previewMode = "current";
      loadProfileIntoEditor(state.wizard.profiles[state.wizard.activeIndex]);
      renderProfileBar();
      await doWizardRender();
    } else {
      if (idx < state.wizard.activeIndex) state.wizard.activeIndex -= 1;
      if (state.wizard.profiles.length <= 1) state.wizard.previewMode = "current";
      renderProfileBar();
      updatePreviewDisplay();
    }
    toast(t("wizard_profile_deleted", { name: removed.profile_name || targetName }), "info");
  }

  function renderProfileBar() {
    const bar = $("wizProfileBar");
    const tabs = $("wizProfileTabs");
    if (!state.wizard.profiles.length) {
      bar.classList.add("hidden");
      return;
    }
    bar.classList.remove("hidden");
    tabs.innerHTML = state.wizard.profiles.map((p, idx) =>
      `<button type="button" class="profile-tab ${idx === state.wizard.activeIndex ? "active" : ""}" data-pidx="${idx}"><span>${esc(p.profile_name || `Profile_${idx + 1}`)}</span><span class="profile-tab-close" role="button" tabindex="0" data-pdel="${idx}" title="${esc(t("wizard_profile_del"))}">${ico("x", "ico-sm")}</span></button>`
    ).join("");
    tabs.querySelectorAll("[data-pidx]").forEach((btn) => {
      btn.onclick = () => switchWizardProfile(Number(btn.dataset.pidx));
    });
    tabs.querySelectorAll("[data-pdel]").forEach((xBtn) => {
      xBtn.onclick = (e) => {
        e.stopPropagation();
        deleteWizardProfile(Number(xBtn.dataset.pdel));
      };
      xBtn.onkeydown = (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          e.stopPropagation();
          deleteWizardProfile(Number(xBtn.dataset.pdel));
        }
      };
    });
  }

  async function switchWizardProfile(idx) {
    if (idx < 0 || idx >= state.wizard.profiles.length) return;
    if (state.wizard.activeIndex >= 0 && state.wizard.activeIndex < state.wizard.profiles.length && state.wizard.loaded) {
      state.wizard.profiles[state.wizard.activeIndex] = snapshotCurrentProfile();
    }
    state.wizard.activeIndex = idx;
    loadProfileIntoEditor(state.wizard.profiles[idx]);
    renderProfileBar();
    await doWizardRender();
  }

  function scheduleWizardRender() {
    clearTimeout(state.wizard.renderTimer);
    state.wizard.renderTimer = setTimeout(doWizardRender, 90);
  }

  async function doWizardRender() {
    if (!state.wizard.loaded) return;
    const snap = snapshotCurrentProfile();
    const res = await api().render_workflow_profile(buildPayloadFromProfile(snap));
    if (res.ok) {
      state.wizard.lastBlock = res.block;
      snap.renderedBlock = res.block;
      if (state.wizard.activeIndex >= 0 && state.wizard.activeIndex < state.wizard.profiles.length) {
        state.wizard.profiles[state.wizard.activeIndex] = snap;
        renderProfileBar();
      }
      updatePreviewDisplay();
    }
  }

  function renderPromptList(containerId, items, selectedSet, manualArr) {
    const box = $(containerId);
    const htmlParts = [];
    if (!items.length && !manualArr.length) {
      htmlParts.push(`<div class="field-hint">${esc(t("wizard_none_detected"))}</div>`);
    }
    const roleMeta = {
      pos: ["badge-ok", "wizard_role_pos"],
      neg: ["badge-err", "wizard_role_neg"],
      unknown: ["badge-warn", "wizard_role_unknown"],
    };
    items.forEach(({ tuple: [nid, cls, key], role }) => {
      const entry = `${nid}:${key}`;
      const checked = selectedSet.has(entry) ? "checked" : "";
      const [rCls, rKey] = roleMeta[role] || roleMeta.unknown;
      htmlParts.push(`<label class="node-item">
        <input type="checkbox" data-prompt-entry="${esc(entry)}" ${checked} />
        <div class="node-item-body">
          <div class="node-item-meta">
            <span class="badge badge-accent">#${esc(nid)}</span>
            <strong>${esc(cls)}</strong>
            <span class="mono" style="color:var(--text-muted)">:${esc(key)}</span>
            <span class="badge ${rCls}">${esc(t(rKey))}</span>
          </div>
        </div>
      </label>`);
    });
    manualArr.forEach((entry, idx) => {
      htmlParts.push(`<div class="node-item">
        <span class="badge badge-info">${esc(t("wizard_manual_add"))}</span>
        <span class="mono" style="flex:1">${esc(entry)}</span>
        <button type="button" class="btn btn-icon btn-sm btn-ghost btn-ghost-danger" data-rm-manual="${idx}" title="${esc(t("settings_base_remove"))}">${ico("x", "ico-sm")}</button>
      </div>`);
    });
    box.innerHTML = htmlParts.join("");
    box.querySelectorAll("[data-prompt-entry]").forEach((cb) => {
      cb.onchange = () => {
        if (cb.checked) selectedSet.add(cb.dataset.promptEntry);
        else selectedSet.delete(cb.dataset.promptEntry);
        scheduleWizardRender();
      };
    });
    box.querySelectorAll("[data-rm-manual]").forEach((btn) => {
      btn.onclick = () => {
        manualArr.splice(Number(btn.dataset.rmManual), 1);
        renderPromptList(containerId, items, selectedSet, manualArr);
        scheduleWizardRender();
      };
    });
  }

  function renderSimpleNodeList(containerId, items, selectedSet, manualArr = []) {
    const box = $(containerId);
    if (!items.length && !manualArr.length) {
      box.innerHTML = `<div class="field-hint">${esc(t("wizard_none_detected"))}</div>`;
      return;
    }
    const autoHtml = items.map((it) => {
      const checked = selectedSet.has(it.node_id) ? "checked" : "";
      return `<label class="node-item">
        <input type="checkbox" data-node-id="${esc(it.node_id)}" ${checked} />
        <div class="node-item-meta">
          <span class="badge badge-accent">#${esc(it.node_id)}</span>
          <strong>${esc(it.class_type)}</strong>
        </div>
      </label>`;
    });
    const manualHtml = manualArr.map((entry, idx) => `<div class="node-item" style="align-items:center;">
      <span class="badge badge-info">${esc(t("wizard_manual_add"))}</span>
      <span class="mono" style="flex:1">${esc(entry)}</span>
      <button type="button" class="btn btn-icon btn-sm btn-ghost btn-ghost-danger" data-s-rm-manual="${idx}" title="${esc(t("settings_base_remove"))}">${ico("x", "ico-sm")}</button>
    </div>`);
    box.innerHTML = [...autoHtml, ...manualHtml].join("");
    box.querySelectorAll("[data-node-id]").forEach((cb) => {
      cb.onchange = () => {
        if (cb.checked) selectedSet.add(cb.dataset.nodeId);
        else selectedSet.delete(cb.dataset.nodeId);
        scheduleWizardRender();
      };
    });
    box.querySelectorAll("[data-s-rm-manual]").forEach((btn) => {
      btn.onclick = () => {
        manualArr.splice(Number(btn.dataset.sRmManual), 1);
        renderSimpleNodeList(containerId, items, selectedSet, manualArr);
        scheduleWizardRender();
      };
    });
  }

  function renderLatentNodeList(items) {
    const box = $("wizLatentList");
    const manualArr = state.wizard.latentManual || [];
    if (!items.length && !manualArr.length) {
      box.innerHTML = `<div class="field-hint">${esc(t("wizard_none_detected"))}</div>`;
      return;
    }
    const autoHtml = items.map((it) => {
      const nid = it.node_id;
      const checked = state.wizard.latentSelected.has(nid) ? "checked" : "";
      const pin = state.wizard.latentPins[nid] || { enabled: false, w: it.width ? String(it.width) : "", h: it.height ? String(it.height) : "" };
      const pinControls = pin.enabled
        ? `<div class="latent-pin-box">
             <span class="latent-dim-label">${esc(t("wizard_latent_w_label"))}</span>
             <input type="number" min="64" step="8" data-lat-w="${esc(nid)}" value="${esc(pin.w)}" placeholder="${esc(t("wizard_latent_w_label"))}" />
             <span style="color:var(--text-dim)">×</span>
             <span class="latent-dim-label">${esc(t("wizard_latent_h_label"))}</span>
             <input type="number" min="64" step="8" data-lat-h="${esc(nid)}" value="${esc(pin.h)}" placeholder="${esc(t("wizard_latent_h_label"))}" />
             <button type="button" class="param-chip-btn" data-lat-toggle="${esc(nid)}">${esc(t("wizard_latent_unpin_btn"))}</button>
           </div>`
        : `<button type="button" class="param-chip-btn" style="margin-left:auto" data-lat-toggle="${esc(nid)}">${esc(t("wizard_latent_pin_btn"))}</button>`;
      return `<div class="node-item" style="align-items:center;">
        <input type="checkbox" data-lat-cb="${esc(nid)}" ${checked} />
        <div class="node-item-meta" style="flex:1; min-width:0;">
          <span class="badge badge-accent">#${esc(nid)}</span>
          <strong>${esc(it.class_type)}</strong>
          ${(it.width && it.height) ? `<span class="mono" style="color:var(--text-dim); font-size:11px;">(${esc(it.width)}×${esc(it.height)})</span>` : ""}
        </div>
        ${pinControls}
      </div>`;
    });
    const manualHtml = manualArr.map((entry, idx) => `<div class="node-item" style="align-items:center;">
      <span class="badge badge-info">${esc(t("wizard_manual_add"))}</span>
      <span class="mono" style="flex:1">${esc(entry)}</span>
      <button type="button" class="btn btn-icon btn-sm btn-ghost btn-ghost-danger" data-lat-rm-manual="${idx}" title="${esc(t("settings_base_remove"))}">${ico("x", "ico-sm")}</button>
    </div>`);
    box.innerHTML = [...autoHtml, ...manualHtml].join("");
    box.querySelectorAll("[data-lat-rm-manual]").forEach((btn) => {
      btn.onclick = () => {
        state.wizard.latentManual.splice(Number(btn.dataset.latRmManual), 1);
        renderLatentNodeList(items);
        scheduleWizardRender();
      };
    });
    box.querySelectorAll("[data-lat-cb]").forEach((cb) => {
      cb.onchange = () => {
        if (cb.checked) state.wizard.latentSelected.add(cb.dataset.latCb);
        else state.wizard.latentSelected.delete(cb.dataset.latCb);
        scheduleWizardRender();
      };
    });
    box.querySelectorAll("[data-lat-toggle]").forEach((btn) => {
      btn.onclick = () => {
        const nid = btn.dataset.latToggle;
        const item = items.find((x) => x.node_id === nid) || {};
        const cur = state.wizard.latentPins[nid] || { enabled: false, w: item.width ? String(item.width) : "", h: item.height ? String(item.height) : "" };
        state.wizard.latentPins[nid] = { ...cur, enabled: !cur.enabled };
        if (!cur.enabled) state.wizard.latentSelected.add(nid);
        renderLatentNodeList(items);
        scheduleWizardRender();
      };
    });
    box.querySelectorAll("[data-lat-w]").forEach((inp) => {
      inp.oninput = () => {
        const nid = inp.dataset.latW;
        state.wizard.latentPins[nid] = { ...(state.wizard.latentPins[nid] || { enabled: true }), w: inp.value.trim() };
        scheduleWizardRender();
      };
    });
    box.querySelectorAll("[data-lat-h]").forEach((inp) => {
      inp.oninput = () => {
        const nid = inp.dataset.latH;
        state.wizard.latentPins[nid] = { ...(state.wizard.latentPins[nid] || { enabled: true }), h: inp.value.trim() };
        scheduleWizardRender();
      };
    });
  }

  function renderOutputNodeList(items) {
    const box = $("wizOutputList");
    const manualArr = state.wizard.outputManual || [];
    if (!items.length && !manualArr.length) {
      box.innerHTML = `<div class="field-hint">${esc(t("wizard_none_detected"))}</div>`;
      return;
    }
    const isPreviewNode = (cls) => String(cls || "").toLowerCase().includes("preview");
    const autoHtml = items.map((it) => {
      const checked = state.wizard.outputSelected.has(it.node_id) ? "checked" : "";
      const preview = isPreviewNode(it.class_type);
      const roleBadge = preview
        ? `<span class="badge badge-warn">${esc(t("wizard_output_preview"))}</span>`
        : `<span class="badge badge-ok">${esc(t("wizard_output_save"))}</span>`;
      return `<label class="node-item">
        <input type="checkbox" data-node-id="${esc(it.node_id)}" ${checked} />
        <div class="node-item-meta">
          <span class="badge badge-accent">#${esc(it.node_id)}</span>
          <strong>${esc(it.class_type)}</strong>
          ${roleBadge}
        </div>
      </label>`;
    });
    const manualHtml = manualArr.map((entry, idx) => `<div class="node-item" style="align-items:center;">
      <span class="badge badge-info">${esc(t("wizard_manual_add"))}</span>
      <span class="mono" style="flex:1">${esc(entry)}</span>
      <button type="button" class="btn btn-icon btn-sm btn-ghost btn-ghost-danger" data-out-rm-manual="${idx}" title="${esc(t("settings_base_remove"))}">${ico("x", "ico-sm")}</button>
    </div>`);
    box.innerHTML = [...autoHtml, ...manualHtml].join("");
    box.querySelectorAll("[data-node-id]").forEach((cb) => {
      cb.onchange = () => {
        if (cb.checked) state.wizard.outputSelected.add(cb.dataset.nodeId);
        else state.wizard.outputSelected.delete(cb.dataset.nodeId);
        scheduleWizardRender();
      };
    });
    box.querySelectorAll("[data-out-rm-manual]").forEach((btn) => {
      btn.onclick = () => {
        state.wizard.outputManual.splice(Number(btn.dataset.outRmManual), 1);
        renderOutputNodeList(items);
        scheduleWizardRender();
      };
    });
  }

  function renderWizardLists() {
    const c = state.wizard.candidates;
    if (!c) return;
    const posPool = [
      ...(c.positive || []).map((tuple) => ({ tuple, role: "pos" })),
      ...(c.other_prompts || []).map((tuple) => ({ tuple, role: "unknown" })),
    ];
    const negPool = [
      ...(c.negative || []).map((tuple) => ({ tuple, role: "neg" })),
      ...(c.other_prompts || []).map((tuple) => ({ tuple, role: "unknown" })),
    ];
    renderPromptList("wizPosList", posPool, state.wizard.posSelected, state.wizard.posManual);
    renderPromptList("wizNegList", negPool, state.wizard.negSelected, state.wizard.negManual);
    renderLatentNodeList(c.latents || []);
    renderOutputNodeList(c.outputs || []);
    renderSimpleNodeList("wizLoadImageList", c.load_images || [], state.wizard.loadImageSelected, state.wizard.loadImageManual);

    const SAMPLER_KEYS = ["steps", "cfg", "denoise", "sampler_name", "scheduler"];
    const sampBox = $("wizSamplerList");
    if (!state.wizard.samplers.length) {
      sampBox.innerHTML = `<div class="field-hint">${esc(t("wizard_none_detected"))}</div>`;
    } else {
      sampBox.innerHTML = state.wizard.samplers.map((s, i) => {
        const params = s.params || {};
        const defs = s.defaults || {};
        const activeKeys = SAMPLER_KEYS.filter((k) => k in params);
        const unusedKeys = SAMPLER_KEYS.filter((k) => !(k in params));
        const activeHtml = activeKeys.length
          ? `<div class="param-edit-grid">${activeKeys.map((k) => `
              <div class="param-edit-item">
                <label>${esc(k)}=</label>
                <input data-samp-p="${i}:${esc(k)}" value="${esc(params[k])}" placeholder="${esc(defs[k] ?? "")}" spellcheck="false" autocomplete="off" />
                <button type="button" class="param-rm-btn" data-samp-prm="${i}:${esc(k)}" title="${esc(t("settings_base_remove"))}" aria-label="${esc(t("settings_base_remove"))}">×</button>
              </div>`).join("")}</div>`
          : "";
        const unusedHtml = unusedKeys.length
          ? `<div class="param-placeholder-row">
              ${!activeKeys.length ? `<span class="field-hint">${esc(t("wizard_sampler_add_param"))}:</span>` : ""}
              ${unusedKeys.map((k) => {
                const hint = defs[k] !== undefined && defs[k] !== "" ? ` (${defs[k]})` : "";
                return `<button type="button" class="param-chip-btn" data-samp-padd="${i}:${esc(k)}">+ ${esc(k)}${esc(hint)}</button>`;
              }).join("")}
            </div>`
          : "";
        const upModels = s.upstream_models || [];
        let upHtml = "";
        if (upModels.length === 1) {
          const fullNorm = upModels[0].replaceAll("\\", "/");
          const shortName = fullNorm.split("/").pop();
          upHtml = `<span class="badge badge-info" title="${esc(fullNorm)}">${esc(t("wizard_lora_upstream"))}: ${esc(shortName)}</span>`;
        } else if (upModels.length > 1) {
          const normList = upModels.map((m) => m.replaceAll("\\", "/"));
          const shortNames = normList.map((m) => m.split("/").pop()).join(" / ");
          upHtml = `<span class="badge badge-warn" title="${esc(normList.join("\n"))}">${esc(t("wizard_sampler_multi_model"))}: ${esc(shortNames)}</span>`;
        }
        return `<div class="node-item">
          <input type="checkbox" data-samp-en="${i}" ${s.enabled ? "checked" : ""} />
          <div class="node-item-body">
            <div class="node-item-meta">
              <span class="badge badge-accent">#${esc(s.node_id)}</span>
              <strong>${esc(s.class_type)}</strong>
              ${upHtml}
              <button type="button" class="btn btn-icon btn-sm btn-ghost btn-ghost-danger" style="margin-left:auto;" data-samp-rm="${i}" title="${esc(t("settings_base_remove"))}">${ico("x", "ico-sm")}</button>
            </div>
            <div class="inline-fields">
              <label class="node-field">
                <span class="node-field-label">${esc(t("wizard_alias_label"))}</span>
                <input class="input mono" data-samp-alias="${i}" value="${esc(s.alias)}" placeholder="${esc(t("wizard_alias_ph"))}" spellcheck="false" autocomplete="off" />
              </label>
              <label class="node-field">
                <span class="node-field-label">${esc(t("wizard_note_label"))}</span>
                <input class="input" data-samp-desc="${i}" value="${esc(s.desc)}" placeholder="${esc(t("wizard_note_ph"))}" spellcheck="false" autocomplete="off" />
              </label>
            </div>
            ${activeHtml}
            ${unusedHtml}
          </div>
        </div>`;
      }).join("");
      sampBox.querySelectorAll("[data-samp-en]").forEach((cb) => {
        cb.onchange = () => { state.wizard.samplers[cb.dataset.sampEn].enabled = cb.checked; scheduleWizardRender(); };
      });
      sampBox.querySelectorAll("[data-samp-rm]").forEach((btn) => {
        btn.onclick = () => {
          state.wizard.samplers.splice(Number(btn.dataset.sampRm), 1);
          renderWizardLists();
          scheduleWizardRender();
        };
      });
      sampBox.querySelectorAll("[data-samp-alias]").forEach((inp) => {
        inp.oninput = () => { state.wizard.samplers[inp.dataset.sampAlias].alias = inp.value; scheduleWizardRender(); };
      });
      sampBox.querySelectorAll("[data-samp-desc]").forEach((inp) => {
        inp.oninput = () => { state.wizard.samplers[inp.dataset.sampDesc].desc = inp.value; scheduleWizardRender(); };
      });
      sampBox.querySelectorAll("[data-samp-padd]").forEach((btn) => {
        btn.onclick = () => {
          const [idx, key] = btn.dataset.sampPadd.split(":");
          const s = state.wizard.samplers[Number(idx)];
          if (!s.params) s.params = {};
          s.params[key] = s.defaults && s.defaults[key] !== undefined ? String(s.defaults[key]) : "";
          renderWizardLists();
          scheduleWizardRender();
        };
      });
      sampBox.querySelectorAll("[data-samp-prm]").forEach((btn) => {
        btn.onclick = () => {
          const [idx, key] = btn.dataset.sampPrm.split(":");
          const s = state.wizard.samplers[Number(idx)];
          if (s.params) delete s.params[key];
          renderWizardLists();
          scheduleWizardRender();
        };
      });
      sampBox.querySelectorAll("[data-samp-p]").forEach((inp) => {
        inp.oninput = () => {
          const [idx, key] = inp.dataset.sampP.split(":");
          const s = state.wizard.samplers[Number(idx)];
          if (!s.params) s.params = {};
          s.params[key] = inp.value.trim();
          scheduleWizardRender();
        };
      });
    }

    const loraBox = $("wizLoraList");
    if (!state.wizard.loras.length) {
      loraBox.innerHTML = `<div class="field-hint">${esc(t("wizard_none_detected"))}</div>`;
    } else {
      loraBox.innerHTML = state.wizard.loras.map((l, i) => {
        const upNorm = String(l.upstream_model || "").replaceAll("\\", "/");
        const upShort = upNorm ? upNorm.split("/").pop() : "";
        const up = upShort
          ? `<span class="badge badge-info" title="${esc(upNorm)}">${esc(t("wizard_lora_upstream"))}: ${esc(upShort)}</span>`
          : "";
        const cur = l.lora_folder ? `<span class="badge badge-muted">${esc(t("wizard_lora_current"))}: ${esc(l.lora_folder)}</span>` : "";
        const matched = l.upstream_model && l.route && routeMatchesUpstream(l.upstream_model, l.route)
          ? `<span class="badge badge-ok">${esc(t("wizard_lora_recommended"))}</span>` : "";
        return `<div class="node-item">
          <input type="checkbox" data-lora-en="${i}" ${l.enabled ? "checked" : ""} />
          <div class="node-item-body">
            <div class="node-item-meta">
              <span class="badge badge-accent">#${esc(l.node_id)}</span>
              <strong>${esc(l.class_type)}</strong>
              ${up}${cur}${matched}
              <button type="button" class="btn btn-icon btn-sm btn-ghost btn-ghost-danger" style="margin-left:auto;" data-lora-rm="${i}" title="${esc(t("settings_base_remove"))}">${ico("x", "ico-sm")}</button>
            </div>
            <div class="inline-fields">
              <label class="node-field">
                <span class="node-field-label">${esc(t("wizard_lora_route_label"))}</span>
                <input class="input mono" list="wizLoraRouteSuggestions" data-lora-route="${i}" value="${esc(l.route)}" placeholder="${esc(t("wizard_lora_route_ph"))}" spellcheck="false" autocomplete="off" autocorrect="off" autocapitalize="off" />
              </label>
              <label class="node-field">
                <span class="node-field-label">${esc(t("wizard_note_label"))}</span>
                <input class="input" data-lora-desc="${i}" value="${esc(l.desc)}" placeholder="${esc(t("wizard_note_ph"))}" spellcheck="false" autocomplete="off" />
              </label>
            </div>
          </div>
        </div>`;
      }).join("");
      loraBox.querySelectorAll("[data-lora-en]").forEach((cb) => {
        cb.onchange = () => { state.wizard.loras[cb.dataset.loraEn].enabled = cb.checked; scheduleWizardRender(); };
      });
      loraBox.querySelectorAll("[data-lora-rm]").forEach((btn) => {
        btn.onclick = () => {
          state.wizard.loras.splice(Number(btn.dataset.loraRm), 1);
          renderWizardLists();
          scheduleWizardRender();
        };
      });
      loraBox.querySelectorAll("[data-lora-route]").forEach((inp) => {
        inp.oninput = () => { state.wizard.loras[inp.dataset.loraRoute].route = inp.value; scheduleWizardRender(); };
      });
      loraBox.querySelectorAll("[data-lora-desc]").forEach((inp) => {
        inp.oninput = () => { state.wizard.loras[inp.dataset.loraDesc].desc = inp.value; scheduleWizardRender(); };
      });
    }

    const hasLoaders = Boolean((c.load_model || []).length || (c.load_clip || []).length || (c.load_vae || []).length);
    $("wizLoadersSection").style.display = hasLoaders ? "block" : "none";
  }

  function applyScanResult(res) {
    const errBox = $("wizErrorBanner");
    errBox.classList.add("hidden");
    if (!res || !res.ok) {
      errBox.textContent = (res && res.code === "not_api")
        ? t("wizard_err_not_api")
        : t("wizard_err_generic", { err: (res && (res.error || res.code)) || t("err_unknown") });
      errBox.classList.remove("hidden");
      return false;
    }
    return true;
  }

  function makeUniqueProfileName(baseName, existingProfiles) {
    const clean = String(baseName || "Workflow").trim() || "Workflow";
    const taken = new Set(
      (existingProfiles || []).map((p) => String((p && p.profile_name) || "").trim().toLowerCase()).filter(Boolean)
    );
    if (!taken.has(clean.toLowerCase())) return clean;
    let idx = 2;
    while (taken.has(`${clean}_${idx}`.toLowerCase())) {
      idx += 1;
    }
    return `${clean}_${idx}`;
  }

  async function finalizeWizardScan(res) {
    // Snapshot the previously active profile BEFORE mutating any wizard state or DOM inputs.
    const hadProfiles = state.wizard.profiles.length > 0;
    if (state.wizard.activeIndex >= 0 && state.wizard.activeIndex < state.wizard.profiles.length && state.wizard.loaded) {
      state.wizard.profiles[state.wizard.activeIndex] = snapshotCurrentProfile();
    }

    const c = res.candidates;
    const loraDir = ($("wizLoraDir").value || "").trim() || state.config.LORA_DIR || "";
    if (loraDir) {
      $("wizLoraDir").value = loraDir;
      const scanRes = await api().scan_lora_routes(loraDir);
      if (scanRes.ok) {
        state.wizard.loraRoutes = { folders: scanRes.folders, base_models: scanRes.base_models };
        const metaEl = $("wizLoraScanMeta");
        metaEl.textContent = t("wizard_lora_scan_ok", {
          folders: scanRes.folders.length,
          bases: scanRes.base_models.length,
        });
        setStatusTone(metaEl, (scanRes.folders.length || scanRes.base_models.length) ? "ok" : "warn");
        updateLoraRouteSuggestions();
      }
    }

    const finalName = makeUniqueProfileName(res.profile_name, state.wizard.profiles);
    const newProfile = {
      profile_name: finalName,
      desc: state.lang === "zh" ? "默认文生图工作流" : "Default text-to-image workflow",
      workflow_path: res.workflow_path,
      candidates: c,
      posSelected: new Set((c.positive || []).slice(0, 1).map(([nid, , key]) => `${nid}:${key}`)),
      negSelected: new Set((c.negative || []).slice(0, 1).map(([nid, , key]) => `${nid}:${key}`)),
      posManual: [],
      negManual: [],
      latentSelected: new Set((c.latents || []).slice(0, 1).map((x) => x.node_id)),
      latentPins: {},
      latentManual: [],
      outputSelected: new Set((c.outputs || []).slice(0, 1).map((x) => x.node_id)),
      outputManual: [],
      loadImageSelected: new Set(),
      loadImageManual: [],
      samplers: (c.samplers || []).map((s, i) => ({
        node_id: s.node_id,
        class_type: s.class_type,
        alias: (c.samplers.length === 1) ? "main" : `stage${i + 1}`,
        desc: "",
        defaults: s.defaults || {},
        upstream_models: s.upstream_models || [],
        params: {},
        enabled: true,
      })),
      loras: (c.loras || []).map((l) => {
        const route = guessDefaultRoute(l);
        return {
          node_id: l.node_id,
          class_type: l.class_type,
          lora_folder: l.lora_folder || "",
          upstream_model: l.upstream_model || "",
          route,
          desc: "",
          enabled: Boolean(route),
        };
      }),
      load_model: c.load_model || [],
      load_clip: c.load_clip || [],
      load_vae: c.load_vae || [],
      include_loaders: false,
      extra_lines: [],
      renderedBlock: "",
    };

    state.wizard.profiles.push(newProfile);
    state.wizard.activeIndex = state.wizard.profiles.length - 1;
    $("wizWfPathInput").value = res.path || $("wizWfPathInput").value;
    $("wizLatentManual").value = "";
    loadProfileIntoEditor(newProfile);
    renderProfileBar();
    await doWizardRender();
    if (hadProfiles) {
      toast(t("toast_wiz_appended", { name: finalName, total: state.wizard.profiles.length }), "ok");
    } else {
      toast(t("toast_wiz_scanned", { name: finalName }), "ok");
    }
  }

  function focusPasteLine(lineNo) {
    const ta = $("wizPasteInput");
    if (!ta || !lineNo || lineNo < 1) return;
    const lines = String(ta.value || "").split(/\r?\n/);
    const targetIdx = Math.min(Math.max(0, lineNo - 1), Math.max(0, lines.length - 1));
    let start = 0;
    for (let i = 0; i < targetIdx; i++) {
      start += lines[i].length + 1;
    }
    const end = start + (lines[targetIdx] ? lines[targetIdx].length : 0);
    ta.focus();
    try {
      ta.setSelectionRange(start, end);
    } catch (_e) {}
    const lineHeight = 20;
    ta.scrollTop = Math.max(0, (targetIdx - 2) * lineHeight);
  }

  function renderParseWarnings(warnings) {
    const box = $("wizParseWarnings");
    if (!box) return;
    if (!Array.isArray(warnings) || !warnings.length) {
      box.innerHTML = "";
      box.classList.add("hidden");
      return;
    }
    const rows = warnings.map((w) => {
      const isErr = w.level === "error";
      const badgeCls = isErr ? "badge-err" : "badge-warn";
      const levelLbl = isErr ? "ERROR" : "WARN";
      const snippet = w.snippet ? `<div class="mono" style="font-size:11px; color:var(--text-dim); margin-top:2px;">${esc(w.snippet)}</div>` : "";
      return `<button type="button" class="valve-warn-item" data-warn-line="${esc(w.line)}">
        <span class="badge ${badgeCls}" style="flex-shrink:0;">${levelLbl}</span>
        <span class="badge badge-muted mono" style="flex-shrink:0;">L${esc(w.line)}</span>
        <span class="valve-warn-msg">${esc(w.message)}${snippet}</span>
      </button>`;
    }).join("");
    box.innerHTML = `
      <div class="valve-warn-header">
        <span>${esc(t("wizard_warn_header", { n: warnings.length }))}</span>
        <button type="button" class="btn btn-icon btn-sm btn-ghost" id="wizWarnDismissBtn" title="${esc(t("wizard_warn_dismiss"))}" aria-label="${esc(t("wizard_warn_dismiss"))}">${ico("x", "ico-sm")}</button>
      </div>
      <div class="valve-warn-list">${rows}</div>`;
    box.classList.remove("hidden");
    const dis = box.querySelector("#wizWarnDismissBtn");
    if (dis) dis.onclick = () => renderParseWarnings([]);
    box.querySelectorAll("[data-warn-line]").forEach((btn) => {
      btn.onclick = () => focusPasteLine(Number(btn.dataset.warnLine));
    });
  }

  async function parsePastedValveText() {
    const raw = $("wizPasteInput").value || "";
    const errBox = $("wizErrorBanner");
    errBox.classList.add("hidden");
    renderParseWarnings([]);
    const res = await api().parse_workflow_profiles_text(raw);
    const warnings = (res && Array.isArray(res.warnings)) ? res.warnings : [];
    renderParseWarnings(warnings);
    if (!res || !res.ok) {
      errBox.textContent = (res && res.error) || t("err_failed");
      errBox.classList.remove("hidden");
      return;
    }
    const parsed = (res.profiles || []).map((p) => ({
      profile_name: p.profile_name || "Workflow",
      desc: p.desc || "",
      workflow_path: p.workflow_path || "",
      candidates: null,
      posSelected: new Set(),
      negSelected: new Set(),
      posManual: [...(p.positive_entries || [])],
      negManual: [...(p.negative_entries || [])],
      latentSelected: new Set(),
      latentPins: {},
      latentManual: [...(p.latent_entries || [])],
      outputSelected: new Set(),
      outputManual: [...(p.output_ids || [])],
      loadImageSelected: new Set(),
      loadImageManual: [...(p.load_image_ids || [])],
      samplers: (p.samplers || []).map((s) => ({
        node_id: s.node_id,
        class_type: "KSampler",
        alias: s.alias || "main",
        desc: s.desc || "",
        defaults: {},
        upstream_models: [],
        params: s.params || {},
        enabled: true,
      })),
      loras: (p.loras || []).map((l) => ({
        node_id: l.node_id,
        class_type: "LoraLoader",
        lora_folder: "",
        upstream_model: "",
        route: l.route || "",
        desc: l.desc || "",
        enabled: true,
      })),
      load_model: p.load_model || [],
      load_clip: p.load_clip || [],
      load_vae: p.load_vae || [],
      include_loaders: Boolean(p.include_loaders),
      extra_lines: [...(p.extra_lines || [])],
      renderedBlock: "",
    }));

    // Pre-render every imported profile so "All Profiles" preview is complete immediately.
    for (const prof of parsed) {
      const rr = await api().render_workflow_profile(buildPayloadFromProfile(prof));
      if (rr.ok) prof.renderedBlock = rr.block;
    }
    state.wizard.profiles = parsed;
    state.wizard.activeIndex = 0;
    state.wizard.previewMode = parsed.length > 1 ? "all" : "current";
    loadProfileIntoEditor(parsed[0]);
    renderProfileBar();
    updatePreviewDisplay();
    if (warnings.length) {
      toast(t("wizard_paste_parsed_warn", { n: parsed.length, w: warnings.length }), "warn");
    } else {
      toast(t("wizard_paste_parsed", { n: parsed.length }), "ok");
    }
  }

  async function scanWizardWorkflow() {
    const path = ($("wizWfPathInput").value || "").trim();
    const res = await api().scan_workflow_file(path);
    if (!applyScanResult(res)) return;
    await finalizeWizardScan(res);
  }

  let _hideOverlayTimer = null;
  let _nativeDropHandledAt = 0;

  function showDropOverlay() {
    const titleEl = $("dropOverlayTitle");
    const subEl = $("dropOverlaySub");
    const count = state.wizard.profiles.length;
    if (titleEl && subEl) {
      if (count > 0) {
        titleEl.textContent = t("wizard_drop_append_title");
        subEl.textContent = t("wizard_drop_append_sub", { n: count });
      } else {
        titleEl.textContent = t("wizard_drop_title");
        subEl.textContent = t("wizard_drop_sub");
      }
    }
    $("dropOverlay").classList.add("active");
    clearTimeout(_hideOverlayTimer);
    // Auto-hide if drag leaves window or cancels without firing drop/dragleave cleanly.
    _hideOverlayTimer = setTimeout(hideDropOverlay, 220);
  }

  function hideDropOverlay() {
    clearTimeout(_hideOverlayTimer);
    _hideOverlayTimer = null;
    $("dropOverlay").classList.remove("active");
  }

  window.__handleNativeDrop = async (paths) => {
    hideDropOverlay();
    if (!Array.isArray(paths) || !paths.length) return;
    _nativeDropHandledAt = Date.now();
    const jsonPath = paths.find((p) => String(p).toLowerCase().endsWith(".json"));
    if (!jsonPath) {
      toast(t("wizard_drop_invalid"), "warn");
      return;
    }
    switchTab("wizard");
    $("wizWfPathInput").value = jsonPath;
    await scanWizardWorkflow();
  };

  function bindDragAndDrop() {
    const hasFiles = (e) => {
      if (!e.dataTransfer) return false;
      const types = Array.from(e.dataTransfer.types || []);
      return types.includes("Files");
    };

    window.addEventListener("dragenter", (e) => {
      if (hasFiles(e)) {
        e.preventDefault();
        showDropOverlay();
      }
    });

    window.addEventListener("dragover", (e) => {
      if (hasFiles(e)) {
        e.preventDefault();
        e.dataTransfer.dropEffect = "copy";
        showDropOverlay();
      }
    });

    window.addEventListener("dragleave", (e) => {
      if (e.clientX <= 0 || e.clientY <= 0 || e.clientX >= window.innerWidth || e.clientY >= window.innerHeight) {
        hideDropOverlay();
      }
    });

    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape") hideDropOverlay();
    });

    window.addEventListener("blur", hideDropOverlay);

    window.addEventListener("drop", (e) => {
      e.preventDefault();
      e.stopPropagation();
      hideDropOverlay();

      // Capture File objects synchronously before the event finishes.
      const files = e.dataTransfer ? Array.from(e.dataTransfer.files || []) : [];
      if (!files.length) return;
      const before = _nativeDropHandledAt;
      const jf = files.find((f) => String(f.name || "").toLowerCase().endsWith(".json"));
      if (!jf) {
        setTimeout(() => {
          if (_nativeDropHandledAt <= before) toast(t("wizard_drop_invalid"), "warn");
        }, 120);
        return;
      }
      // Read text immediately as fallback while allowing native pywebview drop handler to provide full path.
      const textPromise = jf.text().catch((err) => ({ __err: err }));
      setTimeout(async () => {
        if (_nativeDropHandledAt > before) return;
        const result = await textPromise;
        if (_nativeDropHandledAt > before) return;
        if (result && result.__err) {
          toast(t("wizard_err_generic", { err: result.__err.message || result.__err }), "err");
          return;
        }
        switchTab("wizard");
        const res = await api().scan_workflow_content(jf.name, result);
        if (!applyScanResult(res)) return;
        await finalizeWizardScan(res);
      }, 180);
    });
  }

  // ------------------------------------------------------------------
  // Bind Events
  // ------------------------------------------------------------------
  function bindEvents() {
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.onclick = () => switchTab(btn.dataset.tab);
    });
    document.querySelectorAll("[data-goto]").forEach((btn) => {
      btn.onclick = () => switchTab(btn.dataset.goto);
    });
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.onclick = () => switchSubtab(btn.dataset.subtab);
    });
    document.querySelectorAll(".lang-btn").forEach((btn) => {
      btn.onclick = () => {
        if (state.lang === btn.dataset.lang) return;
        state.lang = btn.dataset.lang;
        applyI18n();
        toast(t("toast_lang_switched"), "info");
        api().save_prefs({ ui_lang: state.lang }).catch(() => {});
      };
    });
    $("themeToggleBtn").onclick = () => {
      state.theme = state.theme === "dark" ? "light" : "dark";
      applyTheme();
      api().save_prefs({ ui_theme: state.theme }).catch(() => {});
    };

    // LoRA actions
    $("loraOpenDirBtn").onclick = () => openFolderWithToast(state.config.LORA_DIR || "");
    $("loraRefreshBtn").onclick = () => refreshToolView("lora");
    $("loraIndexBtn").onclick = async () => {
      const res = await api().run_lora_index({
        lang: state.lang,
        force: $("loraForceChk").checked,
        reclassify_other: $("loraReclassifyChk").checked,
      });
      if (!res.ok) return toast(res.error, "err");
      toast(t("toast_task_started", { action: t("lora_btn_index") }), "info");
      startTaskPolling("lora", res.task_id, "index");
    };
    $("loraPreviewBtn").onclick = async () => {
      const res = await api().preview_lora_organize(
        $("loraGroupBaseChk").checked,
        $("loraSepNsfwChk").checked
      );
      if (!res.ok) return toast(res.error, "err");
      state.loraPreview = res.items || [];
      switchSubtab("lora-preview");
      renderLoraPreview();
      const st = res.stats || {};
      toast(t("toast_preview_summary", {
        move: st.move ?? 0,
        same: st.same ?? 0,
        conflict: st.conflict ?? 0,
        missing: st.missing ?? 0,
      }), (st.conflict || st.missing) ? "warn" : "ok");
    };
    $("loraOrganizeBtn").onclick = async () => {
      const ok = await confirmDialog(t("lora_confirm_org_title"), t("lora_confirm_org_body"));
      if (!ok) return;
      const res = await api().run_lora_organize(
        $("loraGroupBaseChk").checked,
        $("loraSepNsfwChk").checked
      );
      if (!res.ok) return toast(res.error, "err");
      toast(t("toast_task_started", { action: t("lora_btn_organize") }), "info");
      startTaskPolling("lora", res.task_id, "organize");
    };
    $("loraRollbackUndoBtn").onclick = async () => {
      const ok = await confirmDialog(t("lora_confirm_undo_title"), t("lora_confirm_undo_body"));
      if (!ok) return;
      const res = await api().run_lora_undo();
      if (!res.ok) return toast(res.error, "err");
      toast(t("toast_task_started", { action: t("rollback_btn_execute") }), "info");
      startTaskPolling("lora", res.task_id, "undo");
    };
    $("loraStopBtn").onclick = () => {
      if (state.tasks.lora.id) {
        api().stop_task(state.tasks.lora.id);
        toast(t("toast_stop_requested"), "warn");
      }
    };
    $("loraClearLogBtn").onclick = () => {
      state.tasks.lora.lines = [];
      renderLogs("lora");
      toast(t("toast_log_cleared"), "info");
    };
    $("loraFilterPills").querySelectorAll(".filter-pill").forEach((pill) => {
      pill.onclick = () => {
        state.loraFilter = pill.dataset.filter;
        $("loraFilterPills").querySelectorAll(".filter-pill").forEach((p) => p.classList.toggle("active", p === pill));
        renderLoraPreview();
      };
    });
    $("loraSearchInput").oninput = renderLoraPreview;
    $("loraTreeExpandBtn").onclick = () => setAllTreeDirs("lora", true);
    $("loraTreeCollapseBtn").onclick = () => setAllTreeDirs("lora", false);
    $("loraTreeSearchInput").oninput = () => renderTree("lora");
    $("loraTreeReindexBtn").onclick = () => triggerTargetedReindex("lora", Array.from(state.treeSelected.lora));
    $("loraTreeClearSelBtn").onclick = () => {
      state.treeSelected.lora.clear();
      syncTreeCheckboxes("lora");
    };
    $("modelTreeReindexBtn").onclick = () => triggerTargetedReindex("model", Array.from(state.treeSelected.model));
    $("modelTreeClearSelBtn").onclick = () => {
      state.treeSelected.model.clear();
      syncTreeCheckboxes("model");
    };
    const bindRollbackUI = (kind) => {
      const isLora = kind === "lora";
      const card = $(isLora ? "loraRollbackCard" : "modelRollbackCard");
      const openRollback = () => switchSubtab(`${kind}-rollback`);
      if (card) {
        card.onclick = openRollback;
        card.onkeydown = (e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            openRollback();
          }
        };
      }
      const filterPills = $(isLora ? "loraRollbackFilterPills" : "modelRollbackFilterPills");
      filterPills.querySelectorAll(".filter-pill").forEach((pill) => {
        pill.onclick = () => {
          state.rollbackFilter[kind] = pill.dataset.filter;
          filterPills.querySelectorAll(".filter-pill").forEach((p) => p.classList.toggle("active", p === pill));
          renderRollbackPreview(kind);
        };
      });
      const viewToggle = $(isLora ? "loraRollbackViewToggle" : "modelRollbackViewToggle");
      viewToggle.querySelectorAll(".filter-pill").forEach((btn) => {
        btn.onclick = () => {
          state.rollbackView[kind] = btn.dataset.view;
          viewToggle.querySelectorAll(".filter-pill").forEach((b) => b.classList.toggle("active", b === btn));
          renderRollbackPreview(kind);
        };
      });
      $(isLora ? "loraRollbackSearchInput" : "modelRollbackSearchInput").oninput = () => renderRollbackPreview(kind);
    };
    const bindClickableCard = (id, handler) => {
      const card = $(id);
      if (!card) return;
      card.onclick = handler;
      card.onkeydown = (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          handler();
        }
      };
    };
    bindClickableCard("loraCountCard", () => openIndexSummaryModal("lora"));
    bindClickableCard("loraMirrorCard", () => openMirrorModal("lora", "catalog"));
    bindClickableCard("loraCatsCard", () => openCategoriesModal());
    bindClickableCard("modelCountCard", () => openIndexSummaryModal("model"));
    bindClickableCard("modelMirrorCard", () => openMirrorModal("model", "catalog"));
    bindClickableCard("modelBasesCard", () => openModelBasesModal());

    bindRollbackUI("lora");
    bindRollbackUI("model");

    // Model actions
    $("modelOpenDirBtn").onclick = () => openFolderWithToast(state.config.MODEL_DIR || "");
    $("modelRefreshBtn").onclick = () => refreshToolView("model");
    $("modelIndexBtn").onclick = async () => {
      const res = await api().run_model_index({
        lang: state.lang,
        use_llm: $("modelUseLlmChk").checked,
        force: $("modelForceChk").checked,
        verify_hashes: $("modelVerifyHashesChk").checked,
        refresh_civitai: $("modelRefreshCivChk").checked,
      });
      if (!res.ok) return toast(res.error, "err");
      toast(t("toast_task_started", { action: t("model_btn_index") }), "info");
      startTaskPolling("model", res.task_id, "index");
    };
    $("modelVerifyBtn").onclick = async () => {
      const mode = document.querySelector('input[name="verifyMode"]:checked')?.value || "fast";
      const res = await api().run_model_verify(mode === "fast");
      if (!res.ok) return toast(res.error, "err");
      toast(t("toast_task_started", { action: t("model_btn_verify") }), "info");
      startTaskPolling("model", res.task_id, "verify");
    };
    $("modelPreviewBtn").onclick = async () => {
      const res = await api().preview_model_organize($("modelSkipUnknownChk").checked);
      if (!res.ok) return toast(res.error, "err");
      state.modelPreview = res.items || [];
      switchSubtab("model-preview");
      renderModelPreview();
      const st = res.stats || {};
      toast(t("toast_preview_summary", {
        move: st.move ?? 0,
        same: st.same ?? 0,
        conflict: st.conflict ?? 0,
        missing: st.missing ?? 0,
      }), (st.conflict || st.missing) ? "warn" : "ok");
    };
    $("modelOrganizeBtn").onclick = async () => {
      const ok = await confirmDialog(t("model_confirm_org_title"), t("model_confirm_org_body"));
      if (!ok) return;
      const res = await api().run_model_organize($("modelSkipUnknownChk").checked);
      if (!res.ok) return toast(res.error, "err");
      toast(t("toast_task_started", { action: t("model_btn_organize") }), "info");
      startTaskPolling("model", res.task_id, "organize");
    };
    $("modelRollbackUndoBtn").onclick = async () => {
      const ok = await confirmDialog(t("model_confirm_undo_title"), t("model_confirm_undo_body"));
      if (!ok) return;
      const res = await api().run_model_undo();
      if (!res.ok) return toast(res.error, "err");
      toast(t("toast_task_started", { action: t("rollback_btn_execute") }), "info");
      startTaskPolling("model", res.task_id, "undo");
    };
    $("modelStopBtn").onclick = () => {
      if (state.tasks.model.id) {
        api().stop_task(state.tasks.model.id);
        toast(t("toast_stop_requested"), "warn");
      }
    };
    $("modelClearLogBtn").onclick = () => {
      state.tasks.model.lines = [];
      renderLogs("model");
      toast(t("toast_log_cleared"), "info");
    };
    $("modelFilterPills").querySelectorAll(".filter-pill").forEach((pill) => {
      pill.onclick = () => {
        state.modelFilter = pill.dataset.filter;
        $("modelFilterPills").querySelectorAll(".filter-pill").forEach((p) => p.classList.toggle("active", p === pill));
        renderModelPreview();
      };
    });
    $("modelSearchInput").oninput = renderModelPreview;
    $("modelTreeExpandBtn").onclick = () => setAllTreeDirs("model", true);
    $("modelTreeCollapseBtn").onclick = () => setAllTreeDirs("model", false);
    $("modelTreeSearchInput").oninput = () => renderTree("model");

    // Wizard
    $("wizPickJsonBtn").onclick = async () => {
      const res = await api().pick_json_file("");
      if (res.ok && res.path) {
        $("wizWfPathInput").value = res.path;
        scanWizardWorkflow();
      }
    };
    $("wizScanBtn").onclick = scanWizardWorkflow;
    $("wizPickLoraDirBtn").onclick = async () => {
      const res = await api().pick_folder(t("settings_lora_dir"), $("wizLoraDir").value || state.config.LORA_DIR || "");
      if (res.ok && res.path) {
        $("wizLoraDir").value = res.path;
        $("wizScanLoraBtn").click();
      }
    };
    $("wizScanLoraBtn").onclick = async () => {
      const dir = ($("wizLoraDir").value || "").trim();
      const metaEl = $("wizLoraScanMeta");
      const res = await api().scan_lora_routes(dir);
      if (!res.ok) {
        metaEl.textContent = res.error || "Failed";
        setStatusTone(metaEl, "err");
        return toast(res.error || t("err_failed"), "err");
      }
      state.wizard.loraRoutes = { folders: res.folders, base_models: res.base_models };
      const msg = t("wizard_lora_scan_ok", {
        folders: res.folders.length,
        bases: res.base_models.length,
      });
      metaEl.textContent = msg;
      const hasRoutes = Boolean(res.folders.length || res.base_models.length);
      setStatusTone(metaEl, hasRoutes ? "ok" : "warn");
      toast(msg, hasRoutes ? "ok" : "warn");
      updateLoraRouteSuggestions();
      state.wizard.loras.forEach((l) => {
        if (!l.route) {
          const g = guessDefaultRoute(l);
          if (g) { l.route = g; l.enabled = true; }
        }
      });
      if (state.wizard.loaded) { renderWizardLists(); scheduleWizardRender(); }
    };
    $("wizPosAddBtn").onclick = () => {
      const v = ($("wizPosManual").value || "").trim();
      if (!v) return toast(t("toast_input_empty"), "warn");
      state.wizard.posManual.push(v);
      $("wizPosManual").value = "";
      renderWizardLists();
      scheduleWizardRender();
      toast(t("toast_item_added", { item: v }), "ok");
    };
    $("wizNegAddBtn").onclick = () => {
      const v = ($("wizNegManual").value || "").trim();
      if (!v) return toast(t("toast_input_empty"), "warn");
      state.wizard.negManual.push(v);
      $("wizNegManual").value = "";
      renderWizardLists();
      scheduleWizardRender();
      toast(t("toast_item_added", { item: v }), "ok");
    };
    $("wizLatentAddBtn").onclick = () => {
      const v = ($("wizLatentManual").value || "").trim();
      if (!v) return toast(t("toast_input_empty"), "warn");
      state.wizard.latentManual.push(v);
      $("wizLatentManual").value = "";
      renderWizardLists();
      scheduleWizardRender();
      toast(t("toast_item_added", { item: v }), "ok");
    };
    $("wizOutputAddBtn").onclick = () => {
      const v = ($("wizOutputManual").value || "").trim();
      if (!v) return toast(t("toast_input_empty"), "warn");
      state.wizard.outputManual.push(v);
      $("wizOutputManual").value = "";
      renderWizardLists();
      scheduleWizardRender();
      toast(t("toast_item_added", { item: v }), "ok");
    };
    $("wizLoadImageAddBtn").onclick = () => {
      const v = ($("wizLoadImageManual").value || "").trim();
      if (!v) return toast(t("toast_input_empty"), "warn");
      state.wizard.loadImageManual.push(v);
      $("wizLoadImageManual").value = "";
      renderWizardLists();
      scheduleWizardRender();
      toast(t("toast_item_added", { item: v }), "ok");
    };
    $("wizSamplerAddBtn").onclick = () => {
      const raw = ($("wizSamplerManual").value || "").trim();
      if (!raw) return toast(t("toast_input_empty"), "warn");
      const [aliasPart, nidPart] = raw.includes(":") ? raw.split(":") : ["main", raw];
      const alias = (aliasPart || "main").trim();
      const nid = (nidPart || "").trim();
      if (!nid) return toast(t("toast_input_empty"), "warn");
      state.wizard.samplers.push({ node_id: nid, class_type: "KSampler", alias, desc: "", defaults: {}, upstream_models: [], params: {}, enabled: true });
      $("wizSamplerManual").value = "";
      renderWizardLists();
      scheduleWizardRender();
      toast(t("toast_item_added", { item: `${alias}:${nid}` }), "ok");
    };
    $("wizLoraAddBtn").onclick = () => {
      const raw = ($("wizLoraManual").value || "").trim();
      if (!raw || !raw.includes(":")) return toast(t("toast_input_empty"), "warn");
      const idx = raw.lastIndexOf(":");
      const route = raw.slice(0, idx).trim();
      const nid = raw.slice(idx + 1).trim();
      if (!route || !nid) return toast(t("toast_input_empty"), "warn");
      state.wizard.loras.push({ node_id: nid, class_type: "LoraLoader", lora_folder: "", upstream_model: "", route, desc: "", enabled: true });
      $("wizLoraManual").value = "";
      renderWizardLists();
      scheduleWizardRender();
      toast(t("toast_item_added", { item: `${route}:${nid}` }), "ok");
    };
    document.querySelectorAll("[data-wiz-input-tab]").forEach((btn) => {
      btn.onclick = () => {
        const mode = btn.dataset.wizInputTab;
        document.querySelectorAll("[data-wiz-input-tab]").forEach((b) => b.classList.toggle("active", b === btn));
        $("wizInputPaneJson").style.display = mode === "json" ? "block" : "none";
        $("wizInputPanePaste").style.display = mode === "paste" ? "block" : "none";
      };
    });
    $("wizParsePasteBtn").onclick = parsePastedValveText;
    $("wizAppendJsonBtn").onclick = async () => {
      const picked = await api().pick_json_file($("wizWfPathInput").value || "");
      if (!picked || !picked.ok || !picked.path) return;
      const res = await api().scan_workflow_file(picked.path);
      if (!applyScanResult(res)) return;
      await finalizeWizardScan(res);
    };
    document.querySelectorAll("[data-pmode]").forEach((btn) => {
      btn.onclick = () => {
        state.wizard.previewMode = btn.dataset.pmode;
        updatePreviewDisplay();
      };
    });
    $("wizProfileNewBtn").onclick = async () => {
      if (state.wizard.activeIndex >= 0 && state.wizard.loaded) {
        state.wizard.profiles[state.wizard.activeIndex] = snapshotCurrentProfile();
      }
      const n = state.wizard.profiles.length + 1;
      const blank = {
        profile_name: `Workflow_${n}`,
        desc: state.lang === "zh" ? "自定义工作流" : "Custom workflow",
        workflow_path: `/workflows/workflow_${n}.json`,
        candidates: null,
        posSelected: new Set(), negSelected: new Set(), posManual: [], negManual: [],
        latentSelected: new Set(), latentPins: {}, latentManual: [],
        outputSelected: new Set(), outputManual: [],
        loadImageSelected: new Set(), loadImageManual: [],
        samplers: [], loras: [],
        load_model: [], load_clip: [], load_vae: [], include_loaders: false,
        extra_lines: [], renderedBlock: "",
      };
      state.wizard.profiles.push(blank);
      state.wizard.activeIndex = state.wizard.profiles.length - 1;
      loadProfileIntoEditor(blank);
      renderProfileBar();
      await doWizardRender();
    };
    $("wizProfileDupBtn").onclick = async () => {
      if (!state.wizard.loaded) return;
      const snap = snapshotCurrentProfile();
      snap.profile_name = `${snap.profile_name || "Workflow"}_copy`;
      state.wizard.profiles.splice(state.wizard.activeIndex + 1, 0, snap);
      state.wizard.activeIndex += 1;
      loadProfileIntoEditor(snap);
      renderProfileBar();
      await doWizardRender();
      toast(t("wizard_profile_duplicated", { name: snap.profile_name }), "ok");
    };
    ["wizProfileName", "wizDesc", "wizContainerPath"].forEach((id) => {
      $(id).oninput = scheduleWizardRender;
    });
    $("wizIncludeLoadersChk").onchange = scheduleWizardRender;
    $("wizCopyBtn").onclick = async () => {
      const showAll = state.wizard.profiles.length > 1 && state.wizard.previewMode === "all";
      const text = showAll ? getAllRenderedText() : state.wizard.lastBlock;
      if (!text) return;
      const res = await api().copy_to_clipboard(text);
      if (res.ok) { flashCopied($("wizCopyBtn")); toast(t("common_copied"), "ok"); }
      else toast(t("toast_copy_fail"), "err");
    };
    $("wizSaveBtn").onclick = async () => {
      const showAll = state.wizard.profiles.length > 1 && state.wizard.previewMode === "all";
      const text = showAll ? getAllRenderedText() : state.wizard.lastBlock;
      if (!text) return;
      const name = showAll ? "workflow_profiles" : $("wizProfileName").value;
      const res = await api().save_workflow_profile(name, text, true);
      if (res.ok) toast(t("wizard_saved_toast", { path: res.path }), "ok");
      else toast(res.error || t("err_save_failed"), "err");
    };
    $("wizOpenWsBtn").onclick = () => openFolderWithToast(state.paths.wizard_workspace || "");

    // Detail modal
    $("detailCloseTopBtn").onclick = closeDetailModal;
    $("detailModal").onclick = (e) => {
      if (e.target === $("detailModal")) closeDetailModal();
    };
    $("detailReindexBtn").onclick = async () => {
      if (!state.detailKind || !state.detailRelPath) return;
      const kind = state.detailKind;
      const rp = state.detailRelPath;
      closeDetailModal();
      await triggerTargetedReindex(kind, [rp]);
    };
    $("detailRevealBtn").onclick = async () => {
      if (!state.detailAbsPath) return;
      const res = await api().reveal_in_explorer(state.detailAbsPath);
      if (res && res.ok) toast(t("toast_folder_opened"), "info");
      else toast(t("toast_folder_open_fail", { err: (res && res.error) || t("err_path_not_found") }), "err");
    };
    $("kpiModalCloseTopBtn").onclick = closeKpiModal;
    $("kpiModal").onclick = (e) => {
      if (e.target === $("kpiModal")) closeKpiModal();
    };
    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && $("detailModal").classList.contains("open")) {
        closeDetailModal();
      }
      if (e.key === "Escape" && $("kpiModal").classList.contains("open")) {
        closeKpiModal();
      }
    });

    // Enter shortcuts
    const bindEnter = (inputId, btnId) => {
      const el = $(inputId);
      if (!el) return;
      el.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          $(btnId).click();
        }
      });
    };
    bindEnter("wizWfPathInput", "wizScanBtn");
    bindEnter("wizPosManual", "wizPosAddBtn");
    bindEnter("wizNegManual", "wizNegAddBtn");
    bindEnter("wizLatentManual", "wizLatentAddBtn");
    bindEnter("wizOutputManual", "wizOutputAddBtn");
    bindEnter("wizLoadImageManual", "wizLoadImageAddBtn");
    bindEnter("wizSamplerManual", "wizSamplerAddBtn");
    bindEnter("wizLoraManual", "wizLoraAddBtn");
    bindEnter("bmNameInput", "bmAddBtn");
    bindEnter("bmAliasesInput", "bmAddBtn");

    // Settings dirty tracking
    ["cfgLoraDir", "cfgModelDir", "cfgLlmUrl", "cfgLlmModel", "cfgLlmTimeout", "cfgCivitaiKey"].forEach((id) => {
      $(id).addEventListener("input", refreshSettingsDirtyState);
    });
    $("cfgRevertBtn").onclick = () => {
      populateSettings();
      toast(t("settings_reverted_toast"), "info");
    };

    // Settings
    $("cfgPickLoraDir").onclick = async () => {
      const res = await api().pick_folder(t("settings_lora_dir"), $("cfgLoraDir").value);
      if (res.ok && res.path) { $("cfgLoraDir").value = res.path; refreshSettingsDirtyState(); }
    };
    $("cfgOpenLoraDir").onclick = () => openFolderWithToast($("cfgLoraDir").value);
    $("cfgPickModelDir").onclick = async () => {
      const res = await api().pick_folder(t("settings_model_dir"), $("cfgModelDir").value);
      if (res.ok && res.path) { $("cfgModelDir").value = res.path; refreshSettingsDirtyState(); }
    };
    $("cfgOpenModelDir").onclick = () => openFolderWithToast($("cfgModelDir").value);
    $("cfgToggleKeyBtn").onclick = () => {
      state.keyVisible = !state.keyVisible;
      $("cfgCivitaiKey").type = state.keyVisible ? "text" : "password";
      renderKeyToggleIcon();
    };
    $("cfgClearKeyBtn").onclick = () => {
      $("cfgCivitaiKey").value = "";
      refreshSettingsDirtyState();
      toast(t("toast_key_cleared_hint"), "info");
    };
    $("cfgTestLlmBtn").onclick = async () => {
      const url = ($("cfgLlmUrl").value || "").trim();
      const statusEl = $("cfgLlmTestStatus");
      const modelsRow = $("cfgLlmModelsRow");
      statusEl.textContent = t("settings_llm_testing");
      setStatusTone(statusEl, "warn");
      modelsRow.style.display = "none";
      const res = await api().test_llm_connection(url);
      if (res.ok) {
        const httpOk = res.status >= 200 && res.status < 300;
        const msg = t("settings_llm_ok", { status: res.status });
        statusEl.textContent = msg;
        setStatusTone(statusEl, httpOk ? "ok" : "warn");
        toast(msg, httpOk ? "ok" : "warn");
        if (res.models && res.models.length) {
          modelsRow.style.display = "flex";
          modelsRow.innerHTML = `<span class="field-hint" style="width:100%">${esc(t("settings_llm_models_tip"))}</span>` +
            res.models.map((m) => `<button class="chip" style="cursor:pointer" data-pick-model="${esc(m)}">${esc(m)}</button>`).join("");
          modelsRow.querySelectorAll("[data-pick-model]").forEach((b) => {
            b.onclick = () => {
              $("cfgLlmModel").value = b.dataset.pickModel;
              refreshSettingsDirtyState();
              toast(t("toast_item_added", { item: b.dataset.pickModel }), "info");
            };
          });
        }
      } else {
        const msg = t("settings_llm_fail", { err: res.error || t("err_unknown") });
        statusEl.textContent = msg;
        setStatusTone(statusEl, "err");
        toast(msg, "err");
      }
    };
    $("cfgSaveBtn").onclick = async () => {
      const updates = {
        LORA_DIR: $("cfgLoraDir").value.trim(),
        MODEL_DIR: $("cfgModelDir").value.trim(),
        LLM_URL: $("cfgLlmUrl").value.trim(),
        LLM_MODEL: $("cfgLlmModel").value.trim(),
        LLM_TIMEOUT_SEC: $("cfgLlmTimeout").value.trim(),
        CIVITAI_API_KEY: $("cfgCivitaiKey").value.trim(),
      };
      const prevLoraDir = state.config.LORA_DIR || "";
      const prevModelDir = state.config.MODEL_DIR || "";
      const res = await api().save_config(updates);
      if (res.ok) {
        state.config = res.config;
        state.loraStatus = res.lora_status;
        state.modelStatus = res.model_status;
        state.trees.lora = null;
        state.trees.model = null;
        if (prevLoraDir !== (state.config.LORA_DIR || "")) state.treeExpanded.lora.clear();
        if (prevModelDir !== (state.config.MODEL_DIR || "")) state.treeExpanded.model.clear();
        refreshSettingsDirtyState();
        renderSidebarPills();
        renderLoraStatus();
        renderModelStatus();
        renderTree("lora");
        renderTree("model");
        toast(t("settings_saved_toast"), "ok");
      } else {
        toast(res.error || t("err_save_failed"), "err");
      }
    };
    $("cfgExportBtn").onclick = async () => {
      const includeKey = Boolean($("cfgExportKeyChk").checked);
      const res = await api().export_config_bundle(includeKey);
      if (res && res.ok) {
        toast(t("settings_exported_toast", { path: res.path }), "ok");
      } else if (res && !res.cancelled) {
        toast(res.error || t("err_export_failed"), "err");
      }
    };
    $("cfgImportBtn").onclick = async () => {
      const prevLoraDir = state.config.LORA_DIR || "";
      const prevModelDir = state.config.MODEL_DIR || "";
      const res = await api().import_config_bundle("");
      if (res && res.ok) {
        state.config = res.config || {};
        state.prefs = res.prefs || state.prefs;
        state.lang = state.prefs.ui_lang || state.lang;
        state.theme = state.prefs.ui_theme || state.theme;
        state.loraStatus = res.lora_status || {};
        state.modelStatus = res.model_status || {};
        state.baseModels = res.base_models || state.baseModels;
        state.trees.lora = null;
        state.trees.model = null;
        if (prevLoraDir !== (state.config.LORA_DIR || "")) state.treeExpanded.lora.clear();
        if (prevModelDir !== (state.config.MODEL_DIR || "")) state.treeExpanded.model.clear();
        applyTheme();
        populateSettings();
        applyI18n();
        toast(t("settings_imported_toast"), "ok");
      } else if (res && !res.cancelled) {
        toast(t("settings_import_fail_toast", { err: res.error || t("err_unknown") }), "err");
      }
    };
    $("bmAddBtn").onclick = async () => {
      const name = ($("bmNameInput").value || "").trim();
      const aliases = ($("bmAliasesInput").value || "").trim();
      if (!name) return toast(t("toast_input_empty"), "warn");
      const res = await api().add_custom_base_model(name, aliases);
      if (res.ok) {
        state.baseModels = res.base_models;
        $("bmNameInput").value = "";
        $("bmAliasesInput").value = "";
        renderBaseModels();
        toast(t("settings_base_added", { name }), "ok");
      } else {
        toast(res.error || t("err_generic"), "err");
      }
    };
  }

  // ------------------------------------------------------------------
  // Bootstrap
  // ------------------------------------------------------------------
  function disableSpellcheckInTree(root) {
    if (!root) return;
    const sel = 'input[type="text"], input:not([type]), textarea';
    if (root.matches && root.matches(sel)) {
      root.setAttribute("spellcheck", "false");
      root.setAttribute("autocorrect", "off");
      root.setAttribute("autocapitalize", "off");
    }
    if (root.querySelectorAll) {
      root.querySelectorAll(sel).forEach((el) => {
        el.setAttribute("spellcheck", "false");
        el.setAttribute("autocorrect", "off");
        el.setAttribute("autocapitalize", "off");
      });
    }
  }

  async function init() {
    disableSpellcheckInTree(document.body);
    if (window.MutationObserver) {
      const mo = new MutationObserver((mutations) => {
        for (const m of mutations) {
          for (const node of m.addedNodes || []) {
            if (node.nodeType === 1) disableSpellcheckInTree(node);
          }
        }
      });
      mo.observe(document.body, { childList: true, subtree: true });
    }
    bindEvents();
    bindDragAndDrop();
    const res = await api().get_bootstrap();
    if (!res || !res.ok) {
      toast(t("err_init_api"), "err");
      return;
    }
    state.mode = res.mode;
    state.appInfo = res.app_info || {};
    state.paths = res.paths || {};
    state.config = res.config || {};
    state.prefs = res.prefs || {};
    state.lang = state.prefs.ui_lang || "zh";
    state.theme = state.prefs.ui_theme || "dark";
    state.loraStatus = res.lora_status || {};
    state.modelStatus = res.model_status || {};
    state.baseModels = res.base_models || { builtin: [], builtin_aliases: {}, builtin_meta: {}, custom: [] };

    applyTheme();
    populateSettings();
    applyI18n();
    switchTab(state.prefs.last_tab || "lora", false);

    // Re-attach any active tasks
    const tasks = res.tasks || {};
    ["lora", "model"].forEach((tool) => {
      if (tasks[tool] && tasks[tool].status === "running") {
        startTaskPolling(tool, tasks[tool].task_id, tasks[tool].action);
      }
    });
  }

  if (window.pywebview && window.pywebview.api) {
    init();
  } else {
    window.addEventListener("pywebviewready", init, { once: true });
  }
})();
