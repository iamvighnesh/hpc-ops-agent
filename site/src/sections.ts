import { sections } from "../nav.mjs";

export { sections };

export function sectionOf(id: string) {
  return sections.find((section) => section.groups.some((group) => group.pages.includes(id)));
}

/** Address of a page, from its path under docs/. */
export function url(page: string) {
  return `${import.meta.env.BASE_URL.replace(/\/$/, "")}/${page}/`;
}
