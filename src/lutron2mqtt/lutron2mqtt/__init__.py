"""Bridge between a Lutron Caséta hub and an MQTT broker."""

import _meteorjson_orjson

# The image runs no .pth files, so map `import orjson` to meteorjson here.
_meteorjson_orjson.install()
