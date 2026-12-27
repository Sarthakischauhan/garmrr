# The production Worker, Queue and Durable Object in Cloudflare's local runtime. Built from packages/, because it serves the review queue too.
FROM node:22-slim
# The runtime refuses to start without CA certificates, which the slim image leaves out.
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/*
RUN npm install --global wrangler@4.177.0
WORKDIR /app/worker
RUN mkdir /state && chown node:node /app/worker /state
USER node
COPY worker/*.mjs worker/wrangler.jsonc ./
COPY worker/delivery ./delivery
COPY worker/api ./api
COPY review-queue/app ../review-queue/app
ENV CI=true WRANGLER_SEND_METRICS=false CLOUDFLARE_INCLUDE_PROCESS_ENV=true
EXPOSE 8787
CMD ["wrangler", "dev", "--ip", "0.0.0.0", "--port", "8787", "--persist-to", "/state"]
