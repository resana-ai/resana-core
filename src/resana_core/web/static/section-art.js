// The enlarged view and the links of a page's scene; the drawing itself is static/iso.js.
(() => {
  for (const figure of document.querySelectorAll("[data-art]")) {
    const sheet = figure.querySelector(".art-sheet");
    const modal = figure.querySelector("dialog");
    const zoom = sheet.querySelector(".art-zoom");
    if (!zoom || !modal || typeof modal.showModal !== "function") continue;
    const links = Array.from(sheet.querySelectorAll("a[data-device]"));
    links.forEach((link, i) => {
      link.addEventListener("click", () => {
        if (modal.open) close();
        const href = link.getAttribute("href");
        if (!href.startsWith("#")) return;
        const target = document.getElementById(href.slice(1));
        if (!target) return;
        if (target.tagName === "DETAILS") target.open = true;
        if (target.tabIndex < 0) target.tabIndex = -1;
        target.focus({preventScroll:true});
      });
      link.addEventListener("keydown", e => {
        const offset = {ArrowRight:1, ArrowDown:1, ArrowLeft:-1, ArrowUp:-1}[e.key];
        if (!offset) return;
        e.preventDefault();
        links[(i + offset + links.length) % links.length].focus();
      });
    });
    function label(value) {
      zoom.setAttribute("aria-expanded", String(modal.open));
      zoom.title = value;
      zoom.setAttribute("aria-label", value);
    }
    function close() {
      modal.close();
      figure.prepend(sheet);
      figure.style.removeProperty("min-height");
      label(zoom.dataset.open);
      zoom.focus({preventScroll:true});
    }
    zoom.addEventListener("click", () => {
      if (modal.open) return close();
      figure.style.minHeight = figure.offsetHeight + "px";
      modal.append(sheet);
      modal.showModal();
      label(zoom.dataset.close);
      zoom.focus();
    });
    modal.addEventListener("cancel", e => { e.preventDefault(); close(); });
    modal.addEventListener("click", e => { if (e.target === modal) close(); });
    zoom.setAttribute("aria-haspopup", "dialog");
    zoom.setAttribute("aria-expanded", "false");
    sheet.dataset.zoomReady = "";
  }
})();
