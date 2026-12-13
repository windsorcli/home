import base64
import importlib.util
import json
import os
import socket
import struct
import tempfile
import threading
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location(
    "driver", os.path.join(os.path.dirname(os.path.abspath(__file__)), "driver.py")
)
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)

NS = "automations"
NAMESPACED = "/apis/homeassistant.windsorcli.dev/v1alpha1/namespaces/"
DAY = 86400
START = 1_800_000_000


def jwt(iss, exp):
    payload = base64.urlsafe_b64encode(json.dumps({"iss": iss, "exp": exp}).encode()).decode().rstrip("=")
    return "e30.%s.sig" % payload


class FakeHomeAssistant:
    """Models the users, credentials, and refresh tokens that the driver changes."""

    def __init__(self, clock):
        self.clock = clock
        self.users = {}
        self.credentials = {}
        self.tokens = {}
        self.next_id = 0
        self.down = False
        self.no_admin = False
        self.refuse = set()
        self.sessions = 0

    def new_id(self):
        self.next_id += 1
        return "id%d" % self.next_id

    def add_user(self, name, group="system-users", system_generated=False):
        uid = self.new_id()
        self.users[uid] = {"id": uid, "name": name, "group_ids": [group], "local_only": True, "system_generated": system_generated}
        return uid

    def add_token(self, user_id, kind, credential=None, lifespan=DAY):
        tid = self.new_id()
        self.tokens[tid] = {"user_id": user_id, "type": kind, "credential": credential}
        return jwt(tid, int(self.clock()) + lifespan)

    def user_info(self, user):
        username = next((n for n, (u, _) in self.credentials.items() if u == user["id"]), None)
        return dict(user, username=username, credentials=[{"type": "homeassistant"}] if username else [])

    def llats(self, user_id):
        return sorted(t for t, v in self.tokens.items() if v["user_id"] == user_id and v["type"] == "long_lived_access_token")

    def admin(self):
        if self.down:
            raise driver.HomeAssistantUnavailable("down")
        if self.no_admin:
            raise driver.NoAdminCredential()
        return FakeSession(self, None)

    def login(self, username, password):
        if self.down:
            raise driver.HomeAssistantUnavailable("down")
        if self.credentials.get(username, (None, None))[1] != password:
            raise driver.Refused("auth/login_flow")
        user_id = self.credentials[username][0]
        self.add_token(user_id, "normal", credential=username)
        return FakeSession(self, user_id)


class FakeSession:
    def __init__(self, ha, user_id):
        self.ha = ha
        self.user_id = user_id
        ha.sessions += 1

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.ha.sessions -= 1

    def command(self, kind, **fields):
        ha = self.ha
        if ha.down:
            raise driver.HomeAssistantUnavailable("down")
        if kind in ha.refuse:
            raise driver.Refused(kind)
        if kind == "config/auth/list":
            return [ha.user_info(u) for u in ha.users.values()]
        if kind == "config/auth/create":
            uid = ha.add_user(fields["name"], fields["group_ids"][0])
            ha.users[uid]["local_only"] = fields["local_only"]
            return {"user": ha.user_info(ha.users[uid])}
        if kind == "config/auth/update":
            ha.users[fields["user_id"]].update(group_ids=fields["group_ids"], local_only=fields["local_only"])
            return {"user": ha.user_info(ha.users[fields["user_id"]])}
        if kind == "config/auth/delete":
            user_id = fields["user_id"]
            del ha.users[user_id]
            ha.credentials = {n: c for n, c in ha.credentials.items() if c[0] != user_id}
            ha.tokens = {t: v for t, v in ha.tokens.items() if v["user_id"] != user_id}
            return None
        if kind == "config/auth_provider/homeassistant/create":
            if fields["username"] in ha.credentials:
                raise driver.Refused(kind)
            ha.credentials[fields["username"]] = (fields["user_id"], fields["password"])
            return {}
        if kind == "config/auth_provider/homeassistant/delete":
            if fields["username"] not in ha.credentials:
                raise driver.Refused(kind)
            del ha.credentials[fields["username"]]
            ha.tokens = {t: v for t, v in ha.tokens.items() if v["credential"] != fields["username"]}
            return {}
        if kind == "auth/long_lived_access_token":
            names = [v.get("client_name") for v in ha.tokens.values() if v["user_id"] == self.user_id]
            if fields["client_name"] in names:
                raise driver.Refused(kind)
            token = ha.add_token(self.user_id, "long_lived_access_token", lifespan=fields["lifespan"] * DAY)
            ha.tokens[driver.token_claims(token)["iss"]]["client_name"] = fields["client_name"]
            return token
        if kind == "auth/refresh_tokens":
            return [{"id": t, "type": v["type"]} for t, v in ha.tokens.items() if v["user_id"] == self.user_id]
        if kind == "auth/delete_refresh_token":
            del ha.tokens[fields["refresh_token_id"]]
            return {}
        raise AssertionError("unexpected command %s" % kind)


