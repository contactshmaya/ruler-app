# Ruler cloud engine (Railway). Build context = the repo root (needs schema/):
#   docker build -f server/Dockerfile -t ruler-engine .
# Settings come from Railway variables (names in product-governance/handover/2026-12-13_engine-api-v1.md); no secret
# is baked into the image. RULER_ENV is not set here on purpose: the engine refuses to start until Railway sets it
# (T-027 audit fix 1, fail closed), and the fake login never starts with RULER_ENV=production or staging.
# One process, one worker: jobs and the in-memory adapters live in that process.
# Railway service settings live in the Railway dashboard: 1 replica; healthcheck /api/v1/health; restart On Failure; Dockerfile via the RAILWAY_DOCKERFILE_PATH variable (no config file in the repo).
FROM python:3.13.1-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    LOCAL_STORAGE_DIR=/data/cloud-storage
# T-109, owner's rule 2026-12-26: settings that are not secrets live here, not in Railway variables (a Railway variable
# of the same name still overrides). FORWARDED_ALLOW_IPS = uvicorn's own safe default: trust proxy headers from this
# container only. Never "*": uvicorn then takes the visitor-chosen leftmost X-Forwarded-For entry as the client. The sim
# code lock reads no X-Forwarded-For at all (T-119): a global cap on wrong codes, plus a per-visitor lock on X-Real-IP
# only when SIM_LOCK_KEY=x-real-ip (off by default, cloud/sim.py).
# SIM_LEADS is not set here (T-109 r2): the code defaults it to supabase only when RULER_ENV=production, memory elsewhere.
ENV FORWARDED_ALLOW_IPS=127.0.0.1,::1

# OS time-zone database (Israel day for the app caps, each user's own midnight for the daily map quota)
RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/*

WORKDIR /app/server
COPY server/requirements.lock.txt ./
RUN pip install --no-deps -r requirements.lock.txt

COPY schema/ /app/schema/
COPY server/ /app/server/
# Elevation-PDF font (D-121, OFL 1.1, licence text shipped beside it): part of server/, the build fails if it is missing
RUN test -s fonts/NotoSansHebrew/NotoSansHebrew-Regular.ttf && test -s fonts/NotoSansHebrew/NotoSansHebrew-Bold.ttf \
    && test -s fonts/NotoSansHebrew/OFL.txt

# Face model for the provider blur (T-039b, MIT, server/models/SOURCES.md): the build fails if it is missing or changed;
# the engine checks the same SHA-256 again before use and refuses to send a photo without it (BLUR_FAILED).
RUN echo "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4  models/face_detection_yunet_2023mar.onnx" \
    | sha256sum -c -
# Person model for the same blur (T-039c, YOLOX-S, Apache-2.0, server/models/SOURCES.md): same check, same fail-closed rule.
RUN echo "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063  models/object_detection_yolox_2022nov.onnx" \
    | sha256sum -c -

RUN useradd --system --uid 10001 --home /app ruler && mkdir -p /data && chown ruler /data
USER ruler

EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn cloud_app:app --host 0.0.0.0 --port ${PORT:-8080} --workers 1 --proxy-headers --no-server-header"]
