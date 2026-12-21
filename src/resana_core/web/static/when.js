// Date and time fields in the reader's own calendar. The plain field stays in the form and keeps the
// value (2026-12-24, 08:30, 2026-12-24T08:30); without this script it works by itself.
(() => {
  const fa = document.documentElement.lang === "fa";
  const say = fa
    ? { date: "انتخاب تاریخ", time: "انتخاب ساعت", none: "انتخاب کنید", prev: "ماه قبل", next: "ماه بعد", today: "امروز", clear: "پاک کردن", done: "تأیید", hour: "ساعت", minute: "دقیقه" }
    : { date: "Choose a date", time: "Choose a time", none: "Choose", prev: "Previous month", next: "Next month", today: "Today", clear: "Clear", done: "Done", hour: "Hour", minute: "Minute" };
  const DAY = 864e5;
  const cal = fa ? "fa-IR-u-ca-persian" : "en-GB";
  const fmt = (o, l = cal) => new Intl.DateTimeFormat(l, { timeZone: "UTC", ...o });
  const parts = fmt({ year: "numeric", month: "numeric", day: "numeric" }, fa ? "en-u-ca-persian-nu-latn" : "en-u-ca-gregory-nu-latn");
  const monthName = fmt({ month: "long" }), yearName = fmt({ year: "numeric" }), dayName = fmt({ day: "numeric" });
  const year = (day) => (yearName.formatToParts(day).find((p) => p.type === "year") || {}).value;
  const title = { format: (day) => `${monthName.format(day)} ${year(day)}` };
  const short = { format: (day) => `${dayName.format(day)} ${title.format(day)}` };
  const weekday = fmt({ weekday: "narrow" }), weekdayLong = fmt({ weekday: "long" });
  const full = { format: (day) => `${weekdayLong.format(day)} ${short.format(day)}` };
  const num = new Intl.NumberFormat(fa ? "fa-IR" : "en", { useGrouping: false });
  const two = new Intl.NumberFormat(fa ? "fa-IR" : "en", { minimumIntegerDigits: 2 });
  const pad = (n) => String(n).padStart(2, "0");
  const of = (day) => Object.fromEntries(parts.formatToParts(day).map((p) => [p.type, Number(p.value)]));
  const first = (day) => new Date(+day - (of(day).day - 1) * DAY);
  const iso = (day) => day.toISOString().slice(0, 10);
  const plus = (day, n) => new Date(+day + n * DAY);
  const months = (day, n) => {
    // to the same day of another month, or its last day
    const want = of(day).day;
    let start = first(day);
    for (; n > 0; n--) start = first(plus(start, 32));
    for (; n < 0; n++) start = first(plus(start, -1));
    const last = of(plus(first(plus(start, 32)), -1)).day;
    return plus(start, Math.min(want, last) - 1);
  };
  const now = () => { const d = new Date(); return new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate())); };
  const clock = (h, m) => `${two.format(h)}:${two.format(m)}`;

  const make = (tag, attrs = {}, ...kids) => {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined && v !== false) node.setAttribute(k, v === true ? "" : v);
    node.append(...kids);
    return node;
  };
  const ICONS = {
    date: "M8 2v4M16 2v4M3 10h18M5 4h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z",
    time: "M12 6v6l4 2M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20z",
    back: "M15 18l-6-6 6-6", on: "M9 18l6-6-6-6",
  };
  const icon = (name) => {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), path = document.createElementNS(svg.namespaceURI, "path");
    svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true"); svg.setAttribute("class", "ico");
    for (const [k, v] of [["fill", "none"], ["stroke", "currentColor"], ["stroke-width", "2"], ["stroke-linecap", "round"], ["stroke-linejoin", "round"]]) svg.setAttribute(k, v);
    path.setAttribute("d", ICONS[name]); svg.append(path);
    return svg;
  };

  const enhance = (input) => {
    const hasDate = input.type !== "time", hasTime = input.type !== "date";
    const needed = input.required;
    const face = make("span", { class: "when-value" });
    const label = input.getAttribute("aria-label") || (input.labels[0] ? [...input.labels[0].childNodes].filter((n) => n !== input).map((n) => n.textContent).join(" ").trim() : "");
    const button = make("button", { type: "button", class: "input when", "aria-haspopup": "dialog", disabled: input.disabled }, icon(hasDate ? "date" : "time"), face);
    if (input.id) { const id = input.id; input.removeAttribute("id"); button.id = id; }
    input.required = false;
    input.classList.add("when-plain");
    input.before(button);

    const read = () => {
      const [, d, h, m] = /^(\d{4}-\d\d-\d\d)?T?(?:(\d\d):(\d\d))?/.exec(input.value) || [];
      return { day: d ? new Date(d + "T00:00:00Z") : null, h: h === undefined ? null : Number(h), m: m === undefined ? null : Number(m) };
    };
    const show = () => {
      const v = read(), text = [hasDate && v.day && short.format(v.day), hasTime && v.h !== null && clock(v.h, v.m)].filter(Boolean).join(fa ? "، " : ", ");
      face.textContent = text || say.none;
      button.classList.toggle("unset", !text);
      button.setAttribute("aria-label", [label, text || say.none].filter(Boolean).join(": "));
    };
    const write = (v) => {
      const d = hasDate ? v.day && iso(v.day) : "", t = hasTime ? `${pad(v.h ?? 9)}:${pad(v.m ?? 0)}` : "";
      input.value = hasDate && !d ? "" : [d, t].filter(Boolean).join("T");
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
      button.removeAttribute("aria-invalid");
      show();
    };

    const open = () => {
      const box = make("div", { class: "when-box", popover: "auto", role: "dialog", "aria-label": label || (hasDate ? say.date : say.time) });
      let v = read(), at = v.day || now();
      const close = () => box.hidePopover();
      const place = () => {
        const r = button.getBoundingClientRect(), w = box.offsetWidth, h = box.offsetHeight;
        const x = fa ? r.right - w : r.left, below = r.bottom + 6 + h <= innerHeight || r.top < h + 6;
        box.style.left = `${Math.max(8, Math.min(x, innerWidth - w - 8))}px`;
        box.style.top = `${Math.max(8, Math.min(below ? r.bottom + 6 : r.top - h - 6, innerHeight - h - 8))}px`;
      };
      const step = (name, text, go) => { const b = make("button", { type: "button", class: "when-step", "aria-label": text }, icon(name)); b.addEventListener("click", go); return b; };

      const days = () => {
        const start = first(at), begin = plus(start, -((start.getUTCDay() + (fa ? 1 : 6)) % 7)), today = iso(now());
        const grid = make("div", { class: "when-days", role: "grid", "aria-label": title.format(at) });
        const head = make("div", { role: "row" });
        for (let i = 0; i < 7; i++) head.append(make("span", { role: "columnheader", "aria-label": weekdayLong.format(plus(begin, i)) }, weekday.format(plus(begin, i))));
        grid.append(head);
        for (let w = 0; w < 6; w++) {
          const week = make("div", { role: "row" });
          for (let i = 0; i < 7; i++) {
            const day = plus(begin, w * 7 + i), p = of(day), key = iso(day);
            if (i === 0 && w > 3 && (p.month !== of(at).month)) break;
            const cell = make("button", {
              type: "button", tabindex: key === iso(at) ? 0 : -1, "data-day": key, "aria-label": full.format(day),
              "aria-pressed": String(Boolean(v.day) && key === iso(v.day)), "aria-current": key === today ? "date" : null,
              class: [p.month !== of(at).month && "out", (fa ? day.getUTCDay() === 5 : day.getUTCDay() % 6 === 0) && "off"].filter(Boolean).join(" ") || null,
            }, num.format(p.day));
            cell.addEventListener("click", () => { v = { ...v, day }; at = day; write(v); if (hasTime) draw(true); else close(); });
            week.append(make("div", { role: "gridcell" }, cell));
          }
          if (week.childElementCount) grid.append(week);
        }
        grid.addEventListener("keydown", (e) => {
          const side = fa ? -1 : 1;
          const to = { ArrowRight: () => plus(at, side), ArrowLeft: () => plus(at, -side), ArrowDown: () => plus(at, 7), ArrowUp: () => plus(at, -7), PageDown: () => months(at, 1), PageUp: () => months(at, -1), Home: () => first(at), End: () => plus(first(months(at, 1)), -1) }[e.key];
          if (!to) return;
          e.preventDefault(); at = to(); draw(true);
        });
        const move = (n, name) => () => { at = months(at, n); draw(false); box.querySelector(`[aria-label="${name}"]`)?.focus(); };
        return make("div", {}, make("div", { class: "when-head" }, step(fa ? "on" : "back", say.prev, move(-1, say.prev)), make("strong", { "aria-live": "polite" }, title.format(at)), step(fa ? "back" : "on", say.next, move(1, say.next))), grid);
      };
      const times = () => {
        const list = (name, key, values) => {
          const wrap = make("div", { class: `when-list ${key}`, role: "group", "aria-label": name });
          for (const n of values) {
            const b = make("button", { type: "button", "aria-pressed": String(v[key] === n), "aria-label": `${name} ${num.format(n)}` }, two.format(n));
            b.addEventListener("click", () => { v = { ...v, [key]: n, h: key === "h" ? n : v.h ?? 9, m: key === "m" ? n : v.m ?? 0 }; if (hasDate && !v.day) v.day = at; write(v); draw(false); box.querySelector(`.${key} [aria-pressed="true"]`)?.focus(); });
            wrap.append(b);
          }
          return make("div", {}, make("small", { "aria-hidden": "true" }, name), wrap);
        };
        const minutes = [...new Set([...Array(12).keys()].map((n) => n * 5).concat(v.m ?? 0))].sort((a, b) => a - b);
        return make("div", { class: "when-time" }, list(say.hour, "h", [...Array(24).keys()]), list(say.minute, "m", minutes));
      };
      const draw = (focus) => {
        const foot = make("div", { class: "when-foot" });
        if (hasDate) { const b = make("button", { type: "button", class: "btn ghost sm" }, say.today); b.addEventListener("click", () => { at = now(); v = { ...v, day: at }; write(v); draw(true); }); foot.append(b); }
        if (!needed && hasDate) { const b = make("button", { type: "button", class: "btn ghost sm" }, say.clear); b.addEventListener("click", () => { v = { day: null, h: null, m: null }; write(v); close(); }); foot.append(b); }
        const ok = make("button", { type: "button", class: "btn sm" }, say.done); ok.addEventListener("click", close); foot.append(ok);
        box.replaceChildren(...[hasDate && days(), hasTime && times(), foot].filter(Boolean));
        if (box.isConnected && box.matches(":popover-open")) place();
        if (focus) (box.querySelector('.when-days [tabindex="0"]') || box.querySelector('.h [aria-pressed="true"]') || box.querySelector("button"))?.focus();
      };
      box.addEventListener("toggle", (e) => { if (e.newState === "closed") { box.remove(); button.setAttribute("aria-expanded", "false"); if (document.activeElement === document.body) button.focus(); } });
      document.body.append(box);
      draw(false); box.showPopover(); place(); draw(true);
      button.setAttribute("aria-expanded", "true");
    };
    button.setAttribute("aria-expanded", "false");
    button.addEventListener("click", open);
    if (needed) input.form?.addEventListener("submit", (e) => { if (input.value || e.defaultPrevented || input.matches(":disabled")) return; e.preventDefault(); button.setAttribute("aria-invalid", "true"); button.focus(); open(); });
    input.form?.addEventListener("reset", () => setTimeout(show));
    show();
  };

  if (!HTMLElement.prototype.showPopover) return;
  document.querySelectorAll('input[type="date"], input[type="time"], input[type="datetime-local"]').forEach(enhance);
})();
