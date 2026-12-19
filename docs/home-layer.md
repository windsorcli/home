# The home layer

Home Assistant, Zigbee2MQTT, tuya2mqtt, lutron2mqtt, Frigate and the automation runner deploy in one Flux layer, `home`. Flux applies the workloads with the Kustomization `home-install` and the routes with `home-resources`. Each app keeps its own namespace.

`home-install` waits until each enabled app is ready. Thus one app that is not ready holds `home-install` not Ready. Then `home-resources` waits, and no app gets a new route. For example, a Zigbee2MQTT pod with no Zigbee dongle on its node, or a Frigate pod with no video device, holds the layer. The pod of that app is Pending or not Ready in the namespace of the app, so `kubectl get pods -n <namespace>` shows which app it is.

The apps share one timeout of 10 minutes. A manifest that the API server rejects stops the apply of all apps in the layer.
