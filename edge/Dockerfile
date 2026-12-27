# The production Worker, Queue and Durable Object in Cloudflare's local runtime.
FROM node:22-slim
# The runtime refuses to start without CA certificates, which the slim image leaves out.
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/*
RUN npm install --global wrangler@4.177.0
WORKDIR /app
RUN mkdir /state && chown node:node /app /state
USER node
COPY *.mjs wrangler.jsonc ./
COPY delivery ./delivery
COPY api ./api
COPY app ./app
ENV CI=true WRANGLER_SEND_METRICS=false CLOUDFLARE_INCLUDE_PROCESS_ENV=true
EXPOSE 8787
CMD ["wrangler", "dev", "--ip", "0.0.0.0", "--port", "8787", "--persist-to", "/state"]
