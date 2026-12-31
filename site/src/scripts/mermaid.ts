/** Draws the Mermaid diagrams of a page. Mermaid loads only on pages that have one. */
const diagrams = [...document.querySelectorAll<HTMLElement>("pre.mermaid")].map((element) => ({
  element,
  source: element.textContent ?? "",
}));

async function draw() {
  const { default: mermaid } = await import("mermaid");
  const style = getComputedStyle(document.documentElement);
  const token = (name: string) => style.getPropertyValue(name).trim();
  mermaid.initialize({
    startOnLoad: false,
    securityLevel: "strict",
    theme: "base",
    fontFamily: token("--sl-font"),
    themeVariables: {
      darkMode: document.documentElement.dataset.theme === "dark",
      background: token("--surface"),
      primaryColor: token("--chip"),
      primaryTextColor: token("--sl-color-white"),
      primaryBorderColor: token("--sl-color-gray-4"),
      lineColor: token("--sl-color-gray-3"),
      textColor: token("--sl-color-white"),
      edgeLabelBackground: token("--surface"),
      clusterBkg: token("--sl-color-black"),
      clusterBorder: token("--sl-color-gray-5"),
    },
  });
  for (const [i, { element, source }] of diagrams.entries()) {
    try {
      const { svg } = await mermaid.render(`diagram-${i}`, source);
      element.innerHTML = svg;
      element.dataset.drawn = "";
    } catch (err) {
      // The source stays readable, so a broken diagram costs the picture and not the content.
      console.error(err);
    }
  }
}

if (diagrams.length > 0) {
  void draw();
  new MutationObserver(() => void draw()).observe(document.documentElement, {
    attributeFilter: ["data-theme"],
  });
}
