import { useEffect, useRef } from "react";
import { useLocation } from "react-router-dom";
import { startVoiceSession } from "../voice/session.js";

/** Ovoz API faqat Rahbar panelida (`/`). Dock hech qachon render qilinmaydi. */
export function GlobalAgent() {
  const location = useLocation();
  const sessionRef = useRef(null);
  const home = location.pathname === "/";

  useEffect(() => {
    if (!home) {
      sessionRef.current?.stop();
      sessionRef.current = null;
      if (window.__lingvoAgent) delete window.__lingvoAgent;
      window.dispatchEvent(new CustomEvent("lingvo-voice", { detail: null }));
      return undefined;
    }

    const api = {
      listen: async () => {
        if (!sessionRef.current) {
          sessionRef.current = await startVoiceSession((next) => {
            window.dispatchEvent(new CustomEvent("lingvo-voice", { detail: next }));
          });
        }
        sessionRef.current.listenNow();
      },
      stop: () => {
        sessionRef.current?.stop();
        sessionRef.current = null;
        window.dispatchEvent(new CustomEvent("lingvo-voice", { detail: null }));
      },
    };
    window.__lingvoAgent = api;
    return () => {
      api.stop();
      if (window.__lingvoAgent === api) delete window.__lingvoAgent;
    };
  }, [home]);

  return null;
}
