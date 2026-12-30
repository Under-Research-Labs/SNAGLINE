# Operating the SNAGLINE sidecar

A single runbook for running `snagline serve` in front of an agent you do not
control from Python: what to bind, how to authenticate, how to read health and
metrics, how to size it, and how to upgrade it.

The sidecar is a stdlib HTTP server with no runtime dependencies. Everything
here uses only what ships in the tree; where a knob lives in `Config` and not on
the command line, the environment variable is named.

## Deployment

Minimal start, bound to loopback:

```bash
snagline serve --host 127.0.0.1 --port 8787
```

It serves these routes (GET and POST; other methods answer 405 naming what the
route allows):

| Route | Method | Purpose |
|:--|:--|:--|
| `/events` | POST | Ingest one `StepEvent` as JSON, answer 202. |
| `/hooks/claude-code` | POST | Ingest a native Claude Code hook payload, answer 202. |
| `/episodes/end` | POST | Close an episode id so it stops counting as active. |
| `/risks` | POST / GET | Record a risk; read the retained ones back. |
| `/security/eval` | POST | Evaluate a payload against `--policy`. |
| `/directive` | GET | The latest halt directive. |
| `/metrics` | GET | Prometheus exposition (or `?format=classic`). |
| `/health` | GET | Liveness, and the one route that is never auth-gated. |

Run it under a supervisor that restarts it (systemd, a container restart
policy, launchd). The process is stateless apart from the risk buffer unless a
state backend is configured, so a restart loses in-memory risk history and
nothing else.

```ini
# /etc/systemd/system/snagline.service
[Unit]
Description=SNAGLINE sidecar
After=network-online.target

[Service]
Environment=SNAGLINE_SERVE_AUTH_TOKEN=<token>
ExecStart=/opt/snagline/bin/snagline serve --host 127.0.0.1 --port 8787
Restart=always
RestartSec=2
User=snagline

[Install]
WantedBy=multi-user.target
```

Keep the token in the unit's environment rather than in `ExecStart`: `argv` is
readable by every process on the host, the environment of a unit is not.

## Network and TLS

`--host` defaults to `127.0.0.1`, which is right when the agent runs on the same
machine. Bind a wider address only behind a firewall or a service mesh; the
sidecar does not implement rate limiting or IP allowlisting.

Plain HTTP is the default. For TLS, pass a PEM certificate and its key:

```bash
snagline serve --host 0.0.0.0 --port 8787 \
  --certfile /etc/snagline/server.pem --keyfile /etc/snagline/server.key
```

`--certfile` bundles the key when the file holds both, so `--keyfile` is
optional in that case. Add `--client-ca /etc/snagline/client-ca.pem` to require
mutual TLS: the sidecar then asks for a client certificate on every handshake
and rejects one that is missing or does not chain to that bundle.

Terminating TLS in a reverse proxy instead is supported and common: the
sidecar then speaks plain HTTP on loopback, and the proxy is the only listener.

## Auth tokens

One shared secret gates every route except `GET /health`:

```bash
snagline serve --auth-token "$(cat /run/secrets/snagline-token)"
```

Clients send it as `Authorization: Bearer <token>` or as `X-Snagline-Token:
<token>`. Prefer the environment variable `SNAGLINE_SERVE_AUTH_TOKEN` over the
flag, because the flag puts the secret in the process list:

```bash
SNAGLINE_SERVE_AUTH_TOKEN="$(cat /run/secrets/snagline-token)" snagline serve
```

With no token set, every route is open. That is only appropriate on a loopback
listener you control, and it is why `/health` is exempt: a supervisor has to be
able to probe the sidecar without holding the secret.

Rotating a token means restarting the sidecar; there is no dual-token window,
so rotate during a window where a brief 401 on ingest is acceptable, or put the
new token in place and restart all senders and the sidecar together.

## Policy configuration

`--policy` points at a JSON or YAML security policy used by
`POST /security/eval`, and `SNAGLINE_POLICY` sets the same path:

```bash
snagline serve --policy /etc/snagline/policy.yaml
```

The halt policy is separate and lives on the escalation path. `--halt-forward
URL` enables it: every risk at or above `--min-severity-for-halt` (default
0.8) is POSTed to that URL, and the response
`{"action": "continue"|"pause", "reason": ...}` becomes the sidecar's latest
directive, readable by a host at `GET /directive`. `--halt-timeout` (default
0.25 seconds) bounds the round trip, and a timeout or an error fails open to
`continue`. Treat the halt endpoint as privileged: it can pause the agent.
`SNAGLINE_HALT_URL` and `SNAGLINE_MIN_SEVERITY_FOR_HALT` set the same values
from the environment.

Escalation sinks are chosen with `--sink`:

| Sink | Required flag |
|:--|:--|
| `console` (default) | none |
| `webhook` | `--webhook-url URL` |
| `slack` | `--slack-url URL` |
| `pagerduty` | `--pagerduty-key KEY` (`--pagerduty-source` labels the event, default `snagline`) |

`--min-severity info|warning|critical` drops risks below a threshold before
they reach the sink, and `--cooldown-seconds N` suppresses repeats of the same
key for N seconds (0, the default, disables it).

