# AI service image: the ai/ package behind its HTTP API (python -m ai.service). Built from the ai/ folder:
#   docker compose build ai        (or: docker build -t screenkit-ai ai/)
# Private: only the backend reaches it, on an internal Docker network. Never publish its port.
# Includes the open-source voice (Kokoro) and listening (Silero VAD + faster-whisper) MediaPipe object detection and the (switched-off) face match: SFace with YuNet (OpenCV, free). CPU builds of PyTorch. Model weights download on
# first use into /srv/data-ai (a volume).
# Set --build-arg WITH_SPEAKERS=true to add pyannote (the second-speaker check; also needs HF_TOKEN at run time). Later pull requests add their models here.
ARG PIP_INDEX_URL=
FROM python:3.12-slim
ARG PIP_INDEX_URL
ARG WITH_SPEAKERS=false
ENV PIP_INDEX_URL=${PIP_INDEX_URL} PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# espeak-ng: Kokoro's fallback for unusual words. ffmpeg + libsndfile: reading recordings.
RUN apt-get update && apt-get install -y --no-install-recommends espeak-ng ffmpeg libsndfile1 && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home --uid 10002 ai && mkdir -p /srv/data-ai && chown ai:ai /srv/data-ai
WORKDIR /srv
COPY . /srv/ai-src
# torch and torchaudio are installed together, as a matching CPU pair, and then HELD there (a pip constraints file) for every later install.
# Without that, installing pyannote replaced them with PyPI's CUDA build of torch 2.15 (3.3 GB of NVIDIA libraries, and a torchaudio it does not
# match, which crashed on import: "libcudart.so.13 not found"). The newest torchaudio that exists is 2.11, so torch 2.11 is the newest usable one.
RUN printf 'torch==2.11.0+cpu\ntorchaudio==2.11.0+cpu\n' > /tmp/constraints.txt \
 && pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu -c /tmp/constraints.txt "torch==2.11.0+cpu" "torchaudio==2.11.0+cpu" \
 && pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu -c /tmp/constraints.txt "/srv/ai-src[aws,service,openai,voice,listen,objects,facematch]" \
 && pip install --no-cache-dir -c /tmp/constraints.txt "https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl" \
 && if [ "$WITH_SPEAKERS" = "true" ]; then pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu -c /tmp/constraints.txt "/srv/ai-src[speakers]"; fi \
 && rm -rf /srv/ai-src /tmp/constraints.txt
USER ai
# The container's own filesystem is read-only; /srv/data-ai (a volume) is the writable place for caches.
ENV AI_DATA_DIR=/srv/data-ai HF_HOME=/srv/data-ai/huggingface TORCH_HOME=/srv/data-ai/torch
EXPOSE 8100
HEALTHCHECK --interval=15s --timeout=3s --retries=5 --start-period=60s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8100/health')"
CMD ["python", "-m", "ai.service", "--host", "0.0.0.0", "--port", "8100"]
