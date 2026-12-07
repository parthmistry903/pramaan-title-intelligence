# Next.js for the `web` service (ARCHITECTURE §5). Target `dev`: the development server (docker-compose.yml); target
# `prod`: the production build's self-contained server (docker-compose.prod.yml, NFR-11).
FROM node:26-slim AS deps
ENV NEXT_TELEMETRY_DISABLED=1
WORKDIR /app

# Never run as root: install and run as the image's `node` user
RUN chown node:node /app
USER node

COPY --chown=node:node package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

FROM deps AS dev
COPY --chown=node:node . .
# Created here so the Compose volume mounted on .next belongs to `node` too
RUN mkdir -p .next
EXPOSE 3000
CMD ["npm", "run", "dev", "--", "--hostname", "0.0.0.0"]

FROM deps AS build
COPY --chown=node:node . .
RUN npm run build

# Only the standalone server and the files it serves: no source, no dev dependencies
FROM node:26-slim AS prod
# HOSTNAME: listen on every interface (Docker sets HOSTNAME to the container's ID). KEEP_ALIVE_TIMEOUT (ms): Caddy
# reuses idle connections for up to 2 minutes, so the server must keep them longer, or a reused socket fails (502)
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 KEEP_ALIVE_TIMEOUT=150000
WORKDIR /app
USER node
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
COPY --from=build --chown=node:node /app/public ./public
EXPOSE 3000
CMD ["node", "server.js"]
