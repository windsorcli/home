# harness

The manifests of the simulators use this image:

```text
ghcr.io/windsorcli/home-harness:0.1.0@sha256:1613061db41a56aafe45e3dc0b0b80fa072daad4fa6eb35d7836d811f5671c36
```

Run `task image -- harness` to build the image and write its tag and digest here.

The `camera` component runs MediaMTX, which publishes the FFmpeg `testsrc` pattern as an RTSP stream.
