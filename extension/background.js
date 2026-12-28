importScripts("./config/config.js");

const API_BASE_URL =
  (globalThis.SE_CONFIG && globalThis.SE_CONFIG.API_BASE_URL) || "http://127.0.0.1:8000";
const WEB_APP_URL =
  (globalThis.SE_CONFIG && globalThis.SE_CONFIG.WEB_APP_URL) || "http://localhost:3000";

function notifyTradingViewTabs() {
  chrome.tabs.query({ url: ["https://*.tradingview.com/*"] }, (tabs) => {
    for (const tab of tabs || []) {
      if (tab.id != null) {
        chrome.tabs.sendMessage(tab.id, { type: "SE_AUTH_SYNCED" }, () => {
          void chrome.runtime.lastError;
        });
      }
    }
  });
}

async function handleSetToken(tokenRaw, profile, sendResponse) {
  const token = typeof tokenRaw === "string" ? tokenRaw.trim() : "";
  if (!token) {
    sendResponse({ ok: false, error: "Empty token" });
    return;
  }

  await chrome.storage.local.set({ se_clerk_token: token });
  notifyTradingViewTabs();

  try {
    const res = await fetch(`${API_BASE_URL}/auth/sync`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
        "X-Client-Source": "extension",
      },
      body: JSON.stringify({
        email: profile?.email ?? null,
        full_name: profile?.full_name ?? null,
        avatar_url: profile?.avatar_url ?? null,
        source: "extension",
      }),
    });

    const data = await res.json().catch(() => ({}));
    if (res.ok && data.user) {
      const mergedUser = {
        ...data.user,
        avatar_url: data.user.avatar_url || profile?.avatar_url || null,
        full_name: data.user.full_name || profile?.full_name || null,
        email: data.user.email || profile?.email || null,
      };
      await chrome.storage.local.set({ se_user_profile: mergedUser });
      notifyTradingViewTabs();
      sendResponse({ ok: true, status: res.status, user: mergedUser });
      return;
    }

    sendResponse({
      ok: false,
      storedToken: true,
      status: res.status,
      error: data?.detail || `auth/sync failed (${res.status})`,
    });
  } catch (err) {
    sendResponse({
      ok: false,
      storedToken: true,
      error: String(err),
    });
  }
}

function handleClearToken(sendResponse) {
  chrome.storage.local.remove(["se_clerk_token", "se_user_profile", "se_user_pairs_v1"], () => {
    notifyTradingViewTabs();
    sendResponse({ ok: true });
  });
}

function handleMessage(message, _sender, sendResponse) {
  if (!message || typeof message !== "object") {
    return false;
  }

  if (message.type === "SE_SET_TOKEN") {
    void handleSetToken(message.token, message.profile || null, sendResponse);
    return true;
  }

  if (message.type === "SE_CLEAR_TOKEN") {
    handleClearToken(sendResponse);
    return true;
  }

  if (message.type === "SE_CHECK_AUTH") {
    chrome.storage.local.get(["se_clerk_token", "se_user_profile"], async (stored) => {
      const token = stored.se_clerk_token;
      if (!token) {
        sendResponse({ ok: false, reason: "NO_TOKEN" });
        return;
      }

      try {
        const res = await fetch(`${API_BASE_URL}/auth/me`, {
          method: "GET",
          headers: {
            Authorization: `Bearer ${token}`,
            "X-Client-Source": "extension",
          },
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          sendResponse({ ok: false, reason: `AUTH_ME_${res.status}`, status: res.status });
          return;
        }
        const mergedUser = {
          ...(data.user || {}),
          avatar_url: data.user?.avatar_url || stored.se_user_profile?.avatar_url || null,
          full_name: data.user?.full_name || stored.se_user_profile?.full_name || null,
          email: data.user?.email || stored.se_user_profile?.email || null,
        };
        await chrome.storage.local.set({ se_user_profile: mergedUser });
        sendResponse({ ok: true, user: mergedUser });
      } catch (err) {
        sendResponse({ ok: false, reason: `FETCH_ERR: ${String(err)}` });
      }
    });
    return true;
  }

  if (message.type === "SE_OPEN_WEB_APP") {
    chrome.tabs.create({ url: WEB_APP_URL });
    sendResponse({ ok: true });
    return false;
  }

  return false;
}

chrome.runtime.onMessage.addListener(handleMessage);
chrome.runtime.onMessageExternal.addListener(handleMessage);