class FakeApi:
    def __init__(self):
        self.claims = {}
        self.secrets = {}
        self.labeled = {NS}
        self.version = 0

    def add_claim(self, name, access="control", namespace=NS, **metadata):
        """Adds a claim; claim names are unique across namespaces in these tests."""
        self.version += 1
        self.claims[name] = {
            "metadata": dict({"namespace": namespace, "name": name, "uid": "uid-" + name, "generation": 1, "resourceVersion": str(self.version)}, **metadata),
            "spec": {"access": access},
        }
        return self.claims[name]

    def list(self, path, params=None):
        if path == driver.NAMESPACES_PATH:
            assert params == {"labelSelector": driver.CLIENTS_LABEL + "=true"}
            return [{"metadata": {"name": n}} for n in sorted(self.labeled)]
        assert path == driver.CLAIMS_PATH
        return json.loads(json.dumps(list(self.claims.values())))

    def request(self, method, path, body=None, content_type="application/json"):
        if path.startswith("/api/v1/namespaces/"):
            namespace, kind, *rest = path[len("/api/v1/namespaces/") :].split("/")
            assert kind == "secrets"
            key = lambda name: name if namespace == NS else "%s/%s" % (namespace, name)
            if method == "GET":
                name = key(rest[0])
                return (200, json.loads(json.dumps(self.secrets[name]))) if name in self.secrets else (404, None)
            if method == "POST":
                assert body["metadata"]["namespace"] == namespace
                if key(body["metadata"]["name"]) in self.secrets:
                    return 409, None
                self.secrets[key(body["metadata"]["name"])] = body
                return 201, body
            if method == "PUT":
                self.secrets[key(rest[0])] = body
                return 200, body
        if path.startswith(NAMESPACED) and method == "PATCH":
            namespace, kind, name, *sub = path[len(NAMESPACED) :].split("/")
            assert kind == "homeassistantusers" and self.claims[name]["metadata"]["namespace"] == namespace
            claim = self.claims[name]
            if sub == ["status"]:
                claim["status"] = dict(claim.get("status") or {}, **body["status"])
                return 200, claim
            for op in body:
                if op["op"] == "test" and op["path"] == "/metadata/resourceVersion" and op["value"] != claim["metadata"]["resourceVersion"]:
                    return 409, None
                if op["op"] == "test" and op["path"] == "/metadata/finalizers" and op["value"] != claim["metadata"].get("finalizers"):
                    return 409, None
                if op["path"] == "/metadata/finalizers/-":
                    claim["metadata"]["finalizers"].append(op["value"])
                elif op["op"] in ("add", "replace") and op["path"] == "/metadata/finalizers":
                    claim["metadata"]["finalizers"] = op["value"]
            if claim["metadata"].get("deletionTimestamp") and not claim["metadata"].get("finalizers"):
                del self.claims[name]
            return 200, claim
        raise AssertionError("unexpected %s %s" % (method, path))

    def token(self, name):
        return base64.b64decode(self.secrets["home-assistant-user-" + name]["data"]["token"]).decode()


