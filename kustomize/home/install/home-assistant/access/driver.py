"""Reconciles HomeAssistantUser claims into Home Assistant users and each claim's token Secret.

It also relays the event types that the claims in the namespace automations list to MQTT.
"""

import base64
import hashlib
import json
import os
import re
import secrets
import select
import socket
import ssl
import struct
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import rooms

GROUP = "homeassistant.windsorcli.dev"
FINALIZER = GROUP + "/user"
CLIENTS_LABEL = GROUP + "/clients"
CLAIMS_PATH = "/apis/%s/v1alpha1/homeassistantusers" % GROUP
NAMESPACES_PATH = "/api/v1/namespaces"
ROTATE_ANNOTATION = GROUP + "/rotate"
MANAGED_BY = "home-assistant-access-driver"
SECRET_PREFIX = "home-assistant-user-"
USER_PREFIX = "windsor:"
SECRET_URL = "http://home-assistant.home-assistant.svc:8123"
GROUPS = {"read": "system-read-only", "control": "system-users"}
LIFESPAN_DAYS = 365
RENEW_BEFORE = 30 * 86400
ROTATE_GRACE = 120
RETRY = 10
SA_DIR = "/var/run/secrets/kubernetes.io/serviceaccount"
WATCH_TIMEOUT = 300
RESYNC = 300
DEBOUNCE = 1.0
TIMEOUT = 30
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
JSON_PATCH = "application/json-patch+json"
MERGE_PATCH = "application/merge-patch+json"
ROOMS_PATH = "/etc/home-rooms/rooms.yaml"
ROOMS_POLL = 10
RELAY_NAMESPACE = "automations"
RELAY_ROOT = "homeassistant-events"
RELAY_FIELDS = ("event_type", "data", "origin", "time_fired")
RELAY_REFUSED = frozenset({"state_changed", "call_service"})
RELAY_TYPE = re.compile(r"^[a-z0-9_]{1,64}$")
RELAY_MAX_BYTES = 65536
RELAY_RATE = 20
RELAY_BURST = 50
RELAY_PING = 30


def log(message):
    print(message, flush=True)


def b64(value):
    return base64.b64encode(value.encode()).decode()


def utc(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def token_claims(token):
    """Returns the unverified JWT payload of an access token, or an empty dict."""
    try:
        payload = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError, AttributeError):
        return {}


class NoAdminCredential(Exception):
    pass


class HomeAssistantUnavailable(Exception):
    pass


class Refused(Exception):
    """Home Assistant refused a command. The message holds the command name only."""

    def __init__(self, command):
        super().__init__(command)
        self.command = command


