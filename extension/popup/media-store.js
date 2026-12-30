(() => {
  const DB_NAME = "tradelab_media_vault";
  const STORE = "captures";

  function openDb() {
    return new Promise((resolve, reject) => {
      const req = indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains(STORE)) {
          db.createObjectStore(STORE, { keyPath: "id" });
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }

  async function saveCaptureVault({ stage, dataUrl, entryId = null, uploaded = false }) {
    if (!dataUrl) return;
    const db = await openDb();
    const record = {
      id: entryId ? `${entryId}_${stage}` : `draft_${stage}`,
      entryId,
      stage,
      dataUrl,
      uploaded,
      updatedAt: Date.now()
    };
    return new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, "readwrite");
      tx.objectStore(STORE).put(record);
      tx.oncomplete = () => resolve(record);
      tx.onerror = () => reject(tx.error);
    });
  }

  async function getCaptureVault(id) {
    const db = await openDb();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, "readonly");
      const req = tx.objectStore(STORE).get(id);
      req.onsuccess = () => resolve(req.result || null);
      req.onerror = () => reject(req.error);
    });
  }

  async function listPendingUploads() {
    const db = await openDb();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, "readonly");
      const req = tx.objectStore(STORE).getAll();
      req.onsuccess = () => {
        const rows = (req.result || []).filter((r) => r.entryId && !r.uploaded);
        resolve(rows);
      };
      req.onerror = () => reject(req.error);
    });
  }

  async function markUploaded(id) {
    const existing = await getCaptureVault(id);
    if (!existing) return;
    await saveCaptureVault({ ...existing, uploaded: true });
  }

  async function deleteCaptureVault(id) {
    const db = await openDb();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, "readwrite");
      tx.objectStore(STORE).delete(id);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(req.error);
    });
  }

  globalThis.TL_MEDIA_STORE = {
    saveCaptureVault,
    getCaptureVault,
    listPendingUploads,
    markUploaded,
    deleteCaptureVault
  };
})();