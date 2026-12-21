// The message box: "/" lists workflows, saved prompts and commands, "@" lists products and the
// workspace's own records, and text, PDF and Word files can be added (Core reads the last two and keeps nothing). Nothing is sent before the person sends it.
(() => {
  "use strict";
  const { copy, button } = window.resanaRich;
  const LIMIT = 20000;
  const FILE_LIMIT = 12000;
  const TEXT = /\.(txt|md|markdown|csv|tsv|json|srt|vtt|log)$/i;
  const PAPER = /\.(pdf|docx)$/i;
  const OPEN = "\n\n--- ";
  const END = "\n--- end of file ---";

  // A message with files, back into what the person wrote and the files under it.
  function split(message) {
    const files = [];
    const own = String(message).replace(/\n\n--- file: ([^\n]{1,200}) ---\n([\s\S]*?)\n--- end of file ---/g, (_, name, text) => {
      files.push({ name, text });
      return "";
    });
    return { own, files };
  }

  function compose(area, source) {
    const form = area.form;
    const id = area.id + "-menu";
    const menu = document.createElement("div");
    menu.id = id;
    menu.className = "studio-menu";
    menu.setAttribute("role", "listbox");
    menu.hidden = true;
    const tray = document.createElement("div");
    tray.className = "studio-files";
    const note = document.createElement("p");
    note.className = "studio-note";
    note.setAttribute("role", "status");
    const notice = document.createElement("p");
    notice.className = "studio-notice";
    notice.hidden = true;
    notice.id = area.id + "-file-notice";
    notice.setAttribute("aria-live", "polite");
    const mode = document.createElement("label");
    mode.className = "studio-file-mode";
    mode.hidden = true;
    const review = document.createElement("input");
    review.type = "checkbox";
    review.checked = true;
    review.setAttribute("aria-describedby", notice.id);
    function describeReview() {
      notice.textContent = review.checked ? copy(
        "The AI model receives the text. This review skips earlier messages and saved memories.",
        "هوش مصنوعی متن فایل‌ها را می‌خواند. پیام‌های قبلی و یادداشت‌های ذخیره‌شده در این بررسی استفاده نمی‌شوند."
      ) : copy(
        "The AI model receives the text and can use connected tools. Remove information it should not see.",
        "هوش مصنوعی متن فایل‌ها را می‌خواند و می‌تواند از ابزارهای متصل استفاده کند. اطلاعات محرمانه را حذف کنید."
      );
      notice.textContent += " " + copy(
        "Chat history keeps the text. Company managers can read shared hiring conversations.",
        "متن در تاریخچه می‌ماند. مدیران شرکت می‌توانند گفت‌وگوهای مشترک استخدام را بخوانند."
      );
    }
    review.addEventListener("change", describeReview);
    mode.append(review, copy("Answer without tools for this message", "برای این پیام بدون ابزار پاسخ بده"));
    const picker = document.createElement("input");
    picker.type = "file";
    picker.multiple = true;
    picker.accept = ".pdf,.docx,.txt,.md,.csv,.tsv,.json,.srt,.vtt,.log";
    picker.hidden = true;
    const bar = document.createElement("div");
    bar.className = "studio-acts";
    let files = [];
    let generation = 0;
    let serial = Promise.resolve();
    let inFlight = 0;
    let written = 0;
    let items = [];
    let active = 0;
    let asked = 0;

    area.setAttribute("aria-autocomplete", "list");
    area.setAttribute("aria-controls", id);

    const say = (text) => { note.textContent = text; };
    function drawFiles() {
      notice.hidden = !files.length;
      if (area.id === "cp-message") {
        area.required = !files.length && !document.getElementById("cp-playbook").value;
      }
      mode.hidden = !files.length;
      if (!files.length) review.checked = true;
      else describeReview();
      tray.replaceChildren(...files.map((file) => {
        const chip = document.createElement("span");
        const name = document.createElement("bdi");
        name.textContent = file.name;
        const drop = button("×", () => { files = files.filter((f) => f !== file); drawFiles(); area.focus(); });
        drop.setAttribute("aria-label", copy("Remove ", "حذف ") + file.name);
        chip.append(name, drop);
        return chip;
      }));
    }
    // A document can finish parsing after the owner opens a different thread.
    // Serialize batches so two quick drops cannot bypass the three-file limit.
    function add(list) {
      if (!list.length) return;
      const ticket = generation;
      inFlight++;
      form.setAttribute("aria-busy", "true");
      serial = serial.then(() => readBatch(list, ticket)).catch((error) => {
        if (ticket === generation) say(error.message);
      }).finally(() => {
        if (ticket === generation && --inFlight === 0) form.removeAttribute("aria-busy");
      });
    }
    async function readBatch(list, ticket) {
      if (ticket !== generation) return;
      say("");
      for (const file of list) {
        const paper = PAPER.test(file.name);
        if (!paper && !TEXT.test(file.name)) { say(copy("PDF, Word (DOCX) and text files can be added here.", "اینجا فایل PDF، ورد (DOCX) و متنی اضافه می‌شود.")); continue; }
        if (files.length >= 3) { say(copy("Three files at most.", "حداکثر سه فایل.")); break; }
        if (file.size > (paper ? 5_000_000 : 1_000_000)) { say(paper ? copy("The file is larger than 5 MB.", "فایل بزرگ‌تر از ۵ مگابایت است.") : copy("The file is larger than 1 MB.", "فایل بزرگ‌تر از ۱ مگابایت است.")); continue; }
        // a line that looks like our own divider must not end the file early
        let raw;
        let cut = false;
        if (paper) {
          say(copy(`Reading ${file.name}…`, `در حال خواندن ${file.name}…`));
          try {
            const read = await source.read(file);
            if (ticket !== generation) return;
            raw = read.text;
            cut = read.truncated;
          } catch (error) {
            if (ticket !== generation) return;
            say(error.message);
            continue;
          }
          say("");
          if (!raw.trim()) { say(copy("This file holds pictures of pages, not text. Add a version with text.", "این فایل فقط عکس صفحه است و متن ندارد. نسخهٔ متنی‌اش را اضافه کنید.")); continue; }
        } else {
          raw = await file.text();
          if (ticket !== generation) return;
        }
        const text = raw.replace(/\u0000/g, "").replace(/^--- /gm, "- - ").trim();
        if (!text) { say(copy("The file is empty.", "فایل خالی است.")); continue; }
        if (cut || text.length > FILE_LIMIT) say(copy(`Only the first ${FILE_LIMIT.toLocaleString("en")} characters of ${file.name} are used.`, `فقط ${FILE_LIMIT.toLocaleString("fa")} کاراکتر اول ${file.name} به کار می‌رود.`));
        review.checked = true;
        files.push({ name: file.name.replace(/[\r\n]|---/g, " ").slice(0, 200), text: text.slice(0, FILE_LIMIT) });
      }
      drawFiles();
    }
    picker.addEventListener("change", () => { add([...picker.files]); picker.value = ""; });
    form.addEventListener("dragover", (event) => { if (event.dataTransfer?.types.includes("Files")) event.preventDefault(); });
    form.addEventListener("drop", (event) => {
      if (!event.dataTransfer?.files.length) return;
      event.preventDefault();
      add([...event.dataTransfer.files]);
    });

    // ---- the menu -----------------------------------------------------------------------------
    // "/" only at the very start; "@" at the start of any word
    function trigger() {
      const before = area.value.slice(0, area.selectionStart);
      const slash = /^\/([^\n]{0,60})$/.exec(before);
      if (slash) return { kind: "/", word: slash[1], from: 0 };
      const at = /(?:^|\s)@([^\s@]{0,40})$/.exec(before);
      return at ? { kind: "@", word: at[1], from: before.length - at[1].length - 1 } : null;
    }
    function close() {
      asked++;
      menu.hidden = true;
      items = [];
      area.removeAttribute("aria-activedescendant");
    }
    function mark(index) {
      active = (index + items.length) % items.length;
      [...menu.querySelectorAll("[role=option]")].forEach((node, i) => {
        node.setAttribute("aria-selected", String(i === active));
        if (i === active) { area.setAttribute("aria-activedescendant", node.id); node.scrollIntoView({ block: "nearest" }); }
      });
    }
    function draw(found) {
      items = found;
      menu.hidden = !items.length;
      if (!items.length) { area.removeAttribute("aria-activedescendant"); return; }
      let group;
      const nodes = [];
      items.forEach((item, i) => {
        if (item.group !== group) {
          group = item.group;
          const head = document.createElement("small");
          head.textContent = group;
          head.setAttribute("role", "presentation");
          nodes.push(head);
        }
        const node = document.createElement("div");
        node.id = `${id}-${i}`;
        node.setAttribute("role", "option");
        const title = document.createElement("bdi");
        title.textContent = item.title;
        node.append(title);
        if (item.note) { const more = document.createElement("span"); more.textContent = item.note; node.append(more); }
        node.addEventListener("mousedown", (event) => { event.preventDefault(); pick(i); });
        nodes.push(node);
      });
      menu.replaceChildren(...nodes);
      mark(0);
    }
    function pick(index) {
      const item = items[index];
      const now = trigger();
      if (!item || !now) return close();
      const end = area.selectionStart;
      const text = item.insert ? item.insert + " " : "";
      area.setRangeText(text, now.from, end, "end");
      close();
      area.focus();
      item.run?.(area);
    }
    async function look() {
      const now = trigger();
      if (!now) return close();
      const mine = ++asked;
      const found = await source(now.kind, now.word.trim(), area).catch(() => []);
      if (mine === asked) draw(found);
    }
    let timer;
    area.addEventListener("input", () => { written++; clearTimeout(timer); say(""); timer = setTimeout(look, 140); });
    area.addEventListener("blur", close);
    area.addEventListener("keydown", (event) => {
      if (menu.hidden || event.isComposing || event.keyCode === 229) return;
      const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
      if (step) mark(active + step);
      else if (event.key === "Enter" || event.key === "Tab") pick(active);
      else if (event.key === "Escape") close();
      else return;
      event.preventDefault();
      event.stopImmediatePropagation(); // Enter chooses here; it does not send
    });

    const insert = (mark) => () => {
      if (mark === "/" && area.value.trim()) return say(copy("Workflows start from an empty message.", "کارهای آماده را وقتی کادر پیام خالی است انتخاب کنید."));
      if (mark === "/") area.value = "";
      else if (/\S$/.test(area.value.slice(0, area.selectionStart))) mark = " @";
      area.focus();
      area.setRangeText(mark, area.selectionStart, area.selectionEnd, "end");
      look();
    };
    function control(label, shape, run) {
      const action = button("", run);
      action.setAttribute("aria-label", label);
      action.title = label;
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("viewBox", "0 0 24 24");
      svg.setAttribute("aria-hidden", "true");
      const path = document.createElementNS(svg.namespaceURI, "path");
      path.setAttribute("d", shape);
      svg.append(path);
      const caption = document.createElement("span");
      caption.textContent = label;
      action.append(svg, caption);
      return action;
    }
    bar.classList.add("composer-tools");
    bar.append(
      control(copy("Add a file", "افزودن فایل"),
        "M19 12 11 20a5 5 0 0 1-7-7l9-9a4 4 0 0 1 6 6l-9 9a2.5 2.5 0 0 1-3.5-3.5l8-8",
        () => picker.click()),
      control(copy("/ Workflows", "/ کارهای آماده"),
        "M3 4h7v6H3z M14 14h7v6h-7z M7 10v5a2 2 0 0 0 2 2h5", insert("/")),
      control(copy("@ Products and records", "@ محصول و مورد"),
        "M16 8v6a3 3 0 0 0 6 0v-2a10 10 0 1 0-4 8 M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0", insert("@")),
    );
    area.before(menu);
    area.after(tray, notice, mode, note, bar, picker);

    return {
      // A successful send can arrive after the person has begun the next message.
      // Only retire the files submitted in this request, by object identity.
      acknowledgement() {
        const batch = new Set(files);
        const text = area.value;
        const stamp = written;
        const current = generation;
        return () => {
          if (current !== generation) return;
          if (written === stamp && area.value === text) {
            area.value = "";
            clearTimeout(timer);
            close();
          }
          files = files.filter(file => !batch.has(file));
          drawFiles();
          if (!this.drafting) say("");
        };
      },
      get drafting() { return !!(area.value || files.length || inFlight); },
      saved() {
        say(copy("Sent. Your next message is still a draft.", "پیام فرستاده شد. پیام بعدی هنوز پیش‌نویس است."));
      },
      get hasFiles() { return files.length > 0; },
      get answerOnly() { return files.length > 0 && review.checked; },
      message() {
        if (inFlight) throw new Error(copy(
          "Wait for the files to finish loading, then send your message.",
          "پس از آماده شدن فایل‌ها، پیام را بفرستید."
        ));
        const text = area.value.trim();
        const whole = text + files.map((f) => `${OPEN}file: ${f.name} ---\n${f.text}${END}`).join("");
        if (whole.length > LIMIT) throw new Error(copy("The message and its files are too long together. Remove a file.", "پیام و فایل‌ها با هم خیلی بلند شده‌اند. یک فایل را حذف کنید."));
        return whole;
      },
      clear() {
        generation++;
        serial = Promise.resolve();
        inFlight = 0;
        clearTimeout(timer);
        form.removeAttribute("aria-busy");
        files = [];
        picker.value = "";
        drawFiles();
        say("");
        close();
      },
    };
  }

  window.resanaCompose = { compose, split };
})();
