/* Asks each source that is due, one after another in two lines, and puts the joined results in place.
   Without it the page still offers a link that reads them all on the server. */
(() => {
  const status = document.getElementById("job-progress");
  let box = document.getElementById("job-results");
  if (!status || !box || !box.dataset.due) return;
  const queue = box.dataset.due.split("\n").filter(Boolean);
  const total = queue.length;
  const page = new URL(location.href);
  let done = 0, failed = 0;

  const show = () => { status.textContent = `${status.dataset.reading} (${done}/${total})`; };

  function put(html) {
    const next = new DOMParser().parseFromString(html, "text/html").getElementById("job-results");
    if (!next) return false;
    const links = [...box.querySelectorAll(".js-job")];
    const open = new Set(links.filter((j) => j.querySelector("details[open]")).map((j) => j.querySelector("h3 a").href));
    const at = document.activeElement;
    const focus = box.contains(at) ? { href: at.href, job: at.closest(".js-job")?.querySelector("h3 a").href, tag: at.tagName } : null;
    const sources = box.querySelector(".js-sources")?.open;
    const fresh = document.importNode(next, true);
    fresh.querySelectorAll(".js-job").forEach((job) => {
      if (open.has(job.querySelector("h3 a").href)) job.querySelector("details").open = true;
    });
    if (sources) fresh.querySelector(".js-sources").open = true;
    box.replaceWith(fresh);
    box = fresh;
    if (focus) {
      const job = [...box.querySelectorAll(".js-job")].find((j) => j.querySelector("h3 a").href === focus.job);
      const target = focus.tag === "SUMMARY"
        ? (job || box).querySelector("summary")
        : [...(job || box).querySelectorAll("a")].find((a) => a.href === focus.href);
      target?.focus({ preventScroll: true });
    }
    return true;
  }

  async function line() {
    while (queue.length) {
      const [source, key] = queue.shift().split("|");
      const url = new URL("/discover/results", location.origin);
      const params = new URLSearchParams(box.querySelector(".js-head a")?.search || page.search);
      params.forEach((value, name) => url.searchParams.set(name, value));
      if (page.searchParams.get("page")) url.searchParams.set("page", page.searchParams.get("page"));
      url.searchParams.set("read", source);
      url.searchParams.set("key", key || "");
      try {
        const answer = await fetch(url, { credentials: "same-origin" });
        if (!answer.ok || !put(await answer.text())) failed++;
      } catch { failed++; }
      done++;
      show();
    }
  }

  show();
  Promise.all([line(), line()]).then(() => {
    status.textContent = failed ? status.dataset.failed : status.dataset.done;
  });
})();
