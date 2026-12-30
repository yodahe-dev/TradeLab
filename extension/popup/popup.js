(() => {
  const CFG = globalThis.SE_CONFIG || {};
  const API_BASE = CFG.API_BASE_URL || "http://127.0.0.1:8000";
  const WEB_URL = CFG.WEB_APP_URL || "http://localhost:3000";
  const KEYS = CFG.STORAGE_KEYS || {
    clerkToken: "se_clerk_token",
    userProfile: "se_user_profile",
    scalpWatches: "tradelab_scalp_watches"
  };
  const WAITING_KEY = "tradelab_waiting_trades";
  const PAIR_CACHE_KEY = "tradelab_pair_cache_v1";
  const SESSION_META_KEY = "se_session_meta_v1";
  const LAYOUT_KEY = "tradelab_dock_layout_v1";
  const THEME_KEY = "tradelab_theme_v1";
  const SESSION_TTL_MS = 365 * 24 * 60 * 60 * 1000;

  const state = {
    mode: "REAL_COMP",
    pair: "XAU/USD",
    pairId: null,
    pairs: [],
    pairMap: {},
    token: "",
    authed: true,
    useCustomDate: false,
    aspectRatio: "16:9",
    theme: "dark",
    pasteTarget: "after",
    rawCaptures: { before: null, after: null },
    captures: { before: null, after: null },
    lists: { accounts: [], competitions: [], "copy-streams": [] },
    crudResource: "pairs",
    pendingPairResolver: null
  };

  let pairSearchTimer = null;

  const $ = (id) => document.getElementById(id);

  function isContextValid() {
    try {
      return Boolean(globalThis.chrome?.runtime?.id && globalThis.chrome?.storage?.local);
    } catch {
      return false;
    }
  }

  function readLocal(key, fallback = "") {
    try {
      return window.localStorage.getItem(key) || fallback;
    } catch {
      return fallback;
    }
  }

  function writeLocal(key, val) {
    try {
      window.localStorage.setItem(key, val);
    } catch {}
  }

  async function safeStorageGet(keys) {
    if (!isContextValid()) return {};
    try {
      return (await chrome.storage.local.get(keys)) || {};
    } catch {
      return {};
    }
  }

  async function safeStorageSet(obj) {
    if (!isContextValid()) return;
    try {
      await chrome.storage.local.set(obj);
    } catch {}
  }

  async function safeStorageRemove(keys) {
    if (!isContextValid()) return;
    try {
      await chrome.storage.local.remove(keys);
    } catch {}
  }

  async function safeSendMessage(msg) {
    if (!isContextValid()) return null;
    try {
      return await chrome.runtime.sendMessage(msg);
    } catch {
      return null;
    }
  }

  function normalizePair(raw) {
    if (!raw) return "";
    const cleaned = String(raw).toUpperCase().replace(/[^A-Z0-9/]/g, "");
    if (cleaned.includes("/")) return cleaned;
    if (cleaned.length === 6) return `${cleaned.slice(0, 3)}/${cleaned.slice(3)}`;
    return cleaned;
  }

  function pairKey(sym) {
    return String(sym || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
  }

  function updateMarquee() {
    const track = $("bgMarqueeTrack");
    if (!track) return;
    const symbols = state.pairs.length
      ? state.pairs.map((p) => normalizePair(p.symbol)).join(" · ")
      : "XAU/USD · GBP/JPY · EUR/USD";
    const chunk = `TRADELAB SMC · ${state.pair} · PERSONAL MODE · ${symbols} · `;
    track.textContent = chunk.repeat(4);
  }

  function applySideLed() {
    const side = $("sideSelect")?.value === "SELL" ? "SELL" : "BUY";
    document.body.setAttribute("data-side", side);
    const sideSelect = $("sideSelect");
    if (sideSelect) {
      sideSelect.classList.toggle("tl-side-sell", side === "SELL");
      sideSelect.classList.toggle("tl-side-buy", side === "BUY");
    }
    void safeStorageSet({ tradelab_side_led: side });
  }

  function detectDefaultRatio() {
    const saved = readLocal(LAYOUT_KEY, "");
    if (saved === "16:9" || saved === "9:16") return saved;
    if (window.innerWidth >= 680 || window.innerWidth > window.innerHeight) return "16:9";
    return "9:16";
  }

  function applyLayoutMode(ratio) {
    const next = ratio === "9:16" ? "9:16" : "16:9";
    state.aspectRatio = next;
    document.body.classList.toggle("tl-wide", next === "16:9");
    if ($("rotateRatioBtn")) $("rotateRatioBtn").textContent = next;
    writeLocal(LAYOUT_KEY, next);
    void safeStorageSet({ [LAYOUT_KEY]: next });
  }

  function applyThemeMode(theme) {
    const next = theme === "light" ? "light" : "dark";
    state.theme = next;
    document.documentElement.classList.toggle("tl-light", next === "light");
    document.body.classList.toggle("tl-light", next === "light");
    if ($("themeToggleBtn")) {
      $("themeToggleBtn").textContent = next === "light" ? "Dark" : "Light";
    }
    writeLocal(THEME_KEY, next);
    void safeStorageSet({ [THEME_KEY]: next });
  }

  function setPasteTarget(stage) {
    state.pasteTarget = stage === "before" ? "before" : "after";
    $("afterSlot")?.classList.toggle("tl-paste-armed", state.pasteTarget === "after");
    $("beforeSlot")?.classList.toggle("tl-paste-armed", state.pasteTarget === "before");
  }

  function unlockWorkspace() {
    state.authed = true;
    $("authGate")?.classList.add("hidden");
    $("authedContent")?.classList.remove("hidden");
  }

  function setMsg(text, isError = false) {
    const el = $("statusMsg");
    if (!el) return;
    el.textContent = text;
    el.style.color = isError ? "var(--sell-fg)" : "var(--buy-fg)";
  }

  function showSaveAnimation(phase, text) {
    const box = $("saveAnimBox");
    const ring = $("saveAnimRing");
    const tick = $("saveAnimTick");
    const label = $("saveAnimLabel");
    if (!box || !ring || !tick || !label) return;
    box.classList.remove("hidden");
    label.textContent = text;
    if (phase === "loading") {
      ring.classList.remove("hidden");
      tick.classList.add("hidden");
    } else {
      ring.classList.add("hidden");
      tick.classList.remove("hidden");
    }
  }

  function hideSaveAnimation() {
    $("saveAnimBox")?.classList.add("hidden");
  }

  async function apiFetch(path, options = {}) {
    const headers = {
      ...(options.headers || {}),
      "X-Client-Source": "extension"
    };
    if (state.token) {
      headers.Authorization = `Bearer ${state.token}`;
    }

    return fetch(`${API_BASE}${path}`, {
      ...options,
      headers
    });
  }

  async function apiGet(path) {
    const res = await apiFetch(path, { method: "GET" });
    if (!res.ok) throw new Error(`${path} (${res.status})`);
    return res.json();
  }

  function findMatchingPairs(queryText) {
    const q = pairKey(queryText);
    if (!q) return state.pairs.slice(0, 8);
    const starts = state.pairs.filter((p) => pairKey(p.symbol).startsWith(q));
    const contains = state.pairs.filter(
      (p) => pairKey(p.symbol).includes(q) && !starts.includes(p)
    );
    return [...starts, ...contains].slice(0, 8);
  }

  function syncPairUi() {
    const input = $("pairSearchInput");
    const createBtn = $("createPairBtn");
    const normalized = normalizePair(state.pair || "XAU/USD");
    const key = pairKey(normalized);

    if (input && document.activeElement !== input) {
      input.value = normalized;
    }

    const matched = state.pairs.find((p) => pairKey(p.symbol) === key);
    if (matched) {
      state.pairId = matched.id;
      createBtn?.classList.add("hidden");
    } else if (state.pairMap[key]) {
      state.pairId = state.pairMap[key];
      createBtn?.classList.add("hidden");
    } else {
      state.pairId = null;
      createBtn?.classList.toggle("hidden", key.length < 3);
    }

    updateMarquee();
  }

  function renderPairSuggestions(queryText) {
    const box = $("pairSuggestBox");
    const createBtn = $("createPairBtn");
    if (!box) return;

    const raw = String(queryText || "").trim();
    const normalized = normalizePair(raw);
    const key = pairKey(normalized);
    const matches = findMatchingPairs(raw);
    const exactMatch = state.pairs.find((p) => pairKey(p.symbol) === key);

    if (exactMatch) {
      state.pair = normalizePair(exactMatch.symbol);
      state.pairId = exactMatch.id;
      createBtn?.classList.add("hidden");
    } else {
      state.pairId = state.pairMap[key] || null;
      createBtn?.classList.toggle("hidden", Boolean(state.pairId) || key.length < 3);
    }

    if (!raw && !matches.length) {
      box.classList.add("hidden");
      return;
    }

    box.innerHTML = "";
    for (const p of matches) {
      const row = document.createElement("div");
      row.className = "tl-suggest-item";
      row.innerHTML = `<span>${normalizePair(p.symbol)}</span><span class="tl-kicker">EXISTS</span>`;
      row.addEventListener("mousedown", (e) => {
        e.preventDefault();
        state.pair = normalizePair(p.symbol);
        state.pairId = p.id;
        if ($("pairSearchInput")) $("pairSearchInput").value = state.pair;
        createBtn?.classList.add("hidden");
        box.classList.add("hidden");
        updateMarquee();
        setMsg(`Selected ${state.pair}`);
      });
      box.appendChild(row);
    }

    if (raw && !exactMatch && !state.pairMap[key] && key.length >= 3) {
      const addRow = document.createElement("div");
      addRow.className = "tl-suggest-item";
      addRow.innerHTML = `<span>Create ${normalized}</span><span class="tl-kicker">NEW</span>`;
      addRow.addEventListener("mousedown", async (e) => {
        e.preventDefault();
        box.classList.add("hidden");
        await createPairInDb(normalized);
      });
      box.appendChild(addRow);
    }

    box.classList.toggle("hidden", box.childElementCount === 0);
  }

  async function loadPairCache() {
    const stored = await safeStorageGet([PAIR_CACHE_KEY]);
    const cached = stored[PAIR_CACHE_KEY];
    if (cached && typeof cached === "object") {
      const nextMap = {};
      const nextPairs = [];
      for (const [k, id] of Object.entries(cached)) {
        const key = pairKey(k);
        if (!key || !id) continue;
        nextMap[key] = id;
        nextPairs.push({ id, symbol: normalizePair(key) });
      }
      state.pairMap = nextMap;
      state.pairs = nextPairs;
    }
  }

  async function fetchPairsAndMatch(targetPair, searchQuery = "") {
    const normalized = normalizePair(targetPair || state.pair || "XAU/USD");
    state.pair = normalized;
    const key = pairKey(normalized);

    if (state.pairMap[key]) state.pairId = state.pairMap[key];

    try {
      const qs = searchQuery ? `?q=${encodeURIComponent(pairKey(searchQuery))}` : "";
      const data = await apiGet(`/pairs${qs}`);
      const items = Array.isArray(data) ? data : data?.items || [];
      const nextMap = searchQuery ? { ...state.pairMap } : {};
      const parsedPairs = [];

      for (const p of items) {
        const sym = normalizePair(p?.symbol || p?.pair || p?.code || "");
        const k = pairKey(sym);
        if (!k || !p?.id) continue;
        nextMap[k] = p.id;
        parsedPairs.push({ id: p.id, symbol: sym, asset_class: p.asset_class || "forex" });
      }

      state.pairMap = nextMap;
      if (!searchQuery) {
        state.pairs = parsedPairs;
        await safeStorageSet({ [PAIR_CACHE_KEY]: nextMap });
      } else {
        const byKey = new Map(state.pairs.map((x) => [pairKey(x.symbol), x]));
        for (const x of parsedPairs) byKey.set(pairKey(x.symbol), x);
        state.pairs = Array.from(byKey.values());
      }
      state.pairId = nextMap[key] || null;
    } catch {
      state.pairId = state.pairMap[key] || null;
    }

    syncPairUi();
  }

  async function createPairInDb(symbolToCreate) {
    const normalized = normalizePair(symbolToCreate || state.pair);
    const key = pairKey(normalized);
    if (!key || key.length < 3) {
      setMsg("Enter a valid pair symbol", true);
      return false;
    }

    if (state.pairMap[key]) {
      state.pair = normalized;
      state.pairId = state.pairMap[key];
      syncPairUi();
      setMsg(`${normalized} already exists`);
      return true;
    }

    const res = await apiFetch("/pairs/ensure", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        symbol: key,
        asset_class: key.includes("XAU") || key.includes("XAG") ? "metals" : "forex"
      })
    });

    if (!res.ok) {
      setMsg(`Create pair failed (${res.status})`, true);
      return false;
    }

    const payload = await res.json().catch(() => ({}));
    const pairObj = payload?.pair || payload;
    const items = Array.isArray(payload?.items) ? payload.items : null;

    if (items) {
      const nextMap = {};
      const parsed = [];
      for (const p of items) {
        const sym = normalizePair(p?.symbol || "");
        const k = pairKey(sym);
        if (!k || !p?.id) continue;
        nextMap[k] = p.id;
        parsed.push({ id: p.id, symbol: sym, asset_class: p.asset_class || "forex" });
      }
      state.pairMap = nextMap;
      state.pairs = parsed;
      await safeStorageSet({ [PAIR_CACHE_KEY]: nextMap });
    }

    if (pairObj?.id) {
      state.pair = normalized;
      state.pairId = pairObj.id;
      state.pairMap[key] = pairObj.id;
      await safeStorageSet({ [PAIR_CACHE_KEY]: state.pairMap });
      syncPairUi();
      setMsg(payload?.created ? `Created ${normalized}` : `Selected ${normalized}`);
      return true;
    }
    return false;
  }

  function askPairCreationConfirm(pairName) {
    return new Promise((resolve) => {
      const pop = $("pairConfirmPopover");
      const txt = $("pairConfirmText");
      if (!pop || !txt) return resolve(false);
      state.pendingPairResolver = resolve;
      txt.textContent = `Create ${pairName} pair?`;
      pop.classList.remove("hidden");
    });
  }

  function resolvePairConfirm(confirmed) {
    $("pairConfirmPopover")?.classList.add("hidden");
    const resolver = state.pendingPairResolver;
    state.pendingPairResolver = null;
    if (resolver) resolver(confirmed);
  }

  async function ensurePairExists() {
    const key = pairKey(state.pair);
    if (state.pairId || state.pairMap[key]) {
      state.pairId = state.pairId || state.pairMap[key];
      return true;
    }
    await fetchPairsAndMatch(state.pair);
    if (state.pairId) return true;

    const confirmed = await askPairCreationConfirm(state.pair);
    if (!confirmed) {
      setMsg(`Cancelled creating ${state.pair}`, true);
      return false;
    }
    return createPairInDb(state.pair);
  }

  function updateRiskRewardBadge() {
    const rrEl = $("rrBadge");
    if (!rrEl) return;

    const entry = parseFloat($("entryInput")?.value);
    const sl = parseFloat($("slInput")?.value);
    const tp = parseFloat($("tpInput")?.value);

    if (!Number.isFinite(entry) || !Number.isFinite(sl) || !Number.isFinite(tp)) {
      rrEl.textContent = "R:R --";
      rrEl.style.color = "var(--muted)";
      return;
    }

    const risk = Math.abs(entry - sl);
    const reward = Math.abs(tp - entry);
    if (risk <= 0 || reward <= 0) {
      rrEl.textContent = "R:R --";
      rrEl.style.color = "var(--muted)";
      return;
    }

    const rr = reward / risk;
    rrEl.textContent = `R:R 1:${rr.toFixed(2)}`;
    rrEl.style.color = rr >= 2 ? "var(--buy-fg)" : rr >= 1 ? "var(--text)" : "var(--sell-fg)";
  }

  function autoDetectSide() {
    const entry = parseFloat($("entryInput").value);
    const sl = parseFloat($("slInput").value);
    const tp = parseFloat($("tpInput").value);
    const badge = $("autoSideBadge");

    let detected = null;
    if (!Number.isNaN(entry) && !Number.isNaN(tp) && tp !== entry) {
      detected = tp > entry ? "BUY" : "SELL";
    } else if (!Number.isNaN(entry) && !Number.isNaN(sl) && sl !== entry) {
      detected = sl < entry ? "BUY" : "SELL";
    }

    if (!detected) {
      badge.textContent = `AUTO: ${$("sideSelect").value}`;
      applySideLed();
      updateRiskRewardBadge();
      return;
    }

    $("sideSelect").value = detected;
    badge.textContent = `AUTO: ${detected}`;
    badge.className = detected === "BUY" ? "tl-side-buy tl-mono" : "tl-side-sell tl-mono";
    badge.style.fontSize = "10px";
    applySideLed();
    updateRiskRewardBadge();
  }

  function buildIsoFromTimeAndDate(timeVal, dateVal) {
    if (!timeVal) return null;
    const now = new Date();
    const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
    const datePart = state.useCustomDate && dateVal ? dateVal : today;
    const d = new Date(`${datePart}T${timeVal}:00`);
    return Number.isNaN(d.getTime()) ? null : d.toISOString();
  }

  function syncWaitingEndTime() {
    const isWaiting = $("statusSelect")?.value === "WAITING";
    const endTime = $("endTimeInput");
    const endDate = $("endDateInput");
    if (endTime) {
      if (isWaiting) endTime.value = "";
      endTime.disabled = isWaiting;
      endTime.closest("label")?.classList.toggle("hidden", isWaiting);
    }
    if (endDate) {
      if (isWaiting) endDate.value = "";
      endDate.disabled = isWaiting;
      endDate.closest("label")?.classList.toggle("hidden", isWaiting);
    }
  }

  function renderPreview(stage) {
    const dataUrl = state.captures[stage];
    const img = $(stage === "after" ? "afterPreview" : "beforePreview");
    const clr = $(stage === "after" ? "clearAfterBtn" : "clearBeforeBtn");
    if (!img || !clr) return;
    if (dataUrl) {
      img.src = dataUrl;
      img.classList.remove("hidden");
      clr.classList.remove("hidden");
    } else {
      img.src = "";
      img.classList.add("hidden");
      clr.classList.add("hidden");
    }
  }

  function transformImageToRatio(dataUrl, ratio) {
    return new Promise((resolve) => {
      const img = new Image();
      img.onload = () => {
        const srcW = img.naturalWidth || img.width;
        const srcH = img.naturalHeight || img.height;
        if (!srcW || !srcH) return resolve(dataUrl);

        const wantsPortrait = ratio === "9:16";
        const isPortrait = srcH > srcW;

        const rotCanvas = document.createElement("canvas");
        const rotCtx = rotCanvas.getContext("2d");
        if (!rotCtx) return resolve(dataUrl);

        if (wantsPortrait !== isPortrait) {
          rotCanvas.width = srcH;
          rotCanvas.height = srcW;
          rotCtx.translate(rotCanvas.width / 2, rotCanvas.height / 2);
          rotCtx.rotate(wantsPortrait ? Math.PI / 2 : -Math.PI / 2);
          rotCtx.drawImage(img, -srcW / 2, -srcH / 2);
        } else {
          rotCanvas.width = srcW;
          rotCanvas.height = srcH;
          rotCtx.drawImage(img, 0, 0);
        }

        const targetRatio = wantsPortrait ? 9 / 16 : 16 / 9;
        let cropW = rotCanvas.width;
        let cropH = Math.round(cropW / targetRatio);
        if (cropH > rotCanvas.height) {
          cropH = rotCanvas.height;
          cropW = Math.round(cropH * targetRatio);
        }
        const sx = Math.max(0, Math.floor((rotCanvas.width - cropW) / 2));
        const sy = Math.max(0, Math.floor((rotCanvas.height - cropH) / 2));

        const maxSide = wantsPortrait ? 900 : 1440;
        const scale = Math.min(1, maxSide / Math.max(cropW, cropH));
        const outW = Math.max(1, Math.round(cropW * scale));
        const outH = Math.max(1, Math.round(cropH * scale));

        const out = document.createElement("canvas");
        out.width = outW;
        out.height = outH;
        const outCtx = out.getContext("2d");
        if (!outCtx) return resolve(rotCanvas.toDataURL("image/jpeg", 0.85));
        outCtx.drawImage(rotCanvas, sx, sy, cropW, cropH, 0, 0, outW, outH);
        resolve(out.toDataURL("image/jpeg", 0.85));
      };
      img.onerror = () => resolve(dataUrl);
      img.src = dataUrl;
    });
  }

  async function recomputeRatioPreviews() {
    for (const stage of ["after", "before"]) {
      const raw = state.rawCaptures[stage];
      if (!raw) {
        state.captures[stage] = null;
        renderPreview(stage);
        continue;
      }
      state.captures[stage] = await transformImageToRatio(raw, state.aspectRatio);
      renderPreview(stage);
    }
  }

  async function applyImageToStage(stage, rawDataUrl, sourceLabel) {
    state.rawCaptures[stage] = rawDataUrl;
    state.captures[stage] = await transformImageToRatio(rawDataUrl, state.aspectRatio);
    setPasteTarget(stage);
    await safeStorageSet({ [`tradelab_raw_${stage}`]: rawDataUrl });
    renderPreview(stage);
    setMsg(`${stage.toUpperCase()} ${sourceLabel} (${state.aspectRatio})`);
  }

  function populateSelect(el, items, placeholder) {
    if (!el) return;
    el.innerHTML = "";
    const noneOpt = document.createElement("option");
    noneOpt.value = "";
    noneOpt.textContent = placeholder;
    el.appendChild(noneOpt);
    for (const item of items) {
      const opt = document.createElement("option");
      opt.value = item.id;
      opt.textContent = item.name || item.title || item.provider_name || "Unnamed";
      el.appendChild(opt);
    }
  }

  async function renderWaitingQueue() {
    const stored = await safeStorageGet(WAITING_KEY);
    const list = Array.isArray(stored[WAITING_KEY]) ? stored[WAITING_KEY] : [];
    const ul = $("waitingList");
    const countEl = $("waitingCount");
    if (!ul || !countEl) return;
    countEl.textContent = String(list.length);
    ul.innerHTML = "";
    if (!list.length) {
      ul.innerHTML = `<li class="tl-kicker" style="padding: 6px 2px;">No waiting trades.</li>`;
      return;
    }

    for (const item of list) {
      const li = document.createElement("li");
      li.className = "tl-capture-slot";
      const hasSlTp = Number(item.stop_loss) > 0 && Number(item.take_profit) > 0;
      const tag = hasSlTp ? "ARMED" : "NO SL/TP";
      const sideCls = item.side === "SELL" ? "tl-side-sell" : "tl-side-buy";
      li.innerHTML = `
        <div class="tl-row-head">
          <span class="tl-mono" style="font-weight: 700;">${item.pair} <span class="${sideCls}">${item.side}</span></span>
          <span class="tl-kicker">${tag}</span>
        </div>
        <div class="tl-grid-2">
          <input type="number" step="any" data-sl placeholder="SL" value="${item.stop_loss ?? ""}" class="tl-input-sm" />
          <input type="number" step="any" data-tp placeholder="TP" value="${item.take_profit ?? ""}" class="tl-input-sm" />
        </div>
        <div style="display: flex; gap: 6px;">
          <button type="button" data-act="done" class="tl-btn tl-btn-xs" style="flex: 1;">Set SL/TP → DONE</button>
          <button type="button" data-act="remove" class="tl-btn tl-btn-xs">Remove + P&L</button>
        </div>
      `;

      li.querySelector('[data-act="done"]').addEventListener("click", async () => {
        const sl = parseFloat(li.querySelector("[data-sl]").value);
        const tp = parseFloat(li.querySelector("[data-tp]").value);
        if (!Number.isFinite(sl) || !Number.isFinite(tp) || sl <= 0 || tp <= 0) {
          return setMsg("Enter both valid SL and TP to mark DONE", true);
        }
        const resp = await safeSendMessage({
          type: "RESOLVE_WAITING_SL_TP",
          entryId: item.id,
          stop_loss: sl,
          take_profit: tp,
          status: "WIN"
        });
        if (!resp?.ok) return setMsg(resp?.error || "Failed to update SL/TP", true);
        await renderWaitingQueue();
        setMsg(`${item.pair} marked DONE`);
      });

      li.querySelector('[data-act="remove"]').addEventListener("click", async () => {
        const rawGain = window.prompt(
          `Remove ${item.pair} (${item.side}) from DB.\nHow much did you gain / P&L ($) ? (0 for BE, blank to skip)`,
          "0"
        );
        if (rawGain === null) return;
        const pnl = rawGain.trim() === "" ? null : Number(rawGain);
        if (pnl !== null && !Number.isFinite(pnl)) {
          return setMsg("Enter a valid number for P&L", true);
        }
        const resp = await safeSendMessage({
          type: "DELETE_WAITING_TRADE",
          entryId: item.id,
          realized_pnl: pnl
        });
        if (!resp?.ok) return setMsg(resp?.error || "Failed to delete trade", true);
        await renderWaitingQueue();
        setMsg(`Removed ${item.pair}${pnl !== null ? ` (P&L: ${pnl})` : ""}`);
      });

      ul.appendChild(li);
    }
  }

  async function verifyAuth() {
    if (!isContextValid()) return true;
    const stored = await safeStorageGet([
      KEYS.clerkToken,
      SESSION_META_KEY,
      LAYOUT_KEY,
      THEME_KEY,
      "tradelab_raw_before",
      "tradelab_raw_after"
    ]);
    applyLayoutMode(stored[LAYOUT_KEY] || detectDefaultRatio());
    applyThemeMode(stored[THEME_KEY] || readLocal(THEME_KEY, "dark"));

    state.token = String(stored[KEYS.clerkToken] || "").trim();

    if (stored.tradelab_raw_after) state.rawCaptures.after = stored.tradelab_raw_after;
    if (stored.tradelab_raw_before) state.rawCaptures.before = stored.tradelab_raw_before;
    await recomputeRatioPreviews();

    unlockWorkspace();
    updateMarquee();

    await safeStorageSet({
      [SESSION_META_KEY]: {
        verified_at: Date.now(),
        expires_at: Date.now() + SESSION_TTL_MS
      }
    });

    return true;
  }

  async function loadLists() {
    const [accs, comps, copies] = await Promise.all([
      apiGet("/accounts").catch(() => null),
      apiGet("/competitions").catch(() => null),
      apiGet("/copy-streams").catch(() => null)
    ]);
    if (accs) state.lists.accounts = Array.isArray(accs) ? accs : accs?.items || [];
    if (comps) state.lists.competitions = Array.isArray(comps) ? comps : comps?.items || [];
    if (copies) state.lists["copy-streams"] = Array.isArray(copies) ? copies : copies?.items || [];

    populateSelect($("accountSelect"), state.lists.accounts, "None (optional)");
    populateSelect($("compSelect"), state.lists.competitions, "None (optional)");
    populateSelect($("copySelect"), state.lists["copy-streams"], "None");
  }

  async function detectPairAndCheckDb() {
    if (!isContextValid()) return;
    let pair = "";
    try {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      if (tab?.id) {
        const res = await chrome.tabs.sendMessage(tab.id, { type: "GET_CHART_PAIR" });
        pair = normalizePair(res?.pair);
      }
    } catch {}
    const resolvedPair = pair || state.pair || "XAU/USD";
    await fetchPairsAndMatch(resolvedPair);
  }

  function syncModeFields() {
    const m = state.mode;
    const needsAcc = m === "REAL" || m === "REAL_COMP";
    const needsComp = m === "COMP_ONLY" || m === "REAL_COMP";
    $("accountRow")?.classList.toggle("hidden", !needsAcc);
    $("compRow")?.classList.toggle("hidden", !needsComp);
    $("realMoneyRow")?.classList.toggle("hidden", !needsAcc);
    $("manualPnlField")?.classList.toggle("hidden", !["MANUAL_CLOSE", "BE"].includes($("statusSelect").value));
    syncWaitingEndTime();
  }

  async function captureStage(stage) {
    setPasteTarget(stage);
    let res = await safeSendMessage({ type: "CAPTURE_VIEW" });
    if (!res?.ok || !res.dataUrl) {
      try {
        const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
        if (tab?.id) {
          res = await chrome.tabs.sendMessage(tab.id, { type: "CAPTURE_CHART_ONLY" });
        }
      } catch {}
    }
    if (!res?.ok || !res.dataUrl) return setMsg(res?.error || "Capture failed", true);
    await applyImageToStage(stage, res.dataUrl, "captured");
  }

  function bindFileUpload(inputId, stage) {
    $(inputId)?.addEventListener("change", (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = async () => {
        await applyImageToStage(stage, String(reader.result || ""), "uploaded");
      };
      reader.readAsDataURL(file);
    });
  }

  function bindPasteAndDrop(slotId, stage) {
    const slot = $(slotId);
    if (!slot) return;
    slot.addEventListener("click", () => setPasteTarget(stage));
    slot.addEventListener("dragover", (e) => {
      e.preventDefault();
      setPasteTarget(stage);
    });
    slot.addEventListener("drop", (e) => {
      e.preventDefault();
      const file = e.dataTransfer?.files?.[0];
      if (!file || !file.type.startsWith("image/")) return;
      const reader = new FileReader();
      reader.onload = async () => {
        await applyImageToStage(stage, String(reader.result || ""), "dropped");
      };
      reader.readAsDataURL(file);
    });
  }

  document.addEventListener("paste", (e) => {
    const items = Array.from(e.clipboardData?.items || []);
    const imgItem = items.find((it) => it.type.startsWith("image/"));
    if (!imgItem) return;
    const file = imgItem.getAsFile();
    if (!file) return;
    e.preventDefault();
    const reader = new FileReader();
    reader.onload = async () => {
      await applyImageToStage(state.pasteTarget, String(reader.result || ""), "pasted");
    };
    reader.readAsDataURL(file);
  });

  async function uploadCapture(entryId, stage, dataUrl) {
    const blob = await (await fetch(dataUrl)).blob();
    const form = new FormData();
    form.append("journal_entry_id", entryId);
    form.append("stage", stage);
    form.append("file", blob, `${stage}.jpg`);

    const res = await apiFetch("/attachments/upload", {
      method: "POST",
      body: form
    });
    if (!res.ok) throw new Error(`Upload ${stage} failed (${res.status})`);
  }

  function resetFormForNextTrade() {
    [
      "entryInput",
      "slInput",
      "tpInput",
      "slMoneyInput",
      "tpMoneyInput",
      "pnlInput",
      "openTimeInput",
      "endTimeInput",
      "openDateInput",
      "endDateInput"
    ].forEach((id) => {
      const el = $(id);
      if (el) el.value = "";
    });
    state.rawCaptures = { before: null, after: null };
    state.captures = { before: null, after: null };
    renderPreview("after");
    renderPreview("before");
    autoDetectSide();
    syncWaitingEndTime();
  }

  function validateAllRequiredFields() {
    const entryVal = parseFloat($("entryInput").value);
    const slVal = parseFloat($("slInput").value);
    const tpVal = parseFloat($("tpInput").value);
    if (!Number.isFinite(entryVal) || !Number.isFinite(slVal) || !Number.isFinite(tpVal)) {
      return "Insert Entry, SL, and TP before saving";
    }
    if (!state.captures.after || !state.captures.before) {
      return "Capture, paste (Ctrl+V), or upload both AFTER and BEFORE screenshots";
    }
    return null;
  }

  async function submitTrade() {
    const status = $("statusSelect").value;
    const isReal = state.mode === "REAL" || state.mode === "REAL_COMP";
    const needsComp = state.mode === "COMP_ONLY" || state.mode === "REAL_COMP";
    const openedAtIso =
      buildIsoFromTimeAndDate($("openTimeInput")?.value, $("openDateInput")?.value) ||
      new Date().toISOString();
    const closedAtIso =
      status === "WAITING"
        ? null
        : buildIsoFromTimeAndDate($("endTimeInput")?.value, $("endDateInput")?.value);

    const validationErr = validateAllRequiredFields();
    if (validationErr) return setMsg(validationErr, true);

    const pairReady = await ensurePairExists();
    if (!pairReady) return;

    const entryVal = parseFloat($("entryInput").value);
    const slVal = parseFloat($("slInput").value);
    const tpVal = parseFloat($("tpInput").value);
    const riskDist = Math.abs(entryVal - slVal);
    const rewardDist = Math.abs(tpVal - entryVal);
    const plannedRr = riskDist > 0 ? Number((rewardDist / riskDist).toFixed(2)) : null;
    const isManualOrBe = ["MANUAL_CLOSE", "BE"].includes(status);

    const payload = {
      pair_id: state.pairId,
      journal_kind: isReal ? "REAL" : "SIGNAL",
      execution_source: state.mode === "COMP_ONLY" ? "competition" : isReal ? "own" : "signal_only",
      account_id: isReal ? $("accountSelect").value || null : null,
      competition_id: needsComp ? $("compSelect").value || null : null,
      copy_stream_id: $("copySelect").value || null,
      trade_style: $("styleSelect").value,
      side: $("sideSelect").value,
      status,
      opened_at: openedAtIso,
      closed_at: closedAtIso,
      entry_price: entryVal,
      stop_loss: slVal,
      take_profit: tpVal,
      planned_rr: plannedRr,
      sl_money_snapshot: isReal ? Number($("slMoneyInput").value) || null : null,
      tp_money_snapshot: isReal ? Number($("tpMoneyInput").value) || null : null,
      manual_pnl_provided: isReal && isManualOrBe,
      pnl_amount: isReal && isManualOrBe ? Number($("pnlInput").value) || 0 : 0,
      has_before_image: true,
      has_after_image: true,
      aspect_ratio: state.aspectRatio
    };

    try {
      showSaveAnimation("loading", "Sending trade & charts to DB…");
      const res = await apiFetch("/journal-entries", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      if (!res.ok) throw new Error(await res.text());
      const saved = await res.json();
      const entryId = saved.id || saved.data?.id || `local_${Date.now()}`;

      await uploadCapture(entryId, "after", state.captures.after);
      await uploadCapture(entryId, "before", state.captures.before);

      if (status === "WAITING") {
        await safeSendMessage({
          type: "WATCH_WAITING_TRADE",
          entry: {
            id: entryId,
            pair: state.pair,
            side: payload.side,
            opened_at: openedAtIso,
            stop_loss: payload.stop_loss,
            take_profit: payload.take_profit,
            tp_sl_unknown: false,
            alert_minutes: 15
          }
        });
      } else {
        await safeSendMessage({ type: "CLEAR_WAITING_TRADE", entryId });
      }

      await safeStorageRemove(["tradelab_raw_before", "tradelab_raw_after"]);
      resetFormForNextTrade();
      await renderWaitingQueue();
      showSaveAnimation("done", "Saved to DB ✓");
      setMsg("Journal entry & charts saved");
      setTimeout(hideSaveAnimation, 2200);
    } catch (err) {
      hideSaveAnimation();
      setMsg(err.message || "Save failed", true);
    }
  }

  function syncCrudDuplicateGuard() {
    const hint = $("crudDuplicateHint");
    const addBtn = $("crudCreateBtn");
    const raw = ($("crudNameInput")?.value || "").trim();
    if (!hint || !addBtn) return;

    if (state.crudResource === "pairs") {
      const key = pairKey(raw);
      const exists = key && (Boolean(state.pairMap[key]) || state.pairs.some((p) => pairKey(p.symbol) === key));
      addBtn.disabled = Boolean(exists);
      if (exists) {
        hint.textContent = `${normalizePair(raw)} already exists (case-insensitive) — select it below.`;
        hint.classList.remove("hidden");
      } else {
        hint.classList.add("hidden");
      }
    } else {
      addBtn.disabled = false;
      hint.classList.add("hidden");
    }
  }

  function renderCrudList() {
    const list = $("crudList");
    if (!list) return;
    list.innerHTML = "";

    const rawFilter = ($("crudNameInput")?.value || "").trim();
    const items =
      state.crudResource === "pairs"
        ? findMatchingPairs(rawFilter)
        : state.lists[state.crudResource] || [];

    for (const item of items) {
      const li = document.createElement("li");
      li.className = "tl-suggest-item";
      const label =
        state.crudResource === "pairs"
          ? normalizePair(item.symbol)
          : item.name || item.title || item.provider_name || "Unnamed";

      li.innerHTML = `
        <span style="overflow: hidden; text-overflow: ellipsis; padding-right: 8px;">${label}</span>
        <div style="display: flex; gap: 4px;">
          ${state.crudResource === "pairs" ? `<button type="button" data-act="use" class="tl-btn tl-btn-xs">Use</button>` : ""}
          <button type="button" data-act="edit" class="tl-btn tl-btn-xs">Edit</button>
          <button type="button" data-act="del" class="tl-btn tl-btn-xs">Del</button>
        </div>
      `;

      li.querySelector('[data-act="use"]')?.addEventListener("click", () => {
        state.pair = label;
        state.pairId = item.id;
        syncPairUi();
        $("crudModal").close();
        setMsg(`Selected ${label}`);
      });

      li.querySelector('[data-act="edit"]').addEventListener("click", async () => {
        const nextName = prompt("Rename:", label)?.trim();
        if (!nextName || pairKey(nextName) === pairKey(label)) return;
        const body =
          state.crudResource === "pairs"
            ? { symbol: pairKey(nextName) }
            : state.crudResource === "copy-streams"
              ? { provider_name: nextName }
              : { name: nextName };
        const res = await apiFetch(`/${state.crudResource}/${item.id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body)
        });
        if (!res.ok) return setMsg(`Update failed (${res.status})`, true);
        if (state.crudResource === "pairs") {
          await fetchPairsAndMatch(state.pair);
        } else {
          await loadLists();
        }
        renderCrudList();
        syncCrudDuplicateGuard();
      });

      li.querySelector('[data-act="del"]').addEventListener("click", async () => {
        const res = await apiFetch(`/${state.crudResource}/${item.id}`, { method: "DELETE" });
        if (!res.ok) return setMsg(`Delete failed (${res.status})`, true);
        if (state.crudResource === "pairs") {
          delete state.pairMap[pairKey(label)];
          await fetchPairsAndMatch(state.pair);
        } else {
          await loadLists();
        }
        renderCrudList();
        syncCrudDuplicateGuard();
      });

      list.appendChild(li);
    }
  }

  document.querySelectorAll("[data-crud]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      state.crudResource = btn.dataset.crud;
      $("crudTitle").textContent = `Manage ${state.crudResource.replace("-", " ")}`;
      $("crudNameInput").value = "";
      if (state.crudResource === "pairs") {
        await fetchPairsAndMatch(state.pair);
      }
      renderCrudList();
      syncCrudDuplicateGuard();
      $("crudModal").showModal();
    });
  });

  $("closeCrudBtn")?.addEventListener("click", () => $("crudModal").close());

  $("crudNameInput")?.addEventListener("input", () => {
    renderCrudList();
    syncCrudDuplicateGuard();
  });

  $("crudCreateBtn")?.addEventListener("click", async () => {
    const name = $("crudNameInput").value.trim();
    if (!name) return;

    if (state.crudResource === "pairs") {
      const ok = await createPairInDb(name);
      if (ok) {
        $("crudNameInput").value = "";
        renderCrudList();
        syncCrudDuplicateGuard();
      }
      return;
    }

    const body =
      state.crudResource === "accounts"
        ? { name, category: "prop_firm" }
        : state.crudResource === "copy-streams"
          ? { provider_name: name }
          : { name };

    const res = await apiFetch(`/${state.crudResource}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    });
    if (!res.ok) return setMsg(`Create failed (${res.status})`, true);
    $("crudNameInput").value = "";
    await loadLists();
    renderCrudList();
  });

  $("pairSearchInput")?.addEventListener("input", (e) => {
    const val = e.target.value;
    renderPairSuggestions(val);
    clearTimeout(pairSearchTimer);
    pairSearchTimer = setTimeout(() => {
      void fetchPairsAndMatch(state.pair, val).then(() => renderPairSuggestions(val));
    }, 180);
  });

  $("pairSearchInput")?.addEventListener("focus", (e) => {
    renderPairSuggestions(e.target.value);
  });

  $("pairSearchInput")?.addEventListener("blur", () => {
    setTimeout(() => $("pairSuggestBox")?.classList.add("hidden"), 140);
  });

  $("createPairBtn")?.addEventListener("click", async () => {
    await createPairInDb($("pairSearchInput")?.value || state.pair);
  });

  $("pairConfirmYesBtn")?.addEventListener("click", () => resolvePairConfirm(true));
  $("pairConfirmNoBtn")?.addEventListener("click", () => resolvePairConfirm(false));

  $("themeToggleBtn")?.addEventListener("click", () => {
    applyThemeMode(state.theme === "light" ? "dark" : "light");
  });

  $("rotateRatioBtn")?.addEventListener("click", async () => {
    const next = state.aspectRatio === "16:9" ? "9:16" : "16:9";
    applyLayoutMode(next);
    await recomputeRatioPreviews();
    setMsg(`Layout updated: ${state.aspectRatio}`);
  });

  document.querySelectorAll(".seg").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".seg").forEach((b) => {
        b.className = "tl-seg seg";
      });
      btn.className = "tl-seg seg is-active";
      state.mode = btn.dataset.mode;
      syncModeFields();
    });
  });

  $("toggleDateBtn")?.addEventListener("click", () => {
    state.useCustomDate = !state.useCustomDate;
    $("dateRow")?.classList.toggle("hidden", !state.useCustomDate);
    $("toggleDateBtn").textContent = state.useCustomDate ? "− Today" : "+ Date";
  });

  $("sideSelect")?.addEventListener("change", applySideLed);
  ["entryInput", "slInput", "tpInput"].forEach((id) => $(id)?.addEventListener("input", autoDetectSide));
  $("captureAfterBtn")?.addEventListener("click", () => captureStage("after"));
  $("captureBeforeBtn")?.addEventListener("click", () => captureStage("before"));
  bindFileUpload("uploadAfterInput", "after");
  bindFileUpload("uploadBeforeInput", "before");
  bindPasteAndDrop("afterSlot", "after");
  bindPasteAndDrop("beforeSlot", "before");

  $("clearAfterBtn")?.addEventListener("click", async () => {
    state.rawCaptures.after = null;
    state.captures.after = null;
    await safeStorageRemove("tradelab_raw_after");
    renderPreview("after");
  });

  $("clearBeforeBtn")?.addEventListener("click", async () => {
    state.rawCaptures.before = null;
    state.captures.before = null;
    await safeStorageRemove("tradelab_raw_before");
    renderPreview("before");
  });

  const openWeb = () => void safeSendMessage({ type: "SE_OPEN_WEB_APP", url: WEB_URL });
  $("openWebBtn")?.addEventListener("click", openWeb);
  $("webLoginBtn")?.addEventListener("click", openWeb);
  $("statusSelect")?.addEventListener("change", syncModeFields);
  $("submitBtn")?.addEventListener("click", submitTrade);

  window.addEventListener("resize", () => {
    if (!readLocal(LAYOUT_KEY, "")) {
      applyLayoutMode(detectDefaultRatio());
    }
  });

  if (isContextValid()) {
    chrome.runtime.onMessage.addListener((msg) => {
      if (msg?.type === "SE_AUTH_SIGNED_OUT") {
        unlockWorkspace();
      }
    });

    chrome.storage.onChanged.addListener((changes, area) => {
      if (!isContextValid()) return;
      if (area === "local" && changes[LAYOUT_KEY]) {
        applyLayoutMode(changes[LAYOUT_KEY].newValue || detectDefaultRatio());
        void recomputeRatioPreviews();
      }
      if (area === "local" && changes[THEME_KEY]) {
        applyThemeMode(changes[THEME_KEY].newValue || "dark");
      }
      if (area === "local" && changes[PAIR_CACHE_KEY]) {
        void loadPairCache().then(() => syncPairUi());
      }
      if (area === "local" && changes[KEYS.clerkToken]) {
        state.token = String(changes[KEYS.clerkToken].newValue || "").trim();
        unlockWorkspace();
        updateMarquee();
        void loadLists();
        void detectPairAndCheckDb();
      }
      if (area === "local" && changes[WAITING_KEY]) {
        void renderWaitingQueue();
      }
    });
  }

  applyLayoutMode(detectDefaultRatio());
  applyThemeMode(readLocal(THEME_KEY, "dark"));
  setPasteTarget("after");
  applySideLed();
  updateRiskRewardBadge();
  syncModeFields();
  updateMarquee();

  void (async () => {
    await loadPairCache();
    syncPairUi();
    await verifyAuth();
    await loadLists();
    await detectPairAndCheckDb();
    await renderWaitingQueue();
  })();
})();