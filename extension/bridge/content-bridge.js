(() => {
  const config = globalThis.SE_CONFIG || {
    WEB_APP_URL: "http://localhost:3000",
    API_BASE_URL: "http://127.0.0.1:8000",
  };

  const allowedOrigins = new Set([
    "http://localhost:3000",
    "http://127.0.0.1:3000",
  ]);

  try {
    allowedOrigins.add(new URL(config.WEB_APP_URL).origin);
  } catch {
    // Ignore invalid URL config
  }

  if (!allowedOrigins.has(window.location.origin)) return;

  let lastToken = null;

  function postResult(result) {
    window.postMessage(
      {
        source: "SHADOW_EDGE_EXT",
        type: "TOKEN_SYNC_RESULT",
        result,
      },
      window.location.origin
    );
  }

  function forwardPayload(payload) {
    if (!payload || payload.source !== "SHADOW_EDGE_WEB") return;

    if (payload.type === "CLERK_SIGNED_OUT") {
      lastToken = null;
      try {
        if (!chrome?.runtime?.id) {
          postResult({ ok: false, error: "Extension context invalidated" });
          return;
        }
        chrome.runtime.sendMessage({ type: "SE_CLEAR_TOKEN" }, (resp) => {
          const errorMsg = chrome.runtime.lastError?.message || null;
          postResult(
            resp || {
              ok: !errorMsg,
              cleared: !errorMsg,
              error: errorMsg || undefined,
            }
          );
        });
      } catch (err) {
        postResult({ ok: false, error: String(err) });
      }
      return;
    }

    if (payload.type !== "CLERK_TOKEN") return;

    const token = typeof payload.token === "string" ? payload.token.trim() : "";
    if (!token) return;
    if (token === lastToken && !payload.force) return;

    try {
      if (!chrome?.runtime?.id) {
        postResult({ ok: false, error: "Extension context invalidated" });
        return;
      }

      chrome.runtime.sendMessage(
        {
          type: "SE_SET_TOKEN",
          token,
          profile: payload.profile || null,
        },
        (resp) => {
          const errorMsg = chrome.runtime.lastError?.message || null;
          const result = resp || {
            ok: false,
            error: errorMsg || "No response from background service worker",
          };

          if (result.ok) {
            lastToken = token;
          }

          postResult(result);
        }
      );
    } catch (err) {
      postResult({
        ok: false,
        error: `Extension context unavailable: ${String(err)}`,
      });
    }
  }

  window.addEventListener("message", (event) => {
    if (!allowedOrigins.has(event.origin)) return;
    forwardPayload(event.data);
  });

  window.addEventListener("se:clerk-token", (event) => {
    forwardPayload(event.detail);
  });

  window.postMessage(
    { source: "SHADOW_EDGE_EXT", type: "BRIDGE_READY" },
    window.location.origin
  );
})();