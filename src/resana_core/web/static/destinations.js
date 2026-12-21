(() => {
  "use strict";

  const page = document.querySelector("[data-destinations]");
  if (!page) return;

  const normalize = (value) => value.trim().toLowerCase().replace(/ي/g, "ی").replace(/ك/g, "ک")
    .replace(/[._\-\s\u200c]+/g, " ");
  const changed = (form) => Array.from(form.querySelectorAll('input[name="event"]'))
    .some((box) => box.checked !== box.defaultChecked);
  const subscriptions = Array.from(page.querySelectorAll("[data-subscriptions]"));
  const changesElsewhere = (saved) => subscriptions.find((form) => form !== saved && changed(form));

  function bindSubscriptions(card) {
    const filter = card.querySelector("[data-event-filter]");
    const form = card.querySelector("[data-subscriptions]");
    const groups = Array.from(card.querySelectorAll("[data-event-group]"), (el) => ({
      el,
      product: normalize(el.dataset.eventGroup + " " + el.querySelector("b").textContent),
      options: Array.from(el.querySelectorAll("[data-event-option]"), (label) => ({
        label,
        box: label.querySelector("input"),
        event: normalize(label.textContent),
      })),
    }));

    function updateSelection() {
      let total = 0;
      for (const group of groups) {
        const count = group.options.filter(({ box }) => box.checked).length;
        group.el.querySelector("[data-group-selected]").textContent = count.toLocaleString(document.documentElement.lang);
        total += count;
      }
      card.querySelector("[data-selected]").textContent = total.toLocaleString(document.documentElement.lang);
      if (!form) return;
      form.querySelector("[data-required]").hidden = total > 0;
      form.querySelector("[data-changed]").hidden = !changed(form);
      form.querySelector('[value="save"]').disabled = total === 0;
    }

    // Searching only changes visibility. Hidden choices still post with the form.
    function search() {
      const query = normalize(filter.value);
      for (const group of groups) {
        const productMatches = group.product.includes(query);
        for (const { label, event } of group.options) {
          label.hidden = !(productMatches || event.includes(query));
        }
        group.el.hidden = !group.options.some(({ label }) => !label.hidden);
        if (query) {
          group.wasOpen ??= group.el.open;
          group.el.open = !group.el.hidden;
        } else if (group.wasOpen !== undefined) {
          group.el.open = group.wasOpen;
          delete group.wasOpen;
        }
      }
      card.querySelector("[data-no-events]").hidden = groups.some(({ el }) => !el.hidden);
    }

    filter.addEventListener("input", search);
    search();
    for (const { el, options } of groups) {
      el.querySelectorAll("[data-bulk]").forEach((button) => {
        button.addEventListener("click", () => {
          for (const { label, box } of options) {
            if (!label.hidden && !box.disabled) box.checked = button.dataset.bulk === "select";
          }
          updateSelection();
        });
      });
    }
    card.addEventListener("change", updateSelection);
    updateSelection();
    if (!form) return;
    form.addEventListener("submit", (event) => {
      const action = event.submitter?.value;
      const test = action === "test";
      const messages = [];
      if (!action || (action === "save" && !form.querySelector("input:checked"))) {
        event.preventDefault();
        return;
      }
      if (test) messages.push(event.submitter.dataset.testConfirm);
      if (changesElsewhere(action === "save" ? form : null)) messages.push(form.dataset.discard);
      if (messages.length && !window.confirm(messages.join("\n\n"))) {
        event.preventDefault();
        return;
      }
      // Keep the submitter enabled until its name and value have been serialized.
      if (form.hasAttribute("aria-busy")) {
        event.preventDefault();
        return;
      }
      form.setAttribute("aria-busy", "true");
    });
    form.querySelector("[data-test-confirm]").disabled = false;
    window.addEventListener("pageshow", () => {
      form.removeAttribute("aria-busy");
      updateSelection();
      search();
    });
  }

  page.querySelectorAll("[data-destination]").forEach(bindSubscriptions);
  page.querySelectorAll("[data-show-target]").forEach((link) => {
    link.addEventListener("click", () => {
      const card = document.getElementById(link.hash.slice(1));
      if (card) {
        card.open = true;
        card.querySelector("summary").focus({ preventScroll: true });
      }
    });
  });

  // The directory and history are already server-filtered to the viewer's role.
  function bindList(input, selector, empty, predicate, counter, choice) {
    if (!input) return;
    const rows = Array.from(page.querySelectorAll(selector), (el) => ({
      el, text: normalize(el.textContent),
    }));
    function filter() {
      const query = normalize(input.value);
      let count = 0;
      for (const { el, text } of rows) {
        el.hidden = !text.includes(query) || !predicate(el);
        if (!el.hidden) count++;
      }
      page.querySelector(empty).hidden = count > 0;
      if (counter) counter.textContent = count.toLocaleString(document.documentElement.lang);
    }
    input.addEventListener("input", filter);
    choice?.addEventListener("change", filter);
    window.addEventListener("pageshow", filter);
    filter();
  }

  const state = page.querySelector("#delivery-state");
  const configured = page.querySelector("#adapter-configured");
  bindList(page.querySelector("#delivery-filter"), "[data-delivery]", "[data-no-deliveries]",
    (row) => !state.value || row.dataset.delivery === state.value, null, state);
  bindList(page.querySelector("#adapter-filter"), "[data-adapter]", "[data-no-adapters]",
    (row) => !configured?.checked || row.dataset.configured === "true",
    page.querySelector("[data-adapter-count]"), configured);

  const refresh = page.querySelector("[data-refresh]");
  if (refresh) {
    refresh.hidden = false;
    refresh.addEventListener("click", (event) => {
      event.preventDefault();
      const dirty = changesElsewhere(null);
      if (dirty && !window.confirm(dirty.dataset.discard)) return;
      location.hash = "delivery-log";
      location.reload();
    });
  }
  page.querySelectorAll("[data-enhance]").forEach((el) => { el.hidden = false; });
})();