class DriverTest(unittest.TestCase):
    def setUp(self):
        self.now = START
        self.api = FakeApi()
        self.ha = FakeHomeAssistant(lambda: self.now)
        self.driver = driver.Driver(self.api, self.ha, clock=lambda: self.now)
        self.log = mock.patch.object(driver, "log").start()
        self.addCleanup(mock.patch.stopall)

    def user(self, name="runner"):
        return next(u for u in self.ha.users.values() if u["name"] == "windsor:automations/" + name)

    def condition(self, name="runner"):
        return self.api.claims[name]["status"]["conditions"][0]

    def test_creates_a_user_and_a_secret_for_a_new_claim(self):
        self.api.add_claim("runner")
        self.assertIsNone(self.driver.sync())
        user = self.user()
        self.assertEqual(user["group_ids"], ["system-users"])
        self.assertTrue(user["local_only"])
        secret = self.api.secrets["home-assistant-user-runner"]
        self.assertEqual(secret["type"], "servicebinding.io/home-assistant")
        self.assertEqual(secret["metadata"]["ownerReferences"][0]["uid"], "uid-runner")
        data = {k: base64.b64decode(v).decode() for k, v in secret["data"].items()}
        self.assertEqual(data["type"], "home-assistant")
        self.assertEqual(data["url"], "http://home-assistant.home-assistant.svc:8123")
        self.assertEqual(self.ha.llats(user["id"]), [driver.token_claims(data["token"])["iss"]])
        self.assertEqual(self.ha.credentials, {})
        self.assertEqual([t["type"] for t in self.ha.tokens.values()], ["long_lived_access_token"])
        status = self.api.claims["runner"]["status"]
        self.assertEqual(status["userId"], user["id"])
        self.assertEqual(status["tokenExpiresAt"], driver.utc(START + 365 * DAY))
        self.assertEqual((self.condition()["status"], self.condition()["reason"]), ("True", "Applied"))
        self.assertEqual(self.api.claims["runner"]["metadata"]["finalizers"], ["homeassistant.windsorcli.dev/user"])
        self.assertEqual(self.ha.sessions, 0)

    def test_maps_read_access_to_the_read_only_group(self):
        self.api.add_claim("runner", access="read")
        self.driver.sync()
        self.assertEqual(self.user()["group_ids"], ["system-read-only"])

    def test_changes_the_group_without_a_new_token(self):
        self.api.add_claim("runner", access="read")
        self.driver.sync()
        token = self.api.token("runner")
        self.api.claims["runner"]["spec"]["access"] = "control"
        self.driver.sync()
        self.assertEqual(self.user()["group_ids"], ["system-users"])
        self.assertEqual(self.api.token("runner"), token)

    def test_a_second_sync_changes_nothing(self):
        self.api.add_claim("runner")
        self.driver.sync()
        token, status = self.api.token("runner"), json.dumps(self.api.claims["runner"]["status"])
        self.now += 60
        self.driver.sync()
        self.assertEqual(self.api.token("runner"), token)
        self.assertEqual(json.dumps(self.api.claims["runner"]["status"]), status)

    def test_rotates_on_a_new_annotation_and_keeps_the_old_token_for_the_grace_period(self):
        self.api.add_claim("runner")
        self.driver.sync()
        old = driver.token_claims(self.api.token("runner"))["iss"]
        self.api.claims["runner"]["metadata"]["annotations"] = {"homeassistant.windsorcli.dev/rotate": "1"}
        self.assertEqual(self.driver.sync(), 120)
        new = driver.token_claims(self.api.token("runner"))["iss"]
        self.assertNotEqual(new, old)
        self.assertEqual(self.ha.llats(self.user()["id"]), sorted([old, new]))
        self.assertEqual(self.api.claims["runner"]["status"]["rotation"], "1")
        self.now += 120
        self.assertIsNone(self.driver.sync())
        self.assertEqual(self.ha.llats(self.user()["id"]), [new])
        self.assertEqual(self.ha.credentials, {})

    def test_renews_a_token_with_less_than_30_days_left(self):
        self.api.add_claim("runner")
        self.driver.sync()
        token = self.api.token("runner")
        self.now += 300 * DAY
        self.driver.sync()
        self.assertEqual(self.api.token("runner"), token)
        self.now += 40 * DAY
        self.driver.sync()
        self.assertNotEqual(self.api.token("runner"), token)
        self.assertEqual(self.api.claims["runner"]["status"]["tokenExpiresAt"], driver.utc(self.now + 365 * DAY))

    def test_mints_again_when_the_secret_is_gone(self):
        self.api.add_claim("runner")
        self.driver.sync()
        del self.api.secrets["home-assistant-user-runner"]
        self.driver.sync()
        self.assertIn("home-assistant-user-runner", self.api.secrets)

    def test_removes_the_user_and_the_finalizer_of_a_deleted_claim(self):
        self.api.add_claim("runner")
        self.driver.sync()
        self.api.claims["runner"]["metadata"]["deletionTimestamp"] = "2027-01-01T00:00:00Z"
        self.driver.sync()
        self.assertEqual(self.ha.users, {})
        self.assertNotIn("runner", self.api.claims)

    def test_keeps_the_finalizer_while_home_assistant_is_down(self):
        self.api.add_claim("runner")
        self.driver.sync()
        self.api.claims["runner"]["metadata"]["deletionTimestamp"] = "2027-01-01T00:00:00Z"
        self.ha.down = True
        self.assertEqual(self.driver.sync(), driver.RETRY)
        self.assertIn("runner", self.api.claims)
        self.assertEqual(self.condition()["reason"], "HomeAssistantUnavailable")
        self.ha.down = False
        self.driver.sync()
        self.assertNotIn("runner", self.api.claims)

    def test_reports_no_admin_credential(self):
        self.api.add_claim("runner")
        self.ha.no_admin = True
        self.assertEqual(self.driver.sync(), driver.RETRY)
        self.assertEqual((self.condition()["status"], self.condition()["reason"]), ("False", "NoAdminCredential"))
        self.assertEqual(self.ha.users, {})

    def test_reports_a_username_another_user_holds(self):
        other = self.ha.add_user("Somebody")
        self.ha.credentials["windsor-automations-runner"] = (other, "x")
        self.api.add_claim("runner")
        self.driver.sync()
        self.assertEqual(self.condition()["reason"], "UsernameTaken")
        self.assertNotIn("home-assistant-user-runner", self.api.secrets)

    def test_fails_on_a_secret_of_another_owner(self):
        self.api.secrets["home-assistant-user-runner"] = {"metadata": {"name": "home-assistant-user-runner", "ownerReferences": []}, "data": {}}
        self.api.add_claim("runner")
        self.driver.sync()
        self.assertEqual(self.condition()["reason"], "Failed")
        self.assertIn("belongs to another owner", self.condition()["message"])
        self.assertEqual(self.api.secrets["home-assistant-user-runner"]["data"], {})

    def test_reports_the_refused_command_only(self):
        self.ha.refuse.add("config/auth/create")
        self.api.add_claim("runner")
        self.assertEqual(self.driver.sync(), driver.RETRY)
        self.assertEqual(self.condition()["reason"], "Failed")
        self.assertEqual(self.condition()["message"], "Home Assistant refused config/auth/create")

    def test_removes_extra_users_with_the_claim_name(self):
        first = self.ha.add_user("windsor:automations/runner")
        second = self.ha.add_user("windsor:automations/runner")
        self.api.add_claim("runner")
        self.api.claims["runner"]["status"] = {"userId": second}
        self.driver.sync()
        self.assertNotIn(first, self.ha.users)
        self.assertEqual(self.api.claims["runner"]["status"]["userId"], second)

    def test_removes_users_that_no_claim_owns(self):
        orphan = self.ha.add_user("windsor:automations/gone")
        elsewhere = self.ha.add_user("windsor:elsewhere/gone")
        person = self.ha.add_user("Person")
        self.api.add_claim("runner")
        self.driver.sync()
        self.assertNotIn(orphan, self.ha.users)
        self.assertNotIn(elsewhere, self.ha.users)
        self.assertIn(person, self.ha.users)

    def test_serves_a_claim_in_each_labeled_namespace(self):
        self.api.labeled.add("node-red")
        self.api.add_claim("runner", access="read")
        self.api.add_claim("flows", namespace="node-red")
        self.driver.sync()
        self.assertEqual(self.condition("flows")["reason"], "Applied")
        flows = next(u for u in self.ha.users.values() if u["name"] == "windsor:node-red/flows")
        self.assertEqual(flows["group_ids"], ["system-users"])
        self.assertEqual(self.user()["group_ids"], ["system-read-only"])
        self.assertEqual(self.api.secrets["node-red/home-assistant-user-flows"]["metadata"]["namespace"], "node-red")
        self.assertIn("home-assistant-user-runner", self.api.secrets)

    def test_skips_a_claim_in_an_unlabeled_namespace(self):
        self.api.add_claim("flows", namespace="node-red")
        self.assertIsNone(self.driver.sync())
        self.assertEqual(self.condition("flows")["reason"], "NamespaceNotLabeled")
        self.assertEqual(self.condition("flows")["message"], "namespace node-red lacks the label homeassistant.windsorcli.dev/clients=true")
        self.assertEqual(self.ha.users, {})
        self.assertEqual(self.api.secrets, {})
        self.assertNotIn("finalizers", self.api.claims["flows"]["metadata"])

    def test_removes_the_user_when_the_namespace_loses_its_label(self):
        self.api.add_claim("runner")
        self.driver.sync()
        self.api.labeled.clear()
        self.driver.sync()
        self.assertEqual(self.ha.users, {})
        self.assertEqual(self.condition()["reason"], "NamespaceNotLabeled")

    def test_drops_a_pending_cleanup_when_the_namespace_loses_its_label(self):
        self.api.add_claim("runner")
        self.driver.sync()
        self.api.claims["runner"]["metadata"]["annotations"] = {driver.ROTATE_ANNOTATION: "1"}
        self.assertEqual(self.driver.sync(), driver.ROTATE_GRACE)
        self.api.labeled.clear()
        self.assertIsNone(self.driver.sync())

    def test_releases_a_deleted_claim_in_a_namespace_that_lost_its_label(self):
        self.api.add_claim("runner")
        self.driver.sync()
        self.api.labeled.clear()
        self.api.claims["runner"]["metadata"]["deletionTimestamp"] = "now"
        self.driver.sync()
        self.assertNotIn("runner", self.api.claims)
        self.assertEqual(self.ha.users, {})

    def test_removes_a_credential_left_by_a_restart(self):
        self.api.add_claim("runner")
        self.driver.sync()
        user_id = self.user()["id"]
        self.ha.credentials["windsor-automations-runner"] = (user_id, "left")
        stale = self.ha.add_token(user_id, "long_lived_access_token")
        restarted = driver.Driver(self.api, self.ha, clock=lambda: self.now)
        restarted.sync()
        self.assertEqual(self.ha.credentials, {})
        self.assertNotIn(driver.token_claims(stale)["iss"], self.ha.llats(user_id))
        self.assertEqual(len(self.ha.llats(user_id)), 1)

    def test_skips_a_claim_that_changed_since_the_list(self):
        self.api.add_claim("runner")
        listed = self.api.list(driver.CLAIMS_PATH)
        self.api.claims["runner"]["metadata"]["resourceVersion"] = "99"
        real = self.api.list
        with mock.patch.object(self.api, "list", side_effect=lambda p, q=None: listed if p == driver.CLAIMS_PATH else real(p, q)):
            self.assertEqual(self.driver.sync(), driver.RETRY)
        self.assertEqual(self.ha.users, {})


