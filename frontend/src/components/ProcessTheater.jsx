import { useEffect, useState } from "react";
import { api } from "../api.js";

const AUDIO = [
  { id: "denoise", stage: "denoise", title: "Shovqin tozalash", kind: "denoise" },
  { id: "pause", stage: "denoise", title: "Pauzani kesish", kind: "pause" },
  { id: "stt", stage: "stt", title: "Nutqni matnga aylantirish", kind: "stt" },
  { id: "tr", stage: "translate", title: "Tarjima / tahlil moduli", kind: "translate" },
  { id: "db", stage: "index", title: "Bilim bazasi", kind: "index" },
];

const VIDEO = [
  { id: "pull", stage: "ffmpeg", title: "Audioni ajratish", kind: "pull" },
  ...AUDIO,
];

const IMAGE = [
  { id: "ocr", stage: "ocr", title: "Hujjatni o‘qish (OCR)", kind: "ocr" },
  { id: "tr", stage: "translate", title: "Tarjima", kind: "translate" },
  { id: "db", stage: "index", title: "Bazaga yozish", kind: "index" },
];

const DOC = [
  { id: "parse", stage: "extract", title: "Matn ajratish", kind: "parse" },
  { id: "tr", stage: "translate", title: "Tarjima", kind: "translate" },
  { id: "db", stage: "index", title: "Bazaga yozish", kind: "index" },
];

const SHEET = [
  { id: "sheet", stage: "extract", title: "Jadval ajratish", kind: "sheet" },
  { id: "tr", stage: "translate", title: "Tarjima", kind: "translate" },
  { id: "db", stage: "index", title: "Bazaga yozish", kind: "index" },
];

const CHAT = [
  { id: "find", stage: "find", title: "Bilim bazasi qidiruvi", kind: "ocr" },
  { id: "write", stage: "write", title: "Javob yozish", kind: "stt" },
  { id: "check", stage: "check", title: "Tekshiruv moduli", kind: "translate" },
];

function scriptFor(fileType, filename) {
  const ext = (filename || "").split(".").pop().toLowerCase();
  if (ext === "xlsx" || fileType === "xlsx") return SHEET;
  if (fileType === "video" || ["mp4", "mkv", "mov", "webm"].includes(ext)) return VIDEO;
  if (fileType === "image" || ["jpg", "jpeg", "png"].includes(ext)) return IMAGE;
  if (fileType === "audio" || ["mp3", "wav", "ogg", "m4a"].includes(ext)) return AUDIO;
  return DOC;
}

function stageOf(stages, id) {
  return (stages || []).find((stage) => stage.id === id);
}

function sceneState(scene, stages, idleOn) {
  if (idleOn) return "run";
  const stage = stageOf(stages, scene.stage);
  if (!stage) return "wait";
  if (scene.id === "tr") {
    const critic = stageOf(stages, "critic");
    if (stage.status === "done" && critic && (critic.status === "failed" || critic.status === "waiting_server")) return critic.status === "failed" ? "fail" : "wait";
  }
  if (stage.status === "done" || stage.status === "skipped") return "done";
  if (stage.status === "failed") return "fail";
  if (stage.status === "running" || stage.status === "waiting_server") return "run";
  return "wait";
}

function boardOf(board, id) {
  const raw = board ? board[id] : null;
  if (!raw) return { status: "wait", note: "" };
  if (typeof raw === "string") return { status: raw, note: "" };
  return { status: raw.status || "wait", note: raw.note || "" };
}

function noteFor(scene, stages) {
  const stage = stageOf(stages, scene.stage);
  const critic = scene.id === "tr" ? stageOf(stages, "critic") : null;
  if (critic && critic.status === "failed") return "Tekshiruvda xato";
  if (critic && critic.status === "waiting_server") return "Tekshiruv kutilmoqda";
  if (!stage) return "";
  if (stage.status === "failed") return "Xato";
  if (stage.status === "waiting_server") return "Servis kutilmoqda";
  if (stage.status === "skipped") return "Ixtiyoriy";
  if (stage.status === "done") return "Tayyor";
  if (stage.status === "running") return "Bajarilmoqda";
  return "Navbatda";
}

function Bars() {
  return (
    <div className="scene-wave" aria-hidden="true">
      {Array.from({ length: 16 }, (_, i) => (
        <span key={i} style={{ "--c": (0.28 + ((i * 17) % 8) / 14).toFixed(2), "--d": (i * 70) + "ms" }}>
          <i className="noise" />
          <i className="clean" />
        </span>
      ))}
    </div>
  );
}

function Cluster({ n }) {
  return (
    <span className="speech">
      {Array.from({ length: n }, (_, i) => (
        <i key={i} style={{ transform: "scaleY(" + (0.35 + ((i * 3) % 5) / 6) + ")" }} />
      ))}
    </span>
  );
}

