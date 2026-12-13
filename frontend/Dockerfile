# Web app image. BACKEND_URL is read when the app is BUILT (Next.js fixes the /api forwarding at build time).
FROM node:22-slim AS build
ARG NPM_REGISTRY=
ARG BACKEND_URL=http://backend:8000
ENV BACKEND_URL=${BACKEND_URL} NEXT_TELEMETRY_DISABLED=1
# A detection model that cannot be fetched and verified fails the build, instead of shipping an image without phone and face checks.
# For an offline build, save the files in frontend/public/mediapipe first (see scripts/setup-mediapipe.mjs) or build with --build-arg MEDIAPIPE_STRICT=false.
ARG MEDIAPIPE_STRICT=true
ENV MEDIAPIPE_STRICT=${MEDIAPIPE_STRICT}
WORKDIR /srv/frontend
COPY package.json package-lock.json ./
COPY scripts ./scripts
# npm ci also runs scripts/setup-mediapipe.mjs, which copies the face detection files and downloads the model.
RUN if [ -n "$NPM_REGISTRY" ]; then npm config set registry "$NPM_REGISTRY"; fi && npm ci --no-audit --no-fund
COPY . .
RUN npm run build && npm prune --omit=dev

FROM node:22-slim
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1
RUN useradd --create-home --uid 10001 app
WORKDIR /srv/frontend
COPY --from=build --chown=app:app /srv/frontend ./
USER app
EXPOSE 3000
HEALTHCHECK --interval=15s --timeout=3s --retries=5 CMD node -e "fetch('http://127.0.0.1:3000/').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
CMD ["npm", "run", "start"]
