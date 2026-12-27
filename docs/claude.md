# Editing quizzes from Claude

Kviss can act as an [MCP](https://modelcontextprotocol.io) server, so you can ask Claude to write a quiz, fix a
typo in one or add a category, and Claude saves it straight into your kviss. It is added to Claude as a
**custom connector**, so it works in claude.ai, the Claude apps and Claude Desktop.

Claude signs in through your own login server (the examples use [Authelia](https://www.authelia.com/)). Who may
connect, and with which second factor, is decided there, in the same place as the rest of your access control.
Kviss only checks the access tokens it issues. The endpoint is off until it is configured.

## What Claude can do

| Tool | What it does |
|---|---|
| `list_quizzes` | The quizzes in the library, with their size and how often they were played |
| `get_quiz` | One quiz in full, in the JSON format the API and the builder use |
| `get_quiz_format` | The rules for a quiz, its JSON Schema and an example |
| `list_media` | The audio files and pictures on the server, so questions can use them |
| `validate_quiz` | Check a quiz without saving it |
| `save_quiz` | Add a quiz, or replace the one with the same slug |
| `delete_quiz` | Delete a quiz |
| `add_media_from_url` | Download a picture or an audio file from the internet into the media folder |
| `delete_media` | Delete a picture or an audio file that no quiz uses |

Every save is checked exactly like an upload ([the quiz format](quizzes.md#the-quiz-format)), so a quiz with a
mistake is refused with a list of what's wrong, and Claude can fix it and try again. Games already played keep
their own copy of the quiz, as they do when a quiz is changed in the builder. `save_quiz` can be told the
`updated_at` the quiz had when Claude read it, and then refuses to save if the quiz was changed meanwhile (for
example in the builder on your phone), so neither edit is lost silently. `save_quiz` and `delete_quiz` are marked
as changing data, so Claude can ask you before it uses them.

**Pictures and music.** Claude can't send a file through the connector, so `add_media_from_url` has kviss fetch
one from a link Claude gives it, for example a picture Claude found on Wikimedia Commons. The file is checked
exactly like an upload on **Mediefiler**: it must be a picture (JPEG, PNG, WebP or GIF, up to 20 MB) or an audio
file (MP3, M4A/AAC or WAV, up to 25 MB), pictures are re-encoded without their metadata, and
`KVISS_MEDIA_MAX_MB` applies. Claude then names the file in a question. For music, a YouTube video ID in the
question needs no download at all. Files you upload yourself (on **Mediefiler** or in the builder) work too.
`delete_media` follows the media page's rule: a file a stored quiz or a game in progress uses can't be deleted.

Claude can't start or run games or see players.

## How it works

```
Claude (Anthropic's servers) ──► https://kviss.example.com/mcp  ──► kviss checks the token
          │                              (Caddy lets /mcp past forward_auth)
          └── you sign in once ──► https://auth.example.com  (Authelia: password, 2FA, group check)
```

1. Claude calls `/mcp` without a token and gets `401` with a link to
   `/.well-known/oauth-protected-resource/mcp`. That document names your Authelia as the server to sign in with.
2. Claude sends you to Authelia. You sign in, Authelia checks that you may use the client, and you allow access
   once on its consent page.
3. Authelia issues a signed access token for `https://kviss.example.com/mcp` and a refresh token, which keeps
   Claude signed in.
4. Every request to `/mcp` carries the token. Kviss checks its signature against the keys Authelia publishes, that
   Authelia issued it, that it was issued **for this kviss** (the audience), its type (an access token, not an ID
   token) and that it hasn't expired. The host password plays no part, and the token opens nothing else in kviss.

## Set it up

The examples use `kviss.example.com` for kviss and `auth.example.com` for Authelia; use your own addresses.
Both must be reachable from the internet on port 443, since the connection comes from Anthropic's servers.
Tested with Authelia 4.39.28.

### 1. A client in Authelia

If Authelia's OpenID Connect provider isn't on yet, it needs an HMAC secret and a key to sign tokens with. See
Authelia's [OpenID Connect provider documentation](https://www.authelia.com/configuration/identity-providers/openid-connect/provider/).
In short:

```bash
authelia crypto rand --length 64 --charset alphanumeric          # for hmac_secret
authelia crypto pair rsa generate --directory /config/keys        # private.pem: the signing key
```

Then make a secret for Claude's client. Keep the **Random Password** for step 4, and put the **Digest** in the
configuration:

```bash
authelia crypto hash generate pbkdf2 --random --random.length 64 --random.charset alphanumeric
```

Add the client to Authelia's `configuration.yml`:

```yaml
identity_providers:
  oidc:
    # hmac_secret and jwks as described above.
    authorization_policies:
      kviss_editors:
        default_policy: 'deny'
        rules:
          - policy: 'two_factor'
            subject: 'group:kviss-admins'      # only this group may connect Claude
    clients:
      - client_id: 'claude-kviss'
        client_name: 'Claude (kviss)'
        client_secret: '$pbkdf2-sha512$310000$...'   # the Digest from above
        redirect_uris:
          - 'https://claude.ai/api/mcp/auth_callback'
        scopes: ['offline_access']                  # refresh tokens, so Claude stays signed in
        grant_types: ['authorization_code', 'refresh_token']
        response_types: ['code']
        audience: ['https://kviss.example.com/mcp']  # exactly KVISS_MCP_URL
        requested_audience_mode: 'implicit'
        authorization_policy: 'kviss_editors'
        pkce_challenge_method: 'S256'
        access_token_signed_response_alg: 'RS256'   # tokens kviss can check itself (JWT, RFC 9068)
        token_endpoint_auth_method: 'client_secret_basic'
```

`access_token_signed_response_alg` is needed: without it Authelia issues opaque tokens, which kviss refuses.
Restart Authelia.

### 2. Kviss's settings

Add both to `.env` and restart kviss (`docker compose up -d`):

```bash
KVISS_OIDC_ISSUER=https://auth.example.com
KVISS_MCP_URL=https://kviss.example.com/mcp
```

`KVISS_OIDC_ISSUER` is Authelia's address, exactly as it puts it in tokens (the `issuer` in
`https://auth.example.com/.well-known/openid-configuration`). `KVISS_MCP_URL` is the public address of the
endpoint, and must be the same as the client's `audience`. With only one of them set, or a URL that isn't
`https://`, kviss refuses to start.

Kviss fetches Authelia's signing keys from `auth.example.com` itself (when the first token arrives, then every 10
minutes), so the server kviss runs on must be able to reach it. For `add_media_from_url` it must also reach the
internet over https, directly: proxy settings aren't used for those downloads.

### 3. Caddy

`/mcp` must get past Authelia's `forward_auth`, since Claude can't log in through it. `deploy/kviss-authelia.caddy`
already has the block. (Not needed when kviss [signs hosts in itself](login.md): then there is no `forward_auth`.) If you wrote your own site block, add this before the `forward_auth` part:

```caddy
@mcp path /mcp /.well-known/oauth-protected-resource /.well-known/oauth-protected-resource/mcp

handle @mcp {
	reverse_proxy 127.0.0.1:8000 {
		header_up -Remote-User
		header_up -Remote-Groups
		header_up -Remote-Name
		header_up -Remote-Email
	}
}
```

Check from outside: the metadata names your Authelia, and `/mcp` asks for a token.

```bash
curl https://kviss.example.com/.well-known/oauth-protected-resource/mcp
curl -i -X POST https://kviss.example.com/mcp
```

The second should answer `401` with a `WWW-Authenticate: Bearer resource_metadata="..."` header. Caddy's login
page instead means the Caddy block is missing; kviss's own `Innlogging kreves` means the two settings aren't set.

### 4. Add the connector in Claude

In Claude, open **Settings → Connectors → Add custom connector**:

- **URL:** `https://kviss.example.com/mcp`
- **Sign-in:** OAuth, with your own OAuth client: client ID `claude-kviss` and the Random Password from step 1 as
  the client secret.

Claude sends you to Authelia. Sign in and allow access. After that, ask Claude something like *"Make a kviss for
Friday about the 90s: six categories of five questions, and a final"* or *"In the quiz fredagskviss, fix the
answer to the 300 question in Geografi"*.

## Security

- **Access is decided in Authelia.** Only users its `authorization_policy` allows get a token, with the second
  factor it asks for. Remove someone from the group to stop new sign-ins and refreshes.
- **A token already issued stays valid until it expires** (an hour by default), since kviss checks tokens without
  asking Authelia. For a shorter window, give the client a shorter access token
  [lifespan](https://www.authelia.com/configuration/identity-providers/openid-connect/provider/#lifespans).
- **Tokens are only accepted for this kviss.** A token Authelia issued for another app has another audience and is
  refused, and tokens kviss gets can't be used anywhere else (kviss never passes them on).
- **What Claude can reach is only the quiz library.** Quizzes include the answers, so anyone who can connect can
  read them. Deleting a quiz can't be undone, except that games already played keep their copy; keep backups of the
  database ([deploy.md](deploy.md)).
- **Downloads can't reach your own network.** `add_media_from_url` fetches only `https://` URLs on port 443,
  without a user name or password in them. Every address the host name resolves to must be public (not
  `localhost`, private ranges such as `192.168.x.x`, link-local ones such as the cloud metadata address
  `169.254.169.254`, or other reserved ranges), and kviss connects to the address it checked, so a second DNS
  answer can't point elsewhere. Redirects (at most 3) are checked the same way. There are timeouts, a two-minute
  limit for the whole download and the upload size limits, and the file must turn out to be a picture or audio.
  So Claude can't use kviss to look at Authelia, your router or other services on the server's network.
- **Every save, delete and download is logged** with the token's user (`sub`) and client, in kviss's log, and
  downloads with their URL.
- **What Claude reads is data, not instructions.** A quiz text could contain words aimed at Claude; since you
  write the quizzes yourself, that matters little, and every write still goes through kviss's checks.
- Requests to `/mcp` from a web page on another site are refused (`Origin` check), and request bodies over 1 MB
  get `413`, as everywhere in kviss. Rate limits belong in Caddy.

See also [security.md](security.md).

## Troubleshooting

| What you see | Why |
|---|---|
| Authelia says `access_denied` | The user isn't allowed by the client's `authorization_policy`. |
| Authelia says the redirect URI is not allowed | The client's `redirect_uris` must be exactly `https://claude.ai/api/mcp/auth_callback`. |
| `401`, "the token was not issued for this kviss" | The client's `audience` and `KVISS_MCP_URL` differ. |
| `401`, "not a JWT access token" | The client has no `access_token_signed_response_alg`, so its tokens are opaque. |
| `401`, issuer error | `KVISS_OIDC_ISSUER` differs from the `issuer` in Authelia's metadata. |
| `503`, "can't check tokens right now" | Kviss couldn't fetch Authelia's keys; its log says why. |
| "not on the public internet" when adding a file | The link points into a private network. Use a public link to the file. |
| "verken en lydfil eller et bilde" when adding a file | The link is to a web page, not the file itself. |
