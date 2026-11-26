export const LINES = {
  greet: "Assalomu alaykum, eshitaman. Qanday ma'lumot olishni xohlaysiz?",
  again: ["Eshitaman, marhamat", "Yana qanday savolingiz bor?", "Labbay, davom eting"],
  silence1: "Kechirasiz, ovozingiz eshitilmadi. Savolingizni qayta ayta olasizmi?",
  silence2: "Hozircha kutish rejimiga o'tdim. Kerak bo'lsam 'Agent' deb chaqiring",
  unclear: "Uzr, aniq tushuna olmadim. Yana bir marta sekinroq ayta olasizmi?",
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
  speaking: "Javob beryapman...",
  listening: "Eshityapman...",
  searching: "Javob tayyorlayapman...",
};

export const SESSION_MS = 3 * 60 * 1000;
export const ARM_MS = 180;
export const SILENCE_MS = 5500;
