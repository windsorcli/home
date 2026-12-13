import os

PROJECT = "/project"
CONFIG = "/config"

CONFIGURATION = """\
default_config:

homeassistant:
  packages: !include_dir_named packages

frontend:
  themes: !include_dir_merge_named themes

automation: !include automations.yaml
script: !include scripts.yaml
scene: !include scenes.yaml
"""
RECORDER = "\nrecorder:\n  db_url: !env_var HOME_ASSISTANT_DB_URL\n"
UI_FILES = {"automations.yaml": "[]\n", "scripts.yaml": "", "scenes.yaml": ""}


def write(path, text):
    with open(path + ".tmp", "w") as f:
        f.write(text)
    os.replace(path + ".tmp", path)


def read(name):
    path = os.path.join(PROJECT, name)
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return f.read()


def add_recorder(target):
    with open(target) as f:
        text = f.read()
    if not any(line.startswith("recorder:") for line in text.splitlines()):
        write(target, text.rstrip("\n") + "\n" + RECORDER)


def sync():
    os.makedirs(CONFIG, exist_ok=True)
    text = read("configuration.yaml")
    target = os.path.join(CONFIG, "configuration.yaml")
    if text is not None:
        write(target, text)
    elif not os.path.exists(target):
        write(target, CONFIGURATION)
    if text is None and os.environ.get("HOME_ASSISTANT_RECORDER") == "true":
        add_recorder(target)
    for name, default in UI_FILES.items():
        target = os.path.join(CONFIG, name)
        if os.path.exists(target):
            continue
        text = read(name)
        write(target, default if text is None else text)


if __name__ == "__main__":
    sync()
