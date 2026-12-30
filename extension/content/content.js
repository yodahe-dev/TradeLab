(() => {
  if (document.getElementById("tl-user-badge")) return;

  const CFG = globalThis.SE_CONFIG || {};
  const WEB_APP_URL = CFG.WEB_APP_URL || "http://localhost:3000";
  const KEYS = CFG.STORAGE_KEYS || {
    clerkToken: "se_clerk_token",
    userProfile: "se_user_profile",
    dockPos: "tradelab_dock_pos_v1",
    badgePos: "tradelab_badge_pos_v1",
  };
  const PROFILE_KEY = KEYS.userProfile || "se_user_profile";
  const SESSION_META_KEY = "se_session_meta_v1";
  const LED_COLOR_KEY = "tradelab_led_color_v1";
  const LAYOUT_KEY = "tradelab_dock_layout_v1";
  const THEME_KEY = "tradelab_theme_v1";
  const THIRTY_DAYS_MS = 30 * 24 * 60 * 60 * 1000;
  const LED_CYCLE_MS = 60 * 1000;

  const LED_PALETTE = [
    { name: "CYAN", dark: "#22d3ee", light: "#0891b2", glow: "rgba(34, 211, 238, 0.36)" },
    { name: "BLUE", dark: "#60a5fa", light: "#2563eb", glow: "rgba(96, 165, 250, 0.36)" },
    { name: "YELLOW", dark: "#facc15", light: "#ca8a04", glow: "rgba(250, 204, 21, 0.36)" },
    { name: "PINK", dark: "#f472b6", light: "#db2777", glow: "rgba(244, 114, 182, 0.36)" },
    { name: "PURPLE", dark: "#a78bfa", light: "#7c3aed", glow: "rgba(167, 139, 250, 0.36)" },
    { name: "ORANGE", dark: "#fb923c", light: "#ea580c", glow: "rgba(251, 146, 60, 0.36)" },
    { name: "BROWN", dark: "#c89d7c", light: "#8b5a2b", glow: "rgba(200, 157, 124, 0.36)" },
    { name: "NEUTRAL", dark: "#cbd5e1", light: "#475569", glow: "rgba(203, 213, 225, 0.30)" },
  ];

  let currentTheme = "dark";
  let currentLedIndex = 0;

  const storageGet = (keys) =>
    new Promise((resolve) => {
      try {
        chrome.storage.local.get(keys, (res) => resolve(res || {}));
      } catch {
        resolve({});
      }
    });

  const storageSet = (obj) => {
    try {
      chrome.storage.local.set(obj);
    } catch {}
  };

  const readLocal = (key, fallback = "") => {
    try {
      return window.localStorage.getItem(key) || fallback;
    } catch {
      return fallback;
    }
  };

  const writeLocal = (key, val) => {
    try {
      window.localStorage.setItem(key, val);
    } catch {}
  };

  const sendBg = (msg) =>
    new Promise((resolve) => {
      try {
        if (!chrome?.runtime?.id) return resolve(null);
        chrome.runtime.sendMessage(msg, (resp) => {
          void chrome.runtime.lastError;
          resolve(resp || null);
        });
      } catch {
        resolve(null);
      }
    });

  function makeDraggable(handle, target, storageKey) {
    let dragging = false;
    let startX = 0;
    let startY = 0;
    let origLeft = 0;
    let origTop = 0;

    handle.addEventListener("pointerdown", (e) => {
      if (e.button !== 0 || e.target.closest("button")) return;
      dragging = true;
      const rect = target.getBoundingClientRect();
      startX = e.clientX;
      startY = e.clientY;
      origLeft = rect.left;
      origTop = rect.top;
      target.style.right = "auto";
      target.style.bottom = "auto";
      target.style.left = `${origLeft}px`;
      target.style.top = `${origTop}px`;
      handle.setPointerCapture(e.pointerId);
    });

    handle.addEventListener("pointermove", (e) => {
      if (!dragging) return;
      const maxX = Math.max(8, window.innerWidth - target.offsetWidth - 8);
      const maxY = Math.max(8, window.innerHeight - target.offsetHeight - 8);
      target.style.left = `${Math.min(maxX, Math.max(8, origLeft + (e.clientX - startX)))}px`;
      target.style.top = `${Math.min(maxY, Math.max(8, origTop + (e.clientY - startY)))}px`;
    });

    const endDrag = () => {
      if (!dragging) return;
      dragging = false;
      storageSet({
        [storageKey]: {
          left: parseFloat(target.style.left) || null,
          top: parseFloat(target.style.top) || null,
        },
      });
    };

    handle.addEventListener("pointerup", endDrag);
    handle.addEventListener("pointercancel", endDrag);
  }

  function applySavedPos(target, pos) {
    if (!pos || pos.left == null || pos.top == null) return;
    target.style.right = "auto";
    target.style.bottom = "auto";
    target.style.left = `${Math.max(8, Math.min(window.innerWidth - 160, pos.left))}px`;
    target.style.top = `${Math.max(8, Math.min(window.innerHeight - 60, pos.top))}px`;
  }

  function applyLedColor(index) {
    const safeIdx = ((index % LED_PALETTE.length) + LED_PALETTE.length) % LED_PALETTE.length;
    currentLedIndex = safeIdx;
    const entry = LED_PALETTE[safeIdx];
    const hex = currentTheme === "light" ? entry.light : entry.dark;
    const shell = document.getElementById("tl-dock-shell");
    const badge = document.getElementById("tl-user-badge");
    if (shell) {
      shell.style.setProperty("--tl-led", hex);
      shell.style.setProperty("--tl-glow", entry.glow);
    }
    if (badge) {
      badge.style.setProperty("--tl-led", hex);
      badge.style.setProperty("--tl-glow", entry.glow);
    }
  }

  function applyDockLayout(ratio) {
    const shell = document.getElementById("tl-dock-shell");
    if (!shell) return;
    const isWide = ratio === "16:9";
    shell.classList.toggle("layout-wide", isWide);
    shell.classList.toggle("layout-tall", !isWide);

    if (isWide) {
      const maxW = Math.max(680, window.innerWidth - 36);
      const maxH = Math.max(300, window.innerHeight - 110);
      const targetW = Math.min(maxW, Math.max(760, Math.round(window.innerWidth * 0.78)));
      const targetH = Math.min(maxH, Math.max(320, Math.round(targetW * (9 / 16) * 0.85)));
      shell.style.width = `${targetW}px`;
      shell.style.height = `${targetH}px`;
    } else {
      shell.style.width = "412px";
      shell.style.height = "580px";
    }
  }

  function applyDockTheme(theme) {
    currentTheme = theme === "light" ? "light" : "dark";
    const shell = document.getElementById("tl-dock-shell");
    const badge = document.getElementById("tl-user-badge");
    const isLight = currentTheme === "light";
    shell?.classList.toggle("theme-light", isLight);
    badge?.classList.toggle("theme-light", isLight);
    applyLedColor(currentLedIndex);
  }

  function getChartPair() {
    const el =
      document.querySelector('[data-name="legend-series-item"] [class*="symbol"]') ||
      document.querySelector('#header-toolbar-symbol-search [class*="symbol"]');
    return (el?.textContent || "").trim();
  }

  function captureChartCanvasFallback() {
    const canvases = Array.from(document.querySelectorAll("canvas")).filter((c) => {
      const r = c.getBoundingClientRect();
      return r.width > 250 && r.height > 150;
    });
    if (!canvases.length) return null;

    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const c of canvases) {
      const r = c.getBoundingClientRect();
      if (r.left < minX) minX = r.left;
      if (r.top < minY) minY = r.top;
      if (r.right > maxX) maxX = r.right;
      if (r.bottom > maxY) maxY = r.bottom;
    }

    const width = Math.max(1, Math.round(maxX - minX));
    const height = Math.max(1, Math.round(maxY - minY));
    const out = document.createElement("canvas");
    out.width = width;
    out.height = height;
    const ctx = out.getContext("2d");
    if (!ctx) return null;

    ctx.fillStyle = "#000000";
    ctx.fillRect(0, 0, width, height);

    for (const c of canvases) {
      const r = c.getBoundingClientRect();
      try {
        ctx.drawImage(c, r.left - minX, r.top - minY, r.width, r.height);
      } catch {}
    }

    try {
      return out.toDataURL("image/png");
    } catch {
      return null;
    }
  }

  function injectUi() {
    const style = document.createElement("style");
    style.textContent = `
      @keyframes tl-led-orbit { to { transform: rotate(360deg); } }

      #tl-user-badge {
        --tl-led: #22d3ee;
        --tl-glow: rgba(34, 211, 238, 0.32);
        position: fixed; right: 16px; bottom: 16px; z-index: 2147483647;
        display: flex; align-items: center; gap: 8px; padding: 7px 13px;
        border-radius: 999px; background: #000000;
        border: 1px solid color-mix(in srgb, var(--tl-led) 50%, transparent); color: #d8dee9;
        font: 700 11px/1.2 ui-sans-serif, system-ui, sans-serif; cursor: grab;
        box-shadow: 0 8px 22px rgba(0, 0, 0, 0.8), 0 0 12px var(--tl-glow);
        user-select: none;
        transition: border-color 0.6s ease, box-shadow 0.6s ease;
      }
      #tl-user-badge.theme-light {
        background: #ffffff; color: #111827;
        box-shadow: 0 2px 6px rgba(17, 24, 39, 0.06), 0 0 8px var(--tl-glow);
      }
      #tl-user-badge.locked {
        border-color: rgba(251, 146, 60, 0.55); color: #fdba74;
      }

      #tl-dock-shell {
        --tl-led: #22d3ee;
        --tl-glow: rgba(34, 211, 238, 0.34);
        position: fixed; right: 16px; bottom: 60px; z-index: 2147483647;
        width: 412px; height: 580px; max-width: calc(100vw - 32px); max-height: calc(100vh - 80px);
        display: none; border-radius: 15px; padding: 2px; overflow: hidden;
        background: #000000;
        box-shadow: 0 18px 48px rgba(0, 0, 0, 0.9), 0 0 20px var(--tl-glow);
        transition: width 0.18s ease, height 0.18s ease, box-shadow 0.6s ease;
      }
      #tl-dock-shell.theme-light {
        background: #f3f5f8;
        box-shadow: 0 4px 14px rgba(17, 24, 39, 0.06), 0 0 10px var(--tl-glow);
      }
      #tl-dock-shell::before {
        content: ""; position: absolute; inset: -85%;
        background: conic-gradient(from 0deg, transparent 0deg, color-mix(in srgb, var(--tl-led) 25%, transparent) 60deg, var(--tl-led) 130deg, color-mix(in srgb, var(--tl-led) 40%, transparent) 210deg, transparent 330deg);
        animation: tl-led-orbit 5s linear infinite; pointer-events: none;
      }

      #tl-dock {
        position: relative; z-index: 1; width: 100%; height: 100%;
        display: flex; flex-direction: column; border-radius: 13px; overflow: hidden;
        background: #000000; color: #d8dee9;
      }
      #tl-dock-shell.theme-light #tl-dock { background: #f3f5f8; color: #111827; }
      #tl-dock-hdr {
        display: flex; align-items: center; justify-content: space-between;
        padding: 7px 12px; background: #000000;
        color: #d8dee9; font: 700 11px/1 ui-sans-serif, system-ui, sans-serif;
        cursor: grab; user-select: none;
      }
      #tl-dock-shell.theme-light #tl-dock-hdr {
        background: #ffffff; color: #111827;
        border-bottom: 1px solid rgba(17, 24, 39, 0.08);
      }
      #tl-dock-hdr button {
        border: none; background: #0d1118; color: #d8dee9;
        border-radius: 6px; padding: 3px 8px; cursor: pointer; font-size: 11px;
      }
      #tl-dock-shell.theme-light #tl-dock-hdr button {
        background: #eaedf2; color: #111827;
      }
      #tl-dock-body { flex: 1; min-height: 0; display: flex; flex-direction: column; overflow: hidden; }
      #tl-lock-screen {
        flex: 1; display: none; flex-direction: column; align-items: center; justify-content: center;
        gap: 12px; padding: 24px; text-align: center; color: #7c8594; background: #000000;
        font: 500 12px/1.5 ui-sans-serif, system-ui, sans-serif;
      }
      #tl-dock-shell.theme-light #tl-lock-screen { background: #f3f5f8; color: #4b5563; }
      #tl-lock-screen button {
        border: none; border-radius: 10px; padding: 10px 16px; cursor: pointer;
        background: var(--tl-led); color: #000000; font-weight: 800;
      }
    `;
    document.head.appendChild(style);

    const badge = document.createElement("button");
    badge.id = "tl-user-badge";
    badge.type = "button";
    badge.textContent = "◈ TradeLab";

    const shell = document.createElement("aside");
    shell.id = "tl-dock-shell";
    shell.innerHTML = `
      <div id="tl-dock">
        <div id="tl-dock-hdr">
          <span>◈ TradeLab</span>
          <button id="tl-dock-close" type="button">✕</button>
        </div>
        <div id="tl-dock-body">
          <div id="tl-lock-screen">
            <strong style="color:inherit;">Sign in on Web Required</strong>
            <span>Sign in once on TradeLab Web (30-day session).</span>
            <button id="tl-open-login" type="button">Open Web Sign-In</button>
          </div>
          <iframe
            id="tl-dock-frame"
            src="${chrome.runtime.getURL("popup/popup.html")}"
            style="flex:1;width:100%;height:100%;border:0;display:none;background:transparent;"
          ></iframe>
        </div>
      </div>
    `;

    document.body.appendChild(shell);
    document.body.appendChild(badge);

    makeDraggable(badge, badge, KEYS.badgePos);
    makeDraggable(shell.querySelector("#tl-dock-hdr"), shell, KEYS.dockPos);

    badge.addEventListener("click", () => {
      const open = shell.style.display !== "flex";
      shell.style.display = open ? "flex" : "none";
      if (open) void syncAuthState();
    });
    shell.querySelector("#tl-dock-close").addEventListener("click", () => {
      shell.style.display = "none";
    });
    shell.querySelector("#tl-open-login").addEventListener("click", () => {
      void sendBg({ type: "SE_OPEN_WEB_APP", url: WEB_APP_URL });
    });
  }

  async function syncAuthState() {
    const stored = await storageGet([
      KEYS.clerkToken,
      PROFILE_KEY,
      SESSION_META_KEY,
      LED_COLOR_KEY,
      LAYOUT_KEY,
      THEME_KEY,
      KEYS.dockPos,
      KEYS.badgePos,
    ]);
    const badge = document.getElementById("tl-user-badge");
    const shell = document.getElementById("tl-dock-shell");
    const lock = document.getElementById("tl-lock-screen");
    const frame = document.getElementById("tl-dock-frame");
    if (!badge || !shell || !lock || !frame) return;

    const layout = stored[LAYOUT_KEY] || readLocal(LAYOUT_KEY, "9:16");
    const theme = stored[THEME_KEY] || readLocal(THEME_KEY, "dark");
    const ledIdx = Number(stored[LED_COLOR_KEY] ?? Math.floor(Date.now() / LED_CYCLE_MS) % LED_PALETTE.length);
    writeLocal(LAYOUT_KEY, layout);
    writeLocal(THEME_KEY, theme);

    applySavedPos(badge, stored[KEYS.badgePos]);
    applySavedPos(shell, stored[KEYS.dockPos]);
    applyDockLayout(layout);
    applyDockTheme(theme);
    applyLedColor(Number.isFinite(ledIdx) ? ledIdx : 0);

    const token = String(stored[KEYS.clerkToken] || "").trim();
    let meta = stored[SESSION_META_KEY];
    if (token && !meta) {
      meta = { verified_at: Date.now(), expires_at: Date.now() + THIRTY_DAYS_MS, user: stored[PROFILE_KEY] || null };
      storageSet({ [SESSION_META_KEY]: meta });
    }

    const valid30Day = Boolean(token) && (!meta || Date.now() <= Number(meta.expires_at || 0));
    if (!valid30Day) {
      badge.classList.add("locked");
      badge.textContent = "🔒 TradeLab · Sign in on Web";
      lock.style.display = "flex";
      frame.style.display = "none";
      return;
    }

    const user = meta?.user || stored[PROFILE_KEY] || null;
    badge.classList.remove("locked");
    badge.textContent = `◈ ${user?.full_name || user?.email || "Connected"}`;
    lock.style.display = "none";
    frame.style.display = "block";
    void sendBg({ type: "SE_CHECK_AUTH", force: false });
  }

  window.addEventListener("resize", () => {
    const layout = readLocal(LAYOUT_KEY, "9:16");
    applyDockLayout(layout);
  });

  window.setInterval(() => {
    const slot = Math.floor(Date.now() / LED_CYCLE_MS) % LED_PALETTE.length;
    applyLedColor(slot);
  }, 1000);

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg?.type === "GET_CHART_PAIR") {
      sendResponse({ pair: getChartPair() });
      return;
    }
    if (msg?.type === "SE_AUTH_SYNCED") {
      void syncAuthState();
      return;
    }
    if (msg?.type === "CAPTURE_CHART_ONLY") {
      const shell = document.getElementById("tl-dock-shell");
      const prevDisplay = shell ? shell.style.display : "";
      if (shell) shell.style.display = "none";

      requestAnimationFrame(() => {
        const dataUrl = captureChartCanvasFallback();
        if (shell) shell.style.display = prevDisplay;
        sendResponse(dataUrl ? { ok: true, dataUrl } : { ok: false, error: "Canvas capture unavailable" });
      });
      return true;
    }
  });

  chrome.storage.onChanged.addListener((changes, area) => {
    if (area !== "local") return;
    if (changes[LED_COLOR_KEY]) {
      const idx = Number(changes[LED_COLOR_KEY].newValue);
      if (Number.isFinite(idx)) applyLedColor(idx);
    }
    if (changes[LAYOUT_KEY]) {
      const v = changes[LAYOUT_KEY].newValue || "9:16";
      writeLocal(LAYOUT_KEY, v);
      applyDockLayout(v);
    }
    if (changes[THEME_KEY]) {
      const t = changes[THEME_KEY].newValue || "dark";
      writeLocal(THEME_KEY, t);
      applyDockTheme(t);
    }
    if (changes[KEYS.clerkToken] || changes[PROFILE_KEY] || changes[SESSION_META_KEY]) {
      void syncAuthState();
    }
  });

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") void syncAuthState();
  });

  injectUi();
  void syncAuthState();
})();