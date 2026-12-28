"""Tests image.sh (the modes that need no Docker) and changed-images.sh in a scratch repo."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
DIGEST_A = "sha256:" + "a" * 64
DIGEST_B = "sha256:" + "b" * 64
REFERENCE = f"demo:0.1.0@{DIGEST_A}"


class Repo(unittest.TestCase):
    """A scratch repo with an empty src/ and a copy of both scripts."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "user.name", "test")
        self.git("config", "commit.gpgsign", "false")
        for name in ("image.sh", "changed-images.sh"):
            (self.repo / "scripts").mkdir(exist_ok=True)
            shutil.copy(SCRIPTS / name, self.repo / "scripts" / name)
        self.write(".github/buildkit.yaml", "")
        self.write(".github/workflows/image.yaml", "")
        self.write("kustomize/other.yaml", "# placeholder\n")
        self.write("src/README.md", "")
        self.base = self.commit("base")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, text=True).stdout.strip()

    def write(self, path, text):
        file = self.repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def run_script(self, name, *args):
        return subprocess.run([f"scripts/{name}", *args], cwd=self.repo, capture_output=True, text=True)

    def output(self, name, *args):
        result = self.run_script(name, *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def changed(self, *args):
        return self.output("changed-images.sh", *args)


class EmptySourceTest(Repo):
    def test_no_image_in_an_empty_src(self):
        self.assertEqual(self.changed("--all"), "[]")

    def test_no_image_changed_in_an_empty_src(self):
        self.assertEqual(self.changed(self.base), "[]")


class ImagesTest(Repo):
    """Two images, one with an IMAGE file, and a directory with no Dockerfile."""

    def setUp(self):
        super().setUp()
        self.write("src/demo/Dockerfile", "FROM scratch\n")
        self.write("src/demo/VERSION", "0.1.0\n")
        self.write("src/runner/Dockerfile", "FROM scratch\n")
        self.write("src/runner/VERSION", "0.2.0\n")
        self.write("src/runner/IMAGE", "runner-python\n")
        self.write("src/notimage/file", "x\n")
        self.write(
            "kustomize/demo.yaml",
            f"image: ghcr.io/windsorcli/{REFERENCE}\n"
            f"sidecar: ghcr.io/windsorcli/{REFERENCE}\n"
            "other: ghcr.io/windsorcli/demo-simulator:9.9.9\n",
        )
        self.write("kustomize/runner.yaml", f'image: "ghcr.io/windsorcli/runner-python:0.2.0@{DIGEST_A}"\n')
        self.images = self.commit("add images")

    def edit_demo(self, old, new, count=-1):
        path = self.repo / "kustomize/demo.yaml"
        path.write_text(path.read_text().replace(old, new, count))

    def fails(self, *args):
        self.assertNotEqual(self.run_script("image.sh", *args).returncode, 0)

    def test_a_dir_with_version_and_dockerfile_is_an_image(self):
        self.assertEqual(self.changed("--all"), '["demo","runner"]')

    def test_a_change_in_an_image_dir_lists_the_image(self):
        self.assertEqual(self.changed(self.base, self.images), '["demo","runner"]')

    def test_image_name(self):
        self.assertEqual(self.output("image.sh", "demo", "--image"), "ghcr.io/windsorcli/demo")

    def test_image_name_from_image_file(self):
        self.assertEqual(self.output("image.sh", "runner", "--image"), "ghcr.io/windsorcli/runner-python")

    def test_tag(self):
        self.assertEqual(self.output("image.sh", "demo", "--tag"), "0.1.0")

    def test_digest(self):
        self.assertEqual(self.output("image.sh", "demo", "--digest"), DIGEST_A)

    def test_digest_from_a_quoted_reference(self):
        self.assertEqual(self.output("image.sh", "runner", "--digest"), DIGEST_A)

    def test_check_passes(self):
        self.output("image.sh", "demo", "--check")

    def test_a_dir_without_a_dockerfile_is_no_image(self):
        self.fails("notimage", "--check")

    def test_only_the_changed_image_is_listed(self):
        self.write("src/demo/file", "x\n")
        self.commit("change demo")
        self.assertEqual(self.changed(self.images), '["demo"]')

    def test_a_change_to_a_file_that_names_the_image_lists_it(self):
        self.edit_demo(REFERENCE, f"{REFERENCE} ", 1)
        self.commit("touch the reference")
        self.assertEqual(self.changed("HEAD~1"), '["demo"]')

    def test_a_change_to_an_unrelated_file_lists_no_image(self):
        self.write("kustomize/other.yaml", "# changed\n")
        self.commit("other file")
        self.assertEqual(self.changed("HEAD~1"), "[]")

    def test_a_change_to_the_image_script_lists_each_image(self):
        with (self.repo / "scripts/image.sh").open("a") as script:
            script.write("# changed\n")
        self.commit("image script")
        self.assertEqual(self.changed("HEAD~1"), '["demo","runner"]')

    def test_a_reference_with_another_version_fails_the_check(self):
        self.write("src/demo/VERSION", "0.1.1\n")
        self.fails("demo", "--check")

    def test_two_digests_fail_the_check(self):
        self.edit_demo(f"sidecar: ghcr.io/windsorcli/{REFERENCE}", f"sidecar: ghcr.io/windsorcli/demo:0.1.0@{DIGEST_B}")
        self.fails("demo", "--check")

    def test_two_digests_fail_the_digest_mode(self):
        self.edit_demo(f"sidecar: ghcr.io/windsorcli/{REFERENCE}", f"sidecar: ghcr.io/windsorcli/demo:0.1.0@{DIGEST_B}")
        self.fails("demo", "--digest")

    def test_a_reference_with_no_digest_fails_the_check(self):
        self.edit_demo(REFERENCE, "demo:latest")
        self.fails("demo", "--check")

    def test_a_version_with_a_v_fails(self):
        self.write("src/demo/VERSION", "v0.1.0\n")
        self.fails("demo", "--tag")


if __name__ == "__main__":
    unittest.main()
