// Entry point of redirect.html, the page Microsoft sends the browser back to after
// sign-in. It must be served from the app's own origin and not cached; see auth.ts.
import { broadcastResponseToMainFrame } from "@azure/msal-browser/redirect-bridge";

void broadcastResponseToMainFrame().catch((err: unknown) => {
  console.error("HPCOps sign-in could not finish", err);
  window.location.replace("/");
});