class StatusTest(unittest.TestCase):
    def claim(self, status=None):
        return {"metadata": {"generation": 2}, "status": status or {}}

    def test_keeps_the_transition_time_while_ready_stays_the_same(self):
        first = driver.desired_status(self.claim(), "Failed", "a", {}, "t1")
        second = driver.desired_status(self.claim(first), "UsernameTaken", "b", {}, "t2")
        self.assertEqual(second["conditions"][0]["lastTransitionTime"], "t1")
        third = driver.desired_status(self.claim(second), "Applied", "", {}, "t3")
        self.assertEqual(third["conditions"][0]["lastTransitionTime"], "t3")

    def test_adds_a_relay_condition_with_its_own_transition_time(self):
        first = driver.desired_status(self.claim(), "Applied", "", {}, "t1", ("RelayDisconnected", "x"))
        self.assertEqual([c["type"] for c in first["conditions"]], ["Ready", "Relay"])
        second = driver.desired_status(self.claim(first), "Applied", "", {}, "t2", ("Relaying", ""))
        self.assertEqual([c["lastTransitionTime"] for c in second["conditions"]], ["t1", "t2"])
        self.assertEqual(second["conditions"][1]["status"], "True")

    def test_returns_none_when_nothing_changed(self):
        status = driver.desired_status(self.claim(), "Applied", "", {"userId": "u"}, "t1")
        self.assertIsNone(driver.desired_status(self.claim(status), "Applied", "", {"userId": "u"}, "t2"))


