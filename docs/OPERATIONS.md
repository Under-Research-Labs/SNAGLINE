# Container operations

SNAGLINE ships a supported container recipe for the `snagline serve` HTTP
sidecar. The core image has zero runtime dependencies and runs as a non-root
user (`snagline`, UID/GID 10001).

## Build

```bash
docker build -t snagline-sidecar .
```

Optional extras can be installed at build time without changing the default
zero-dependency image:

```bash
# Example: include the optional OpenTelemetry sink.
docker build --build-arg SNAGLINE_EXTRAS=otel -t snagline-sidecar:otel .
```

`.dockerignore` keeps the build context small and excludes local virtualenvs,
caches, tests, docs, `.git`, and `.env` files. No secrets are copied into the
image.

## Run

The image listens on `0.0.0.0:8787` inside the container and declares
`EXPOSE 8787` plus a `HEALTHCHECK` against `GET /health`. Publish it on the
host loopback by default:

```bash
docker run --rm -p 127.0.0.1:8787:8787 --name snagline-sidecar snagline-sidecar
```

Verify the health endpoint and ingest a sample event:

```bash
curl -sf http://127.0.0.1:8787/health
# -> {"status": "ok"}

curl -s -X POST http://127.0.0.1:8787/events \
  -H 'Content-Type: application/json' \
  -d '{"step_id":"s1","episode_id":"demo","timestamp":1718300000.0,"action_type":"tool_call","action_signature":"search","tool_name":"search"}'
# -> {"status": "ingested", "step_id": "s1"}
```

If `SNAGLINE_SERVE_AUTH_TOKEN` is set, send it on every request except
`GET /health`:

```bash
docker run --rm -p 127.0.0.1:8787:8787 \
  -e SNAGLINE_SERVE_AUTH_TOKEN="$SNAGLINE_SERVE_AUTH_TOKEN" \
  snagline-sidecar

curl -s -X POST http://127.0.0.1:8787/events \
  -H "Authorization: Bearer $SNAGLINE_SERVE_AUTH_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"step_id":"s1","episode_id":"demo","timestamp":1718300000.0,"action_type":"tool_call","action_signature":"search","tool_name":"search"}'
```

Keep secrets out of the image and out of `docker build` arguments: pass them
at runtime with `-e`, `--env-file`, or your orchestrator's secret store.

## Compose example

`docker-compose.yml` runs the sidecar with a minimal environment-based
configuration and a loopback-only host port:

```bash
# Recommended: supply the sidecar token from your shell/secret store.
SNAGLINE_SERVE_AUTH_TOKEN=change-me docker compose up --build -d
docker compose ps
curl -sf http://127.0.0.1:8787/health
```

Ingest the same sample event as above against the compose service, then stop
it with `docker compose down`.

The compose file also contains commented examples for mounting a config file
and a security policy instead of passing every setting through the environment:

```yaml
volumes:
  - ./snagline-config.json:/etc/snagline/config.json:ro
  - ./snagline-policy.json:/etc/snagline/policy.json:ro
command: ["snagline", "serve", "--host", "0.0.0.0", "--port", "8787", "--config", "/etc/snagline/config.json", "--policy", "/etc/snagline/policy.json"]
```

All `SNAGLINE_*` environment variables documented in the README are honoured
by the sidecar (for example `SNAGLINE_LOG_FORMAT=json` and detector
thresholds). The sidecar can also terminate TLS itself with
`--certfile`/`--keyfile`; mount the certificate files read-only and add the
flags to the command. For production exposure, front the sidecar with an
authenticated, TLS-terminating reverse proxy as described in
[docs/ATTACH_ANY_SYSTEM.md](ATTACH_ANY_SYSTEM.md).