function Pauses() {
  return (
    <div className="scene-cuts" aria-hidden="true">
      <Cluster n={4} />
      <span className="gap"><i /></span>
      <Cluster n={6} />
      <span className="gap"><i /></span>
      <Cluster n={3} />
    </div>
  );
}

function Words() {
  return (
    <div className="scene-script" aria-hidden="true">
      {["nutq", "boʻlagi", "matnga"].map((word, i) => (
        <span key={word} style={{ "--d": (i * 220) + "ms" }}>{word}</span>
      ))}
      <i className="caret" />
    </div>
  );
}

function Translate() {
  return (
    <div className="scene-tr" aria-hidden="true">
      <span className="src">asl satr</span>
      <span className="dst">tarjima satri</span>
    </div>
  );
}

function Store() {
  return (
    <div className="scene-db" aria-hidden="true">
      <span className="track"><i className="packet" /></span>
      <span className="node">Baza</span>
    </div>
  );
}

function Scan() {
  return (
    <div className="scene-page" aria-hidden="true">
      <i className="scan" />
      <span style={{ "--d": "0ms" }} />
      <span style={{ "--d": "180ms" }} />
      <span style={{ "--d": "360ms", width: "62%" }} />
    </div>
  );
}

function Lines() {
  return (
    <div className="scene-lines" aria-hidden="true">
      {[0, 1, 2, 3].map((i) => <span key={i} style={{ "--d": (i * 160) + "ms", width: i === 3 ? "58%" : "100%" }} />)}
    </div>
  );
}

function Grid() {
  return (
    <div className="scene-grid" aria-hidden="true">
      {Array.from({ length: 6 }, (_, i) => <span key={i} style={{ "--d": (i * 120) + "ms" }} />)}
    </div>
  );
}

function Pull() {
  return (
    <div className="scene-pull" aria-hidden="true">
      <span className="frames"><i /><i /><i /></span>
      <span className="grow" />
    </div>
  );
}

const DRAW = {
  denoise: Bars,
  pause: Pauses,
  stt: Words,
  translate: Translate,
  index: Store,
  ocr: Scan,
  parse: Lines,
  sheet: Grid,
  pull: Pull,
};

export function ProcessTheater({ fileType, filename, stages, onRetry, idle, board, script }) {
  const scenes = script === "chat" ? CHAT : scriptFor(fileType, filename);
  const guided = board && typeof board === "object" && Object.keys(board).length > 0;
  const [beat, setBeat] = useState(0);
  useEffect(() => {
    if (!idle || guided) return undefined;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduce) return undefined;
    const id = setInterval(() => setBeat((n) => n + 1), 2200);
    return () => clearInterval(id);
  }, [idle, guided]);
  const focus = idle && !guided ? beat % scenes.length : -1;
  return (
    <div className="proc" aria-label="Jarayon sahnalari">
      {scenes.map((scene, index) => {
        const guidedState = boardOf(board, scene.id).status;
        const state = guided ? (["done", "run", "fail", "wait"].includes(guidedState) ? guidedState : "wait") : idle ? (index === focus ? "run" : "wait") : sceneState(scene, stages, false);
        const Draw = DRAW[scene.kind];
        const failed = state === "fail";
        const foot = guided ? (boardOf(board, scene.id).note || (state === "done" ? "Tayyor" : state === "run" ? "Bajarilmoqda" : "")) : idle ? (index === focus ? "jonlanmoqda" : "") : noteFor(scene, stages);
        return (
          <article key={scene.id} className={"proc-scene " + state}>
            <header>
              <b>{scene.title}</b>
              <span className="mark" aria-hidden="true">{state === "done" ? "✓" : failed ? "!" : ""}</span>
            </header>
            <Draw />
              <footer title={foot}>
              {foot}
            </footer>
            {failed && onRetry ? (
              <button type="button" className="ai-btn" onClick={onRetry}>Qayta urinish</button>
            ) : null}
          </article>
        );
      })}
    </div>
  );
}

export function ProcShow({ kind, board }) {
  const mode = kind || "audio";
  const guided = board && typeof board === "object" && Object.keys(board).length > 0;
  const [job, setJob] = useState(null);
  useEffect(() => {
    if (guided || mode === "chat") return undefined;
    let stop = false;
    const pull = () => {
      api.pipelineLive().then((data) => {
        if (stop) return;
        const found = (data.jobs || []).find((item) => item.status !== "done" && (item.file_type === mode || (mode === "audio" && item.file_type === "video") || (mode === "document" && item.file_type === "xlsx")));
        setJob(found || null);
      }).catch(() => {});
    };
    pull();
    const id = setInterval(pull, 2000);
    return () => { stop = true; clearInterval(id); };
  }, [mode, guided]);
  if (mode === "chat") return <ProcessTheater script="chat" idle />;
  if (guided) return <ProcessTheater fileType={mode} board={board} />;
  if (job) return <ProcessTheater fileType={job.file_type} filename={job.filename} stages={job.stages} />;
  return <ProcessTheater idle fileType={mode === "xlsx" ? "xlsx" : mode} />;
}
