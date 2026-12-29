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
    def run_script(self, tmp, host_names, types):
        """Run the start script with fake nodes; host_names maps a pod node to its host name.

        The fake nodes are plain files, so the script takes sr0 as the one block device.
        """
        query = '.spec.template.spec.containers[] | select(.name == "ripper") | .command[2]'
        script = subprocess.check_output(["yq", query, str(DEPLOYMENT)], text=True)
        stubs = [
            'chgrp() { echo "chgrp $*"; }',
            'chmod() { echo "chmod $*"; }',
            'mknod() { echo "mknod $*"; : > "$3"; }',
        ]
        cases = []
        for kind in ("block", "char"):
            Path(tmp, "sys-dev", kind).mkdir(parents=True, exist_ok=True)
        for minor, (node, host_name) in enumerate(host_names.items()):
            Path(tmp, node).touch()
            device = Path(tmp, "sysfs", host_name, "device")
            device.mkdir(parents=True, exist_ok=True)
            device.joinpath("type").write_text(types.get(node, "5") + "\n")
            kind = "block" if node == "sr0" else "char"
            entry = Path(tmp, "sys-dev", kind, f"11:{minor}")
            entry.unlink(missing_ok=True)
            entry.symlink_to(Path(tmp, "sysfs", host_name))
            cases.append(f'*{node}) [ "$2" = %t ] && echo b || echo {minor};;')
        stubs.append('stat() { case "$3" in ' + " ".join(cases) + " esac; }")
        self.assertIn('[ ! -b "$dev" ]', script)
        script = script.replace('[ ! -b "$dev" ]', '[ "${dev##*/}" != sr0 ]')
        body = script.replace("/sys/dev/", f"{tmp}/sys-dev/").replace("/dev/", f"{tmp}/")
        body = body.replace("exec /sbin/my_init", "echo my_init")
        return subprocess.check_output(["/bin/sh", "-c", "\n".join([*stubs, body])], text=True)

    def test_opens_each_present_node_to_cdrom_and_adds_its_host_name(self):
        for host_names in ({"sr0": "sr1"}, {"sr0": "sr1", "sg0": "sg3"}, {"sr0": "sr0"}):
            with self.subTest(host_names=host_names), tempfile.TemporaryDirectory() as tmp:
                output = self.run_script(tmp, host_names, {})
                expected = []
                for node, host_name in host_names.items():
                    expected += [f"chgrp cdrom {tmp}/{node}", f"chmod 0660 {tmp}/{node}"]
                    alias = Path(tmp, host_name)
                    if node == host_name:
                        continue
                    if node == "sr0":
                        expected += [f"mknod -m 0660 {alias} b 11 0", f"chgrp cdrom {alias}"]
                        self.assertFalse(alias.is_symlink())
                    else:
                        self.assertTrue(alias.is_symlink())
                        self.assertTrue(alias.samefile(Path(tmp, node)))
                self.assertEqual(output.splitlines(), [*expected, "my_init"])

    def test_keeps_an_existing_host_name_on_a_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            host_names = {"sr0": "sr1", "sg0": "sg3"}
            first = self.run_script(tmp, host_names, {}).splitlines()
            again = self.run_script(tmp, host_names, {}).splitlines()
            self.assertEqual(again, [line for line in first if not line.startswith("mknod ")])

    def test_leaves_a_node_that_is_not_optical_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = self.run_script(tmp, {"sr0": "sr1", "sg0": "sg3"}, {"sg0": "0"})
            expected = [
                f"chgrp cdrom {tmp}/sr0",
                f"chmod 0660 {tmp}/sr0",
                f"mknod -m 0660 {tmp}/sr1 b 11 0",
                f"chgrp cdrom {tmp}/sr1",
                "my_init",
            ]
            self.assertEqual(output.splitlines(), expected)
            self.assertFalse(Path(tmp, "sg3").exists())


if __name__ == "__main__":
    unittest.main()
