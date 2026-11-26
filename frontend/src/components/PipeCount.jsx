import { useEffect, useState } from "react";
import { api } from "../api.js";

export function PipeCount() {
  const [n, setN] = useState(0);
  useEffect(() => {
    let stop = false;
    const tick = () => {
      api.pipelineLive().then((d) => {
        if (!stop) setN(d?.active_count || 0);
      }).catch(() => {});
    };
    tick();
    const id = setInterval(tick, 5000);
    return () => { stop = true; clearInterval(id); };
  }, []);
  if (!n) return null;
  return (
    <span style={{ marginLeft: "auto", minWidth: 18, height: 18, padding: "0 5px", borderRadius: 9, background: "#1E3A8A", color: "#FFFFFF", fontSize: 11, fontWeight: 700, display: "inline-flex", alignItems: "center", justifyContent: "center", fontVariantNumeric: "tabular-nums" }}>{n}</span>
  );
}
