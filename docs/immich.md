# Immich sign-in with OIDC

To let people sign in to Immich with a Core identity provider, set `immich.oidc.enabled` to `true`. The local password login stays, so a person who loses the provider can still sign in.

With the Keycloak that Core hosts (`identity.driver: keycloak`, the default), set `identity.enabled` to `true`. Core registers the `immich` client in the realm and writes its secret to the `immich-oidc` Secret. Do not set `immich.oidc.client_secret` in this mode.

With an external provider (`identity.driver: oidc`), register the client `immich` at the provider. Use the redirect URIs `https://<immich host>/auth/login`, `https://<immich host>/user-settings`, and `app.immich:///oauth-callback`. Then set `identity.oidc.issuer` and `immich.oidc.client_secret`. If the issuer has a private root certificate, add the root to `pki.trusted_cas`.

```yaml
identity:
  enabled: true
  driver: oidc
  oidc:
    issuer: https://keycloak.example.net/realms/platform
immich:
  oidc:
    enabled: true
    client_secret: ${secret(...)}
```

Immich reads its OAuth settings from a configuration file, so the web UI cannot change the OAuth settings. The pod needs the cluster CA and a route to the issuer URL.

Immich sets the role of a new user from the `immich_role` claim, with the value `user` or `admin`. The client that Core registers maps only the `groups` claim. To make a group an Immich admin, map `immich_role` in the realm or at your provider, for example with a mapper that sets `admin` for the members of `identity.admin_group`.
