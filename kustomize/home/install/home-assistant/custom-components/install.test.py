import hashlib
import importlib.util
import io
import json
import os
import tarfile
import tempfile
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location("install", os.path.join(os.path.dirname(os.path.abspath(__file__)), "install.py"))
install = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install)


def archive(*domains):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for domain in domains:
            data = b"{}"
            info = tarfile.TarInfo("repo-1.0/custom_components/%s/manifest.json" % domain)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class InstallTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        install.CONFIG = tmp.name
        self.root = os.path.join(tmp.name, "custom_components")
        self.urls = []
        self.archives = {}
        patcher = mock.patch.object(install.urllib.request, "urlopen", side_effect=self.urlopen)
        patcher.start()
        self.addCleanup(patcher.stop)

    def urlopen(self, url, timeout=None):
        self.urls.append(url)
        return io.BytesIO(self.archives[url])

    def manifest(self):
        with open(os.path.join(install.CONFIG, ".custom_components.json")) as f:
            return json.load(f)["pins"]

    def test_installs_every_domain_of_a_pin(self):
        self.archives["https://github.com/acme/thing/archive/refs/tags/v1.0.tar.gz"] = archive("one", "two")
        install.sync(["acme/thing@v1.0"])
        self.assertEqual(sorted(os.listdir(self.root)), ["one", "two"])
        self.assertEqual(self.manifest(), {"acme/thing@v1.0": ["one", "two"]})

    def test_checks_the_archive_digest(self):
        data = archive("one")
        self.archives["https://github.com/acme/thing/archive/refs/tags/v1.0.tar.gz"] = data
        install.sync(["acme/thing@v1.0#" + hashlib.sha256(data).hexdigest()])
        self.assertEqual(os.listdir(self.root), ["one"])
        with self.assertRaises(SystemExit):
            install.sync(["acme/thing@v1.0#" + "0" * 64])

    def test_skips_the_download_for_an_owned_pin(self):
        self.archives["https://github.com/acme/thing/archive/refs/tags/v1.0.tar.gz"] = archive("one")
        install.sync(["acme/thing@v1.0"])
        self.urls.clear()
        install.sync(["acme/thing@v1.0"])
        self.assertEqual(self.urls, [])

    def test_downloads_again_when_a_directory_is_missing(self):
        self.archives["https://github.com/acme/thing/archive/refs/tags/v1.0.tar.gz"] = archive("one")
        install.sync(["acme/thing@v1.0"])
        os.rename(os.path.join(self.root, "one"), os.path.join(install.CONFIG, "gone"))
        install.sync(["acme/thing@v1.0"])
        self.assertTrue(os.path.isdir(os.path.join(self.root, "one")))
        self.assertEqual(len(self.urls), 2)

    def test_removes_the_domains_of_a_dropped_pin(self):
        self.archives["https://github.com/acme/thing/archive/refs/tags/v1.0.tar.gz"] = archive("one")
        install.sync(["acme/thing@v1.0"])
        install.sync([])
        self.assertEqual(os.listdir(self.root), [])
        self.assertEqual(self.manifest(), {})

    def test_replaces_a_domain_on_a_new_tag(self):
        self.archives["https://github.com/acme/thing/archive/refs/tags/v1.0.tar.gz"] = archive("one")
        self.archives["https://github.com/acme/thing/archive/refs/tags/v2.0.tar.gz"] = archive("one")
        install.sync(["acme/thing@v1.0"])
        install.sync(["acme/thing@v2.0"])
        self.assertEqual(os.listdir(self.root), ["one"])
        self.assertEqual(self.manifest(), {"acme/thing@v2.0": ["one"]})

    def test_fails_without_a_component_directory(self):
        self.archives["https://github.com/acme/thing/archive/refs/tags/v1.0.tar.gz"] = archive()
        with self.assertRaises(SystemExit):
            install.sync(["acme/thing@v1.0"])

    def test_leaves_no_work_directory_behind(self):
        self.archives["https://github.com/acme/thing/archive/refs/tags/v1.0.tar.gz"] = archive("one")
        install.sync(["acme/thing@v1.0"])
        self.assertEqual(sorted(os.listdir(install.CONFIG)), [".custom_components.json", "custom_components"])


if __name__ == "__main__":
    unittest.main()
