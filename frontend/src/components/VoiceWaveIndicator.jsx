export function VoiceWaveIndicator({ active }) {
  const on = active === true || active === "true";
  return (
    <span aria-hidden="true" style={{ display: "inline-flex", alignItems: "center", gap: 2, height: 16, opacity: on ? 1 : 0.35 }}>
      {[0, 1, 2, 3, 4].map((i) => (
        <span key={i} className={on ? "voice-bar" : ""} style={{
          width: 3,
          height: 14,
          borderRadius: 2,
          background: "#2563EB",
          transform: on ? undefined : "scaleY(0.35)",
          animationDelay: (i * 90) + "ms",
        }} />
      ))}
    </span>
  );
}