class WebSocket:
    """A minimal RFC 6455 client for text messages over plain TCP."""

    def __init__(self, host, port, path, timeout=TIMEOUT):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.buffer = b""
        self.lock = threading.Lock()
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(
            (
                "GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % (path, host, port, key)
            ).encode()
        )
        while b"\r\n\r\n" not in self.buffer:
            self.fill()
        head, self.buffer = self.buffer.split(b"\r\n\r\n", 1)
        lines = head.decode("latin-1").split("\r\n")
        headers = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in lines[1:])}
        accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()
        if lines[0].split(" ")[1:2] != ["101"] or headers.get("sec-websocket-accept") != accept:
            self.sock.close()
            raise ConnectionError("WebSocket handshake failed: %s" % lines[0][:64])

    def fill(self):
        chunk = self.sock.recv(65536)
        if not chunk:
            raise ConnectionError("WebSocket closed")
        self.buffer += chunk

    def read(self, n):
        while len(self.buffer) < n:
            self.fill()
        data, self.buffer = self.buffer[:n], self.buffer[n:]
        return data

    def send_frame(self, opcode, payload):
        header = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header += bytes([0x80 | n])
        elif n < 65536:
            header += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            header += bytes([0x80 | 127]) + struct.pack("!Q", n)
        mask = os.urandom(4)
        with self.lock:
            self.sock.sendall(header + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def send(self, text):
        self.send_frame(0x1, text.encode())

    def recv(self):
        """Returns the next text message, answering pings on the way."""
        parts = []
        while True:
            first, second = self.read(2)
            opcode, n = first & 0x0F, second & 0x7F
            if n == 126:
                n = struct.unpack("!H", self.read(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self.read(8))[0]
            mask = self.read(4) if second & 0x80 else None
            payload = self.read(n)
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 0x8:
                raise ConnectionError("WebSocket closed by Home Assistant")
            if opcode == 0x9:
                self.send_frame(0xA, payload)
                continue
            if opcode == 0xA:
                continue
            parts.append(payload)
            if first & 0x80:
                return b"".join(parts).decode()

    def close(self):
        try:
            self.send_frame(0x8, struct.pack("!H", 1000))
        except OSError:
            pass
        self.sock.close()


class Session:
    """An authenticated Home Assistant WebSocket API connection."""

    def __init__(self, url, access_token):
        parsed = urllib.parse.urlsplit(url)
        try:
            self.ws = WebSocket(parsed.hostname, parsed.port or 80, "/api/websocket")
        except OSError as e:
            raise HomeAssistantUnavailable(str(e))
        self.next_id = 0
        try:
            if json.loads(self.ws.recv()).get("type") != "auth_required":
                raise Refused("auth")
            self.ws.send(json.dumps({"type": "auth", "access_token": access_token}))
            if json.loads(self.ws.recv()).get("type") != "auth_ok":
                raise Refused("auth")
        except OSError as e:
            self.ws.close()
            raise HomeAssistantUnavailable(str(e))
        except Refused:
            self.ws.close()
            raise

    def send(self, kind, **fields):
        """Sends one command and returns its ID without waiting for the result."""
        self.next_id += 1
        try:
            self.ws.send(json.dumps(dict(fields, id=self.next_id, type=kind)))
        except OSError as e:
            raise HomeAssistantUnavailable(str(e))
        return self.next_id

    def command(self, kind, **fields):
        """Sends one command and returns its result, or raises Refused."""
        self.send(kind, **fields)
        try:
            while True:
                message = json.loads(self.ws.recv())
                for item in message if isinstance(message, list) else [message]:
                    if item.get("id") == self.next_id and item.get("type") == "result":
                        if not item.get("success"):
                            raise Refused(kind)
                        return item.get("result")
        except OSError as e:
            raise HomeAssistantUnavailable(str(e))

    def close(self):
        self.ws.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class HomeAssistant:
    """Opens admin and user sessions on the local Home Assistant."""

    def __init__(self, url, token_path):
        self.url = url.rstrip("/")
        self.token_path = token_path
        self.client_id = self.url + "/"
        self.admin_access = None

    def post(self, path, body, form=False):
        """Returns (status, object) for a POST, mapping a connection failure to HomeAssistantUnavailable."""
        if form:
            data, kind = urllib.parse.urlencode(body).encode(), "application/x-www-form-urlencoded"
        else:
            data, kind = json.dumps(body).encode(), "application/json"
        request = urllib.request.Request(self.url + path, data=data, method="POST", headers={"Content-Type": kind})
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as e:
            return e.code, None
        except (OSError, ValueError) as e:
            raise HomeAssistantUnavailable(str(e))

    def admin_token(self):
        """Returns an admin access token, getting a new one from the refresh token near expiry."""
        if self.admin_access and token_claims(self.admin_access).get("exp", 0) - time.time() > 60:
            return self.admin_access
        try:
            with open(self.token_path) as f:
                refresh = f.read().strip()
        except FileNotFoundError:
            raise NoAdminCredential()
        status, body = self.post("/auth/token", {"grant_type": "refresh_token", "refresh_token": refresh}, form=True)
        if status in (400, 401, 403):
            raise NoAdminCredential()
        if status != 200 or not body or "access_token" not in body:
            raise HomeAssistantUnavailable("/auth/token returned %d" % status)
        self.admin_access = body["access_token"]
        return self.admin_access

    def admin(self):
        try:
            return Session(self.url, self.admin_token())
        except Refused:
            self.admin_access = None
            raise NoAdminCredential()

    def login(self, username, password):
        """Logs in with the login flow and returns a user session."""
        status, flow = self.post(
            "/auth/login_flow",
            {"client_id": self.client_id, "handler": ["homeassistant", None], "redirect_uri": self.client_id},
        )
        if status != 200 or not flow or "flow_id" not in flow:
            raise Refused("auth/login_flow")
        status, step = self.post(
            "/auth/login_flow/" + flow["flow_id"],
            {"client_id": self.client_id, "username": username, "password": password},
        )
        if status != 200 or not step or step.get("type") != "create_entry":
            raise Refused("auth/login_flow")
        status, body = self.post(
            "/auth/token",
            {"grant_type": "authorization_code", "code": step["result"], "client_id": self.client_id},
            form=True,
        )
        if status != 200 or not body or "access_token" not in body:
            raise Refused("auth/token")
        return Session(self.url, body["access_token"])


class Api:
    def __init__(self):
        host = os.environ["KUBERNETES_SERVICE_HOST"]
        if ":" in host:
            host = "[%s]" % host
        self.base = "https://%s:%s" % (host, os.environ.get("KUBERNETES_SERVICE_PORT", "443"))
        self.context = ssl.create_default_context(cafile=os.path.join(SA_DIR, "ca.crt"))

    def open(self, method, path, params=None, body=None, content_type="application/json", timeout=30):
        with open(os.path.join(SA_DIR, "token")) as f:
            token = f.read().strip()
        headers = {"Authorization": "Bearer " + token, "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = content_type
        url = self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        request = urllib.request.Request(url, data=data, method=method, headers=headers)
        return urllib.request.urlopen(request, context=self.context, timeout=timeout)

    def request(self, method, path, body=None, content_type="application/json"):
        """Returns (status, object), with no object for 404, 409, and 422."""
        try:
            with self.open(method, path, body=body, content_type=content_type) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as e:
            if e.code in (404, 409, 422):
                return e.code, None
            raise RuntimeError("%s %s: %d" % (method, path, e.code))

    def list(self, path, params=None):
        with self.open("GET", path, params=params) as response:
            return json.load(response)["items"]


def watch(api, path, params, changed):
    """Sets changed on each event at path, reconnecting with backoff."""
    version, backoff = "", 1
    while True:
        try:
            query = dict(params, watch="1", allowWatchBookmarks="true", timeoutSeconds=WATCH_TIMEOUT)
            if version:
                query["resourceVersion"] = version
            with api.open("GET", path, params=query, timeout=WATCH_TIMEOUT + 30) as response:
                backoff = 1
                for line in response:
                    event = json.loads(line)
                    if event["type"] == "ERROR":
                        version = ""
                        changed.set()
                        break
                    version = event["object"]["metadata"].get("resourceVersion", version)
                    if event["type"] != "BOOKMARK":
                        changed.set()
        except Exception as e:
            log("watch %s: %s" % (path, e))
            version = ""
            changed.set()
            time.sleep(backoff)
            backoff = min(backoff * 2, 60)


def claim_key(claim):
    return claim["metadata"]["namespace"], claim["metadata"]["name"]


def display_name(key):
    return "%s%s/%s" % ((USER_PREFIX,) + key)


def username_of(key):
    return "windsor-%s-%s" % key


def condition(current, kind, ok, reason, message, generation, now):
    """Returns a condition that keeps its transition time while its status stays the same."""
    status = "True" if ok else "False"
    previous = next((c for c in current.get("conditions") or [] if c.get("type") == kind), {})
    return {
        "type": kind,
        "status": status,
        "reason": reason,
        "message": message,
        "observedGeneration": generation,
        "lastTransitionTime": previous.get("lastTransitionTime")
        if previous.get("status") == status and previous.get("lastTransitionTime")
        else now,
    }


def desired_status(claim, reason, message, fields, now, relay=None):
    """Returns the status to patch onto a claim, or None when it already holds it."""
    current = claim.get("status") or {}
    generation = claim["metadata"].get("generation")
    conditions = [condition(current, "Ready", reason == "Applied", reason, message, generation, now)]
    if relay:
        conditions.append(condition(current, "Relay", relay[0] == "Relaying", relay[0], relay[1], generation, now))
    status = dict(fields, observedGeneration=generation, conditions=conditions)
    if all(current.get(k) == v for k, v in status.items()):
        return None
    return status


def claim_path(claim):
    return "/apis/%s/v1alpha1/namespaces/%s/homeassistantusers/%s" % ((GROUP,) + claim_key(claim))


def secrets_path(namespace):
    return "/api/v1/namespaces/%s/secrets" % namespace


def claim_events(claim):
    """Returns the valid event types of a claim; the CRD refuses the others."""
    events = (claim.get("spec") or {}).get("events") or []
    return sorted({e for e in events if isinstance(e, str) and RELAY_TYPE.match(e) and e not in RELAY_REFUSED})


def relayed_events(claims, labeled):
    """Returns the union of the event types of the live claims in the relay namespace."""
    return frozenset(
        e
        for c in claims
        if c["metadata"]["namespace"] == RELAY_NAMESPACE and RELAY_NAMESPACE in labeled and not c["metadata"].get("deletionTimestamp")
        for e in claim_events(c)
    )


class TokenBucket:
    def __init__(self, rate, burst, clock):
        self.rate, self.burst, self.clock = rate, burst, clock
        self.tokens, self.last = float(burst), clock()

    def take(self):
        now = self.clock()
        self.tokens = min(self.burst, self.tokens + (now - self.last) * self.rate)
        self.last = now
        if self.tokens < 1:
            return False
        self.tokens -= 1
        return True


class Relay:
    """Publishes the wanted event types to MQTT through mqtt.publish; the lock guards each field."""

    def __init__(self, home_assistant, changed, clock=time.monotonic):
        self.ha = home_assistant
        self.changed = changed
        self.clock = clock
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.wanted = frozenset()
        self.session = None
        self.subscriptions = {}
        self.pending = {}
        self.ping = None
        self.unavailable = set()
        self.bucket = TokenBucket(RELAY_RATE, RELAY_BURST, clock)
        self.dropped = {}
        self.error = None

    def want(self, events):
        """Sets the event types to relay, and subscribes and unsubscribes on a live session."""
        events = frozenset(events)
        with self.lock:
            if events == self.wanted:
                return
            self.wanted = events
            self.unavailable &= events
            if self.session is not None:
                try:
                    self.resubscribe()
                except HomeAssistantUnavailable:
                    pass
        self.wake.set()

    def state(self, events):
        """Returns the (reason, message) of the Relay condition of a claim with these events."""
        with self.lock:
            if self.session is None:
                return "RelayDisconnected", "the access driver is not connected to Home Assistant"
            failed = sorted(set(events) & self.unavailable)
        if failed:
            return "RelayUnavailable", "mqtt.publish failed for %s; the mqtt integration of Home Assistant is not loaded" % ", ".join(failed)
        return "Relaying", ""

    def resubscribe(self):
        """Matches the subscriptions to the wanted types. The caller holds the lock."""
        for event_type in sorted(self.wanted - set(self.subscriptions)):
            message_id = self.session.send("subscribe_events", event_type=event_type)
            self.subscriptions[event_type] = message_id
            self.pending[message_id] = ("subscribe", event_type)
        for event_type in sorted(set(self.subscriptions) - self.wanted):
            message_id = self.session.send("unsubscribe_events", subscription=self.subscriptions.pop(event_type))
            self.pending[message_id] = ("unsubscribe", event_type)

    def connect(self):
        session = self.ha.admin()
        with self.lock:
            self.session, self.subscriptions, self.pending, self.ping = session, {}, {}, None
            self.resubscribe()
            count = len(self.wanted)
        log("relay: connected, relaying %d event types" % count)
        self.changed.set()

    def disconnect(self):
        with self.lock:
            session, self.session = self.session, None
            self.subscriptions, self.pending = {}, {}
        if session is not None:
            session.close()
            self.changed.set()

    def handle(self, message):
        """Acts on one message from Home Assistant."""
        kind = message.get("type")
        if kind == "event":
            self.forward(message.get("event") or {})
        elif kind == "pong":
            with self.lock:
                self.ping = None
        elif kind == "result":
            with self.lock:
                what, event_type = self.pending.pop(message.get("id"), (None, None))
                if what == "subscribe" and not message.get("success"):
                    self.subscriptions.pop(event_type, None)
                    log("relay: Home Assistant refused subscribe_events for %s" % event_type)
                if what != "publish" or event_type not in self.wanted:
                    return
                if message.get("success"):
                    if event_type not in self.unavailable:
                        return
                    self.unavailable.discard(event_type)
                else:
                    if event_type in self.unavailable:
                        return
                    self.unavailable.add(event_type)
                    code = (message.get("error") or {}).get("code", "unknown")
                    log("relay: mqtt.publish failed for %s: %s" % (event_type, code))
            self.changed.set()

    def forward(self, event):
        """Publishes one event without its context, inside the size and rate limits."""
        event_type = event.get("event_type")
        with self.lock:
            if event_type not in self.wanted:
                return
        payload = json.dumps({k: event.get(k) for k in RELAY_FIELDS}, separators=(",", ":"))
        size = len(payload.encode())
        if size > RELAY_MAX_BYTES:
            log("relay: dropped a %s event of %d bytes, above the limit of %d" % (event_type, size, RELAY_MAX_BYTES))
            return
        if not self.bucket.take():
            self.drop(event_type)
            return
        with self.lock:
            if self.session is None:
                return
            message_id = self.session.send(
                "call_service",
                domain="mqtt",
                service="publish",
                service_data={"topic": "%s/%s" % (RELAY_ROOT, event_type), "payload": payload, "qos": 1, "retain": False},
            )
            self.pending[message_id] = ("publish", event_type)

    def drop(self, event_type):
        """Counts an event above the rate limit and logs the count at most once a second for each type."""
        count, logged = self.dropped.get(event_type, (0, None))
        count += 1
        now = self.clock()
        if logged is None or now - logged >= 1:
            log("relay: dropped %d %s events above the rate limit of %d each second" % (count, event_type, RELAY_RATE))
            count, logged = 0, now
        self.dropped[event_type] = (count, logged)

    def serve(self):
        """Reads messages until the connection fails, or returns when no type is wanted."""
        ws = self.session.ws
        while True:
            if not ws.buffer:
                ready, _, _ = select.select([ws.sock], [], [], RELAY_PING)
                if not ready:
                    with self.lock:
                        if not self.wanted:
                            return
                        if self.ping is not None:
                            raise ConnectionError("Home Assistant sent no pong")
                        self.ping = self.session.send("ping")
                    continue
            message = json.loads(ws.recv())
            for item in message if isinstance(message, list) else [message]:
                if isinstance(item, dict):
                    self.handle(item)

    def fail(self, error):
        """Logs a connection failure once until the relay connects again."""
        if error != self.error:
            log("relay: %s" % error)
        self.error = error

    def run(self):
        backoff = 1
        while True:
            with self.lock:
                idle = not self.wanted
            if idle:
                self.wake.wait()
                self.wake.clear()
                continue
            try:
                self.connect()
                backoff, self.error = 1, None
                self.serve()
            except (NoAdminCredential, HomeAssistantUnavailable, OSError) as e:
                self.fail(str(e) or type(e).__name__)
            except (Refused, ValueError) as e:
                self.fail(type(e).__name__)
            finally:
                self.disconnect()
            time.sleep(backoff)
            backoff = min(backoff * 2, 60)


class Driver:
    def __init__(self, api, home_assistant, clock=time.time, rooms_path=ROOMS_PATH, relay=None):
        self.api = api
        self.ha = home_assistant
        self.relay = relay
        self.clock = clock
        self.pending = {}
        self.rooms_path = rooms_path
        self.rooms_applied = None

    def secret_body(self, claim, token, existing=None):
        metadata = dict((existing or {}).get("metadata") or {})
        metadata.update(
            name=SECRET_PREFIX + claim["metadata"]["name"],
            namespace=claim["metadata"]["namespace"],
            labels=dict(metadata.get("labels") or {}, **{"app.kubernetes.io/managed-by": MANAGED_BY}),
            ownerReferences=[
                {
                    "apiVersion": GROUP + "/v1alpha1",
                    "kind": "HomeAssistantUser",
                    "name": claim["metadata"]["name"],
                    "uid": claim["metadata"].get("uid", ""),
                    "controller": True,
                }
            ],
        )
        data = {"type": "home-assistant", "url": SECRET_URL, "token": token}
        return {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": metadata,
            "type": "servicebinding.io/home-assistant",
            "data": {k: b64(v) for k, v in data.items()},
        }

    def read_secret(self, claim):
        """Returns (secret, token); secret is False when another owner holds the name."""
        path = "%s/%s%s" % (secrets_path(claim["metadata"]["namespace"]), SECRET_PREFIX, claim["metadata"]["name"])
        status, secret = self.api.request("GET", path)
        if status == 404:
            return None, None
        uid = claim["metadata"].get("uid", "")
        if not any(r.get("uid") == uid for r in secret["metadata"].get("ownerReferences") or []):
            return False, None
        try:
            token = base64.b64decode((secret.get("data") or {}).get("token", "")).decode()
        except ValueError:
            token = ""
        return secret, token or None

    def write_secret(self, claim, token, existing):
        path = secrets_path(claim["metadata"]["namespace"])
        if existing:
            status, _ = self.api.request("PUT", "%s/%s" % (path, existing["metadata"]["name"]), self.secret_body(claim, token, existing))
        else:
            status, _ = self.api.request("POST", path, self.secret_body(claim, token))
        if status not in (200, 201):
            raise RuntimeError("write Secret %s%s: %d" % (SECRET_PREFIX, claim["metadata"]["name"], status))

    def set_credential(self, admin, user, username):
        """Gives the user a new password credential and returns the password."""
        try:
            admin.command("config/auth_provider/homeassistant/delete", username=username)
        except Refused:
            pass
        password = secrets.token_urlsafe(32)
        admin.command("config/auth_provider/homeassistant/create", user_id=user["id"], username=username, password=password)
        return password

    def mint(self, admin, user, username, key):
        """Returns a new long-lived token; Home Assistant refuses a client name that the user already has."""
        password = self.set_credential(admin, user, username)
        with self.ha.login(username, password) as session:
            return session.command(
                "auth/long_lived_access_token",
                lifespan=LIFESPAN_DAYS,
                client_name="%s %s %s" % (display_name(key), utc(self.clock()), secrets.token_hex(2)),
            )

    def cleanup(self, admin, user, username, keep):
        """Removes each long-lived token of the user except keep, then the password credential."""
        password = self.set_credential(admin, user, username)
        with self.ha.login(username, password) as session:
            for token in session.command("auth/refresh_tokens") or []:
                if token.get("type") == "long_lived_access_token" and token.get("id") != keep:
                    session.command("auth/delete_refresh_token", refresh_token_id=token["id"])
        admin.command("config/auth_provider/homeassistant/delete", username=username)

    def add_finalizer(self, claim):
        """Returns False when the claim changed since the list."""
        finalizers = claim["metadata"].get("finalizers")
        if finalizers and FINALIZER in finalizers:
            return True
        ops = [{"op": "test", "path": "/metadata/resourceVersion", "value": claim["metadata"]["resourceVersion"]}]
        if finalizers:
            ops.append({"op": "add", "path": "/metadata/finalizers/-", "value": FINALIZER})
        else:
            ops.append({"op": "add", "path": "/metadata/finalizers", "value": [FINALIZER]})
        status, _ = self.api.request("PATCH", claim_path(claim), ops, JSON_PATCH)
        return status == 200

    def remove_finalizer(self, claim):
        finalizers = claim["metadata"].get("finalizers") or []
        if FINALIZER not in finalizers:
            return
        ops = [
            {"op": "test", "path": "/metadata/finalizers", "value": finalizers},
            {"op": "replace", "path": "/metadata/finalizers", "value": [f for f in finalizers if f != FINALIZER]},
        ]
        self.api.request("PATCH", claim_path(claim), ops, JSON_PATCH)

    def release(self, admin, users, claim):
        """Removes each user of a deleted claim, then its finalizer."""
        key = claim_key(claim)
        user_id = (claim.get("status") or {}).get("userId")
        for user in list(users):
            if not user.get("system_generated") and (user["id"] == user_id or user.get("name") == display_name(key)):
                admin.command("config/auth/delete", user_id=user["id"])
                users.remove(user)
        self.pending.pop(key, None)
        self.remove_finalizer(claim)
        log("released %s/%s" % key)

    def reconcile(self, admin, users, claim, now):
        """Returns (reason, message, status fields) for one live claim."""
        key = claim_key(claim)
        name, username = display_name(key), username_of(key)
        status = claim.get("status") or {}
        group = GROUPS.get((claim.get("spec") or {}).get("access"))
        if group is None:
            return "Failed", "spec.access is not read or control", {}
        mine = [u for u in users if not u.get("system_generated") and u.get("name") == name]
        user = next((u for u in mine if u["id"] == status.get("userId")), mine[0] if mine else None)
        if any(u is not user and (u.get("username") or "").casefold() == username for u in users):
            return "UsernameTaken", "another Home Assistant user has the username %s" % username, {}
        for extra in (u for u in mine if u is not user):
            admin.command("config/auth/delete", user_id=extra["id"])
            users.remove(extra)
        new = user is None
        if new:
            user = admin.command("config/auth/create", name=name, group_ids=[group], local_only=True)["user"]
            users.append(user)
            log("created Home Assistant user %s" % name)
        elif user.get("group_ids") != [group] or user.get("local_only") is not True:
            admin.command("config/auth/update", user_id=user["id"], group_ids=[group], local_only=True)
        secret, token = self.read_secret(claim)
        if secret is False:
            return "Failed", "Secret %s%s belongs to another owner" % (SECRET_PREFIX, key[1]), {"userId": user["id"]}
        rotate = (claim["metadata"].get("annotations") or {}).get(ROTATE_ANNOTATION, "")
        rotation = status.get("rotation", "")
        exp = token_claims(token).get("exp", 0) if token else 0
        if new or not token or status.get("userId") != user["id"] or rotate != rotation or exp - now < RENEW_BEFORE:
            old = token is not None and not new
            token = self.mint(admin, user, username, key)
            self.write_secret(claim, token, secret)
            self.pending[key] = now + (ROTATE_GRACE if old else 0)
            rotation, exp = rotate, token_claims(token).get("exp", 0)
            log("minted a token for %s/%s" % key)
        elif user.get("credentials") and key not in self.pending:
            self.pending[key] = now
        keep = token_claims(token).get("iss")
        if keep and key in self.pending and self.pending[key] <= now:
            self.cleanup(admin, user, username, keep)
            del self.pending[key]
        return "Applied", "", {"userId": user["id"], "tokenExpiresAt": utc(exp), "rotation": rotation}

    def sync(self):
        """Reconciles each claim and returns the seconds until the next sync is due, or None."""
        claims = self.api.list(CLAIMS_PATH)
        labeled = {n["metadata"]["name"] for n in self.api.list(NAMESPACES_PATH, {"labelSelector": CLIENTS_LABEL + "=true"})}
        now = self.clock()
        if self.relay is not None:
            self.relay.want(relayed_events(claims, labeled))
        results, retry = {}, False
        try:
            admin = self.ha.admin()
        except NoAdminCredential:
            admin, failure = None, ("NoAdminCredential", "the access driver has no Home Assistant admin; restart the Home Assistant pod after onboarding")
        except HomeAssistantUnavailable:
            admin, failure = None, ("HomeAssistantUnavailable", "cannot connect to Home Assistant")
        if admin is None:
            retry = True
            for claim in claims:
                results[claim_key(claim)] = failure + ({},)
        else:
            with admin:
                retry = self.sync_users(admin, claims, labeled, now, results)
                retry = self.sync_rooms(admin) or retry
        stamp = utc(now)
        for claim in claims:
            key = claim_key(claim)
            if key not in results:
                continue
            reason, message, fields = results[key]
            status = desired_status(claim, reason, message, fields, stamp, self.relay_state(claim, labeled))
            if status is not None:
                self.api.request("PATCH", claim_path(claim) + "/status", {"status": status}, MERGE_PATCH)
                if reason != "Applied":
                    log("skip %s/%s: %s: %s" % (key + (reason, message)))
        delays = [due - now for due in self.pending.values()] + ([RETRY] if retry else [])
        return max(min(delays), 1) if delays else None

    def relay_state(self, claim, labeled):
        """Returns the (reason, message) of the Relay condition, or None for a claim with no events."""
        events = claim_events(claim)
        if not events:
            return None
        if claim["metadata"]["namespace"] != RELAY_NAMESPACE:
            return "NotRelayed", "the access driver relays events only for claims in the namespace %s" % RELAY_NAMESPACE
        if self.relay is None:
            return "RelayDisconnected", "the access driver runs no relay"
        return self.relay.state(events)

    def sync_rooms(self, admin):
        """Applies rooms.yaml when it changed or a device entry had no match; returns True to retry soon."""
        try:
            text = read_rooms(self.rooms_path)
        except OSError as e:
            log("rooms: %s" % e)
            return False
        if text is None or text == self.rooms_applied:
            return False
        try:
            data = rooms.load(text)
        except rooms.RoomsError as e:
            log("rooms: skip rooms.yaml: %s" % e)
            self.rooms_applied = text
            return False
        try:
            unmatched = rooms.Rooms(admin, log).apply(data)
        except Refused as e:
            log("rooms: Home Assistant refused %s" % e.command)
            return True
        except HomeAssistantUnavailable:
            return True
        if not unmatched:
            self.rooms_applied = text
        return False

    def sync_users(self, admin, claims, labeled, now, results):
        """Reconciles each claim against the Home Assistant user list and returns True to retry soon."""
        users = admin.command("config/auth/list")
        retry = False
        for claim in claims:
            key = claim_key(claim)
            try:
                if claim["metadata"].get("deletionTimestamp"):
                    if FINALIZER in (claim["metadata"].get("finalizers") or []):
                        self.release(admin, users, claim)
                    continue
                if key[0] not in labeled:
                    results[key] = ("NamespaceNotLabeled", "namespace %s lacks the label %s=true" % (key[0], CLIENTS_LABEL), {})
                    continue
                if not self.add_finalizer(claim):
                    retry = True
                    continue
                results[key] = self.reconcile(admin, users, claim, now)
            except Refused as e:
                results[key] = ("Failed", "Home Assistant refused %s" % e.command, {})
                retry = True
            except HomeAssistantUnavailable:
                results[key] = ("HomeAssistantUnavailable", "cannot connect to Home Assistant", {})
                retry = True
        owned = {display_name(claim_key(c)) for c in claims if claim_key(c)[0] in labeled}
        for key in [k for k in self.pending if display_name(k) not in owned]:
            del self.pending[key]
        for user in users:
            if not user.get("system_generated") and user.get("name", "").startswith(USER_PREFIX) and user["name"] not in owned:
                try:
                    admin.command("config/auth/delete", user_id=user["id"])
                    log("removed Home Assistant user %s, which no claim owns" % user["name"])
                except Refused as e:
                    log("remove Home Assistant user %s: Home Assistant refused %s" % (user["name"], e.command))
                    retry = True
        return retry


def read_rooms(path):
    """Returns the text of rooms.yaml, or None when the file does not exist."""
    try:
        with open(path) as f:
            return f.read()
    except FileNotFoundError:
        return None


def watch_rooms(path, changed):
    """Sets changed when the content of rooms.yaml changes."""
    last = read_rooms(path)
    while True:
        time.sleep(ROOMS_POLL)
        try:
            text = read_rooms(path)
        except OSError as e:
            log("rooms: %s" % e)
            continue
        if text != last:
            last = text
            changed.set()


def rooms_export(home_assistant):
    with home_assistant.admin() as admin:
        sys.stdout.write(rooms.dump(rooms.export(admin)))


def main():
    driver = Driver(
        Api(),
        HomeAssistant(os.environ.get("HOME_ASSISTANT_URL", "http://127.0.0.1:8123"), os.environ.get("TOKEN_PATH", "/access/refresh-token")),
    )
    if sys.argv[1:] == ["rooms-export"]:
        try:
            rooms_export(driver.ha)
        except (NoAdminCredential, HomeAssistantUnavailable, Refused) as e:
            print("rooms-export: %s" % (e or type(e).__name__), file=sys.stderr)
            return 1
        return 0
    if sys.argv[1:]:
        print("usage: driver.py [rooms-export]", file=sys.stderr)
        return 2
    changed = threading.Event()
    driver.relay = Relay(driver.ha, changed)
    threading.Thread(target=driver.relay.run, daemon=True).start()
    threading.Thread(target=watch_rooms, args=(driver.rooms_path, changed), daemon=True).start()
    for path, params in ((CLAIMS_PATH, {}), (NAMESPACES_PATH, {"labelSelector": CLIENTS_LABEL + "=true"})):
        threading.Thread(target=watch, args=(driver.api, path, params, changed), daemon=True).start()
    backoff, wait = 1, RESYNC
    changed.set()
    while True:
        changed.wait(wait)
        time.sleep(DEBOUNCE)
        changed.clear()
        try:
            due = driver.sync()
            wait = min(RESYNC, due) if due is not None else RESYNC
            backoff = 1
        except Exception as e:
            log("sync: %s" % e)
            changed.set()
            time.sleep(backoff)
            backoff = min(backoff * 2, 60)


if __name__ == "__main__":
    sys.exit(main())
