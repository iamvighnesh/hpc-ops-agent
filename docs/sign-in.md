# Sign-in

With sign-in on, the web UI signs users in with an OpenID Connect identity provider (IdP), and the API accepts only access tokens that IdP issued for it. Any IdP that issues its access tokens as signed JWTs works: Microsoft Entra ID, Okta, Auth0, Keycloak and most others. Every IdP is set up the same way, through the `HPC_OPS_OIDC_*` settings below.

## When sign-in is on

`hpc-ops serve` takes `--auth auto` by default, which turns sign-in on whenever its settings are in the environment, so `make dev` picks them up too:

| Environment | `--auth auto` runs |
| --- | --- |
| `HPC_OPS_OIDC_ISSUER`, `_CLIENT_ID` or `_AUDIENCE` set | Sign-in on; `serve` stops if one of the three is missing |
| None of them set | Sign-in off |

`--auth oidc` requires the settings and `--auth off` ignores them. The `HPC_OPS_ENTRA_*` variables of an earlier version are no longer read: with any of them set, `serve` stops and asks for the `HPC_OPS_OIDC_*` settings, unless `--auth off` is given.

With sign-in off, whether by `auto` or `--auth off`, `serve` listens only on this machine (`127.0.0.1`, `localhost` or `::1`): a `--host` any other machine can reach stops it at start, because an open API lets anyone ask about the clusters and read every recorded run. The container image and the Helm chart keep that rule ([Install with Helm](deployment.md#sign-in-decides-how-the-app-is-reached)).

## Who asked each run

With sign-in on and run recording on, each run record has a `userId`: an HMAC-SHA256 of the token's issuer and subject (the `oid` claim for Microsoft Entra ID, otherwise `sub`), cut to 32 hex digits. The key is a random 32-byte file, `.user-key`, made beside the run file on first use (`agent/runs/.user-key` by default, ignored by git) and readable only by its owner. Records never hold the IdP's ids, names or usernames, so a record copied elsewhere, such as an eval fixture, names nobody while the key stays on this machine. With more than one API replica, set `HPC_OPS_USER_KEY_FILE` to a key file that every replica mounts from the same secret ([The user-id key](postgres-hosting.md#the-user-id-key)).

The same person gets the same `userId` in every run. Deleting `.user-key` gives everyone a new one, and earlier runs then read as asked by another user. Runs from the CLI, or with sign-in off, record `userId` as `null`. The web UI shows "Asked by" in a recorded run's details: you, another signed-in user, or not recorded. The API sends only that comparison, never the `userId` itself.

## How it fits together

```mermaid
sequenceDiagram
    participant B as Browser (web UI)
    participant I as IdP
    participant A as hpc-ops API
    A->>I: At start: discovery document, then signing keys (JWKS)
    B->>A: GET /api/auth/config
    A-->>B: issuer, client id, scope
    B->>I: Sign in (authorization code + PKCE), back to /redirect.html
    I-->>B: ID token, access token for the API, refresh token
    B->>A: GET /api/fleet with Authorization: Bearer token
    A-->>B: 200, or 401 / 403
```

The API reads `{issuer}/.well-known/openid-configuration` at start, checks that it names the same issuer, and fetches the signing keys from its `jwks_uri`. `serve` stops there if either fails, and prints the IdP and the number of keys when both work. On each request the API checks:

1. The signature, against the IdP's keys, with an asymmetric algorithm (RS, PS or ES). Symmetric (HS) and unsigned tokens are refused.
2. The issuer, which must equal the configured issuer exactly.
3. The audience, which must equal the configured audience.
4. The expiry and issue time, with 60 seconds of leeway, and a subject.
5. The required scope, when one is configured, in the `scp` or `scope` claim.

A missing or bad token gets 401 and a valid token without the scope gets 403. `/api/health` and `/api/auth/config` stay open.

The web UI uses [oidc-client-ts](https://github.com/authts/oidc-client-ts), loaded only when sign-in is on. It signs in with a redirect (authorization code with PKCE, no client secret), keeps the tokens in `sessionStorage`, and renews the access token shortly before it expires: with the refresh token when the IdP issued one, otherwise in a hidden iframe.

## Settings

`hpc-ops serve --auth oidc` reads:

| Variable | Required | Meaning |
| --- | --- | --- |
| `HPC_OPS_OIDC_ISSUER` | Yes | The IdP's issuer URL, exactly as its discovery document names it, trailing slash included. `https`, or `http` for an IdP on `localhost` |
| `HPC_OPS_OIDC_CLIENT_ID` | Yes | The client id of the web UI's registration at the IdP, a public client |
| `HPC_OPS_OIDC_AUDIENCE` | Yes | The `aud` value the API accepts in access tokens |
| `HPC_OPS_OIDC_SCOPES` | No | Scopes the UI asks for on top of `openid profile`, space separated, such as `offline_access` and the API's own scope |
| `HPC_OPS_OIDC_REQUIRED_SCOPE` | No | A scope every token must carry; empty checks none |
| `HPC_OPS_OIDC_SEND_AUDIENCE` | No | `true` sends `audience=<audience>` on the sign-in request, which Auth0 needs |
| `HPC_OPS_OIDC_PROVIDER_NAME` | No | The name on the sign-in button; the issuer's host by default |

Whatever the IdP, its registration for the web UI needs:

1. Client type: public (single-page application), with PKCE and no secret.
2. Redirect URIs: `http://localhost:5173/redirect.html` for sign-in and `http://localhost:5173` for sign-out, plus the same two for any other origin the UI is served from.
3. CORS: the IdP must accept token requests from the UI's origin. SPA registrations usually do.
4. Access tokens as JWTs with the API's audience.

## Microsoft Entra ID

[Microsoft Entra ID](entra-id.md) has its own guide, from the tenant to the settings. It is the only provider that this setup was tested with.

## Other IdPs

These notes describe how each IdP is usually set up for a single-page app that calls an API. They have not been tested against these IdPs, so check the IdP's own documentation as well.

| IdP | Issuer | Audience | Notes |
| --- | --- | --- | --- |
| Okta | `https://YOUR_ORG.okta.com/oauth2/default` (a custom authorization server) | The authorization server's audience, `api://default` unless changed | The org authorization server (`https://YOUR_ORG.okta.com`) issues access tokens only for Okta's own APIs, so use a custom one. Scopes arrive in `scp` |
| Auth0 | `https://YOUR_TENANT.auth0.com/` (trailing slash) | The API identifier, such as `https://hpc-ops/api` | Set `HPC_OPS_OIDC_SEND_AUDIENCE=true`: without `audience` on the sign-in request, Auth0 issues an opaque token. Scopes arrive in `scope` |
| Keycloak | `https://HOST/realms/REALM` | The API client's id, added to the token by an audience mapper | Scopes arrive in `scope`. A local Keycloak on `http://localhost:8080` works with `npm run dev`; built pages allow only `https` IdPs |
| Google | `https://accounts.google.com` | Not usable | Google issues opaque access tokens for its own APIs, which this API cannot check. Not supported |

A run against a local IdP:

```bash
export HPC_OPS_OIDC_ISSUER=http://localhost:8080/realms/hpc
export HPC_OPS_OIDC_CLIENT_ID=hpc-ops-web
export HPC_OPS_OIDC_AUDIENCE=hpc-ops-api
export HPC_OPS_OIDC_SCOPES="offline_access hpc-ops"
export HPC_OPS_OIDC_REQUIRED_SCOPE=hpc-ops
export HPC_OPS_OIDC_PROVIDER_NAME=Keycloak
cd agent
uv run hpc-ops serve --clusters ../mcp-server/fleet.example.yaml --auth oidc
```

## Tokens in the browser

The tokens live in `sessionStorage`, so they last until the tab closes, and any script running in the page could read them. The built pages (`npm run build`) carry a Content Security Policy that allows scripts only from the UI's own origin, which stops injected markup from running code. The IdP is chosen when the API starts, after the build, so the policy lets calls and the renewal iframe go to any `https` origin. `npm run dev` runs without the policy, because Vite's dev server needs an inline script and a WebSocket for hot reload.

## Check it by hand

```bash
curl -i localhost:8000/api/fleet          # 401 with WWW-Authenticate: Bearer
curl -s localhost:8000/api/auth/config    # issuer, client id, scope
```

## Troubleshooting

| Symptom | Likely cause |
| --- | --- |
| `serve` stops with "names issuer ..., expected ..." | The issuer setting differs from the discovery document's, often by a trailing slash |
| `serve` stops with "cannot read ..." | Wrong issuer URL, or no outbound HTTPS to the IdP |
| 401 on every call after sign-in | Wrong audience, or (Entra) `requestedAccessTokenVersion` is not `2` |
| 403 on every call | The token lacks the required scope: the scope was not requested, granted or consented |
| 503 on calls | The IdP's keys could not be fetched since the API started |
| `serve` warns "does not ask for the required scope" | Another IdP than Entra, with the required scope missing from `HPC_OPS_OIDC_SCOPES`; fine only if the IdP adds it by itself, as a Keycloak default client scope does |
| 401 "Signature verification failed" for a minute after the IdP restarted | A test IdP reused a key id for a new key; the API refetches the keys at most once a minute, so a new sign-in works after that |
| `serve` stops with "HPC_OPS_ENTRA_... is no longer read" | Old exports; unset them and set the `HPC_OPS_OIDC_*` settings ([Microsoft Entra ID](entra-id.md#5-run-with-entra-id)) |
| Redirect URI mismatch at the IdP (Entra: `AADSTS50011`) | The page origin plus `/redirect.html` is not registered |
| Entra `AADSTS65001` | Admin consent was not granted, and users cannot consent in this tenant |
| Entra `AADSTS500011` | The App ID URI is not `api://API_CLIENT_ID`, or the API has no service principal |
| Entra `AADSTS50105` | Assignment required is on and the user has no assignment |
| UI says the API is not reachable | `hpc-ops serve` is not running on port 8000 |

## References

- [OpenID Connect Discovery 1.0](https://openid.net/specs/openid-connect-discovery-1_0.html)
- [OAuth 2.0 for Browser-Based Applications](https://datatracker.ietf.org/doc/html/draft-ietf-oauth-browser-based-apps)
- [oidc-client-ts](https://github.com/authts/oidc-client-ts)
- [Microsoft Entra authentication and national clouds](https://learn.microsoft.com/en-us/entra/identity-platform/authentication-national-cloud)
- [Access tokens in the Microsoft identity platform](https://learn.microsoft.com/en-us/entra/identity-platform/access-tokens)
- [apiApplication resource type](https://learn.microsoft.com/graph/api/resources/apiapplication) (`requestedAccessTokenVersion`, `oauth2PermissionScopes`)
