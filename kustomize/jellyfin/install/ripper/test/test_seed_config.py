"""Run the seed-config script of the ripper Deployment with any set of API keys.

yq reads the script from deployment.yaml. Its two arm.yaml paths move to a temporary directory.
"""

import itertools
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

KEYS = ("MAKEMKV_PERMA_KEY", "OMDB_API_KEY", "TMDB_API_KEY")
DEFAULT = "".join(f'{key}: ""\n' for key in KEYS)
QUERY = '.spec.template.spec.initContainers[] | select(.name == "seed-config") | .command[2]'
DEPLOYMENT = Path(__file__).resolve().parents[1] / "deployment.yaml"
SCRIPT = subprocess.check_output(["yq", QUERY, str(DEPLOYMENT)], text=True)


def mounts(container):
    """Return the mountPath, volume, and subPath of each PVC mount of a container."""
    query = (
        f".spec.template.spec | (.initContainers[], .containers[]) | select(.name == \"{container}\")"
        " | .volumeMounts[] | select(.name == \"data\" or .name == \"library\")"
        ' | .mountPath + " " + .name + " " + (.subPath // "")'
    )
    lines = subprocess.check_output(["yq", query, str(DEPLOYMENT)], text=True)
    return {line.split()[0]: line.split()[1:] for line in lines.splitlines()}


class SeedConfig(unittest.TestCase):
    def run_script(self, values):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp, "default.yaml")
            config = Path(tmp, "arm.yaml")
            source.write_text(DEFAULT)
            script = SCRIPT.replace("/opt/arm/setup/arm.yaml", str(source))
            script = script.replace("/etc/arm/config/arm.yaml", str(config))
            # Only root can give the file to UID 1000.
            result = subprocess.run(
                ["/bin/sh", "-c", "chown() { :; }\n" + script],
                env={"PATH": os.environ["PATH"], **values},
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            return config.read_text()

    def check(self, values):
        expected = "".join(
            f"{key}: '{values[key]}'\n" if values.get(key) else f'{key}: ""\n'
            for key in KEYS
        )
        self.assertEqual(self.run_script(values), expected)

    def test_each_set_of_unset_keys(self):
        for count in range(len(KEYS) + 1):
            for names in itertools.combinations(KEYS, count):
                with self.subTest(set=names):
                    self.check({name: f"{name.lower()}-value" for name in names})

    def test_empty_keys(self):
        self.check(dict.fromkeys(KEYS, ""))
        self.check({**dict.fromkeys(KEYS, ""), "OMDB_API_KEY": "omdb-value"})

    def test_owns_each_volume_that_arm_writes(self):
        self.assertEqual(mounts("seed-config"), mounts("ripper"))
        chown = next(line for line in SCRIPT.splitlines() if line.startswith("chown "))
        owner, *paths = chown.split()[1:]
        self.assertEqual(owner, "1000:1000")
        self.assertLessEqual({*mounts("ripper"), "/home/arm/media"}, set(paths))


class DriveAccess(unittest.TestCase):
    def test_gives_each_present_drive_node_to_cdrom(self):
        query = '.spec.template.spec.containers[] | select(.name == "ripper") | .command[2]'
        script = subprocess.check_output(["yq", query, str(DEPLOYMENT)], text=True)
        for present in (("sr0",), ("sr0", "sg0")):
            with self.subTest(present=present), tempfile.TemporaryDirectory() as tmp:
                for name in present:
                    Path(tmp, name).touch()
                stub = 'chgrp() { echo "chgrp $*"; }\nchmod() { echo "chmod $*"; }\n'
                body = script.replace("/dev/", f"{tmp}/").replace("exec /sbin/my_init", "echo my_init")
                output = subprocess.check_output(["/bin/sh", "-c", stub + body], text=True)
                expected = []
                for name in present:
                    expected += [f"chgrp cdrom {tmp}/{name}", f"chmod 0660 {tmp}/{name}"]
                self.assertEqual(output.splitlines(), [*expected, "my_init"])


if __name__ == "__main__":
    unittest.main()