## Health and metrics

Liveness:

```bash
curl -fsS http://127.0.0.1:8787/health
```

Readiness for a supervisor is the same call: a 200 means the listener is
accepting and the handler is running. Because `/health` is not auth-gated, a
probe needs no token.

Metrics:

```bash
curl -fsS -H "Authorization: Bearer $SNAGLINE_SERVE_AUTH_TOKEN" \
  http://127.0.0.1:8787/metrics
```

`/metrics` is auth-gated like every other route. It renders Prometheus
exposition by default; `?format=classic` asks for the older format per request,
and `SNAGLINE_METRICS_FORMAT=classic` (or `Config.metrics_format`) changes the
default. An unrecognised value is logged and replaced by `prometheus`, so a
typo cannot silently change the scrape format.

The series to alert on:

- `snagline_events_total` flat while the agent is working: nothing is reaching
  the sidecar, which is a wiring problem, not a quiet agent.
- `snagline_risks_total{trigger,severity}` by trigger, to see which detector is
  carrying the noise.
- `snagline_episodes_active` climbing without `/episodes/end` calls: the host
  is not closing episodes, and the gauge will drift up.

### Pairing with a heartbeat

The sidecar's `/health` proves the listener is alive. It does not prove the
agent is still producing events, because a hung agent produces none. For that,
run the watch path with `--heartbeat` beside the sidecar and let an external
supervisor watch the file's mtime:

```bash
snagline watch --follow --file /var/log/agent/events.jsonl \
  --heartbeat /var/run/snagline/heartbeat
```

The file's mtime is touched on every ingest and on every idle follow-poll, so a
stale mtime means the host is silent. A cron entry, a systemd timer or a
Kubernetes probe can then alert on it:

```bash
# /etc/cron.d/snagline-heartbeat
* * * * * test $(( $(date +%s) - $(stat -c %Y /var/run/snagline/heartbeat) )) -lt 120 || logger -t snagline "heartbeat stale"
```

For a host that posts to `POST /events` rather than writing a file, scrape
`snagline_events_total` on the same schedule and alert when it stops moving.

## Sizing and timeouts

| Knob | Default | What it bounds |
|:--|:--|:--|
| `--max-body-bytes` | 1000000 | POST body size; larger bodies get 413. Must be positive, and 0 rejects every POST rather than meaning unlimited. |
| `--read-timeout` | 30 | Socket read timeout; a stalled sender is closed. Also `SNAGLINE_SERVER_READ_TIMEOUT` or `Config.server_read_timeout`. |
| `--episode-ttl-seconds` | disabled | Expiry for episode ids not seen for this long; 0 disables it. Also `SNAGLINE_EPISODE_TTL_SECONDS` or `Config.episode_ttl_seconds`. |
| `--max-risks` | 1000 | How many risks are retained for `GET /risks`. |

The sidecar is a single stdlib HTTP server with one thread per connection and
no external client libraries, so its footprint is small: size it for the
request rate rather than for memory, and raise `--max-body-bytes` only when a
payload is actually being turned away with 413.

Episode TTL is worth setting on a long-lived sidecar. Without it,
`snagline_episodes_active` only falls when a host calls `/episodes/end`, and a
host that crashes mid-episode leaves its ids counted forever. Note the TTL is a
wall-clock value with monotonic expiry, so replayed traffic can resurrect a
stale id.

For multi-process or multi-host deployments, `SNAGLINE_STATE_BACKEND`
(`memory` or `redis`, default `memory`, read by `snagline.state`) selects a
shared state backend; `SNAGLINE_STATE_REDIS_URL` and
`SNAGLINE_STATE_REDIS_LOCK_TIMEOUT` configure the Redis one.

## Log format

`SNAGLINE_LOG_FORMAT=json` switches the sidecar's log lines to JSON and adds a
`LoggingSink` alongside the console sink, which is what a log pipeline wants.
Leave it unset for human-readable lines.

## Upgrade and rollback

Releases are tagged and the changelog is assembled from fragments under
`changelog.d/` into `CHANGELOG.md`; CI runs a version-tag check, so the tag and
`pyproject.toml` agree in every release. Upgrading is:

```bash
pip install --upgrade "snagline[dev]"
snagline --version
```

Before upgrading a production sidecar, check the release notes for changes to
the route surface, the metric names, and the config keys. The metric names are
a scrape contract: renaming a series breaks dashboards and alerts silently, so
a rename lands with a note in the changelog rather than as a surprise.

Rolling back is a reinstall of the previous version and a restart; there is no
on-disk migration to undo in the default configuration. If a state backend is
configured, check its release notes separately, since that state outlives the
process.

## See also

- [README](../README.md) for the quick start and the configuration table.
- [docs/FRAMEWORK_BRIDGES.md](FRAMEWORK_BRIDGES.md) for the bridge payloads.
- [docs/ADAPTER_GUIDE.md](ADAPTER_GUIDE.md) and
  [docs/DETECTOR_GUIDE.md](DETECTOR_GUIDE.md) for the contracts behind the
  detectors.
- [docs/MCP_GATEWAY.md](MCP_GATEWAY.md) for the MCP surface.
