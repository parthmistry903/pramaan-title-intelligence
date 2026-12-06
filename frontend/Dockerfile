# Next.js development server for the `web` service (ARCHITECTURE §5). P7 adds the production build.
FROM node:26-slim
ENV NEXT_TELEMETRY_DISABLED=1
WORKDIR /app

# Never run as root: install and run as the image's `node` user
RUN chown node:node /app
USER node

COPY --chown=node:node package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY --chown=node:node . .
# Created here so the Compose volume mounted on .next belongs to `node` too
RUN mkdir -p .next

EXPOSE 3000
CMD ["npm", "run", "dev", "--", "--hostname", "0.0.0.0"]
