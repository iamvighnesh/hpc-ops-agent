# Microsoft Entra ID

This guide sets up [sign-in](sign-in.md) with Microsoft Entra ID. Entra ID needs a tenant and two app registrations, neither with a secret:

| Registration | Role |
| --- | --- |
| `hpc-ops-api` | The resource. Its client id is the token audience, and it exposes `access_as_user` |
| `hpc-ops-web` | The single-page app that signs users in |

## 1. Choose a tenant

Use a tenant where creating app registrations is allowed and nothing else depends on it:

1. A personal Microsoft or Azure account comes with a default directory on Microsoft Entra ID Free, named like `<account>outlook.onmicrosoft.com`. App registrations, scopes and admin consent all work on Free. It is listed in the [Microsoft Entra admin center](https://entra.microsoft.com) under **Entra ID**, **Overview**, **Manage tenants**.
2. Creating a new workforce tenant there needed a paid licence when this guide was written (December 2026). An **External** tenant (Entra External ID) signs users in through `ciamlogin.com`; it is not covered here.

An employer's tenant is not a good fit: app registration is often restricted there, and test users do not belong in it. Licensing terms change, so check the current ones.

Create a test user under **Users**, **New user**, such as `hpcops.operator@<domain>` named "HPCOps Operator", and sign in as that user rather than the account that owns the directory.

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
3. **Manifest**: set `requestedAccessTokenVersion` to `2` in the `api` object and save. Without it, Entra ID issues v1.0 tokens, whose issuer is `https://sts.windows.net/TENANT_ID/`, and the API rejects them because the issuer does not match.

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

1. **Authentication**: under the SPA platform, add `http://localhost:5173` as a second redirect URI; the IdP returns there after sign-out. Add the same two URIs for any other origin the UI is served from. Leave the implicit grant boxes unticked.
2. **API permissions**, **Add a permission**, **APIs my organization uses**, `hpc-ops-api`, **Delegated permissions**, tick `access_as_user`, **Add permissions**.
3. **Grant admin consent** for the tenant, so users are not asked to consent one by one. This step needs an admin role in the tenant.

No client secret or certificate is needed: an SPA is a public client.

## 4. Choose who can sign in (optional)

By default every user in the tenant can sign in. To limit it, open **Enterprise applications**, `hpc-ops-web`, **Properties**, set **Assignment required** to **Yes**, and add users or groups under **Users and groups**.

## 5. Run with Entra ID

```bash
export HPC_OPS_OIDC_ISSUER=https://login.microsoftonline.com/TENANT_ID/v2.0
export HPC_OPS_OIDC_CLIENT_ID=SPA_CLIENT_ID
export HPC_OPS_OIDC_AUDIENCE=API_CLIENT_ID
export HPC_OPS_OIDC_SCOPES="offline_access api://API_CLIENT_ID/access_as_user"
export HPC_OPS_OIDC_REQUIRED_SCOPE=access_as_user
cd agent
uv run hpc-ops serve --clusters ../mcp-server/fleet.example.yaml
```

The issuer is the v2.0 one, with the tenant id in it; the audience is the API registration's client id, without `api://`; the scope the web UI asks for is the full `api://` form, while the token carries only `access_as_user` in its `scp` claim. `offline_access` gets a refresh token, so the UI renews access tokens without a hidden iframe. An issuer on an Entra sign-in host puts the Microsoft logo and name on the sign-in button: `login.microsoftonline.com`, or for the national clouds `login.microsoftonline.us` (US Government) and `login.partner.microsoftonline.cn` (China operated by 21Vianet).

`serve` checks two Entra mistakes at start. It stops when `HPC_OPS_OIDC_SCOPES` has no `api://.../access_as_user` entry for the required scope, because Entra puts an API's scope in a token only when the sign-in asks for it. It warns when the audience starts with `api://`, because v2.0 tokens carry the bare client id.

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

echo "HPC_OPS_OIDC_AUDIENCE=$API_CLIENT_ID HPC_OPS_OIDC_CLIENT_ID=$SPA_CLIENT_ID"
```

## With the Helm chart

The same values go under `auth` in the chart, and the redirect URIs become the ones of the Ingress host. [Install with sign-in](deployment.md#install-with-sign-in) has a complete values file.

## Troubleshooting

The table in [Sign-in](sign-in.md#troubleshooting) includes the Entra error codes.
