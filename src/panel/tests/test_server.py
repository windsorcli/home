import json
import threading
import urllib.error
import urllib.request

import pytest

from panel import dashboards
from panel.server import App, serve


class Capture:
    def __init__(self):
        self.messages = []

    def put(self, messages, coalesce=True):
        self.messages.extend(messages)
        self.coalesce = coalesce


@pytest.fixture
def running(state, tmp_path):
    custom = tmp_path / "dash"
    (custom / "mine").mkdir(parents=True)
    (custom / "mine" / "dashboard.yaml").write_text("name: Mine\n")
    (custom / "mine" / "index.html").write_text("<p>mine</p>")
    (custom / "mine" / ".secret").write_text("x")
    (tmp_path / "outside.txt").write_text("outside")
    app = App(state, Capture(), dashboards.discover(str(custom)), "mine", ("clean",))
    server = serve(app, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield app, f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def get(url):
    try:
        with urllib.request.urlopen(url) as response:
            return response.status, response.read(), response.headers
    except urllib.error.HTTPError as error:
        return error.code, error.read(), error.headers


def post(url, body, ctype="application/json"):
    request = urllib.request.Request(url, data=body, headers={"Content-Type": ctype})
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def test_info_lists_rooms_dashboards_and_air(running):
    _, base = running
    status, body, _ = get(base + "/api/info")
    info = json.loads(body)
    assert status == 200
    assert [r["id"] for r in info["rooms"]] == ["living_room", "laundry_room"]
    assert info["active"] == "mine"
    assert {d["id"] for d in info["dashboards"]} == {"default", "mine"}
    assert len(info["air"]) == 6
    assert info["actions"] == ["clean"]


def test_root_goes_to_the_active_dashboard(running):
    _, base = running
    status, body, _ = get(base + "/")
    assert status == 200
    assert body == b"<p>mine</p>"


def test_default_dashboard_and_sdk_are_served_with_csp(running):
    _, base = running
    status, body, headers = get(base + "/d/default/")
    assert status == 200 and b"/sdk/panel.js" in body
    assert "connect-src 'self'" in headers["Content-Security-Policy"]
    status, body, _ = get(base + "/sdk/panel.js")
    assert status == 200 and b"class Panel" in body


@pytest.mark.parametrize(
    "path",
    [
        "/d/mine/.secret",
        "/d/mine/dashboard.yaml",
        "/d/mine/../../outside.txt",
        "/d/mine/%2e%2e/outside.txt",
        "/d/nope/",
        "/nope",
    ],
)
def test_files_outside_the_dashboard_are_not_served(running, path):
    _, base = running
    assert get(base + path)[0] == 404


def test_command_is_queued(running):
    app, base = running
    status, doc = post(
        base + "/api/command",
        json.dumps({"type": "room", "room": "living_room", "on": True}).encode(),
    )
    assert status == 202 and doc["queued"] == 3
    assert ("tuya2mqtt/id1/light_switch/set", "ON") in app.outbox.messages


def test_bad_commands_are_refused(running):
    _, base = running
    assert (
        post(
            base + "/api/command",
            b"{",
        )[0]
        == 400
    )
    assert post(base + "/api/command", b"{}")[0] == 400
    assert post(base + "/api/command", b"{}", "text/plain")[0] == 415
    assert post(base + "/api/command", b"x" * 5000)[0] == 413
    body = json.dumps({"type": "device", "device": "tuya2mqtt/sensor-1", "on": True}).encode()
    assert post(base + "/api/command", body)[0] == 404


def test_events_start_with_the_state(running):
    _, base = running
    with urllib.request.urlopen(base + "/api/events") as response:
        assert response.headers["Content-Type"] == "text/event-stream"
        assert "default-src" in response.headers["Content-Security-Policy"]
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert response.readline() == b"event: state\n"
        assert json.loads(response.readline()[len(b"data: ") :])["rooms"]


def test_action_is_queued_without_coalescing(running):
    app, base = running
    body = json.dumps({"type": "action", "action": "clean", "room": "living_room"}).encode()
    status, doc = post(base + "/api/command", body)
    assert status == 202 and doc["queued"] == 1
    assert app.outbox.messages == [("panel/action/clean", '{"room": "living_room"}')]
    assert app.outbox.coalesce is False


def test_unlisted_action_is_not_found(running):
    _, base = running
    body = json.dumps({"type": "action", "action": "dock", "room": "living_room"}).encode()
    assert post(base + "/api/command", body)[0] == 404


def test_info_lists_the_features_that_devices_have_reported(running):
    app, base = running
    app.state.on_message("tuya2mqtt/id1/light_color_temp/state", b"250")
    info = json.loads(get(base + "/api/info")[1])
    supports = {d["id"]: d["supports"] for d in info["devices"]}
    assert supports["tuya2mqtt/bulb-1"] == ["temp"]
    assert supports["tuya2mqtt/bulb-2"] == []
    assert info["meters"] == []
