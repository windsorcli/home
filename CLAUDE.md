# Windsor Home: Claude Code context

Skills are in `.claude/skills/`. Claude Code, Cursor, and other tools find them automatically.

## Non-negotiable rules

1. **Code comments.** Describe current behavior and non-obvious constraints only. Do not cite issues, PRs, or ADRs. Do not narrate reasoning or change history. Keep each comment to one line of about 15 words. Match the comment density of the surrounding file.

2. **The Core boundary.** `home` authors only the apps a household runs. A common service (hardware discovery, an NFS driver, backups, a mesh VPN, UPS shutdown) belongs in `core`. Turn `core` capabilities on through context values. Do not redeclare a `core` facet or schema key.

3. **Schema keys.** Each home automation app has its key below `home`, such as `home.zigbee2mqtt`. Each other app has its own top-level key, such as `jellyfin`. Do not add a namespace such as `addons`.

   A home automation app deploys in the `home` Flux layer. Follow "The home layer" in `facet-author`.

   Name each app facet `app-<name>`. A facet with no known prefix gets ordinal 0 and loses every merge.

4. **Facet authoring.** Follow `facet-author` for facet YAML structure, config layering, and `when:` and `requires:` conventions.

5. **Testing.** A test of cluster behavior is a Chainsaw test in `tests/e2e/`. Do not add a shell test script. A facet test stays a `.test.yaml` file. Follow `windsor-test` for both. Run `task test` before you call work done.

6. **PRs.** Use `create-pr` to push and open or update a PR. Use `address-pr-feedback` to work through review comments and CI failures one finding at a time.

7. **Prose.** Write all prose in Simplified Technical English.

8. **Planning docs.** `home` keeps no ADRs, plans, roadmaps, or release charters. Put them in `windsorcli/sdlc`: the roadmap in [`roadmap/home.md`](https://github.com/windsorcli/sdlc/blob/main/roadmap/home.md), release charters in [`releases/home-vX.Y.Z.md`](https://github.com/windsorcli/sdlc/tree/main/releases), and ADRs in [`adrs/home/`](https://github.com/windsorcli/sdlc/tree/main/adrs/home).

## Python services in `src/`

Each service in `src/<name>/` builds one image. Follow these rules for its code:

- Never commit a certificate, a private key, a hub address, or an MQTT password. Read each from a mounted file.
- Pin each Python dependency by hash in `uv.lock`. Pin each container base image by digest.
- The image runs as a non-root user with a read-only root filesystem. Do not add a shell or a package manager to the final image.

## Key commands

```
task test             # all tests
task test:blueprint   # blueprint facet tests only
task lint             # yamllint
```
