# Frigate cameras and sign-in

Frigate reads the cameras in `home.frigate.cameras` and the streams in `home.frigate.go2rtc.streams`. The two maps have the format of the [`cameras`](https://docs.frigate.video/configuration/cameras) and [`go2rtc.streams`](https://docs.frigate.video/guides/configuring_go2rtc) sections of the Frigate config file. Make each config change in `values.yaml`. The config file in the pod is read-only, so a change in the Frigate web UI is not saved, although Frigate can report success.

## Camera passwords

Put each password in `home.frigate.secrets`, under a name that starts with `FRIGATE_`. In a camera or a stream, write the name in braces where the password goes. Windsor keeps the values in the Secret `frigate-secrets` in the `frigate` namespace, and Frigate reads each one as an environment variable. The cameras and streams go into a ConfigMap, which holds only the names.

Each value is a string, so quote a number. The names `FRIGATE_MQTT_USER` and `FRIGATE_MQTT_PASSWORD` are reserved for the MQTT login.

Frigate encodes the password in the `path` of a camera, but it does not encode the password in a go2rtc stream. A value for a stream MUST be URL-encoded: `p@ss` becomes `p%40ss`. A camera password of only letters and digits is the same in both places.

Windsor stops with an error when a camera or a stream uses a name that `home.frigate.secrets` does not have. It also stops when it finds a plain-text password in a URL or in a `password` field.

After you change a password, run `windsor apply`. Windsor updates the Secret and restarts Frigate.

## Add a Reolink camera

Use a camera that has a power cable. A [battery camera](https://support.reolink.com/articles/360004441753-Can-Reolink-Battery-Powered-Cameras-Work-with-3rd-Party-Software/), such as the Argus series, has no RTSP, HTTP, or ONVIF stream when it operates alone. Some battery cameras get these protocols through a Reolink Home Hub, but a continuous stream drains the battery.

The [Frigate documentation](https://docs.frigate.video/configuration/camera_specific#reolink-cameras) selects the stream type by resolution and generation:

| Camera | Stream type |
| --- | --- |
| 5 MP or lower | HTTP-FLV |
| 6 MP or higher, latest generation | HTTP-FLV or RTSP |
| 6 MP or higher, older generation, such as the RLC-8 series | RTSP |

Turn on HTTP or RTSP in the advanced network settings of the camera. Give the camera a fixed IP address, and make a camera user for Frigate. In the examples, the camera is at `192.0.2.10` and its user is `frigate`.

Each example records the main stream and detects objects on the smaller sub stream. Frigate records only when `record.enabled` is `true`.

### HTTP-FLV

go2rtc reads the camera, and Frigate reads each stream from go2rtc at `rtsp://127.0.0.1:8554/<stream name>`.

```yaml
home:
  frigate:
    enabled: true
    secrets:
      FRIGATE_DRIVEWAY_PASSWORD: ${secret("home", "driveway-camera", "password")}
    go2rtc:
      streams:
        driveway: "ffmpeg:http://192.0.2.10/flv?port=1935&app=bcs&stream=channel0_main.bcs&user=frigate&password={FRIGATE_DRIVEWAY_PASSWORD}#video=copy#audio=copy"
        driveway_sub: "ffmpeg:http://192.0.2.10/flv?port=1935&app=bcs&stream=channel0_ext.bcs&user=frigate&password={FRIGATE_DRIVEWAY_PASSWORD}"
    cameras:
      driveway:
        ffmpeg:
          inputs:
            - path: rtsp://127.0.0.1:8554/driveway
              input_args: preset-rtsp-restream
              roles:
                - record
            - path: rtsp://127.0.0.1:8554/driveway_sub
              input_args: preset-rtsp-restream
              roles:
                - detect
        record:
          enabled: true
```

### RTSP

Frigate reads the camera directly.

```yaml
home:
  frigate:
    enabled: true
    secrets:
      FRIGATE_GARDEN_PASSWORD: ${secret("home", "garden-camera", "password")}
    cameras:
      garden:
        ffmpeg:
          inputs:
            - path: rtsp://frigate:{FRIGATE_GARDEN_PASSWORD}@192.0.2.10:554/Preview_01_main
              roles:
                - record
            - path: rtsp://frigate:{FRIGATE_GARDEN_PASSWORD}@192.0.2.10:554/Preview_01_sub
              roles:
                - detect
        record:
          enabled: true
```

## Sign in

The Frigate page needs a login. On its first start, Frigate creates the user `admin` with a random password and writes the password to the pod log once:

```bash
windsor exec -- kubectl logs -n frigate deploy/frigate | grep -A 4 "Password:"
```

A later pod does not write the password again. If the log is gone, or you forget the password, set a new one through port 5000. Frigate gives admin access on that port with no login.

1. Forward the port to your computer:

   ```bash
   windsor exec -- kubectl port-forward -n frigate deploy/frigate 5000:5000
   ```

2. Open `http://localhost:5000`, and go to Settings > Users.
3. Set the password of `admin`.
4. Stop the port forward.

Frigate keeps its users in the database on the `frigate-config` volume, so the password stays when the pod restarts. If you lose the volume, Frigate makes a new `admin` password.

A NetworkPolicy lets only the gateway connect to Frigate, and only on port 8971, which needs the login. On a cluster whose CNI enforces NetworkPolicy, such as Cilium, another pod cannot reach port 5000 or the go2rtc ports. Flannel does not enforce NetworkPolicy. On Docker Desktop, or with `cluster.cni.driver: flannel`, each pod in the cluster can reach port 5000 and has admin access to Frigate. Anyone who can forward a port with `kubectl` has admin access to Frigate.

Home Assistant reads Frigate through the MQTT topics below `frigate/`, which need no Frigate login.
