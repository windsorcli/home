import hashlib
from pathlib import Path
from typing import Any

import yaml
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding

from harness.fixture import LUTRON_IP, TUYA_DEVICES

ROOT = Path(__file__).resolve().parents[3]
VALUES = yaml.safe_load((ROOT / "contexts/local/values.yaml").read_text())["home"]
CATEGORIES = {"dj_light": "dj", "cz_socket": "cz", "kg_switch": "kg"}


def _device_values() -> list[dict[str, Any]]:
    devices: list[dict[str, Any]] = VALUES["tuya2mqtt"]["devices"]
    return devices


def test_values_list_the_fixture_devices() -> None:
    expected = [
        {
            "id": d.device_id,
            "key": d.key,
            "ip": d.ip,
            "version": d.version,
            "product_id": d.product_id,
            "category": CATEGORIES[d.profile],
        }
        for d in TUYA_DEVICES
    ]
    actual = [{k: v for k, v in d.items() if k != "name"} for d in _device_values()]
    assert actual == expected


def test_values_give_the_hub_address_and_certificate_fingerprint() -> None:
    lutron = VALUES["lutron2mqtt"]
    assert lutron["hub_ip"] == LUTRON_IP
    pem = (ROOT / "src/harness/pki/hub.pem").read_bytes()
    der = x509.load_pem_x509_certificate(pem).public_bytes(Encoding.DER)
    assert lutron["hub_fingerprint"] == hashlib.sha256(der).hexdigest()


def test_the_pairing_certificate_chain_ends_at_the_ca() -> None:
    pairing = VALUES["lutron2mqtt"]["pairing"]
    ca = x509.load_pem_x509_certificate(pairing["ca"].encode())
    client = x509.load_pem_x509_certificate(pairing["cert"].encode())
    assert client.issuer == ca.subject
    client.verify_directly_issued_by(ca)
