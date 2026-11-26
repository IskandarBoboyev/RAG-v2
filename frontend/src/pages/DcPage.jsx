import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../api.js";
import { bindPage, wavUrl } from "../dc/bind.js";
import { createLogic, designRaw, designScript, pageHtml, renderTemplate, setBeforeNav, setNavigator } from "../dc/runtime.js";
import { AppShell } from "../layout/AppShell.jsx";

export function DcPage({ name, bare }) {
  const navigate = useNavigate();
  const params = useParams();
  const rootRef = useRef(null);
  const logicRef = useRef(null);
  const logicKey = useRef("");
  const [, setTick] = useState(0);
  setNavigator(navigate);

  const raw = designRaw(name);
  const html = useMemo(() => pageHtml(raw, name), [raw, name]);
  const pageKey = name + ":" + (params.id || "");

  if (logicKey.current !== pageKey) {
    logicKey.current = pageKey;
    const logic = createLogic(designScript(raw), { id: params.id });
    logic.__refresh = () => setTick((n) => n + 1);
    bindPage(name, logic, { id: params.id });
    logicRef.current = logic;
  }

  useEffect(() => {
    const logic = logicRef.current;
    if (logic.componentDidMount) logic.componentDidMount();
    return () => { if (logic.componentWillUnmount) logic.componentWillUnmount(); };
  }, [pageKey]);

  useEffect(() => {
    if (name !== "Login") {
      setBeforeNav(null);
      return;
    }
    document.title = "Tarjimon — Kirish";
    setBeforeNav(async () => {
      const root = rootRef.current;
      const username = root?.querySelector('input[autocomplete="username"]')?.value?.trim() || "tahlilchi1";
      const password = root?.querySelector('input[type="password"]')?.value || "local";
      let shown = username;
      try {
        const res = await api.login({ username, password });
        shown = res?.user?.name || username;
        if (res?.token) localStorage.setItem("lingvo.token", res.token);
      } catch (err) {
        /* Server javob bermasa ham ichki tarmoq oflayn kirish ochiq qoladi. */
      }
      if (shown) localStorage.setItem("lingvo.user", shown);
    });
    return () => {
      document.title = "Maxsus AI";
      setBeforeNav(null);
    };
  }, [name]);

  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const onChange = (e) => {
      const t = e.target;
      if (t instanceof HTMLInputElement && t.type === "file" && t.files && t.files[0]) {
        const file = t.files[0];
        const path = name === "OCR" ? "/api/v1/ocr/process" : name === "Denoise" ? "/api/v1/denoise/process" : "/api/v1/studio/process";
        if (name === "OCR") {
          const logic = logicRef.current;
          const localUrl = URL.createObjectURL(file);
          if (name === "Denoise" && logic) {
            logic.setState({
              fileName: file.name,
              phase: "run",
              fileMeta: "yuklandi · qayta ishlanmoqda",
              jobNote: "Audio qayta ishlanmoqda…",
              origUrl: localUrl,
              cleanUrl: null,
            });
            const probe = new Audio(localUrl);
            probe.onloadedmetadata = () => {
              if (!Number.isFinite(probe.duration)) return;
              const m = Math.floor(probe.duration / 60);
              const sec = Math.floor(probe.duration % 60);
              const clock = m + ":" + String(sec).padStart(2, "0");
              const phase = logic.state.phase;
              const tail = phase === "ok" ? "tozalandi" : phase === "off" ? "asl saqlandi" : "yuklandi · qayta ishlanmoqda";
              logic.setState({ durClock: clock, durSec: probe.duration, fileMeta: clock + " · " + tail });
            };
          }
          api.upload(path, file).then((res) => {
            if (res?.text && logic?.state?.texts) {
              logic.setState({ texts:  { ...logic.state.texts, 1: res.text } });
            }
            if (name !== "Denoise" || !logic) return;
            const cleanUrl = res?.audio_wav_base64 ? wavUrl(res.audio_wav_base64) : null;
            const offline = !res || res.offline !== false || !cleanUrl;
            const n = Array.isArray(res?.segments) ? res.segments.length: 0;
            const clock = logic.state.durClock ? logic.state.durClock + " · " : "";
            logic.setState({
              cleanUrl,
              cutSegs: Array.isArray(res?.segments) && res.segments.length ? res.segments : logic.state.cutSegs,
              phase: offline ? "off" : "ok",
              fileMeta: clock + (offline ? "asl saqlandi · tozalash servisi oflayn" : "tozalandi · " + n + " boʻlak"),
              jobNote: offline
                ? "Server 3 ulanmagan — asl audio tayyor. Tozalangan nusxa servis ulangach shu yerga tushadi."
                : "Tozalangan · " + n + " ta nutq boʻlagi",
            });
          }).catch(() => {
            if (name === "Denoise" && logic) {
              logic.setState({
                phase: "off",
                fileMeta: (logic.state.durClock ? logic.state.durClock + " · " : "") + "asl saqlandi",
                jobNote: "Server javob bermadi — asl audio saqlandi, ijro tugmasi shu faylni chaladi",
              });
            }
          });
        }
      }
      if (t instanceof HTMLSelectElement && /^(DOCX|PDF|ODT|PPTX)/.test(t.value)) {
        const chosen = t.value;
        t.selectedIndex = 0;
        const job = typeof logic?.exportDocument === "function"
          ? logic.exportDocument(chosen)
          : api.exportReport(chosen);
        Promise.resolve(job).catch((err) => {
          if (logic?.setState) logic.setState({ exportErr: err?.message || "Eksport boʻlmadi" });
        });
      }
    };
    root.addEventListener("change", onChange);
    return () => root.removeEventListener("change", onChange);
  }, [name, html]);

  let vals = {};
  let failed = "";
  try {
    vals = logicRef.current.renderVals() || {};
  } catch (err) {
    failed = err?.message || String(err);
  }

  let view = null;
  if (failed) {
    view = <p role="alert" style={{ margin: 24, color: "#991B1B" }}>Sahifa chizmasi ochilmadi:  {failed}</p>;
  } else {
    try {
      view = renderTemplate(html, vals);
    } catch (err) {
      view = <p role="alert" style={{ margin: 24, color: "#991B1B" }}>Sahifa chizmasi ochilmadi:  {err?.message || String(err)}</p>;
    }
  }
  const body = (
    <div ref={rootRef} id="dc-page">
      {view}
    </div>
  );

  if (bare) return body;
  return <AppShell>{body}</AppShell>;
}