class WebSocketTest(unittest.TestCase):
    def setUp(self):
        self.ws = driver.WebSocket.__new__(driver.WebSocket)
        self.ws.sock, self.peer = socket.socketpair()
        self.ws.sock.settimeout(5)
        self.peer.settimeout(5)
        self.ws.buffer = b""
        self.ws.lock = threading.Lock()
        self.addCleanup(self.ws.sock.close)
        self.addCleanup(self.peer.close)

    def frame(self, opcode, payload, fin=True):
        n = len(payload)
        head = bytes([(0x80 if fin else 0) | opcode])
        if n < 126:
            head += bytes([n])
        elif n < 65536:
            head += bytes([126]) + struct.pack("!H", n)
        else:
            head += bytes([127]) + struct.pack("!Q", n)
        return head + payload

    def read_frame(self):
        first, second = self.peer.recv(2)
        n = second & 0x7F
        if n == 126:
            n = struct.unpack("!H", self.peer.recv(2))[0]
        mask = self.peer.recv(4)
        data = b""
        while len(data) < n:
            data += self.peer.recv(n - len(data))
        self.assertTrue(second & 0x80)
        return first & 0x0F, bytes(b ^ mask[i % 4] for i, b in enumerate(data))

    def test_sends_masked_text_frames(self):
        self.ws.send("x" * 300)
        self.assertEqual(self.read_frame(), (0x1, b"x" * 300))

    def test_joins_fragments_and_answers_pings(self):
        self.peer.sendall(self.frame(0x1, b'{"a":', fin=False) + self.frame(0x9, b"hi") + self.frame(0x0, b"1}"))
        self.assertEqual(self.ws.recv(), '{"a":1}')
        self.assertEqual(self.read_frame(), (0xA, b"hi"))

    def test_reads_a_long_frame(self):
        sender = threading.Thread(target=self.peer.sendall, args=(self.frame(0x1, b"y" * 70000),))
        sender.start()
        self.assertEqual(self.ws.recv(), "y" * 70000)
        sender.join()

    def test_raises_on_close(self):
        self.peer.sendall(self.frame(0x8, b""))
        with self.assertRaises(ConnectionError):
            self.ws.recv()


