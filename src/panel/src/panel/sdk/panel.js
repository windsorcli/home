// Panel client for dashboards. Load it with <script src="/sdk/panel.js"></script>.
//
//   const panel = new Panel();
//   panel.on("ready", (info) => {});        // rooms, devices, air and meter specs, units, actions
//   panel.on("state", (state) => {});       // on each change; also panel.state
//   panel.on("connection", (up) => {});     // true while the feed is open
//   panel.setRoom(roomId, true);            // switch a room
//   panel.setRoomBrightness(roomId, 60);    // 1 to 100; also switches the bulbs on
//   panel.setDevice(deviceId, false);
//   panel.setDeviceBrightness(deviceId, 30);
//   panel.setRoomTemp(roomId, 400);         // 0 (warm) to 1000 (cool); does not switch bulbs on
//   panel.setDeviceTemp(deviceId, 400);     // for a device whose info.supports has "temp"
//   panel.setRoomColor(roomId, { h: 200, s: 80 });    // h 0 to 359, s 0 to 100
//   panel.setDeviceColor(deviceId, { h: 200, s: 80 }); // for info.supports with "color"
//   panel.setOutlet(stripId, "lantern_switch", true);  // one outlet of a power strip
//   panel.allOff();
//   panel.action("clean", roomId);          // an action in info.actions; the panel publishes it
//
// The page holds no broker credentials. It can reach only /api/ of the origin that serves it.
(function (global) {
  "use strict";

  class Panel {
    constructor() {
      this.info = null;
      this.state = null;
      this._handlers = { ready: [], state: [], connection: [] };
      this._start();
    }

    on(event, handler) {
      this._handlers[event].push(handler);
      if (event === "ready" && this.info) handler(this.info);
      if (event === "state" && this.state) handler(this.state);
      return this;
    }

    _emit(event, value) {
      for (const handler of this._handlers[event]) handler(value);
    }

    async _start() {
      for (;;) {
        try {
          const response = await fetch("/api/info", { cache: "no-store" });
          this.info = await response.json();
          this._emit("ready", this.info);
          break;
        } catch (error) {
          await new Promise((resolve) => setTimeout(resolve, 2000));
        }
      }
      const source = new EventSource("/api/events");
      source.addEventListener("state", (event) => {
        this.state = JSON.parse(event.data);
        this._emit("state", this.state);
      });
      source.onopen = () => this._emit("connection", true);
      source.onerror = () => this._emit("connection", false);
    }

    async _command(body) {
      const response = await fetch("/api/command", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw new Error(detail.error || "command failed: " + response.status);
      }
    }

    setRoom(room, on) { return this._command({ type: "room", room, on }); }
    setRoomBrightness(room, brightness) {
      return this._command({ type: "room", room, brightness });
    }
    setDevice(device, on) { return this._command({ type: "device", device, on }); }
    setOutlet(device, outlet, on) { return this._command({ type: "device", device, outlet, on }); }
    setDeviceBrightness(device, brightness) {
      return this._command({ type: "device", device, brightness });
    }
    setRoomTemp(room, temp) { return this._command({ type: "room", room, temp }); }
    setDeviceTemp(device, temp) { return this._command({ type: "device", device, temp }); }
    setRoomColor(room, color) { return this._command({ type: "room", room, color }); }
    setDeviceColor(device, color) { return this._command({ type: "device", device, color }); }
    allOff() { return this._command({ type: "all_off" }); }
    action(action, room) { return this._command({ type: "action", action, room }); }
  }

  global.Panel = Panel;
})(window);
