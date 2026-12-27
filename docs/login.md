# How hosts get in

`KVISS_AUTH` says who can use the host pages. It has no default: kviss doesn't start without it, so a server is
never open because somebody forgot a setting.

| `KVISS_AUTH` | Who can use the host pages | Fits | Also needs |
|---|---|---|---|
| `none` | Everyone who can reach the server | A closed network, no network at all, or behind a login proxy | |
| `password` | Everyone with the password (any user name) | A small setup | `KVISS_PASSWORD` |
| `oidc` | Users an OpenID Connect provider signs in | A server on the internet with a provider | [the settings below](#sign-in-with-openid-connect) |

```bash
# .env
KVISS_AUTH=password
KVISS_PASSWORD=a-long-random-password
```

- Kviss doesn't start if a setting the mode needs is missing, or with `none` when a password or OIDC login is set up too.
- With `password` or `oidc`, settings for the other one are ignored, with a warning in the log.
- The log says which mode kviss started in: `Login: password, hosts need KVISS_PASSWORD`.
- `python app.py`, for development, uses `none` by itself while it only listens on the machine it runs on.
- `compose.yaml` publishes kviss on `127.0.0.1` only. For phones on a closed network without a proxy, change the port to
  `"8000:8000"`, and open kviss at the server's network address so that the QR code gets it.

**Upgrading** from a version without `KVISS_AUTH`: add `KVISS_AUTH=password` if you have a `KVISS_PASSWORD`. If you
run without one, for example behind Authelia's `forward_auth`, add `KVISS_AUTH=none`.

**Players never sign in.** They scan the QR code, type a name and play, without a user at the provider. Their pages
(`/spill/...`) are outside the login in every mode.

## Sign in with OpenID Connect

With `KVISS_AUTH=oidc`, hosts sign in with their own user at an OpenID Connect provider, such as
[Authelia](https://www.authelia.com/), Authentik or Keycloak. Passwords, second factors and who may sign in stay
with the provider. Kviss gets to know who the user is, and shows it on the start page. In the other modes it never
contacts a provider for the login. All signed-in users have the same rights. There are no roles yet.

The examples use `kviss.example.com` for kviss and `auth.example.com` for Authelia. Tested with Authelia 4.39.28.

### 1. A client in Authelia

If Authelia's OpenID Connect provider isn't on yet, see [claude.md](claude.md#1-a-client-in-authelia) for the keys it
needs. Make a secret, keep the **Random Password** for step 2, and put the **Digest** in the configuration:

```bash
authelia crypto hash generate pbkdf2 --random --random.length 64 --random.charset alphanumeric
```

```yaml
identity_providers:
  oidc:
    authorization_policies:
      kviss_hosts:
        default_policy: 'deny'
        rules:
          - policy: 'one_factor'                  # or two_factor
            subject: ['group:kviss-admins', 'group:family']
    clients:
      - client_id: 'kviss'
        client_name: 'Kviss'
        client_secret: '$pbkdf2-sha512$310000$...'   # the Digest from above
        redirect_uris: ['https://kviss.example.com/logg-inn/retur']
        scopes: ['openid', 'profile', 'groups']
        authorization_policy: 'kviss_hosts'
        require_pkce: true
        pkce_challenge_method: 'S256'
        consent_mode: 'implicit'                  # no "allow kviss?" page: it is your own app
        token_endpoint_auth_method: 'client_secret_basic'
```

This is a client of its own, next to the one for Claude if you have it. Restart Authelia.

**Another provider** needs a confidential client with the authorization code flow, the redirect address above, and ID
tokens signed with an asymmetric key (RS256 is the usual one; HS256 is refused).

### 2. Kviss's settings

In `.env`, then `docker compose up -d`:

```bash
KVISS_AUTH=oidc
KVISS_PUBLIC_URL=https://kviss.example.com
KVISS_OIDC_ISSUER=https://auth.example.com
KVISS_OIDC_CLIENT_ID=kviss
KVISS_OIDC_CLIENT_SECRET=the Random Password from step 1
```

- `KVISS_PUBLIC_URL`: the address browsers use for kviss, without a path. It must be `https://` (or `http://localhost`
  for development).
- `KVISS_OIDC_ISSUER`: the `issuer` in the provider's `/.well-known/openid-configuration`. The same setting as
  [Claude's connector](claude.md) uses; it needs `KVISS_MCP_URL` too, the login doesn't.
- `KVISS_OIDC_GROUPS` (optional): groups that may sign in, separated by commas. The provider's own rule is usually
  enough; this is for providers that can't limit who may use a client. It needs a `groups` claim.

The server kviss runs on must be able to reach the provider over https.

### 3. The proxy

Use the plain site block, `deploy/kviss.caddy`. Kviss guards its own pages, so `forward_auth` and its exceptions for
players and Claude (`deploy/kviss-authelia.caddy`) are no longer needed. `KVISS_JOIN_KEY` is optional: with it, the
players' links stay harder to guess, and it no longer has to match anything in the proxy.

**Moving from `forward_auth`:** set up steps 1 and 2 first, while `forward_auth` is still in place. Sign in and check
that the start page shows your name. Then change the Caddy file, and check in a private window that
`https://kviss.example.com/` sends you to the login and that a player's link doesn't.

## How it behaves

- A login lasts **7 days**. After that kviss sends the browser to the provider again, which often lets it straight
  through. A TV signs in once, like any other browser.
- **Removing somebody** at the provider stops new logins at once, but a login they already have lasts until its 7 days
  are over. To end every login now:

  ```bash
  docker compose exec kviss python -c "import sqlite3; d = sqlite3.connect('/data/kviss.db'); d.execute('DELETE FROM sessions'); d.commit()"
  ```

- **Logg ut** ends the login in kviss, not at the provider.
- If the provider is down, those who are signed in can carry on, and nobody new can sign in.
- **Scripts** that use the API with `curl -u` and the password don't work with OIDC. Claude's connector does.

## Troubleshooting

`docker compose logs kviss` says why a login failed.

| What you see | Why |
|---|---|
| Authelia says the redirect URI is not allowed | `redirect_uris` must be exactly `KVISS_PUBLIC_URL` followed by `/logg-inn/retur`. |
| "Du har ikke tilgang" | The provider's policy or `KVISS_OIDC_GROUPS` doesn't include the user. |
| "Innloggingen gikk ikke", `invalid_client` in the log | The client secret is wrong: kviss needs the Random Password, not the Digest. |
| "Innloggingen gikk ikke" with nothing in the log | The answer came to a browser that hadn't asked: cookies are blocked, the login took over 15 minutes, or kviss was opened at another address than `KVISS_PUBLIC_URL`. |
| "Innloggingen svarer ikke" | Kviss can't reach the provider, or `KVISS_OIDC_ISSUER` isn't its issuer. |
