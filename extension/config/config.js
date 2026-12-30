(() => {
  const cfg = {
    WEB_APP_URL: "http://localhost:3000",
    API_BASE_URL: "http://127.0.0.1:8000",
    STORAGE_KEYS: {
      clerkToken: "se_clerk_token",
      userProfile: "se_user_profile",
      userPairs: "se_user_pairs_v1",
      scalpWatches: "tradelab_scalp_watches",
      dockPos: "tradelab_dock_pos_v1",
      badgePos: "tradelab_badge_pos_v1"
    }
  };

  globalThis.SE_CONFIG = cfg;
  globalThis.TradeLabConfig = cfg;
})();