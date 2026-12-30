import subprocess
import sys

CHECK = """
import sys
sys.path[:] = {path!r}
import lutron2mqtt, pylutron_caseta.leap, meteorjson
assert pylutron_caseta.leap.orjson is meteorjson
"""


def test_pylutron_caseta_uses_meteorjson_without_pth_files() -> None:
    # -S skips .pth files, as the image does for its dependency directory.
    subprocess.run([sys.executable, "-S", "-c", CHECK.format(path=sys.path)], check=True)  # noqa: S603