class FakeRelay:
    def __init__(self, reason="Relaying"):
        self.wanted = None
        self.reason = reason

    def want(self, events):
        self.wanted = events

    def state(self, events):
        return self.reason, ""


class RelayDriverTest(unittest.TestCase):
    def setUp(self):
        self.api = FakeApi()
        self.api.labeled = {NS, "other"}
        self.relay = FakeRelay()
        self.driver = driver.Driver(self.api, FakeHomeAssistant(lambda: START), clock=lambda: START, relay=self.relay)
        mock.patch.object(driver, "log").start()
        self.addCleanup(mock.patch.stopall)

    def add(self, name, events, namespace=NS, **metadata):
        self.api.add_claim(name, namespace=namespace, **metadata)["spec"]["events"] = events

    def conditions(self, name):
        return {c["type"]: c["reason"] for c in self.api.claims[name]["status"]["conditions"]}

    def test_relays_the_union_of_the_events_in_the_automations_namespace(self):
        self.add("garage", ["tag_scanned", "zha_event"])
        self.add("porch", ["tag_scanned", "state_changed", "Bad"])
        self.add("elsewhere", ["other_event"], namespace="other")
        self.add("plain", [])
        self.driver.sync()
        self.assertEqual(self.relay.wanted, {"tag_scanned", "zha_event"})
        self.assertEqual(self.conditions("garage"), {"Ready": "Applied", "Relay": "Relaying"})
        self.assertEqual(self.conditions("elsewhere"), {"Ready": "Applied", "Relay": "NotRelayed"})
        self.assertEqual(self.conditions("plain"), {"Ready": "Applied"})

    def test_reports_a_relay_that_cannot_publish(self):
        self.relay.reason = "RelayUnavailable"
        self.add("garage", ["tag_scanned"])
        self.driver.sync()
        relay = self.api.claims["garage"]["status"]["conditions"][1]
        self.assertEqual((relay["status"], relay["reason"]), ("False", "RelayUnavailable"))

    def test_skips_deleting_claims_and_unlabeled_namespaces(self):
        self.add("garage", ["tag_scanned"], deletionTimestamp="t", finalizers=[])
        self.driver.sync()
        self.assertEqual(self.relay.wanted, frozenset())
        self.api.labeled = {"other"}
        self.add("porch", ["zha_event"])
        self.driver.sync()
        self.assertEqual(self.relay.wanted, frozenset())

    def test_wants_no_events_when_home_assistant_is_down(self):
        self.driver.ha.down = True
        self.add("garage", ["tag_scanned"])
        self.driver.sync()
        self.assertEqual(self.relay.wanted, {"tag_scanned"})


