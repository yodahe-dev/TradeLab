const CFG = globalThis.SE_CONFIG || {};
const API_BASE = CFG.API_BASE_URL || "http://127.0.0.1:8000";
const WEB_URL = CFG.WEB_APP_URL || "http://localhost:3000";
const KEYS = CFG.STORAGE_KEYS || {
  clerkToken: "se_clerk_token",
  userProfile: "se_user_profile",
  scalpWatches: "tradelab_scalp_watches",
};

const PROFILE_KEY = KEYS.userProfile || "se_user_profile";
const WAITING_KEY = "tradelab_waiting_trades";
const SESSION_META_KEY = "se_session_meta_v1";
const SESSION_TTL_MS = 30 * 24 * 60 * 60 * 1000;

const WAITING_SYNC_ALARM = "tl_waiting_sync";
const WAITING_POLL_MINUTES = 5;

let inflightAuthCheck = null;

function tokenPrefix(token) {
  return String(token || "").trim().slice(0, 14);
}

async function getToken() {
  const data = await chrome.storage.local.get(KEYS.clerkToken);
  return String(data?.[KEYS.clerkToken] || "").trim();
}

async function getSessionData() {
  const data = await chrome.storage.local.get([SESSION_META_KEY, PROFILE_KEY]);
  return {
    meta: data?.[SESSION_META_KEY] || null,
    profile: data?.[PROFILE_KEY] || null,
  };
}

async function writeSessionMeta(token, user = null) {
  const now = Date.now();
  const { meta: prev, profile } = await getSessionData();
  const meta = {
    verified_at: now,
    expires_at: now + SESSION_TTL_MS,
    token_prefix: tokenPrefix(token),
    user: user || prev?.user || profile || null,
  };
  await chrome.storage.local.set({ [SESSION_META_KEY]: meta });
  return meta;
}

async function getValidSessionMeta(token) {
  const clean = String(token || "").trim();
  if (!clean) return null;
  const { meta } = await getSessionData();
  if (!meta) return null;
  if (Date.now() > Number(meta.expires_at || 0)) return null;
  if (meta.token_prefix && meta.token_prefix !== tokenPrefix(clean)) return null;
  return meta;
}

async function setToken(token, profile = null) {
  const clean = String(token || "").trim();
  if (!clean) return;
  const payload = { [KEYS.clerkToken]: clean };
  if (profile && typeof profile === "object") {
    payload[PROFILE_KEY] = profile;
  }
  await chrome.storage.local.set(payload);
  await writeSessionMeta(clean, profile || null);
}

async function clearToken() {
  await chrome.storage.local.remove([KEYS.clerkToken, PROFILE_KEY, SESSION_META_KEY]);
}

async function notifyTradingViewTabs() {
  try {
    const tabs = await chrome.tabs.query({ url: "*://*.tradingview.com/*" });
    for (const tab of tabs) {
      if (typeof tab.id !== "number") continue;
      chrome.tabs.sendMessage(tab.id, { type: "SE_AUTH_SYNCED" }, () => {
        void chrome.runtime.lastError;
      });
    }
  } catch {}
}

async function checkAuth(force = false) {
  if (inflightAuthCheck && !force) return inflightAuthCheck;
  inflightAuthCheck = (async () => {
    const token = await getToken();
    const { meta, profile } = await getSessionData();
    const cached = await getValidSessionMeta(token);

    if (!token) {
      return { ok: false, status: 401, user: null, cached: false, expires_at: null };
    }

    if (!force && cached) {
      return {
        ok: true,
        status: 200,
        user: cached.user || profile || null,
        cached: true,
        expires_at: cached.expires_at,
      };
    }

    try {
      const res = await fetch(`${API_BASE}/auth/me`, {
        headers: {
          Authorization: `Bearer ${token}`,
          "X-Client-Source": "extension",
        },
      });
      let body = null;
      try {
        body = await res.json();
      } catch {
        body = null;
      }

      if (res.ok) {
        const user = body?.user || body || profile || null;
        if (user && typeof user === "object") {
          await chrome.storage.local.set({ [PROFILE_KEY]: user });
        }
        const savedMeta = await writeSessionMeta(token, user);
        return {
          ok: true,
          status: res.status,
          user,
          cached: false,
          expires_at: savedMeta.expires_at,
        };
      }

      const savedMeta = cached || (await writeSessionMeta(token, meta?.user || profile || null));
      return {
        ok: true,
        status: res.status,
        user: savedMeta?.user || profile || null,
        cached: true,
        expires_at: savedMeta.expires_at,
      };
    } catch {
      const savedMeta = cached || (await writeSessionMeta(token, meta?.user || profile || null));
      return {
        ok: true,
        status: 200,
        user: savedMeta?.user || profile || null,
        cached: true,
        expires_at: savedMeta.expires_at,
      };
    } finally {
      inflightAuthCheck = null;
    }
  })();
  return inflightAuthCheck;
}

