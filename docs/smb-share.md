# SMB share for the Jellyfin media

The share serves the `jellyfin-media` volume to computers on the home network over SMB, so that you can open and copy the library from macOS, Windows, or Linux. [Samba](https://www.samba.org) runs in the `jellyfin` namespace. The share is named `media`, and it is off by default.

## Turn it on

1. Choose a free address inside the load balancer pool of the cluster, `network.loadbalancer_ips` in core. The address MUST NOT be a gateway address.
2. Put a username and a password in a secret. Do not put them in the repository.
3. Set the values in `values.yaml`:

```yaml
jellyfin:
  enabled: true
  share:
    enabled: true
    ip: 192.168.1.50
    username: ${secret("share", "username")}
    password: ${secret("share", "password")}
```

Use your own secret references and an address from your network. `ip`, `username`, and `password` have no default, and composition fails when one is unset.

## Connect

The DNS name of the share is `share.<dns.private_domain>`, such as `share.home.example.com`. A computer that does not use the private DNS server can use the address in `jellyfin.share.ip`.

On macOS, in Finder, choose **Go**, then **Connect to Server**, and enter:

```
smb://share.home.example.com/media
```

On Windows, map a drive. The command asks for the password:

```
net use M: \\share.home.example.com\media /user:<username> *
```

On Linux, install `cifs-utils` and mount the share:

```bash
sudo mount -t cifs //share.home.example.com/media /mnt -o username=<username>,uid=$(id -u),gid=$(id -g)
```

## Write access

The share is read-only until you set `jellyfin.share.writable: true`. The share user can then add, change, rename, and delete each file in the library, which includes the files that the ripper wrote. Samba runs as UID and GID 1000, the same as Jellyfin and the ripper, so the three read and write the same files.

## Design choices

**Where the share runs.** The `jellyfin-media` volume is `ReadWriteOnce`, so a required pod affinity keeps the share pod on the node that runs Jellyfin. When `jellyfin.node_selector` is set, the share pod gets the same selector. If Jellyfin is not running, the share pod stays `Pending`. Jellyfin also gets a preferred affinity to the share pod, so that an upgrade starts the new pod on the node that holds the volume. The scheduler MAY still choose another node when that one has no room, and Jellyfin then waits for the volume until you delete the share pod.

**Network.** The share has its own `LoadBalancer` Service on port 445 and no route on a gateway. An Ingress with the class `dns-only` publishes the DNS name through external-dns. No ingress controller claims that class, so the Ingress carries no traffic.

**Security.** Each connection needs the username and password, and Samba refuses guests and anonymous listing. The lowest protocol is SMB 3. The pod runs without root, without added capabilities, and with a read-only root filesystem, and the namespace keeps Pod Security `baseline`. The image entry point needs root, so the pod runs `smbd` from its own start script.

The share is not available on `aws`, `azure`, `gcp`, or `hetzner`, because a load balancer there can get a public address.

## Limits

- The share has one user.
- Samba reads the password when the pod starts. After you change the secret, restart the pod with `kubectl -n jellyfin rollout restart deploy/share`.
- The test suite connects with `smbclient`. It does not test a mount from macOS, Windows, or Linux.
