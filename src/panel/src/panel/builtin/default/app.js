"use strict";

// Levels at which an air value turns amber and red. A value below the first level is green.
const LEVELS = {
  co2: [1000, 1500],
  pm25: [12, 35],
  voc: [0.5, 1],
  co: [9, 35],
};

const panel = new Panel();
const tiles = new Map();
const metrics = new Map();
const $ = (id) => document.getElementById(id);

function tick() {
  const now = new Date();
  $("time").textContent = now.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  $("date").textContent = now.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" });
}
tick();
setInterval(tick, 5000);

$("all-off").addEventListener("click", () => panel.allOff().catch(console.error));

function buildRoom(room) {
  const tile = document.createElement("div");
  tile.className = "tile";
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "toggle";
  const name = document.createElement("span");
  name.className = "name";
  name.textContent = room.name;
  const status = document.createElement("span");
  status.className = "status";
  toggle.append(name, status);
  const slider = document.createElement("input");
  slider.type = "range";
  slider.min = 1;
  slider.max = 100;
  tile.append(toggle, slider);
  tile.dataset.on = "false";
  toggle.addEventListener("click", () =>
    panel.setRoom(room.id, tile.dataset.on !== "true").catch(console.error));
  let last = 0;
  slider.addEventListener("input", () => {
    const now = Date.now();
    if (now - last < 150) return;
    last = now;
    panel.setRoomBrightness(room.id, Number(slider.value)).catch(console.error);
  });
  slider.addEventListener("change", () =>
    panel.setRoomBrightness(room.id, Number(slider.value)).catch(console.error));
  const dimmable = room.devices.some((id) => panel.info.devices.find((d) => d.id === id)?.dimmable);
  slider.hidden = !dimmable;
  tiles.set(room.id, { tile, status, slider });
  return tile;
}

function buildMetric(spec) {
  const el = document.createElement("div");
  el.className = "metric";
  const label = document.createElement("span");
  label.className = "label";
  label.textContent = spec.label;
  const row = document.createElement("div");
  const value = document.createElement("span");
  value.className = "value";
  value.textContent = "--";
  const unit = document.createElement("span");
  unit.className = "unit";
  unit.textContent = spec.unit;
  row.append(value, unit);
  el.append(label, row);
  metrics.set(spec.id, { el, value, spec });
  return el;
}

panel.on("ready", (info) => {
  $("rooms").replaceChildren(...info.rooms.map(buildRoom));
  $("air").replaceChildren(...info.air.map(buildMetric));
});

panel.on("state", (state) => {
  for (const [id, view] of tiles) {
    const room = state.rooms[id];
    if (!room) continue;
    view.tile.classList.toggle("on", room.on);
    view.tile.dataset.on = String(room.on);
    view.status.textContent = room.on
      ? room.brightness == null ? "On" : `${room.brightness}%`
      : "Off";
    if (room.brightness != null && document.activeElement !== view.slider) {
      view.slider.value = room.brightness;
    }
  }
  for (const [id, view] of metrics) {
    const value = state.air[id];
    view.value.textContent = value == null ? "--" : value.toFixed(view.spec.decimals);
    const levels = LEVELS[id];
    view.el.classList.remove("ok", "warn", "bad");
    if (levels && value != null) {
      view.el.classList.add(value < levels[0] ? "ok" : value < levels[1] ? "warn" : "bad");
    }
  }
  const weather = state.weather;
  $("weather").hidden = !weather;
  if (weather) {
    $("weather-temp").textContent = `${weather.temperature}${weather.unit}`;
    $("weather-label").textContent = weather.label;
  }
});

panel.on("connection", (up) => { $("offline").hidden = up; });
