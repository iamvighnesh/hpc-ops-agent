// Entry point of redirect.html, the page the IdP sends the browser back to: after a sign-in
// redirect, and inside the hidden iframe of a silent renewal. It must be served from the
// app's own origin; see auth.ts.
import { createUserManager, fetchAuthConfig } from "./auth";

async function finish(): Promise<void> {
  const config = await fetchAuthConfig();
  if (config.mode === "off") {
    window.location.replace("/");
    return;
  }
  const manager = await createUserManager(config);
  // Stores the tokens after a redirect, or hands the response to the app in a silent renewal.
  const user = await manager.signinCallback();
  if (window.parent === window) window.location.replace(`/${user?.url_state ?? ""}`);
}

finish().catch((err: unknown) => {
  console.error("HPCOps sign-in could not finish", err);
  if (window.parent === window) window.location.replace("/");
});