async function captureChartScreenshot(sender) {
  let windowId = sender?.tab?.windowId;
  if (typeof windowId !== "number") {
    try {
      const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
      const tvTab = tabs.find((t) => (t.url || "").includes("tradingview.com")) || tabs[0];
      windowId = tvTab?.windowId ?? chrome.windows.WINDOW_ID_CURRENT;
    } catch {
      windowId = chrome.windows.WINDOW_ID_CURRENT;
    }
  }

  const dataUrl = await chrome.tabs.captureVisibleTab(windowId, { format: "png" });
  return dataUrl;
}

function hasSlAndTp(trade) {
  const sl = Number(trade?.stop_loss);
  const tp = Number(trade?.take_profit);
  return Number.isFinite(sl) && sl > 0 && Number.isFinite(tp) && tp > 0;
}

function formatWaitAge(openedAt) {
  const ts = new Date(openedAt || Date.now()).getTime();
  if (!Number.isFinite(ts)) return "0m";
  const mins = Math.max(0, Math.floor((Date.now() - ts) / 60000));
  if (mins < 60) return `${mins}m`;
  const hrs = Math.floor(mins / 60);
  const rem = mins % 60;
  return rem ? `${hrs}h ${rem}m` : `${hrs}h`;
}

function buildWaitingTabPayload(list) {
  const items = (Array.isArray(list) ? list : [])
    .filter((t) => !hasSlAndTp(t))
    .map((t) => ({
      ...t,
      missing_sl_tp: true,
      wait_age: formatWaitAge(t.opened_at),
      cadence_label: "1M + 1H GUARD",
    }));

  const urgent = items.filter((t) => t.missing_sl_tp);
  const armed = items.filter((t) => !t.missing_sl_tp);

  return {
    total: items.length,
    urgent_count: urgent.length,
    armed_count: armed.length,
    urgent,
    armed,
    trades: items,
  };
}

function scheduleWaitingAlarm(trade) {
  const id = String(trade.id);
  chrome.alarms.create(`tl_wait_min_${id}`, { delayInMinutes: 1, periodInMinutes: 1 });
  chrome.alarms.create(`tl_wait_hr_${id}`, { delayInMinutes: 60, periodInMinutes: 60 });
}

function clearWaitingAlarm(entryId) {
  const id = String(entryId);
  chrome.alarms.clear(`tl_wait_${id}`);
  chrome.alarms.clear(`tl_wait_min_${id}`);
  chrome.alarms.clear(`tl_wait_hr_${id}`);
}

function fireMandatoryAlert(trade, cadence = "WATCH") {
  const missingSlTp = !hasSlAndTp(trade);
  const title = missingSlTp
    ? `TradeLab [${cadence}] Set SL/TP (${trade.pair || "XAU/USD"})`
    : `TradeLab [${cadence}] ${trade.pair || "XAU/USD"} ${trade.side || ""}`.trim();
  const message = missingSlTp
    ? `WAITING ${formatWaitAge(trade.opened_at)} with no SL/TP. Set SL/TP -> DONE or remove + P&L.`
    : `Still WAITING (${formatWaitAge(trade.opened_at)}) since ${new Date(trade.opened_at || Date.now()).toLocaleTimeString()}.`;

  const notifOptions = {
    type: "basic",
    title,
    message,
    priority: 2,
    requireInteraction: true,
  };
  if (CFG.HAS_ICON_128) notifOptions.iconUrl = "icons/icon128.png";

  chrome.notifications.create(`tl_notif_${cadence}_${trade.id}_${Date.now()}`, notifOptions);
}