class RelaySession:
    def __init__(self):
        self.sent = []
        self.closed = False

    def send(self, kind, **fields):
        self.sent.append(dict(fields, type=kind))
        return len(self.sent)

    def close(self):
        self.closed = True

    def publishes(self):
        return [m for m in self.sent if m["type"] == "call_service"]


class RelayTest(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.session = RelaySession()
        self.ha = mock.Mock()
        self.ha.admin.return_value = self.session
        self.changed = threading.Event()
        self.relay = driver.Relay(self.ha, self.changed, clock=lambda: self.now)
        self.log = mock.patch.object(driver, "log").start()
        self.addCleanup(mock.patch.stopall)

    def event(self, event_type="tag_scanned", **data):
        return {"type": "event", "id": 1, "event": {"event_type": event_type, "data": data, "origin": "LOCAL", "time_fired": "t", "context": {"user_id": "u"}}}

    def test_publishes_an_event_without_its_context(self):
        self.relay.want({"tag_scanned"})
        self.relay.connect()
        self.assertEqual(self.session.sent, [{"type": "subscribe_events", "event_type": "tag_scanned"}])
        self.relay.handle(self.event(tag_id="abc"))
        [publish] = self.session.publishes()
        self.assertEqual((publish["domain"], publish["service"]), ("mqtt", "publish"))
        data = publish["service_data"]
        self.assertEqual((data["topic"], data["qos"], data["retain"]), ("homeassistant-events/tag_scanned", 1, False))
        self.assertEqual(json.loads(data["payload"]), {"event_type": "tag_scanned", "data": {"tag_id": "abc"}, "origin": "LOCAL", "time_fired": "t"})

    def test_ignores_an_event_type_it_does_not_want(self):
        self.relay.want({"tag_scanned"})
        self.relay.connect()
        self.relay.handle(self.event("zha_event"))
        self.assertEqual(self.session.publishes(), [])

    def test_drops_an_event_above_the_size_limit(self):
        self.relay.want({"tag_scanned"})
        self.relay.connect()
        self.relay.handle(self.event(blob="x" * driver.RELAY_MAX_BYTES))
        self.assertEqual(self.session.publishes(), [])
        self.assertNotIn("xxx", self.log.call_args.args[0])

    def test_limits_the_rate(self):
        self.relay.want({"tag_scanned"})
        self.relay.connect()
        for _ in range(60):
            self.relay.handle(self.event())
        self.assertEqual(len(self.session.publishes()), 50)
        self.now += 0.5
        for _ in range(20):
            self.relay.handle(self.event())
        self.assertEqual(len(self.session.publishes()), 60)

    def test_subscribes_and_unsubscribes_when_the_types_change(self):
        self.relay.want({"tag_scanned"})
        self.relay.connect()
        self.relay.want({"zha_event"})
        self.assertEqual(
            self.session.sent[1:],
            [{"type": "subscribe_events", "event_type": "zha_event"}, {"type": "unsubscribe_events", "subscription": 1}],
        )

    def test_reports_a_failed_publish_until_one_succeeds(self):
        self.relay.want({"tag_scanned"})
        self.assertEqual(self.relay.state(["tag_scanned"])[0], "RelayDisconnected")
        self.relay.connect()
        self.changed.clear()
        self.relay.handle(self.event())
        self.relay.handle({"type": "result", "id": 2, "success": False, "error": {"code": "service_validation_error"}})
        self.assertEqual(self.relay.state(["tag_scanned"])[0], "RelayUnavailable")
        self.assertTrue(self.changed.is_set())
        self.relay.handle(self.event())
        self.relay.handle({"type": "result", "id": 3, "success": True})
        self.assertEqual(self.relay.state(["tag_scanned"]), ("Relaying", ""))

    def test_does_not_connect_while_no_type_is_wanted(self):
        connected = threading.Event()

        def admin():
            connected.set()
            threading.Event().wait()

        self.ha.admin.side_effect = admin
        threading.Thread(target=self.relay.run, daemon=True).start()
        self.assertFalse(connected.wait(0.2))
        self.relay.want({"tag_scanned"})
        self.assertTrue(connected.wait(5))


class RelayServeTest(unittest.TestCase):
    def setUp(self):
        ws = driver.WebSocket.__new__(driver.WebSocket)
        ws.sock, self.peer = socket.socketpair()
        ws.sock.settimeout(5)
        self.peer.settimeout(5)
        ws.buffer, ws.lock = b"", threading.Lock()
        self.addCleanup(ws.sock.close)
        self.addCleanup(self.peer.close)
        session = driver.Session.__new__(driver.Session)
        session.ws, session.next_id = ws, 0
        self.relay = driver.Relay(mock.Mock(), threading.Event())
        self.relay.wanted = frozenset({"tag_scanned"})
        self.relay.session = session
        mock.patch.object(driver, "log").start()
        mock.patch.object(driver, "RELAY_PING", 0.05).start()
        self.addCleanup(mock.patch.stopall)
        self.frames = WebSocketTest("test_sends_masked_text_frames")
        self.frames.peer = self.peer

    def message(self):
        return json.loads(self.frames.read_frame()[1])

    def test_publishes_each_event_of_a_batch(self):
        event = {"type": "event", "event": {"event_type": "tag_scanned", "data": {}}}
        self.peer.sendall(self.frames.frame(0x1, json.dumps([event, event]).encode()) + self.frames.frame(0x8, b""))
        with self.assertRaises(ConnectionError):
            self.relay.serve()
        self.assertEqual([self.message()["type"] for _ in range(2)], ["call_service", "call_service"])

    def test_reconnects_when_a_ping_gets_no_pong(self):
        with self.assertRaisesRegex(ConnectionError, "pong"):
            self.relay.serve()
        self.assertEqual(self.message(), {"id": 1, "type": "ping"})


class AdminTokenTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "refresh-token")
        self.ha = driver.HomeAssistant("http://127.0.0.1:8123", self.path)

    def test_needs_the_token_file(self):
        with self.assertRaises(driver.NoAdminCredential):
            self.ha.admin_token()

    def test_maps_a_rejected_refresh_token_to_no_admin_credential(self):
        with open(self.path, "w") as f:
            f.write("refresh")
        with mock.patch.object(self.ha, "post", return_value=(400, None)):
            with self.assertRaises(driver.NoAdminCredential):
                self.ha.admin_token()

    def test_reuses_the_access_token_until_near_expiry(self):
        with open(self.path, "w") as f:
            f.write("refresh")
        first = jwt("a", int(driver.time.time()) + 1800)
        with mock.patch.object(self.ha, "post", return_value=(200, {"access_token": first})) as post:
            self.assertEqual(self.ha.admin_token(), first)
            self.assertEqual(self.ha.admin_token(), first)
        self.assertEqual(post.call_count, 1)
        self.assertEqual(post.call_args.args[1], {"grant_type": "refresh_token", "refresh_token": "refresh"})


if __name__ == "__main__":
    unittest.main()
