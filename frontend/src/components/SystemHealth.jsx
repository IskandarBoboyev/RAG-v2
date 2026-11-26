import { useEffect, useState } from "react";
import { api } from "../api.js";

function Bar({ used, total, dark }) {
  const pct = total ? Math.min(100, Math.round((used / total) * 100)) : 0;
  return (
    <span style={{ display: "block", height: 6, borderRadius: 3, background: dark ? "#1F2937" : "#E2E8F0", overflow: "hidden" }}>
      <span style={{ display: "block", width: "100%", height: "100%", background: pct > 85 ? "#B91C1C" : "#2563EB", transform: "scaleX(" + (pct / 100) + ")", transformOrigin: "left" }} />
    </span>
  );
}

function ServerCard({ server }) {
  const gpus = server.gpus || [];
  return (
    <article style={{ background: "#FFFFFF", border: "1px solid #E2E8F0", borderRadius: 10, overflow: "hidden", display: "flex", flexDirection: "column", minWidth: 0 }}>
      <header style={{ display: "flex", alignItems: "center", gap: 8, background: "#0F172A", color: "#F8FAFC", padding: "10px 12px" }}>
        <span className={server.online ? "pulse-live" : ""} style={{ width: 7, height: 7, borderRadius: 4, background: server.online ? "#4ADE80" : "#B45309" }} />
        <b style={{ fontFamily: "'Space Grotesk', sans-serif", fontSize: 15, fontWeight: 600 }}>{server.name}</b>
        <span style={{ fontSize: 12, color: "#94A3B8" }}>{server.gpu}</span>
        <span style={{ marginLeft: "auto", fontSize: 11, fontWeight: 600, color: "#CBD5E1" }}>{server.online ? "jonli" : "ulanmagan"}</span>
      </header>
      <div style={{ padding: 12, display: "flex", flexDirection: "column", gap: 8 }}>
      {gpus.length === 0 ? (
        <span style={{ fontSize: 13, color: "#475467" }}>{server.detail || "Telemetriya yoʻq"}</span>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {gpus.map((g) => (
            <div key={g.index} style={{ display: "grid", gridTemplateColumns: "28px minmax(0, 1fr) auto", gap: 8, alignItems: "center" }}>
              <span style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 12, color: "#475467" }}>#{g.index}</span>
              <span style={{ minWidth: 0, display: "flex", flexDirection: "column", gap: 4 }}>
                <span style={{ fontSize: 12, color: "#0F172A", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{g.name}</span>
                <Bar used={g.vram_used_mb || 0} total={g.vram_total_mb || 0} />
              </span>
              <span style={{ fontFamily: "'JetBrains Mono', monospace", fontSize: 11, color: "#334155", textAlign: "right", fontVariantNumeric: "tabular-nums" }}>
                {g.vram_used_mb ?? "—"}/{g.vram_total_mb ?? "—"} MB
                <br />
                {g.temperature_c ?? "—"}°C
              </span>
            </div>
          ))}
        </div>
      )}
      </div>
    </article>
  );
}

const EMPTY = {
  ok: false,
  servers: [
    { id: "s1", name: "Server 1", gpu: "A5000", online: false, detail: "Telemetriya soʻrovi kutilmoqda", gpus: [] },
    { id: "s2", name: "Server 2", gpu: "3× RTX 3070 Ti", online: false, detail: "Telemetriya soʻrovi kutilmoqda", gpus: [] },
    { id: "s3", name: "Server 3", gpu: "4× RTX 3070 Ti", online: false, detail: "Server 3 tarmoqqa ulanmagan", gpus: [] },
  ],
};

export function SidebarLive() {
  const [data, setData] = useState(EMPTY);
  useEffect(() => {
    let stop = false;
    const tick = () => {
      api.health().then((d) => { if (!stop && d) setData(d); }).catch(() => {});
    };
    tick();
    const id = setInterval(tick, 5000);
    return () => { stop = true; clearInterval(id); };
  }, []);
  return (
    <div aria-label="Serverlar" style={{ display: "flex", flexDirection: "column", gap: 8, margin: "4px 8px 0", padding: "10px 8px 2px", borderTop: "1px solid #E2E8F0" }}>
      {(data.servers || []).map((s) => {
        const g = (s.gpus || [])[0];
        return (
          <div key={s.id} style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12 }}>
              <span className={s.online ? "pulse-live" : ""} style={{ width: 6, height: 6, borderRadius: 3, background: s.online ? "#15803D" : "#B45309", flex: "none" }} />
              <span style={{ color: "#0F172A", fontWeight: 600 }}>{s.name}</span>
              <span style={{ marginLeft: "auto", fontFamily: "'JetBrains Mono', monospace", fontVariantNumeric: "tabular-nums", fontSize: 11, color: "#475467" }}>
                {s.online && g ? (g.temperature_c ?? "—") + "°C" : "—"}
              </span>
            </div>
            {s.online && g ? <Bar used={g.vram_used_mb || 0} total={g.vram_total_mb || 0} /> : null}
          </div>
        );
      })}
      <span style={{ fontSize: 11, color: "#475467", fontVariantNumeric: "tabular-nums" }}>Lokal AI · {(data.servers || []).filter((s) => s.online).length}/3 server faol</span>
    </div>
  );
}

export function SystemHealth() {
  const [data, setData] = useState(EMPTY);
  useEffect(() => {
    let stop = false;
    const tick = () => {
      api.health().then((d) => { if (!stop && d) setData(d); }).catch(() => {
        if (!stop) setData({ ...EMPTY, ok: false, servers: EMPTY.servers.map((s) => ({ ...s, detail: "Backend javob bermadi" })) });
      });
    };
    tick();
    const id = setInterval(tick, 5000);
    return () => { stop = true; clearInterval(id); };
  }, []);
  return (
    <section aria-label="Tizim va GPU holati" style={{ display: "flex", flexDirection: "column", gap: 10, marginBottom: 16 }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: 10 }}>
        <h2 style={{ margin: 0, fontFamily: "'Space Grotesk', sans-serif", fontSize: 18, fontWeight: 600 }}>AI Cluster Telemetry</h2>
        <span style={{ fontSize: 12, color: "#64748B" }}>Server 1 · Server 2 · Server 3</span>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: 12 }}>
        {(data.servers || []).map((s) => <ServerCard key={s.id} server={s} />)}
      </div>
    </section>
  );
}