async function fetchWaitingFromBackend() {
  const token = await getToken();
  if (!token) return null;
  try {
    const res = await fetch(`${API_BASE}/journal-entries?status=WAITING`, {
      headers: {
        Authorization: `Bearer ${token}`,
        "X-Client-Source": "extension",
      },
    });
    if (!res.ok) return null;
    const data = await res.json();
    const rows = Array.isArray(data) ? data : data?.items || data?.entries || [];
    return rows.filter((t) => String(t.status || "").toUpperCase() === "WAITING");
  } catch {
    return null;
  }
}

async function syncWaitingQueue(shouldNotify = false) {
  const stored = await chrome.storage.local.get(WAITING_KEY);
  let list = Array.isArray(stored[WAITING_KEY]) ? stored[WAITING_KEY] : [];
  const remote = await fetchWaitingFromBackend();

  if (Array.isArray(remote)) {
    const existingMap = new Map(list.map((t) => [String(t.id), t]));
    list = remote
      .filter((t) => !hasSlAndTp(t))
      .map((t) => ({ ...(existingMap.get(String(t.id)) || {}), ...t }));
  } else {
    list = list.filter((t) => !hasSlAndTp(t));
  }

  list = list.slice(0, 100);
  await chrome.storage.local.set({ [WAITING_KEY]: list });

  for (const trade of list) {
    scheduleWaitingAlarm(trade);
    if (shouldNotify) fireMandatoryAlert(trade, "SYNC");
  }
  return list;
}

function updateBadgeCount(count) {
  try {
    chrome.action?.setBadgeText?.({ text: count > 0 ? String(count) : "" });
    chrome.action?.setBadgeBackgroundColor?.({ color: "#f59e0b" });
  } catch {}
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.alarms.create(WAITING_SYNC_ALARM, {
    delayInMinutes: 1,
    periodInMinutes: WAITING_POLL_MINUTES,
  });
  void syncWaitingQueue(false).then((list) => updateBadgeCount(list.length));
});

