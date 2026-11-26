#!/usr/bin/env bash
# Qolgan yengil og'irliklar: Silero VAD va Resemble-Enhance.
# DeepFilterNet3, MMS-1B, Faster-Whisper, Gemma va NLLB bu skriptda yo'q.
# Yuklash tartibi: avval VAD, keyin denoise. STT, RAG va TTS allaqachon
# models/stt-pipeline-models ichida; ular qayta yuklanmaydi.
# Server 3 ga ulanmaydi. Tayyor daraxt keyin /srv/ai-models/{vad,denoise} ga ko'chiriladi.
set -euo pipefail

LINGVO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -d "${LINGVO}/models/stt" || -d "${LINGVO}/models/vad" ]]; then
  DEFAULT_ROOT="${LINGVO}/models"
else
  DEFAULT_ROOT="/mnt/lexar-data/Projects/Tarjimon/TArjimon/models/extra-s3-models"
fi
ROOT="${EXTRA_MODELS_ROOT:-$DEFAULT_ROOT}"
VAD_DIR="${ROOT}/vad/silero"
DENOISE_DIR="${ROOT}/denoise/resemble-enhance/enhancer_stage2"

SILERO_URL="https://github.com/snakers4/silero-vad/raw/master/src/silero_vad/data/silero_vad.jit"
SILERO_BYTES=2241404

HF="https://huggingface.co/ResembleAI/resemble-enhance/resolve/main/enhancer_stage2"
HPARAMS_BYTES=717
LATEST_BYTES=7
CKPT_BYTES=713176232

fetch() {
  local url="$1" dest="$2" expect="$3"
  mkdir -p "$(dirname "${dest}")"
  if [[ -f "${dest}" ]]; then
    local have
    have="$(stat -c%s "${dest}")"
    if [[ "${have}" -eq "${expect}" ]]; then
      echo "bor  ${dest} (${have} bayt)"
      return 0
    fi
    if [[ "${have}" -gt "${expect}" ]]; then
      rm -f "${dest}"
    fi
  fi
  echo "yuklanmoqda  ${dest}"
  curl -fL --retry 5 --retry-all-errors --retry-delay 2 --continue-at - \
    -o "${dest}" "${url}"
  local got
  got="$(stat -c%s "${dest}")"
  if [[ "${got}" -ne "${expect}" ]]; then
    echo "hajm mos emas: ${dest} ${got} != ${expect}" >&2
    exit 1
  fi
  echo "tayyor  ${dest} (${got} bayt)"
}

fetch "${SILERO_URL}" "${VAD_DIR}/silero_vad.jit" "${SILERO_BYTES}"
fetch "${HF}/hparams.yaml?download=true" "${DENOISE_DIR}/hparams.yaml" "${HPARAMS_BYTES}"
fetch "${HF}/ds/G/latest?download=true" "${DENOISE_DIR}/ds/G/latest" "${LATEST_BYTES}"
fetch "${HF}/ds/G/default/mp_rank_00_model_states.pt?download=true" \
  "${DENOISE_DIR}/ds/G/default/mp_rank_00_model_states.pt" "${CKPT_BYTES}"

echo "tekshiruv:"
find "${ROOT}/vad" "${ROOT}/denoise" -type f -printf '%s\t%p\n' | sort

if [[ -z "${PIPELINE_ROOT:-}" ]]; then
  if [[ -d "${ROOT}/stt" ]]; then
    PIPELINE_ROOT="${ROOT}"
  else
    PIPELINE_ROOT="/mnt/lexar-data/Projects/Tarjimon/TArjimon/models/stt-pipeline-models"
  fi
fi
PIPELINE="${PIPELINE_ROOT}"
echo
echo "Ishga tushirish tartibi (4 GPU, og'ir model alohida):"
echo "  1. ai-qdrant-s3          CPU"
echo "  2. ai-denoise-vad-s3     GPU ${GPU_DENOISE:-0}   Silero + Resemble"
echo "  3. ai-stt-s3             GPU ${GPU_STT:-1}   bitta STT modeli"
echo "  4. ai-rag-s3             GPU ${GPU_RAG:-2}   embed + rerank float16"
echo "  5. ai-tts-s3             GPU ${GPU_TTS:-3}   CosyVoice3 yolg'iz"
echo "Allaqachon joyida (qayta yuklanmaydi):"
for rel in \
  stt/standart-v9/uzbek_fast_conformer_hybrid_v9_avg3.nemo \
  stt/muqobil-v9/step015518-wer0.1385.ckpt \
  stt/kop-tilli-v1/pytorch_model.bin \
  rag/embed-v1/model.safetensors \
  rag/rerank-v1/model.safetensors \
  tts/tabiiy-v1/llm.pt
do
  if [[ -f "${PIPELINE}/${rel}" ]]; then
    echo "  bor   ${rel}"
  else
    echo "  yo'q  ${rel}"
  fi
done
