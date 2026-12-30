# secure-gate

secure-gate is the only MQTT client that writes the `secure` zone of the Zigbee2MQTT and Z-Wave bridges. Other clients publish a command to `secure-gate/<client>/<device>/set`. The gate checks the command and forwards it to the bridge.

The gate always honors `LOCK` and `CLOSE`. It honors `UNLOCK` and `OPEN` only for a client that the `unlock` setting names for that device. See [docs/secure-gate.md](../../docs/secure-gate.md) for the topics, the grants, and the broker rules.

## Run

```bash
python3 -m secure_gate run --config /run/config/secure-gate.yaml
```

The config file has these keys:

| Key | Default | Meaning |
| --- | --- | --- |
| `mqtt.host`, `mqtt.port` | none, `1883` | Broker address. |
| `mqtt.user`, `mqtt.client_id` | none | Broker identity. |
| `mqtt.password_file` | none | File that holds the broker password. The gate reads it at each connect. |
| `mqtt.tls` | off | Broker TLS settings. |
| `zigbee`, `zwave` | `false` | Bridges to follow. |
| `discovery` | `true` | Publish Home Assistant discovery for each secure device. |
| `unlock` | `{}` | Map of a device name to the clients that can unlock or open it. |
| `log_level` | `info` | `debug`, `info`, `warning`, or `error`. |

The exit code is 2 for a config error and 1 for two secure devices with the same name.

## Health

`python3 -m secure_gate health --live` and `--ready` are the probes of the container. Ready means the gate has a broker session.

## Develop

```bash
cd src/secure-gate
uv run pytest
uv run ruff check .
uv run mypy
```
