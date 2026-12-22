# Sign-in with Microsoft Entra ID

Sign-in is optional and off by default. `hpc-ops serve --auth entra` turns it on: the web UI signs users in with Microsoft Entra ID, and the API accepts only Entra ID access tokens issued for it. This guide sets up a tenant and two app registrations for local development.

## How it fits together

```mermaid
sequenceDiagram
    participant B as Browser (web UI)
    participant E as Entra ID
    participant A as hpc-ops API
    B->>A: GET /api/auth/config
    A-->>B: tenantId, SPA clientId, scope
    B->>E: Sign in (auth code + PKCE) via /redirect.html
    E-->>B: Access token for api://API_CLIENT_ID/access_as_user
    B->>A: GET /api/fleet with Authorization: Bearer token
    A->>E: Fetch signing keys (JWKS, cached)
    A-->>B: 200, or 401 / 403
```

Two app registrations keep the roles apart:

| Registration | Role | Secrets |
| --- | --- | --- |
| `hpc-ops-api` | The resource. Its client id is the token audience, and it exposes the `access_as_user` scope | None |
| `hpc-ops-web` | The single-page app that signs users in with auth code + PKCE | None |

The API checks the RS256 signature against the tenant's keys, the audience (the API client id), the v2.0 issuer, the tenant id, the expiry with 60 seconds of leeway, and that `scp` contains `access_as_user`. A missing or bad token gets 401; a valid token without the scope gets 403. `/api/health` and `/api/auth/config` stay open.

## 1. Choose a tenant

Use a tenant where creating app registrations is allowed and nothing else depends on it:

