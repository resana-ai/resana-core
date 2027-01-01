// What an answer looks like: Markdown and tool results as page elements. Everything here comes
// from a model or a product, so it is only ever set as text; no markup, image or script is read.
(() => {
  "use strict";
  const cfg = JSON.parse(document.getElementById("copilot-config").textContent);
  const copy = (en, fa) => (cfg.locale === "fa" ? fa : en);
  const el = (tag, text, cls) => {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  };

  // Only web addresses and this site's own pages become links; the address shows on hover.
  function link(href, text) {
    let url;
    try { url = new URL(href, location.origin); } catch { return null; }
    if (!["https:", "http:"].includes(url.protocol) || url.username || url.password) return null;
    const node = el("a", text || url.href);
    node.href = url.href;
    node.title = url.href;
    node.dir = "auto";
    if (url.origin !== location.origin) {
      node.target = "_blank";
      node.rel = "noopener noreferrer nofollow";
    }
    return node;
  }

  const INLINE = /`([^`\n]+)`|\*\*([^\n]+?)\*\*|\[([^\]\n]{1,200})\]\(([^\s()]{1,2000})\)|(https?:\/\/[^\s<>"'`]+[^\s<>"'`.,;:!?)\]،؛؟»])/g;
  function inline(host, text) {
    let at = 0;
    for (const found of text.matchAll(INLINE)) {
      host.append(text.slice(at, found.index));
      at = found.index + found[0].length;
      const [whole, code, strong, label, href, bare] = found;
      if (code) { const node = el("code", code); node.dir = "ltr"; host.append(node); }
      else if (strong) inline(host.appendChild(el("strong")), strong);
      else host.append((bare ? link(bare) : link(href, label)) || whole);
    }
    host.append(text.slice(at));
    return host;
  }

  const cells = (line) => line.trim().replace(/^\||\|$/g, "").split("|").map((cell) => cell.trim());
  const RULE = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;
  const ITEM = /^\s*(?:([-*•])|([\d۰-۹]{1,3})[.)])\s+(.*)$/;
  const HEAD = /^(#{1,6})\s+(.*)$/;

  function markdown(text) {
    const out = el("div", null, "studio-rich");
    const lines = String(text).replace(/\r\n?/g, "\n").split("\n");
    for (let i = 0; i < lines.length;) {
      const line = lines[i];
      if (!line.trim()) { i++; continue; }
      if (line.trimStart().startsWith("```")) {
        const body = [];
        for (i++; i < lines.length && !lines[i].trimStart().startsWith("```"); i++) body.push(lines[i]);
        i++;
        const pre = el("pre", body.join("\n"), "cp-pre");
        pre.dir = "ltr";
        pre.tabIndex = 0;
        out.append(pre);
        continue;
      }
      if (line.includes("|") && RULE.test(lines[i + 1] || "")) {
        const head = cells(line);
        const rows = [];
        for (i += 2; i < lines.length && lines[i].includes("|") && lines[i].trim(); i++) rows.push(cells(lines[i]));
        out.append(table(head, rows, inline));
        continue;
      }
      const title = HEAD.exec(line);
      if (title) {
        const node = el(title[1].length < 3 ? "h3" : "h4");
        node.dir = "auto";
        out.append(inline(node, title[2]));
        i++;
        continue;
      }
      const item = ITEM.exec(line);
      if (item) {
        const list = el(item[1] ? "ul" : "ol");
        for (let next; i < lines.length && (next = ITEM.exec(lines[i])) && Boolean(next[1]) === Boolean(item[1]); i++) {
          const row = el("li");
          row.dir = "auto";
          list.append(inline(row, next[3]));
        }
        out.append(list);
        continue;
      }
      const quote = /^\s*>\s?/;
      const quoted = quote.test(line);
      const words = [];
      for (; i < lines.length && lines[i].trim() && (!words.length || (quoted === quote.test(lines[i]) && !ITEM.test(lines[i]) && !HEAD.test(lines[i]) && !lines[i].trimStart().startsWith("```"))); i++) words.push(lines[i].replace(quoted ? quote : /^/, ""));
      const node = el(quoted ? "blockquote" : "p");
      node.dir = "auto";
      out.append(inline(node, words.join("\n")));
    }
    return out;
  }

  function table(head, rows, fill = (host, value) => { host.textContent = value; }) {
    const scroll = el("div", null, "studio-table");
    scroll.tabIndex = 0;
    scroll.setAttribute("role", "region");
    scroll.setAttribute("aria-label", copy("Table", "جدول"));
    const node = el("table");
    const top = node.createTHead().insertRow();
    for (const title of head) { const cell = el("th"); cell.scope = "col"; cell.dir = "auto"; fill(cell, title); top.append(cell); }
    const body = node.createTBody();
    for (const values of rows) {
      const row = body.insertRow();
      head.forEach((_, i) => { const cell = row.insertCell(); cell.dir = "auto"; fill(cell, values[i] ?? ""); });
    }
    scroll.append(node);
    return scroll;
  }

  // ---- a tool's result as a table or a list of facts ------------------------------------------

  const NAMES = { kind: "نوع سابقه", path: "مسیر", title: "عنوان", name: "نام", status: "وضعیت", city: "شهر", company: "شرکت", stage: "مرحله", date: "تاریخ", starts_at: "شروع", created_at: "ثبت", updated_at: "به‌روزرسانی", due_at: "مهلت", salary: "حقوق", score: "امتیاز", product: "محصول", note: "یادداشت", url: "لینک", link: "لینک", skills: "مهارت‌ها", role: "نقش", source: "منبع", count: "تعداد", total: "کل", remote: "دورکاری", job_title: "شغل", candidate: "متقاضی", summary: "خلاصه", type: "نوع", price: "قیمت", duration: "مدت" };
  const TRACKER = ["title", "company_name", "stage", "next_action_at", "applied_at"];
  const FIRST = ["title", "name", "job_title", "candidate", "company", "kind", "status", "stage", "city", "starts_at", "date", "salary", "score", "url", "link"];
  const HIDDEN = /(^|_)(ids?|uuid|refs?|tokens?|keys?|cursor|hash|secrets?|credentials?|password|signature|authorization|cookies?|bearer|apikey|accesstoken|refreshtoken|privatekey|clientsecret)($|_)/i;
  function hidden(key) {
    const parts = key.normalize("NFKC").replace(/([A-Z]+)([A-Z][a-z])/g, "$1_$2")
      .replace(/([a-z0-9])([A-Z])/g, "$1_$2").replace(/[^a-z0-9]+/gi,"_");
    return HIDDEN.test(parts) || ["__proto__","constructor","prototype"].includes(key);
  }
  const nameOf = (key) => {
    if (key === "company_name") return copy("Company", "شرکت");
    if (key === "next_action_at") return copy("Next action", "اقدام بعدی");
    if (key === "applied_at") return copy("Applied", "زمان درخواست");
    const name = key.replaceAll("_", " ");
    const english = key === "kind" ? "Record type" : name
      .replace(/^[a-z]/, c => c.toUpperCase())
      .replace(/\b(?:url|api|ai|mcp|csv|pdf|sms|otp)\b/gi, word => word.toUpperCase());
    return copy(english, Object.hasOwn(NAMES,key) ? NAMES[key] : name);
  };
  const kinds = {
    session: copy("Session", "جلسه"), question: copy("Question", "پرسش"),
    mentor: copy("Mentor", "منتور"), case: copy("Case", "پرونده"),
    lawyer: copy("Lawyer", "وکیل"), resume: copy("Résumé", "رزومه"),
    role: copy("Role", "نقش"), job: copy("Job", "فرصت شغلی"),
    interview: copy("Interview", "مصاحبه"), application: copy("Application", "درخواست شغلی"),
    contract: copy("Contract", "قرارداد"), booking: copy("Booking", "رزرو"),
    offer: copy("Offer", "پیشنهاد شغلی"), document: copy("Document", "سند"),
  };
  const plain = (value) => value == null || typeof value !== "object";
  const DATE = /^\d{4}-\d\d-\d\dT\d\d:\d\d/;
  function shown(value, key) {
    if (key === "kind" && typeof value === "string" && Object.hasOwn(kinds, value)) return kinds[value];
    if (value == null || value === "") return "—";
    if (typeof value === "boolean") return value ? copy("Yes", "بله") : copy("No", "خیر");
    if (typeof value === "number") return value.toLocaleString(cfg.locale);
    if (Array.isArray(value)) return value.filter(plain).map(shown).join(copy(", ", "، "));
    if (DATE.test(value) && !Number.isNaN(Date.parse(value))) return new Intl.DateTimeFormat(cfg.locale === "fa" ? "fa-IR" : "en-GB", { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
    return String(value);
  }
  function put(host, value, key) {
    const address = typeof value === "string" && /^(https?:\/\/|\/(?!\/))\S+$/.test(value) && link(value, copy("Open", "باز کردن"));
    if (address) host.replaceChildren(address);
    else if (typeof value === "string" && DATE.test(value) && Number.isFinite(Date.parse(value))) {
      const time = el("time", shown(value, key));
      time.dateTime = value;
      host.replaceChildren(time);
    } else host.textContent = shown(value, key).slice(0, 300);
  }

  // the longest list of records in the result, wherever the product put it
  function records(value, depth = 0) {
    if (Array.isArray(value)) return value.length && value.every((v) => v && typeof v === "object" && !Array.isArray(v)) ? value : null;
    if (!value || typeof value !== "object" || depth > 2) return null;
    return Object.entries(value).filter(([k]) => !hidden(k)).map(([, v]) => records(v, depth + 1)).filter(Boolean).sort((a, b) => b.length - a.length)[0] || null;
  }
  function columns(rows) {
    const usable = (key) => !hidden(key) && rows.some((r) => r[key] != null && r[key] !== "" && (plain(r[key]) || (Array.isArray(r[key]) && r[key].length && r[key].every(plain))));
    const keys = [...new Set(rows.flatMap(Object.keys))].filter(usable);
    // Keep the follow-up visible even when the posting has several other dates.
    const priority = keys.includes("next_action_at") ? [...TRACKER, ...FIRST] : FIRST;
    const rank = (key) => (priority.includes(key) ? priority.indexOf(key) : priority.length);
    return keys.sort((a, b) => rank(a) - rank(b)).slice(0, 5);
  }
  // A cell that starts like a formula would run in a spreadsheet; a quote makes it text.
  const csvCell = (value) => {
    const text = String(value == null ? "" : typeof value === "object" ? JSON.stringify(value) : value);
    return '"' + (typeof value === "string" && /^(?:[\t\r\n]|[\s\u200b-\u200f\ufeff]*[=+\-@＝＋－＠])/.test(text) ? "'" : "") + text.replaceAll('"', '""') + '"';
  };
  const csv = (keys, rows) => "\ufeff" + [keys, ...rows.map((r) => keys.map((k) => r[k]))].map((row) => row.map(csvCell).join(",")).join("\r\n");

  function save(name, type, content) {
    const url = URL.createObjectURL(new Blob([content], { type }));
    const node = el("a");
    node.href = url;
    node.download = name;
    node.click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  }
  function button(text, onclick) {
    const node = el("button", text, "studio-act");
    node.type = "button";
    node.addEventListener("click", onclick);
    return node;
  }

  const SHOWN = 8;
  const normalized = value => String(value).normalize("NFKC").toLocaleLowerCase(cfg.locale)
    .replace(/[۰-۹٠-٩]/g, c => String(c.charCodeAt(0) & 15))
    .replace(/[يى]/g,"ی").replace(/ك/g,"ک").replace(/[\u064B-\u065F\u0670]/g,"")
    .replace(/[\s\u200c\u200d]+/g," ").trim();
  function explorer(rows, keys, partial) {
    // Selection is local to the card. Two records with the same name are independent.
    const box = el("div", null, "studio-result rw-records");
    box.dataset.widget = "records";
    const search = el("input", null, "input");
    search.type = "search";
    search.dir = "auto";
    search.placeholder = copy("Search these results", "جست‌وجو در این نتایج");
    search.setAttribute("aria-label", search.placeholder);
    search.maxLength = 120;
    const facet = keys.find(k => ["status","stage","city","product","company","type","kind","source"].includes(k) &&
      new Set(rows.map(r=>r[k]).filter(v=>typeof v==="string" && v.trim())).size > 1);
    const filter = el("select", null, "input");
    if (facet) {
      filter.setAttribute("aria-label", nameOf(facet));
      const option = (value,label) => {
        const o=el("option", label);
        o.value=value;
        filter.append(o);
      };
      option("",copy("All","همهٔ موارد")+" · "+nameOf(facet));
      for (const value of new Set(rows.map(r => r[facet]))) {
        if (typeof value === "string" && value.trim()) option(value, shown(value, facet).slice(0,70));
      }
    }
    const selected = new Set();
    const count = el("span", "", "faint");
    count.setAttribute("role","status");
    const grid = el("div", null, "rw-grid");
    const empty = el("p", copy("No matching rows. Try a shorter search or clear the filters.","ردیفی پیدا نشد. عبارت کوتاه‌تری بنویسید یا فیلترها را پاک کنید."),"rw-note");
    const inputs = el("div",null,"rw-inputs");
    inputs.append(search);
    if (facet) inputs.append(filter);
    let pickedOnly = false, expanded = false, order = null, descending = false, current = [];
    const reset = button(copy("Clear","پاک کردن"), () => {
      selected.clear();
      pickedOnly = expanded = descending = false;
      order = null;
      search.value = filter.value = "";
      render();
      search.focus();
    });
    reset.dataset.reset="";
    const picked = button("", () => {
      pickedOnly = !pickedOnly;
      expanded = false;
      render();
    });
    picked.dataset.picked="";
    const more = button(copy("Show all", "نمایش همه"), () => {
      expanded = !expanded;
      render();
    });
    const download = button(copy("Download CSV", "دریافت برای اکسل"), () => {
      if (current.length) save("resana.csv","text/csv;charset=utf-8",csv(keys, current));
    });
    download.dataset.export="";
    const bar = el("div",null,"studio-acts rw-table-actions");
    bar.append(picked, reset, count, more, download);
    const collator = new Intl.Collator(cfg.locale, {numeric:true,sensitivity:"base"});
    const title = keys[0];
    const pickedLabel = copy("Selected", "انتخاب‌شده");
    const allLabel = copy("Back to search","بازگشت به جست‌وجو");
    const updateSelection = () => {
      picked.textContent = pickedOnly ? allLabel : pickedLabel + " · " + selected.size.toLocaleString(cfg.locale);
      search.hidden = filter.hidden = pickedOnly;
      inputs.hidden = pickedOnly;
      picked.disabled = !selected.size && !pickedOnly;
      picked.setAttribute("aria-pressed",String(pickedOnly));
    };
    function render() {
      const q=normalized(search.value);
      const filtered=rows.filter(row => pickedOnly ? selected.has(row) :
        (!facet || !filter.value || row[facet] === filter.value) && (!q || keys.some(k =>
          normalized(shown(row[k], k)).includes(q) ||
          (k === "kind" && typeof row[k] === "string" && normalized(row[k]).includes(q)))));
      if (order) filtered.sort((a,b) => {
        const x=a[order], y=b[order];
        const emptyX = x == null || x === "", emptyY = y == null || y === "";
        if (emptyX || emptyY) return Number(emptyX) - Number(emptyY);
        const instants = typeof x === "string" && typeof y === "string" && DATE.test(x) && DATE.test(y)
          ? Date.parse(x) - Date.parse(y) : NaN;
        const delta = Number.isFinite(instants) ? instants
          : typeof x==="number" && typeof y==="number" ? x-y : collator.compare(
          order === "kind" ? shown(x,order) : String(x), order === "kind" ? shown(y,order) : String(y));
        return descending ? -delta : delta;
      });
      current=filtered;
      search.disabled = filter.disabled = pickedOnly;
      const shownRows=expanded ? filtered : filtered.slice(0,SHOWN);
      const view=table(["",...keys.map(nameOf)],shownRows.map(row=>["",...keys.map(k=>row[k])]),
        (cell, value) => put(cell, value, keys[cell.cellIndex - 1]));
      // Keep explicit table semantics in the stacked narrow view, including WebKit.
      view.querySelector("table").setAttribute("role","table");
      for (const [query,role] of [["thead,tbody","rowgroup"],["tr","row"],["th","columnheader"],["td","cell"]]) {
        view.querySelectorAll(query).forEach(el=>el.setAttribute("role",role));
      }
      const headers=view.querySelectorAll("th");
      headers[0].textContent=copy("Pick","گزینش");
      keys.forEach((key,i)=>{
        const col=headers[i+1];
        const sort = button(nameOf(key), () => {
          descending = order===key && !descending;
          order=key;
          render();
          grid.querySelectorAll("[data-order]")[i].focus({preventScroll:true});
        });
        sort.dataset.order=key;
        const arrow=el("span", order===key ? (descending ? " ↓" : " ↑") : " ↕");
        arrow.setAttribute("aria-hidden","true");
        sort.append(arrow);
        col.replaceChildren(sort);
        if(order===key) col.setAttribute("aria-sort", descending ? "descending" : "ascending");
      });
      view.querySelectorAll("tbody tr").forEach((tr,i)=>{
        const row=shownRows[i];
        keys.forEach((key,idx)=>{
          const label=el("span", nameOf(key),"rw-key");
          label.setAttribute("aria-hidden","true");
          const cell = tr.cells[idx+1];
          cell.prepend(label);
          const destination = cell.querySelector("a");
          if (destination) {
            const record = shown(row[title], title).slice(0,100);
            destination.setAttribute("aria-label", [destination.textContent, record, nameOf(key)].join(" · "));
          }
        });
        const field=el("input");
        field.type="checkbox";
        field.checked=selected.has(row);
        const label=el("label");
        field.setAttribute("aria-label", copy("Select row ","انتخاب ردیف ")+(i+1).toLocaleString(cfg.locale)+" · "+shown(row[title], title).slice(0,100));
        label.append(field);
        tr.cells[0].removeAttribute("dir"); // Keep the selection rail on the table's start edge.
        tr.cells[0].replaceChildren(label);
        tr.dataset.checked=String(field.checked);
        field.addEventListener("change",()=>{
          if(field.checked) selected.add(row); else selected.delete(row);
          tr.dataset.checked=String(field.checked);
          if (pickedOnly) {
            if (!selected.size) pickedOnly=false;
            render();
            const options = grid.querySelectorAll("tbody input");
            const next = options[Math.min(i,options.length-1)];
            (pickedOnly && next ? next : search).focus({preventScroll:true});
          } else updateSelection();
        });
      });
      updateSelection();
      grid.replaceChildren(view);
      count.textContent = filtered.length.toLocaleString(cfg.locale) + copy(" of "," از ") + rows.length.toLocaleString(cfg.locale);
      empty.hidden=filtered.length!==0;
      download.disabled=!filtered.length;
      more.hidden=filtered.length<=SHOWN;
      more.textContent = expanded ? copy("Show fewer","نمایش کمتر") : copy("Show all","نمایش همه");
    }
    search.addEventListener("input",()=>{expanded=false;render();});
    filter.addEventListener("change",()=>{expanded=false;render();});
    box.append(inputs,bar,empty,grid);
    if (partial) box.append(el("p",copy("Only the returned page is available here.","فقط ردیف‌های همین صفحه در دسترس هستند."),"rw-note"));
    render();
    return box;
  }
  // Only first-party, complete read receipts may identify the size of a search.
  // The ordinary counter and local filters still describe just this page.
  function matched(value, receipt, rows) {
    if (!receipt || receipt.status !== "ok" || receipt.tool_class !== "read" ||
        !["vitrin.search_records", "separ.search_records", "separ.find_lawyers",
          "tajrobe.search_records", "tajrobe.find_mentors"].includes(receipt.tool)) return null;
    const outcome = receipt.outcome;
    if (outcome?.status !== "ok" || outcome.result !== value || outcome.cut || outcome.truncated ||
        value?.cut || value?.truncated || !Number.isSafeInteger(value?.total)) return null;
    const page = receipt.tool === "tajrobe.find_mentors" ? value.mentors : value.items;
    if (rows !== page || value.total < rows.length) return null;
    const n = value.total.toLocaleString(cfg.locale);
    const here = rows.length.toLocaleString(cfg.locale);
    const label = value.total === 1 ? copy("1 match", "۱ نتیجه") : copy(n + " matches", n + " نتیجه");
    const note = el("p", label + (value.total > rows.length
      ? copy(" · " + here + " returned on this page", " · " + here + " مورد در این صفحه") : ""), "rw-note");
    note.dataset.searchTotal = String(value.total);
    return note;
  }
  function result(value, receipt = null) {
    const rows = records(value);
    const keys = rows && columns(rows);
    if (keys?.length) {
      const total = matched(value, receipt, rows);
      const partial = Boolean(value?.next_cursor || value?.truncated || value?.cut || value?.more_roles ||
        (total && value.total > rows.length));
      // A scalar in one result does not make nested data in another result exportable.
      // Give search, selection and CSV the same fields and flat values the table can show.
      const visible = rows.map(row => Object.fromEntries(keys.map(key => {
        const v = Object.hasOwn(row, key) ? row[key] : null;
        return [key, Array.isArray(v) ? v.filter(plain) : plain(v) ? v : null];
      })));
      const box = explorer(visible, keys, partial);
      if (total) box.prepend(total);
      return box;
    }
    if (!value || typeof value !== "object" || Array.isArray(value)) return null;
    const facts = Object.entries(value).filter(([k, v]) => !hidden(k) && plain(v) && v != null && v !== "").slice(0, 8);
    if (!facts.length) return null;
    const list = el("dl", null, "studio-result cp-metrics");
    for (const [key, v] of facts) {
      const pair = el("div");
      const dd = el("dd");
      dd.dir = "auto";
      put(dd, v, key);
      pair.append(el("dt", nameOf(key)), dd);
      list.append(pair);
    }
    return list;
  }

  window.resanaRich = { markdown, result, save, button, copy };
})();
