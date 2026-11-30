FROM node:26-alpine

# Node 25+ images no longer ship corepack: install the pinned pnpm with npm.
RUN npm install --global pnpm@11.9.0

WORKDIR /workspace

COPY package.json pnpm-workspace.yaml pnpm-lock.yaml* ./
COPY apps/web/package.json apps/web/package.json
COPY packages/shared/package.json packages/shared/package.json

RUN pnpm install --frozen-lockfile

COPY . .

EXPOSE 3000

CMD ["pnpm", "--filter", "@agent/web", "dev", "--hostname", "0.0.0.0"]
