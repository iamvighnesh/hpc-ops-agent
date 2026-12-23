# syntax=docker/dockerfile:1
# The whole app in one image: the Python API, the Go MCP server it starts for each run,
# and the built web UI. Build it from the repository root:
#
#   docker build --build-arg GIT_COMMIT="$(git rev-parse --short HEAD)" -t hpc-ops-agent .
#
# The Node and Go stages run on the build machine and only the last two run on the target
# platform, so a multi-platform build compiles nothing under emulation.

FROM --platform=$BUILDPLATFORM node:22-trixie-slim AS web
WORKDIR /src
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM --platform=$BUILDPLATFORM golang:1.27-trixie AS mcp-server
ARG TARGETOS TARGETARCH
ARG GIT_COMMIT=""
WORKDIR /src
COPY mcp-server/go.mod mcp-server/go.sum ./
RUN go mod download
COPY mcp-server/ ./
RUN CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath \
    -ldflags "-s -w -X main.version=${GIT_COMMIT:-dev}" -o /out/hpc-ops-mcp ./cmd/server

FROM python:3.15-slim-trixie AS agent
RUN pip install --no-cache-dir uv==0.13.15
# Compile to bytecode here, because the app runs with a read-only file system.
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/hpc-ops
WORKDIR /src
COPY agent/pyproject.toml agent/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY agent/README.md ./
COPY agent/src ./src
RUN uv sync --locked --no-dev --no-editable

FROM python:3.15-slim-trixie
ARG GIT_COMMIT=""
LABEL org.opencontainers.image.title="hpc-ops-agent" \
      org.opencontainers.image.description="Read-only AI agent for Kubernetes HPC and GPU clusters: API, web UI and MCP server" \
      org.opencontainers.image.source="https://github.com/iamvighnesh/hpc-ops-agent" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.revision="$GIT_COMMIT"
COPY --from=agent /opt/hpc-ops /opt/hpc-ops
COPY --from=mcp-server /out/hpc-ops-mcp /usr/local/bin/hpc-ops-mcp
COPY --from=web /src/dist /usr/share/hpc-ops/web
# /data is the only folder the app writes to: run records and the user-id key, when they
# are not kept in PostgreSQL and a mounted secret.
RUN install -d -o 65532 -g 65532 /data
ENV PATH=/opt/hpc-ops/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    HPC_OPS_MCP_SERVER=/usr/local/bin/hpc-ops-mcp \
    HPC_OPS_WEB_DIR=/usr/share/hpc-ops/web \
    HPC_OPS_BUILD_COMMIT=$GIT_COMMIT
WORKDIR /data
# A number, so Kubernetes can check runAsNonRoot.
USER 65532:65532
EXPOSE 8000
# serve listens on 127.0.0.1 unless sign-in is on and --host says otherwise, in a container
# too (docs/deployment.md).
ENTRYPOINT ["hpc-ops"]
CMD ["serve"]
