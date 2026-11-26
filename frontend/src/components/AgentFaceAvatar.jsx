import { useEffect, useRef } from "react";

function levelOf(analyser, bins) {
  if (!analyser) return 0;
  analyser.getByteTimeDomainData(bins);
  let sum = 0;
  for (let i = 0; i < bins.length; i += 1) {
    const v = (bins[i] - 128) / 128;
    sum += v * v;
  }
  return Math.min(1, Math.sqrt(sum / bins.length) * 3.2);
}

export function AgentFaceAvatar({ state = "idle", playbackAnalyser = null, micStream = null, large = false }) {
  const rootRef = useRef(null);
  const eyeLRef = useRef(null);
  const eyeRRef = useRef(null);
  const pupilLRef = useRef(null);
  const pupilRRef = useRef(null);
  const browLRef = useRef(null);
  const browRRef = useRef(null);
  const mouthRef = useRef(null);
  const smileRef = useRef(null);
  const innerRef = useRef(null);
  const micRef = useRef(null);

  useEffect(() => {
    const bins = new Uint8Array(256);
    const micBins = new Uint8Array(256);
    let raf = 0;
    let smooth = 0;
    let blinkUntil = 0;
    let nextBlink = performance.now() + 2800 + Math.random() * 1800;

    const tapMic = () => {
      if (!micStream) return null;
      if (micRef.current?.stream === micStream) return micRef.current;
      micRef.current?.ctx?.close?.();
      try {
        const ctx = new AudioContext();
        const src = ctx.createMediaStreamSource(micStream);
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 512;
        src.connect(analyser);
        micRef.current = { stream: micStream, ctx, analyser };
        return micRef.current;
      } catch (err) {
        return null;
      }
    };

    const frame = (now) => {
      const mic = state === "listening" ? tapMic() : null;
      let target = 0;
      if (state === "speaking") {
        target = levelOf(playbackAnalyser, bins);
      } else if (state === "listening") {
        target = 0.12 + levelOf(mic?.analyser, micBins) * 0.2;
      } else if (state === "processing") {
        target = 0.08;
      } else if (state === "retry") {
        target = 0.16 + 0.06 * Math.sin(now / 280);
      } else {
        target = 0.08 + 0.04 * Math.sin(now / 900);
      }
      smooth += (target - smooth) * 0.38;

      if (now > nextBlink && now > blinkUntil) {
        blinkUntil = now + 140;
        nextBlink = now + 3000 + Math.random() * 2000;
      }
      const blinking = now < blinkUntil;
      const wide = state === "listening" ? 1.22 : 1;
      const shut = blinking ? `scale(${wide}, 0.08)` : `scale(${wide})`;
      if (eyeLRef.current) eyeLRef.current.style.transform = shut;
      if (eyeRRef.current) eyeRRef.current.style.transform = shut;

      let px = Math.sin(now / 2400) * 1.5;
      let py = Math.cos(now / 2800) * 0.6;
      if (state === "thinking" || state === "processing") {
        px = 7;
        py = -6;
      }
      if (state === "listening") py = -2.2;
      if (state === "retry") px = 2.5;
      const look = `translate(${px.toFixed(2)} ${py.toFixed(2)})`;
      if (pupilLRef.current) pupilLRef.current.setAttribute("transform", look);
      if (pupilRRef.current) pupilRRef.current.setAttribute("transform", look);

      const brows = {
        idle: ["translate(0 0)", "translate(0 0)"],
        listening: ["translate(0 -8)", "translate(0 -8)"],
        thinking: ["rotate(-12 76 82) translate(0 -2)", "rotate(8 120 82) translate(0 -5)"],
        processing: ["rotate(-12 76 82) translate(0 -2)", "rotate(8 120 82) translate(0 -5)"],
        speaking: ["translate(0 -2)", "translate(0 -2)"],
        retry: ["rotate(-14 76 82) translate(0 -3)", "translate(0 1)"],
      };
      const pair = brows[state] || brows.idle;
      if (browLRef.current) browLRef.current.setAttribute("transform", pair[0]);
      if (browRRef.current) browRRef.current.setAttribute("transform", pair[1]);

      const speaking = state === "speaking" && smooth > 0.05;
      const open = speaking ? 4 + smooth * 14 : 0;
      const mouthWide = speaking ? 12 + smooth * 6 : 0;
      if (smileRef.current) smileRef.current.setAttribute("opacity", state === "speaking" ? "0.55" : "1");
      if (mouthRef.current) {
        mouthRef.current.setAttribute("opacity", speaking ? "1" : "0");
        mouthRef.current.setAttribute("ry", open.toFixed(2));
        mouthRef.current.setAttribute("rx", mouthWide.toFixed(2));
      }
      if (innerRef.current) {
        innerRef.current.setAttribute("opacity", speaking ? "1" : "0");
        innerRef.current.setAttribute("ry", speaking ? Math.max(0, open - 4).toFixed(2) : "0");
        innerRef.current.setAttribute("rx", Math.max(4, mouthWide - 6).toFixed(2));
      }
      if (rootRef.current) rootRef.current.style.setProperty("--amp", smooth.toFixed(3));
      raf = requestAnimationFrame(frame);
    };
    raf = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(raf);
  }, [state, playbackAnalyser, micStream]);

  useEffect(() => () => {
    micRef.current?.ctx?.close?.();
    micRef.current = null;
  }, []);

  return (
    <div
      ref={rootRef}
      className={"agent-face" + (large ? " lg" : "") + " is-" + state}
      aria-hidden="true"
    >
      <svg viewBox="0 0 200 200" width="100%" height="100%">
        <defs>
          <linearGradient id="botShell" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#F7F8FB" />
            <stop offset="100%" stopColor="#D9DEE8" />
          </linearGradient>
          <linearGradient id="botScreen" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#8E97E8" />
            <stop offset="55%" stopColor="#6D78D6" />
            <stop offset="100%" stopColor="#5B68C4" />
          </linearGradient>
          <radialGradient id="botBall" cx="35%" cy="30%" r="70%">
            <stop offset="0%" stopColor="#E4D9FF" />
            <stop offset="100%" stopColor="#A78BDB" />
          </radialGradient>
        </defs>
        <ellipse cx="100" cy="118" rx="84" ry="68" fill="url(#botShell)" />
        <ellipse cx="18" cy="112" rx="14" ry="22" fill="#B7A4E8" />
        <ellipse cx="18" cy="112" rx="8" ry="16" fill="#8ED4F2" />
        <ellipse cx="182" cy="112" rx="14" ry="22" fill="#B7A4E8" />
        <ellipse cx="182" cy="112" rx="8" ry="16" fill="#8ED4F2" />
        <rect x="36" y="64" width="128" height="92" rx="32" fill="url(#botScreen)" />
        <ellipse cx="100" cy="78" rx="46" ry="16" fill="#FFFFFF" opacity="0.18" />
        <path ref={browLRef} d="M64 86h20" fill="none" stroke="#EEF2FF" strokeWidth="0" />
        <path ref={browRRef} d="M116 86h20" fill="none" stroke="#EEF2FF" strokeWidth="0" />
        <g ref={eyeLRef} style={{ transformOrigin: "78px 104px" }}>
          <ellipse cx="78" cy="104" rx="12" ry="14" fill="#F8FAFC" />
          <g ref={pupilLRef}><circle cx="78" cy="106" r="5.5" fill="#1E293B" /></g>
        </g>
        <g ref={eyeRRef} style={{ transformOrigin: "122px 104px" }}>
          <ellipse cx="122" cy="104" rx="12" ry="14" fill="#F8FAFC" />
          <g ref={pupilRRef}><circle cx="122" cy="106" r="5.5" fill="#1E293B" /></g>
        </g>
        <path ref={smileRef} d="M82 126 Q100 140 118 126" fill="none" stroke="#F8FAFC" strokeWidth="4" strokeLinecap="round" />
        <ellipse ref={mouthRef} cx="100" cy="132" rx="14" ry="6" fill="#F8FAFC" opacity="0" />
        <ellipse ref={innerRef} cx="100" cy="134" rx="8" ry="0" fill="#5B68C4" />
        <rect x="70" y="46" width="4" height="14" rx="2" fill="#E7EAF0" />
        <rect x="126" y="46" width="4" height="14" rx="2" fill="#E7EAF0" />
        <circle cx="72" cy="38" r="12" fill="url(#botBall)" />
        <circle cx="128" cy="38" r="12" fill="url(#botBall)" />
      </svg>
    </div>
  );
}
