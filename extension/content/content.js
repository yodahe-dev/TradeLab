(() => {
  if (document.getElementById("tl-user-badge")) return;

  const STORAGE_KEYS = {
    TOKEN: "se_clerk_token",
    USER: "se_user_profile",
  };

  function storageGet(keys) {
    return new Promise((resolve) => {
      try {
        if (!chrome?.storage?.local) return resolve({});
        chrome.storage.local.get(keys, (res) => resolve(res || {}));
      } catch {
        resolve({});
      }
    });
  }

  function runtimeSendMessage(message) {
    return new Promise((resolve) => {
      try {
        if (!chrome?.runtime?.sendMessage) return resolve(null);
        chrome.runtime.sendMessage(message, (resp) => {
          if (chrome.runtime?.lastError) return resolve(null);
          resolve(resp || null);
        });
      } catch {
        resolve(null);
      }
    });
  }

  function injectStyles() {
    if (document.getElementById("tl-inline-styles")) return;
    const style = document.createElement("style");
    style.id = "tl-inline-styles";
    style.textContent = `
      #tl-user-badge {
        position: fixed;
        right: 16px;
        bottom: 16px;
        z-index: 2147483647;
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 6px 12px 6px 6px;
        border-radius: 9999px;
        background: rgba(18, 18, 22, 0.92);
        border: 1px solid rgba(251, 191, 36, 0.35);
        color: #f4f4f5;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        font-size: 12px;
        font-weight: 600;
        box-shadow: 0 8px 24px rgba(0, 0, 0, 0.45);
        backdrop-filter: blur(8px);
        cursor: pointer;
        user-select: none;
      }
      #tl-user-badge .tl-avatar {
        width: 28px;
        height: 28px;
        border-radius: 9999px;
        object-fit: cover;
        border: 1px solid rgba(251, 191, 36, 0.6);
        background: #27272a;
        display: flex;
        align-items: center;
        justify-content: center;
        color: #fbbf24;
        font-size: 12px;
        font-weight: 700;
        flex-shrink: 0;
      }
      #tl-user-badge .tl-meta {
        display: flex;
        flex-direction: column;
        line-height: 1.2;
      }
      #tl-user-badge .tl-brand {
        font-size: 9px;
        letter-spacing: 0.08em;
        text-transform: uppercase;
        color: #fbbf24;
      }
      #tl-user-badge .tl-name {
        font-size: 12px;
        color: #ffffff;
        max-width: 150px;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
    `;
    document.head.appendChild(style);
  }

  function buildBadge() {
    injectStyles();
    const badge = document.createElement("div");
    badge.id = "tl-user-badge";
    badge.title = "TradeLab — click to refresh session";
    badge.innerHTML = `
      <div class="tl-avatar" id="tl-avatar-slot">T</div>
      <div class="tl-meta">
        <span class="tl-brand">TradeLab</span>
        <span class="tl-name" id="tl-user-name">Syncing...</span>
      </div>
    `;
    document.body.appendChild(badge);
    badge.addEventListener("click", () => {
      void refreshUser();
    });
  }

  function renderUser(user) {
    const avatarSlot = document.getElementById("tl-avatar-slot");
    const nameEl = document.getElementById("tl-user-name");
    if (!avatarSlot || !nameEl) return;

    if (!user) {
      nameEl.textContent = "Not signed in";
      avatarSlot.outerHTML = `<div class="tl-avatar" id="tl-avatar-slot">T</div>`;
      return;
    }

    const displayName = user.full_name || user.email || "TradeLab User";
    nameEl.textContent = displayName;

    if (user.avatar_url) {
      const img = document.createElement("img");
      img.id = "tl-avatar-slot";
      img.className = "tl-avatar";
      img.src = user.avatar_url;
      img.alt = displayName;
      avatarSlot.replaceWith(img);
    } else {
      const div = document.createElement("div");
      div.id = "tl-avatar-slot";
      div.className = "tl-avatar";
      div.textContent = displayName.trim().charAt(0).toUpperCase() || "T";
      avatarSlot.replaceWith(div);
    }
  }

  async function refreshUser() {
    const stored = await storageGet([STORAGE_KEYS.TOKEN, STORAGE_KEYS.USER]);
    if (stored[STORAGE_KEYS.USER]) {
      renderUser(stored[STORAGE_KEYS.USER]);
    }
    if (!stored[STORAGE_KEYS.TOKEN]) {
      renderUser(null);
      return;
    }
    const bgCheck = await runtimeSendMessage({ type: "SE_CHECK_AUTH" });
    if (bgCheck?.ok && bgCheck.user) {
      renderUser(bgCheck.user);
    }
  }

  buildBadge();
  void refreshUser();

  try {
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area === "local" && (changes.se_clerk_token || changes.se_user_profile)) {
        void refreshUser();
      }
    });
  } catch {
    // Ignore if unavailable
  }

  try {
    chrome.runtime?.onMessage?.addListener((message) => {
      if (message?.type === "SE_AUTH_SYNCED") {
        void refreshUser();
      }
    });
  } catch {
    // Ignore if unavailable
  }
})();