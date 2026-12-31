import { defineRouteMiddleware } from "@astrojs/starlight/route-data";
import { sectionOf } from "./sections";

/** Keeps only the sidebar groups of the section that the page belongs to. */
export const onRequest = defineRouteMiddleware((context) => {
  const route = context.locals.starlightRoute;
  const section = sectionOf(route.id);
  if (!section) return;
  const labels = section.groups.map((group) => group.label);
  route.sidebar = route.sidebar.filter((entry) => labels.includes(entry.label));
});
