import { exampleFor } from "./assessment.mjs";

// Clockwise from PA (taking the floor). All eight radii use the same 1–5 scale.
function point(index, value) {
  const angle = index * Math.PI / 4;
  const radius = value * 19;
  return [(radius * Math.sin(angle)).toFixed(2), (-radius * Math.cos(angle)).toFixed(2)];
}

function chart(styles, scores) {
  const rings = [1, 2, 3, 4, 5].map(value => `<circle r="${value * 19}"/>`);
  const positions = styles.map(({ id }, index) => point(index, scores[id]));
  const spokes = positions.map((_, index) => {
    const [x, y] = point(index, 5);
    return `<line x1="0" y1="0" x2="${x}" y2="${y}"/>`;
  });
  const dots = positions.map(([x, y], index) =>
    `<circle data-dot="${styles[index].id}" cx="${x}" cy="${y}" r="4"/>`);
  // Each spoke has a wide touch target. The labelled buttons below provide
  // the same choices with keyboard controls and screen-reader text.
  const sectors = styles.map(({ id }, index) => {
    const start = point(index - .5, 5).join(" ");
    const end = point(index + .5, 5).join(" ");
    return `<path data-sector="${id}" d="M 0 0 L ${start} A 95 95 0 0 1 ${end} Z"/>`;
  });
  return `<svg class="wheel" aria-hidden="true" viewBox="-106 -106 212 212">
    <g class="grid">${rings.join("")}${spokes.join("")}</g>
    <polygon points="${positions.map(xy => xy.join(",")).join(" ")}"/>
    ${dots.join("")}
    ${sectors.join("")}
  </svg>`;
}

export function mountProfile(host, catalog, scores, sample = false) {
  const styles = catalog.styles;
  const controls = styles.map(({ id, name }) => `
    <button type="button" data-octant="${id}" aria-pressed="false">
      <span>${name}</span><b>${scores[id].toFixed(2)}<span class="sr-only"> out of 5</span></b>
    </button>`).join("");
  host.innerHTML = `
    <div class="dial" role="group" aria-label="${sample ? "Sample" : "Your"} eight style scores">
      ${chart(styles, scores)}${controls}
    </div>
    <div class="style-reading" aria-live="polite" aria-atomic="true"></div>`;

  function select(id) {
    const guide = styles.find(style => style.id === id);
    for (const button of host.querySelectorAll("[data-octant]")) {
      button.setAttribute("aria-pressed", String(button.dataset.octant === id));
    }
    for (const dot of host.querySelectorAll("[data-dot]")) {
      dot.classList.toggle("selected", dot.dataset.dot === id);
    }
    const example = exampleFor(guide, scores[id], catalog.midpointRange);
    host.querySelector(".style-reading").innerHTML = `
      <div><strong>${guide.name}</strong><b>${scores[id].toFixed(2)} / 5</b></div>
      <p>${example}</p>
      ${sample ? "" : `<p class="reflect-prompt">${guide.prompt}</p>`}`;
  }

  host.querySelector(".dial").addEventListener("click", event => {
    const target = event.target.closest("[data-octant], [data-sector]");
    if (target) select(target.dataset.octant ?? target.dataset.sector);
  });
  select("LM");
}
