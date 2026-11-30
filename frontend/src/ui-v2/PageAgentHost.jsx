import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { clearRead, formatReading, loadChat, loadRead, readPageContent, rememberChat } from "./pageAgent.js";


export function PageAgentHost() {
  const location = useLocation();
  const navigate = useNavigate();
  const [toast, setToast] = useState("");

  useEffect(() => {
    let note = "";
    try { note = sessionStorage.getItem("lingvo.agentToast") || ""; } catch (err) { note = ""; }
    if (!note) return undefined;
    setToast(note);
    const timer = window.setTimeout(() => {
      try { sessionStorage.removeItem("lingvo.agentToast"); } catch (err) { /* eslatma o‘chmadi */ }
      setToast("");
    }, 4500);
    return () => window.clearTimeout(timer);
  }, [location.pathname]);

  useEffect(() => {
    const job = loadRead();
    if (!job || job.route !== location.pathname) return undefined;
    let stop = false;
    (async () => {
      let last = "";
      let stable = 0;
      let best = { text: "", empty: true, loading: true };
      for (let i = 0; i < 10 && !stop; i += 1) {
        await new Promise((resolve) => window.setTimeout(resolve, 320));
        if (stop) return;
        const page = readPageContent();
        if (!page.empty) best = page;
        if (page.text && page.text === last) stable += 1;
        else stable = 0;
        last = page.text;
        if (stable >= 2 && !page.empty) break;
      }
      if (stop) return;
      const reply = formatReading(job.label || "Sahifa", best);
      rememberChat(loadChat().concat([{ role: "ai", text: reply, sources: {}, suggestions: [] }]));
      clearRead();
      if (location.pathname !== "/") navigate("/");
    })();
    return () => { stop = true; };
  }, [location.pathname, navigate]);

  if (!toast) return null;
  return <div className="agent-toast" data-agent-toast role="status">{toast}</div>;
}
