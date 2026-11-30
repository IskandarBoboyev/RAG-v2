import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { countryName, localBrief, looksForeignTitle } from "./countryModel.js";

function fileKind(name) {
  const ext = String(name || "").split(".").pop().toLowerCase();
  if (ext === "pdf") return "PDF";
  if (ext === "doc" || ext === "docx") return "DOCX";
  if (ext === "png" || ext === "jpg" || ext === "jpeg" || ext === "webp" || ext === "gif") return "Rasm";
  if (ext === "wav" || ext === "mp3" || ext === "m4a" || ext === "ogg") return "Audio";
  if (ext === "txt") return "Matn";
  return ext ? ext.toUpperCase() : "Hujjat";
}

function richerBody(row, current) {
  const parts = [row?.summary_uz, row?.title_uz, row?.uz_text, row?.translated_text]
    .map((value) => String(value || "").replace(/\s+/g, " ").trim())
    .filter((value) => value.length > 12 && !looksForeignTitle(value));
  const next = parts.sort((a, b) => b.length - a.length)[0] || "";
  if (!next || next === current) return current;
  return next.length > 900 ? next.slice(0, 900).trimEnd() + "…" : next;
}

export function DocumentDossier({ topic, onBack, onDraft }) {
  const scrollRef = useRef(null);
  const frameRef = useRef(0);
  const [text, setText] = useState(() => localBrief(topic));
  const [shown, setShown] = useState("");
  const [done, setDone] = useState(false);
  const [fresh, setFresh] = useState(false);
  const badge = (topic.country ? topic.country + " · " : "") + countryName(topic.country || "");
  const day = String(topic.created || "").slice(0, 10);
  const kind = fileKind(topic.file || topic.kind);

  useEffect(() => {
    const box = scrollRef.current;
    if (box) box.scrollTop = 0;
    const ctrl = new AbortController();
    const initial = localBrief(topic);
    setText(initial);
    setFresh(false);
    if (!topic.id) return () => ctrl.abort();
    const token = typeof localStorage !== "undefined" ? localStorage.getItem("lingvo.token") : "";
    const headers = token ? { Authorization: "Bearer " + token } : {};
    fetch("/api/v1/documents/" + encodeURIComponent(topic.id), { signal: ctrl.signal, headers })
      .then((res) => (res.ok ? res.json() : null))
      .then((row) => {
        if (!row || ctrl.signal.aborted) return;
        const next = richerBody(row, initial);
        if (next !== initial) {
          setText(next);
          setFresh(true);
          if (scrollRef.current) scrollRef.current.scrollTop = 0;
        }
      })
      .catch(() => {});
    return () => ctrl.abort();
  }, [topic.token]);

  useEffect(() => {
    cancelAnimationFrame(frameRef.current);
    if (!text) {
      setShown("");
      setDone(true);
      return undefined;
    }
    let index = 0;
    setShown("");
    setDone(false);
    const tick = () => {
      index = Math.min(text.length, index + 4);
      setShown(text.slice(0, index));
      if (index < text.length) frameRef.current = requestAnimationFrame(tick);
      else setDone(true);
    };
    frameRef.current = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frameRef.current);
  }, [text, topic.token]);

  useEffect(() => {
    const onKey = (event) => {
      if (event.key === "Escape") onBack();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onBack]);

  function finish() {
    cancelAnimationFrame(frameRef.current);
    setShown(text);
    setDone(true);
  }

  async function copyText() {
    const value = text || shown;
    try {
      await navigator.clipboard.writeText(value);
    } catch (err) {
      const area = document.createElement("textarea");
      area.value = value;
      document.body.appendChild(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }
  }

  return (
    <section className="exec-dossier-view" aria-label="Hujjat tahlili">
      <header className="exec-doc-head">
        <div>
          <button type="button" onClick={onBack}>← AI Chatga qaytish</button>
          <span className="exec-doc-badge">{badge}</span>
        </div>
        <div>
          {topic.id ? <Link to={"/analyst?id=" + encodeURIComponent(topic.id)}>Tahlilchida ochish ↗</Link> : null}
          <button type="button" aria-label="Yopish" onClick={onBack}>×</button>
        </div>
      </header>
      <div className="exec-doc-scroll" ref={scrollRef} onClick={finish}>
        <h2 className="exec-doc-title">{topic.title}</h2>
        <div className="exec-doc-meta">
          {day ? <span>{day}</span> : null}
          <span>{kind}</span>
          {topic.file ? <span>{topic.file}</span> : null}
          {fresh ? <span>Yangilandi</span> : null}
        </div>
        <p className="exec-doc-body">
          {shown}
          {done ? null : <i className="exec-doc-caret" aria-hidden="true" />}
        </p>
        {done ? null : <button type="button" className="exec-doc-skip" onClick={finish}>To‘liq ko‘rsatish</button>}
      </div>
      <footer className="exec-doc-actions">
        <button type="button" onClick={copyText}>Nusxalash</button>
        <button type="button" onClick={() => onDraft(topic.title ? "«" + topic.title + "» hujjati bo‘yicha qisqa tahlil ber" : "")}>Shu hujjat bo‘yicha chatda so‘rash</button>
      </footer>
    </section>
  );
}
