export const LINES = {
  greet: "Assalomu alaykum! Xizmatingizdaman, qaysi davlat yoki hujjat bo‘yicha ma’lumot kerak?",
  again: ["Eshitmoqdaman, marhamat", "Yana qanday savolingiz bor?", "Marhamat, davom eting"],
  silence1: "Kechirasiz, fikringizni to‘liq eshitolmadim. Iltimos, savolingizni qaytarib aytsangiz.",
  silence2: "Hozircha kutaman. Kerak bo‘lsam, yana ayting.",
  unclear: "Kechirasiz, oxirini aniq eshitolmadim. Iltimos, qaytarib aytsangiz.",
};

const src = (name) => "/audio/zilola/" + name + ".wav";

export const CLIPS = {
  greet: { src: src("greet"), text: LINES.greet },
  again: LINES.again.map((text, i) => ({ src: src("again-" + (i + 1)), text })),
  silence1: { src: src("silence-1"), text: LINES.silence1 },
  silence2: { src: src("silence-2"), text: LINES.silence2 },
  unclear: { src: src("unclear"), text: LINES.unclear },
};

export const LABEL = {
  idle: "Tayyor (yuzga bosing)",
  speaking: "Javob bermoqda...",
  listening: "Eshitmoqdaman...",
  searching: "Tahlil qilinmoqda...",
};

export const SESSION_MS = 3 * 60 * 1000;
export const ARM_MS = 180;
export const SILENCE_MS = 5500;
