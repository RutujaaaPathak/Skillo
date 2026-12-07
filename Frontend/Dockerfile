FROM node:24-alpine AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# Public ids, not secrets. Empty hides the Google and Apple buttons.
ARG VITE_GOOGLE_CLIENT_ID= VITE_APPLE_CLIENT_ID=
RUN npm run build

FROM caddy:2-alpine
COPY Caddyfile /etc/caddy/Caddyfile
COPY --from=build /src/dist /srv

# SITE_HOST is SITE_URL without https:// and the port.
CMD ["sh", "-c", "h=${SITE_URL#*://}; SITE_HOST=${h%%:*} exec caddy run --config /etc/caddy/Caddyfile --adapter caddyfile"]
