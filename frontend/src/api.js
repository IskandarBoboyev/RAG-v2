async function send(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  const token = typeof localStorage !== "undefined" ? localStorage.getItem("lingvo.token") : "";
  if (token && !headers.Authorization) headers.Authorization = "Bearer " + token;
  const opts = { ...options, headers };
  if (opts.body && !(opts.body instanceof FormData) && typeof opts.body !== "string") {
    headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(opts.body);
  }
  const res = await fetch(path, opts);
  if (!res.ok) {
    let detail = "";
    try {
      const body = await res.clone().json();
      detail = typeof body.detail === "string" ? body.detail : body.detail ? JSON.stringify(body.detail) : "";
    } catch (e) { /* javob JSON emas */ }
    const err = new Error((res.status + " " + (detail || path)).trim());
    err.status = res.status;
    err.detail = detail;
    throw err;
  }
  const type = res.headers.get("content-type") || "";
  if (type.includes("application/json")) return res.json();
  return res.blob();
}

function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export const api = {
  login: (body) => send("/api/v1/auth/login", { method: "POST", body }),
  documents: () => send("/api/v1/documents"),
  dashboardSummary: (refresh) => send("/api/v1/dashboard/summary" + (refresh ? "?refresh=1" : "")),
  document: (id) => send("/api/v1/documents/" + encodeURIComponent(id)),
  documentDetail: (id) => send("/api/v1/documents/" + encodeURIComponent(id)),
  updateDocument: (id, data) => send("/api/v1/documents/" + encodeURIComponent(id), { method: "PATCH", body: data }),
  toggleReview: (id, reviewed) => send("/api/v1/documents/" + encodeURIComponent(id) + "/review", { method: "POST", body: { reviewed } }),
  retranslateDocument: (id) => send("/api/v1/documents/" + encodeURIComponent(id) + "/retranslate", { method: "POST", body: {} }),
  flag: (id, important) =>
    send(`/api/v1/documents/${encodeURIComponent(id)}/important`, { method: "POST", body: { important } }),
  chat: (body) => send("/api/v1/rag/chat", { method: "POST", body }),
  chatBriefReport: (body) => send("/api/v1/rag/chat/brief-report", { method: "POST", body }),
  saveReportFromChat: (body) => send("/api/v1/reports/save-from-chat", { method: "POST", body }),
  ragStats: () => send("/api/v1/rag/stats"),
  chats: () => send("/api/v1/chats"),
  chatSession: (id) => send("/api/v1/chats/" + encodeURIComponent(id)),
  deleteChat: (id) => send("/api/v1/chats/" + encodeURIComponent(id), { method: "DELETE" }),
  exportChatDocx: async (id) => {
    const blob = await send("/api/v1/chats/" + encodeURIComponent(id) + "/export-docx", { method: "POST", body: {} });
    saveBlob(blob, "bilim-chati.docx");
  },
  voiceTurn: (form, signal) => send("/api/v1/voice/turn", { method: "POST", body: form, signal }),
  transcribe: (form) => send("/api/v1/stt/transcribe", { method: "POST", body: form }),
  studio: (form) => send("/api/v1/studio/process", { method: "POST", body: form }),
  studioSave: (body) => send("/api/v1/studio/save", { method: "POST", body }),
  studioExport: async (body) => {
    const blob = await send("/api/v1/studio/export", { method: "POST", body });
    saveBlob(blob, body && body.format === "docx" ? "ai-studio.docx" : "ai-studio.txt");
  },
  studioSaveKb: (body) => send("/api/v1/studio/save-to-kb", { method: "POST", body }),
  speak: (text) => send("/api/v1/tts/speak", { method: "POST", body: { text, voice: "Zilola" } }),
  generateReport: (body) => send("/api/v1/reports/generate", { method: "POST", body }),
  reports: () => send("/api/v1/reports"),
  report: (id) => send("/api/v1/reports/" + encodeURIComponent(id)),
  deleteReport: (id) => send("/api/v1/reports/" + encodeURIComponent(id), { method: "DELETE" }),
  monitoring: () => send("/api/v1/monitoring/analytics"),
  exportReport: async (format, html, title, grif) => {
    const headers = { "Content-Type": "application/json" };
    const token = typeof localStorage !== "undefined" ? localStorage.getItem("lingvo.token") : "";
    if (token) headers.Authorization = "Bearer " + token;
    const body = format && typeof format === "object"
      ? format
      : { format, html: html || "", title: title || "Hisobot", grif: grif || "" };
    const res = await fetch("/api/v1/reports/export", {
      method: "POST",
      headers,
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      let detail = "";
      try {
        const body = await res.json();
        detail = typeof body.detail === "string" ? body.detail : "";
      } catch (err) { /* matn emas */ }
      throw new Error(detail || "Eksport boʻlmadi");
    }
    const match = /filename="?([^";]+)"?/i.exec(res.headers.get("content-disposition") || "");
    saveBlob(await res.blob(), match ? match[1] : "hisobot.docx");
  },
  health: () => send("/api/v1/system/health"),
  inbox: () => send("/api/v1/inbox"),
  glossary: () => send("/api/v1/glossary"),
  saveGlossary: (body) => send("/api/v1/glossary", { method: "POST", body }),
  patchGlossary: (id, body) => send("/api/v1/glossary/" + encodeURIComponent(id), { method: "PATCH", body }),
  deleteGlossary: (id) => send("/api/v1/glossary/" + encodeURIComponent(id), { method: "DELETE" }),
  importGlossary: (form) => send("/api/v1/glossary/import", { method: "POST", body: form }),
  exportGlossary: async () => {
    const blob = await send("/api/v1/glossary/export");
    saveBlob(blob, "glossariy.csv");
  },
  adminUsers: () => send("/api/v1/admin/users"),
  createUser: (body) => send("/api/v1/admin/users", { method: "POST", body }),
  patchUser: (id, body) => send("/api/v1/admin/users/" + encodeURIComponent(id), { method: "PATCH", body }),
  deleteUser: (id) => send("/api/v1/admin/users/" + encodeURIComponent(id), { method: "DELETE" }),
  roles: () => send("/api/v1/admin/roles"),
  saveRoles: (body) => send("/api/v1/admin/roles", { method: "PUT", body }),
  audit: (query) => send("/api/v1/admin/audit" + (query || "")),
  backupDb: async () => {
    const headers = {};
    const token = typeof localStorage !== "undefined" ? localStorage.getItem("lingvo.token") : "";
    if (token) headers.Authorization = "Bearer " + token;
    const res = await fetch("/api/v1/admin/backup", { headers });
    if (!res.ok) throw new Error("Zaxira olinmadi");
    const match = /filename="?([^";]+)"?/i.exec(res.headers.get("content-disposition") || "");
    saveBlob(await res.blob(), match ? match[1] : "maxsus-ai-backup.db");
  },
  restoreDb: (form) => send("/api/v1/admin/restore", { method: "POST", body: form }),
  folders: () => send("/api/v1/admin/folders"),
  createFolder: (body) => send("/api/v1/admin/folders", { method: "POST", body }),
  deleteFolder: (code) => send("/api/v1/admin/folders/" + encodeURIComponent(code), { method: "DELETE" }),
  browseFolders: (path, host) => send("/api/v1/admin/folders/browse?path=" + encodeURIComponent(path || "") + (host ? "&host=" + encodeURIComponent(host) : "")),
  patchFolder: (code, body) => send("/api/v1/admin/folders/" + encodeURIComponent(code), { method: "PATCH", body }),
  scanFolder: (code) => send("/api/v1/admin/folders/" + encodeURIComponent(code) + "/scan", { method: "POST" }),
  uploadBatch: (form) => send("/api/v1/ingest/upload-batch", { method: "POST", body: form }),
  archiveImport: (body) => send("/api/v1/admin/archive-import", { method: "POST", body }),
  batch: (id) => send("/api/v1/ingest/batches/" + encodeURIComponent(id)),
  settings: () => send("/api/v1/settings"),
  saveSettings: (body) => send("/api/v1/settings", { method: "PUT", body }),
  ocr: () => send("/api/v1/ocr"),
  upload: (path, file) => {
    const fd = new FormData();
    fd.append("file", file);
    return send(path, { method: "POST", body: fd });
  },
  saveDataset: (body) => send("/api/v1/stt/dataset", { method: "POST", body }),
  pipelineLive: () => send("/api/v1/pipeline/live"),
  pipelineRetry: (id) => send("/api/v1/pipeline/" + encodeURIComponent(id) + "/retry", { method: "POST" }),
  pipelineRetryFailed: () => send("/api/v1/pipeline/retry-failed", { method: "POST" }),
  pipelineScan: () => send("/api/v1/pipeline/scan", { method: "POST" }),
};