1. A personal Azure subscription comes with a default directory, which works.
2. A new tenant can be created in the [Microsoft Entra admin center](https://entra.microsoft.com) under **Entra ID**, **Overview**, **Manage tenants**, **Create**, as a **Microsoft Entra ID** (workforce) tenant.

An employer's tenant is not a good fit: app registration is often restricted there, and test users do not belong in it. Free-tier limits and the availability of the Microsoft 365 Developer Program change over time, so check the current terms before relying on either.

Note the **Tenant ID** (a GUID) on the tenant's **Overview** page.

## 2. Register the API

In the admin center, under **Entra ID**, **App registrations**, **New registration**:

1. Name: `hpc-ops-api`.
2. Supported account types: **Accounts in this organizational directory only** (single tenant).
3. Leave the redirect URI empty, then **Register**.
4. Note the **Application (client) ID**. This is `API_CLIENT_ID`.

Then, in the new registration:

1. **Expose an API**, **Add** next to Application ID URI, and accept the default `api://API_CLIENT_ID`. The web UI asks for `api://API_CLIENT_ID/access_as_user`, so the URI must keep this form.
2. **Add a scope**: name `access_as_user`, who can consent **Admins and users**, a display name and description such as "Ask HPCOps about the clusters", state **Enabled**.
3. **Manifest**: set `requestedAccessTokenVersion` to `2` in the `api` object and save. Without it, Entra ID issues v1.0 tokens, whose issuer is `https://sts.windows.net/TENANT_ID/`, and the API rejects them.

```json
"api": {
    "requestedAccessTokenVersion": 2
}
```

The excerpt shows only the property to change; the rest of the `api` object stays as it is.

## 3. Register the web UI

**App registrations**, **New registration** again:

1. Name: `hpc-ops-web`.
2. Supported account types: single tenant, as above.
3. Redirect URI: platform **Single-page application (SPA)**, URI `http://localhost:5173/redirect.html`, then **Register**.
4. Note the **Application (client) ID**. This is `SPA_CLIENT_ID`.

Then, in the new registration:

1. **Authentication**: under the SPA platform, add `http://localhost:5173` as a second redirect URI. MSAL returns there after sign-out. Add the same two URIs for any other origin the UI is served from.
2. **API permissions**, **Add a permission**, **APIs my organization uses**, `hpc-ops-api`, **Delegated permissions**, tick `access_as_user`, **Add permissions**.
3. **Grant admin consent** for the tenant, so users are not asked to consent one by one. This step needs an admin role in the tenant.

No client secret or certificate is needed: an SPA is a public client.

## 4. Choose who can sign in (optional)

By default every user in the tenant can sign in. To limit it, open **Enterprise applications**, `hpc-ops-web`, **Properties**, set **Assignment required** to **Yes**, and add users or groups under **Users and groups**.

## 5. Run with sign-in on

```bash
export HPC_OPS_ENTRA_TENANT_ID=TENANT_ID
export HPC_OPS_ENTRA_API_CLIENT_ID=API_CLIENT_ID
export HPC_OPS_ENTRA_SPA_CLIENT_ID=SPA_CLIENT_ID
cd agent
uv run hpc-ops serve --clusters ../mcp-server/fleet.example.yaml --auth entra
```

In a second terminal:

```bash
cd web
npm run dev
```

Open `http://localhost:5173`. The UI reads `/api/auth/config`, shows **Sign in with Microsoft**, and opens the app after sign-in. Settings shows **Sign-in** as Microsoft Entra ID, and the avatar menu in the header signs out.

The three ids are identifiers, not secrets, and `/api/auth/config` returns two of them to any caller. `serve --auth entra` stops with an error that names any missing variable. It also fetches the tenant's signing keys from `login.microsoftonline.com` before it listens and prints how many it found, so a wrong tenant id or no outbound HTTPS stops it at start instead of failing every request.

## Tokens in the browser

MSAL keeps the tokens in `sessionStorage`, so they last until the tab closes, and any script running in the page could read them. The built pages (`npm run build`) carry a Content Security Policy that allows scripts only from the UI's own origin, which stops injected markup from running code. `npm run dev` runs without it, because Vite's dev server needs an inline script and a WebSocket for hot reload. A backend that holds the tokens and gives the browser an `httpOnly` cookie would keep them out of reach entirely; that is more than a local tool needs today.

## 6. Check a token by hand (optional)

```bash
curl -i localhost:8000/api/fleet                      # 401 with WWW-Authenticate: Bearer
curl -s localhost:8000/api/auth/config                # mode, tenantId, clientId, scope
```

A real token can be read from the browser's session storage after sign-in and decoded locally, for example with `jq -R 'split(".")[1] | @base64d | fromjson'` after fixing the base64 padding. Pasting tokens into online decoders sends them to a third party; avoid that.

## The same setup with the Azure CLI (verify before use)

The portal steps above are the main path. The commands below should do the same, but they were written from the Azure CLI and Microsoft Graph references and have not been run against a tenant, so check each result in the portal.

```bash
az login --tenant TENANT_ID --allow-no-subscriptions

# API registration, its App ID URI and v2.0 tokens
API_CLIENT_ID=$(az ad app create --display-name hpc-ops-api \
  --sign-in-audience AzureADMyOrg --query appId -o tsv)
az ad app update --id "$API_CLIENT_ID" \
  --identifier-uris "api://$API_CLIENT_ID" \
  --set api.requestedAccessTokenVersion=2

# The access_as_user scope (needs a new GUID for its id)
SCOPE_ID=$(uuidgen)
API_OBJECT_ID=$(az ad app show --id "$API_CLIENT_ID" --query id -o tsv)
az rest --method PATCH \
  --uri "https://graph.microsoft.com/v1.0/applications/$API_OBJECT_ID" \
  --body "{\"api\":{\"oauth2PermissionScopes\":[{\"id\":\"$SCOPE_ID\",\"value\":\"access_as_user\",\"type\":\"User\",\"isEnabled\":true,\"adminConsentDisplayName\":\"Ask HPCOps about the clusters\",\"adminConsentDescription\":\"Ask HPCOps about the clusters\",\"userConsentDisplayName\":\"Ask HPCOps about the clusters\",\"userConsentDescription\":\"Ask HPCOps about the clusters\"}]}}"
az ad sp create --id "$API_CLIENT_ID"

# SPA registration with its redirect URIs and the delegated permission
SPA_CLIENT_ID=$(az ad app create --display-name hpc-ops-web \
  --sign-in-audience AzureADMyOrg --query appId -o tsv)
SPA_OBJECT_ID=$(az ad app show --id "$SPA_CLIENT_ID" --query id -o tsv)
az rest --method PATCH \
  --uri "https://graph.microsoft.com/v1.0/applications/$SPA_OBJECT_ID" \
  --body '{"spa":{"redirectUris":["http://localhost:5173/redirect.html","http://localhost:5173"]}}'
az ad app permission add --id "$SPA_CLIENT_ID" \
  --api "$API_CLIENT_ID" --api-permissions "$SCOPE_ID=Scope"
az ad sp create --id "$SPA_CLIENT_ID"
az ad app permission admin-consent --id "$SPA_CLIENT_ID"

echo "HPC_OPS_ENTRA_API_CLIENT_ID=$API_CLIENT_ID HPC_OPS_ENTRA_SPA_CLIENT_ID=$SPA_CLIENT_ID"
```

## Troubleshooting

| Symptom | Likely cause |
| --- | --- |
| 401 on every call after sign-in | v1.0 tokens: `requestedAccessTokenVersion` is not `2` on `hpc-ops-api` |
| 403 on every call | The token lacks `access_as_user`: the SPA permission is missing or not consented |
| `AADSTS50011` redirect URI mismatch | The page origin plus `/redirect.html` is not a SPA redirect URI on `hpc-ops-web` |
| `AADSTS65001` consent required | Admin consent was not granted, and users cannot consent in this tenant |
| `AADSTS500011` resource not found | The App ID URI is not `api://API_CLIENT_ID`, or the API has no service principal |
| `AADSTS50105` user not assigned | Assignment required is on and the user has no assignment |
| UI says the API is not reachable | `hpc-ops serve` is not running on port 8000 |

## References

- [Access tokens in the Microsoft identity platform](https://learn.microsoft.com/en-us/entra/identity-platform/access-tokens)
- [apiApplication resource type](https://learn.microsoft.com/graph/api/resources/apiapplication) (`requestedAccessTokenVersion`, `oauth2PermissionScopes`)
- [MSAL.js v4 to v5 migration](https://github.com/AzureAD/microsoft-authentication-library-for-js/blob/dev/lib/msal-browser/docs/v4-migration.md) (redirect bridge page)
