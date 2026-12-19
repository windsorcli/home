# harness

The `home-harness` image has the simulators and the checks for the `local` context. It
runs three subcommands.

| Command | What it does |
| --- | --- |
| `tuya` | Serves four simulated Tuya devices and a control API on port 8080. |
| `lutron` | Serves a simulated Lutron hub (LEAP, port 8081) and a control API on port 8080. |
| `check` | Runs the checks against the bridges through MQTT and the two control APIs. |

The package holds the protocol fakes that the bridge tests also use. `tuya2mqtt` and
`lutron2mqtt` have `harness` as a path development dependency.

## Fixture

| Device | Type | Version | Address |
| --- | --- | --- | --- |
| `harness-light-1` | `dj_light` | 3.3 | `10.96.0.200` |
| `harness-light-2` | `dj_light` | 3.5 | `10.96.0.201` |
| `harness-plug` | `cz_socket` | 3.4 | `10.96.0.202` |
| `harness-switch` | `kg_switch` | 3.3 | `10.96.0.203` |

Each address is a fixed ClusterIP that maps port 6668 to the listener of the device. The
Lutron hub is at `10.96.0.210` and has a dimmer, a switch, and a Pico remote. The fixture
routine for a press of the Pico button 2 switches on `harness-light-1`.

## Control API

The API has no authentication. Reach it only from inside the namespace.

| Simulator | Request | Effect |
| --- | --- | --- |
| `tuya` | `GET /devices`, `GET /devices/<id>` | Read the state. |
| `tuya` | `POST /devices/<id>/dps` with `{"dps": {"20": true}}` | Change the state as a person would. |
| `tuya` | `POST /devices/<id>/drop`, `/freeze`, `/thaw` | Close the connections, or stop or start the answers. |
| `lutron` | `GET /state` | Read the zone levels and the commands received. |
| `lutron` | `POST /zones/<n>/level` with `{"level": 70}` | Change a zone level. |
| `lutron` | `POST /buttons/<n>/press` | Press and release a Pico button. |
| `lutron` | `POST /drop`, `POST /reply` | Close the connection, or set the answer to commands. |

## Test PKI

The hub certificate and key in `pki/` are for tests only and are valid for 100 years. The
`lutron` command needs the CA file of the client certificate with `--ca-file`. Run
`task harness:pki -- <client-dir>` to make a new set. The hub files go to `pki/`, the CA and
client files go to `<client-dir>`, and the command prints the `hub_fingerprint` for the
bridge.

## Test

```bash
cd src/harness
uv run pytest
```