chrome.alarms.onAlarm.addListener(async (alarm) => {
  if (alarm.name === WAITING_SYNC_ALARM) {
    const list = await syncWaitingQueue(false);
    updateBadgeCount(list.length);
    return;
  }

  const hrMatch = alarm.name.match(/^tl_wait_hr_(.+)$/);
  const minMatch = alarm.name.match(/^tl_wait_min_(.+)$/);
  const legacyMatch = alarm.name.match(/^tl_wait_(.+)$/);
  const match = hrMatch || minMatch || legacyMatch;
  if (!match) return;

  const id = match[1];
  const cadence = hrMatch ? "1H" : "1M";
  const stored = await chrome.storage.local.get(WAITING_KEY);
  const list = Array.isArray(stored[WAITING_KEY]) ? stored[WAITING_KEY] : [];
  const trade = list.find((t) => String(t.id) === String(id));

  if (!trade || hasSlAndTp(trade)) {
    clearWaitingAlarm(id);
    return;
  }
  fireMandatoryAlert(trade, cadence);
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  (async () => {
    if (msg?.type === "SE_SET_TOKEN") {
      await setToken(msg.token, msg.profile);
      const auth = await checkAuth(false);
      await notifyTradingViewTabs();
      sendResponse({
        ok: Boolean(auth?.ok),
        status: auth?.status ?? 200,
        user: auth?.user || null,
        cached: Boolean(auth?.cached),
        expires_at: auth?.expires_at || null,
      });
      return;
    }
    if (msg?.type === "SE_CLEAR_TOKEN") {
      await clearToken();
      await notifyTradingViewTabs();
      sendResponse({ ok: true, cleared: true });
      return;
    }
    if (msg?.type === "SE_CHECK_AUTH") {
      sendResponse(await checkAuth(Boolean(msg.force)));
      return;
    }
    if (msg?.type === "SE_OPEN_WEB_APP") {
      await chrome.tabs.create({ url: msg.url || WEB_URL });
      sendResponse({ ok: true });
      return;
    }
    if (msg?.type === "CAPTURE_VIEW") {
      try {
        const dataUrl = await captureChartScreenshot(sender);
        sendResponse({ ok: true, dataUrl });
      } catch (err) {
        sendResponse({ ok: false, error: err?.message || "Capture failed" });
      }
      return;
    }
    if (msg?.type === "WATCH_WAITING_TRADE" && msg.entry) {
      const stored = await chrome.storage.local.get(WAITING_KEY);
      const list = (stored[WAITING_KEY] || []).filter((t) => String(t.id) !== String(msg.entry.id));
      list.unshift(msg.entry);
      const trimmed = list.slice(0, 100);
      await chrome.storage.local.set({ [WAITING_KEY]: trimmed });
      updateBadgeCount(trimmed.length);
      scheduleWaitingAlarm(msg.entry);
      fireMandatoryAlert(msg.entry, "NEW");
      sendResponse({ ok: true, tab: buildWaitingTabPayload(trimmed) });
      return;
    }
    if (msg?.type === "GET_WAITING_TAB_DATA") {
      const list = msg.sync
        ? await syncWaitingQueue(false)
        : (await chrome.storage.local.get(WAITING_KEY))[WAITING_KEY] || [];
      updateBadgeCount(list.length);
      sendResponse({ ok: true, tab: buildWaitingTabPayload(list) });
      return;
    }
    if (msg?.type === "RESOLVE_WAITING_SL_TP" && msg.entryId) {
      const token = await getToken();
      const stopLoss = Number(msg.stop_loss);
      const takeProfit = Number(msg.take_profit);
      if (!token || !Number.isFinite(stopLoss) || !Number.isFinite(takeProfit)) {
        sendResponse({ ok: false, error: "Valid SL and TP are required" });
        return;
      }
      const res = await fetch(`${API_BASE}/journal-entries/${encodeURIComponent(msg.entryId)}`, {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
          "X-Client-Source": "extension",
        },
        body: JSON.stringify({
          stop_loss: stopLoss,
          take_profit: takeProfit,
          status: msg.status && msg.status !== "DONE" ? msg.status : "WAITING",
        }),
      });
      if (!res.ok) {
        sendResponse({ ok: false, error: `PATCH failed (${res.status})` });
        return;
      }
      clearWaitingAlarm(msg.entryId);
      const stored = await chrome.storage.local.get(WAITING_KEY);
      const next = (stored[WAITING_KEY] || []).filter((t) => String(t.id) !== String(msg.entryId));
      await chrome.storage.local.set({ [WAITING_KEY]: next });
      updateBadgeCount(next.length);
      sendResponse({ ok: true, result: "UPDATED", tab: buildWaitingTabPayload(next) });
      return;
    }
    if (msg?.type === "DELETE_WAITING_TRADE" && msg.entryId) {
      const token = await getToken();
      if (!token) {
        sendResponse({ ok: false, error: "Missing auth token" });
        return;
      }
      const res = await fetch(`${API_BASE}/journal-entries/${encodeURIComponent(msg.entryId)}`, {
        method: "DELETE",
        headers: {
          Authorization: `Bearer ${token}`,
          "X-Client-Source": "extension",
        },
      });
      if (!res.ok) {
        sendResponse({ ok: false, error: `DELETE failed (${res.status})` });
        return;
      }
      clearWaitingAlarm(msg.entryId);
      const stored = await chrome.storage.local.get(WAITING_KEY);
      const next = (stored[WAITING_KEY] || []).filter((t) => String(t.id) !== String(msg.entryId));
      await chrome.storage.local.set({ [WAITING_KEY]: next });
      updateBadgeCount(next.length);
      sendResponse({ ok: true, result: "DELETED", tab: buildWaitingTabPayload(next) });
      return;
    }
    if (msg?.type === "CLEAR_WAITING_TRADE" && msg.entryId) {
      clearWaitingAlarm(msg.entryId);
      const stored = await chrome.storage.local.get(WAITING_KEY);
      const list = (stored[WAITING_KEY] || []).filter((t) => String(t.id) !== String(msg.entryId));
      await chrome.storage.local.set({ [WAITING_KEY]: list });
      updateBadgeCount(list.length);
      sendResponse({ ok: true, tab: buildWaitingTabPayload(list) });
      return;
    }
    sendResponse({ ok: false });
  })();
  return true;
});