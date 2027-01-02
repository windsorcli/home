# Review rules

`home` is a Windsor blueprint that adds household apps to `core`. An upgrade runs on a cluster that holds the data and devices of a household.

Report as important:

- A common service, such as hardware discovery, an NFS driver, backups, or a mesh VPN, that `home` adds. It belongs in `core`. So does a `core` facet or schema key that `home` declares again.
- An `MQTTUser` grant, `exports` entry, or topic filter that gives a client more than it needs.
- A path that lets a client other than the secure gate write the `secure` zone, or that unlocks a lock or opens a garage door without a grant in `home.secure_gate.unlock`.
- A committed certificate, private key, hub address, MQTT password, or other secret.
- A renamed or removed schema key or topic, or a changed default, that breaks a running context on upgrade.
- A change that can delete or replace a volume or the data of an app.
- An image or a Python dependency without a pinned digest or hash.
- A final image from `src/` that runs as root, needs a writable root filesystem, or has a shell or a package manager.
- A home app facet that breaks a rule in "The home layer" in `.claude/skills/facet-author/SKILL.md`.
- An app facet with a name that does not start with `app-`, so that it loses each merge.

Report as a nit:

- A changed behavior, value, or MQTT grant that the file in `docs/` no longer matches.
- A new `when:` condition or schema key with no facet test.
- A new shell test script. A test of cluster behavior is a Chainsaw test in `tests/e2e/`.

The shared workflow that `claude-code-review.yaml` calls sets the job conditions, the permissions of each job, concurrency, and the credential scan. Do not report one as missing from the caller. Do report a caller that removes `contents: write`, `pull-requests: write`, or `security-events: write` from the `review` job, or grants more.

Do not report the style of YAML or Python.
