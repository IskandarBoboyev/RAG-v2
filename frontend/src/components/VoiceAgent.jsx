import { useEffect, useRef, useState } from "react";
import { AgentFaceAvatar } from "./AgentFaceAvatar.jsx";
import { startVoiceSession } from "../voice/session.js";

const OFF = { on: false, phase: "off", label: "", detail: "" };

export function VoiceAgent() {
  const [view, setView] = useState(OFF);
  const session = useRef(null);

  useEffect(() => () => {
    session.current?.stop();
    session.current = null;
  }, []);

  const toggle = async () => {
    if (session.current) {
      session.current.stop();
      session.current = null;
      setView(OFF);
      return;
    }
    try {
      session.current = await startVoiceSession(setView);
    } catch (err) {
      session.current = null;
      setView({ on: false, phase: "error", label: "", detail: err && err.message ? err.message : "Mikrofon ochilmadi" });
    }
  };

  const [large, setLarge] = useState(false);
  const on = !!view.on;
  const phase = view.phase || "off";
  const face = view.face || (phase === "thinking" || phase === "searching" ? "thinking" : phase === "error" ? "retry" : phase === "listening" ? "listening" : phase === "speaking" ? "speaking" : "idle");

  useEffect(() => {
    document.body.classList.toggle("agent-live", on);
    return () => document.body.classList.remove("agent-live");
  }, [on]);

  return (
    <div className={"agent-slot" + (on ? " on" : "")}>
      {on ? (
        <div className={"agent-face-dock" + (large ? " lg" : "")}>
          <div className="agent-face-tools">
            <button type="button" aria-label={large ? "Kichraytirish" : "Kattalashtirish"} onClick={() => setLarge((v) => !v)}>
              <svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                {large
                  ? <path d="M9 5H5v4M15 5h4v4M9 19H5v-4M15 19h4v-4" />
                  : <path d="M5 9V5h4M19 9V5h-4M5 15v4h4M19 15v4h-4" />}
              </svg>
            </button>
            <button type="button" aria-label="Yopish" onClick={toggle}>×</button>
          </div>
          <button type="button" aria-label="Darhol tinglash" title="Darhol tinglash" onClick={() => session.current?.listenNow?.()} style={{ border: 0, padding: 0, background: "transparent", cursor: "pointer" }}>
            <AgentFaceAvatar state={face} playbackAnalyser={view.playbackAnalyser || null} micStream={view.micStream || null} large={large} />
          </button>
          <p className={"agent-status is-" + face}>{view.label || "Tayyor (yuzga bosing)"}</p>
        </div>
      ) : null}
      <button
        type="button"
        className={"agent-orb" + (on ? " on" : "") + (phase === "error" ? " err" : "")}
        aria-pressed={on ? "true" : "false"}
        aria-label="Ovozli yordamchi (Agent)"
        title="Ovozli yordamchi (Agent)"
        onClick={toggle}
      >
        <svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="currentColor">
          <rect x="1" y="6" width="2" height="4" rx="1" />
          <rect x="5" y="3" width="2" height="10" rx="1" />
          <rect x="9" y="5" width="2" height="6" rx="1" />
          <rect x="13" y="4" width="2" height="8" rx="1" />
        </svg>
      </button>
    </div>
  );
}
