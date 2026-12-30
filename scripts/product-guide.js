(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const data = JSON.parse($("content-data").textContent);
  const query = new URLSearchParams(location.search);
  const lang = ["en", "fa"].includes(query.get("lang")) ? query.get("lang") : data.locale;
  const fa = lang === "fa";
  const t = (en, persian) => fa ? persian : en;
  const local = (row) => row[fa ? 1 : 0];
  const root = document.documentElement;
  root.lang = lang;
  root.dir = fa ? "rtl" : "ltr";
  const num = (n) => n.toLocaleString(lang);
  document.title = data.name[lang] + t(" · Product guide", " · راهنمای محصول");
  $("nav").ariaLabel = t("Guide", "راهنما");
  const make = (tag, text) => {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    return el;
  };
  const marked = (node, on) => node.setAttribute("aria-pressed", String(on));
  const key = (n) => (n < 9 ? num(0) : "") + num(n + 1);
  const save = (name, value) => {
    const url = new URL(location.href);
    if (value === null) url.searchParams.delete(name);
    else url.searchParams.set(name, value);
    try { history.replaceState(null, "", url); } catch {}
  };
  function route(section, item) {
    const url = new URL(data.ref, location.href);
    url.searchParams.set("lang", lang);
    url.searchParams.set("theme", root.dataset.theme);
    if (data.combined || data.suite || data.id === "core") url.searchParams.set("product", data.id);
    url.searchParams.set("section", section);
    if (item) url.searchParams.set("item", item);
    return url.href;
  }
  function switchGuide(id, locale) {
    const url = new URL(location.href);
    if (id !== data.id) { url.search = ""; url.hash = ""; }
    if (data.combined) {
      url.pathname = url.pathname.replace(/[^/]*$/, id + "-" + locale + ".html");
      url.searchParams.delete("lang");
    } else {
      if(data.suite) url.pathname = url.pathname.replace(/[^/]*$/, "guide-"+id+".html");
      url.searchParams.set("lang", locale);
    }
    url.searchParams.set("theme", root.dataset.theme);
    location.assign(url);
  }
  $("language").onclick = () => switchGuide(data.id, t("fa", "en"));
  $("language").ariaLabel = t("فارسی", "English");
  if ($("switch")) {
    const groups = new Map();
    for (const [id, name, group] of data.products) {
      if (!groups.has(group)) {
        const option = make("optgroup");
        option.label = fa ? ({Core:"هسته", Hire:"استخدام", Shared:"مشترک", Talent:"کارجو"}[group] || group) : group;
        groups.set(group, option);
        $("switch").append(option);
      }
      groups.get(group).append(new Option(name[lang], id, false, data.id === id));
    }
    $("switch").onchange = () => switchGuide($("switch").value, lang);
  }
  function theme(light) {
    root.dataset.theme = light ? "light" : "dark";
    // Only decorate documentation links. Never forward guide preferences to the app.
    for (const link of document.querySelectorAll("#return-directory, #step-link[href], #components a, #open-ref[href], #results a, [data-manual-link]")) {
      const url = new URL(link.href);
      url.searchParams.set("theme", root.dataset.theme);
      if (link.id === "return-directory") url.searchParams.set("lang", lang);
      link.href = url.href;
    }
    $("theme").ariaLabel = $("theme").title = light ? t("Use dark mode","حالت تیره") : t("Use light mode","حالت روشن");
  }
  theme(query.get("theme") === "light");
  $("theme").onclick = () => {
    theme(root.dataset.theme !== "light");
    save("theme", root.dataset.theme);
  };

  function diagram(id, labels, pick) {
    const wrapper = $(id);
    const svg = wrapper.querySelector("svg[data-iso]");
    const controls = [...wrapper.querySelectorAll("[data-pin]")];
    const focus = (i) => svg.dispatchEvent(new CustomEvent("iso-focus", {detail: controls[i]?.dataset.pin || null}));
    wrapper.addEventListener("iso-press", e => {
      const index = controls.findIndex(c => c.dataset.pin === e.detail);
      if (index !== -1) pick(index, true);
    });
    wrapper.setAttribute("role", "group");
    wrapper.ariaLabel = labels.join(" · ");
    controls.forEach((node, i) => {
      node.ariaLabel = node.title = num(i + 1) + " · " + labels[i];
      node.textContent = num(i + 1);
      node.onclick = () => pick(i, true);
    });
    return {
      select(i) { controls.forEach((node, j) => marked(node, i === j)); },
      link(node, i) {
        for (const event of ["focus","pointerenter"]) node.addEventListener(event, () => focus(i));
        for (const event of ["blur","pointerleave"]) node.addEventListener(event, () => focus(-1));
      }
    };
  }
  const walk = data.tour.map(item => item[lang]);
  const tabs = [];
  let selectedStep=0, onStep;
  function watchStep(update) {
    onStep=update;
    update(selectedStep);
  }
  function step(i, reveal = false) {
    const [title,...copy] = walk[i];
    const item = data.tour[i];
    tour.select(i);
    tabs.forEach((tab, j) => {
      tab.setAttribute("aria-selected", String(i === j));
      tab.tabIndex = i === j ? 0 : -1;
    });
    $("instructions").setAttribute("aria-labelledby", tabs[i].id);
    $("progress").textContent = t("Step " + num(i+1) + " of 3", "گام " + num(i+1) + " از ۳");
    $("step-name").textContent = title;
    $("step-link").href = route("handbook", item.id);
    $("feature-page").href = "#guide/" + encodeURIComponent(item.id);
    const note = data.chapters.find(ch => ch.id === item.id);
    $("step-note").replaceChildren(make("strong", t("Watch for this", "نکتهٔ کاربردی")), make("p", local(note.tip)));
    const phases = t(["Before you begin","What to do","Check the result"], ["پیش از شروع","مراحل انجام","بررسی نتیجه"]);
    $("step-body").replaceChildren(...copy.map((paragraph,j) => {
      const block = make("div");
      block.append(make("h3", phases[j]), make("p", paragraph));
      return block;
    }));
    selectedStep=i;
    onStep?.(i);
    save("step", item.id);
    if (reveal) {
      tabs[i].focus({preventScroll:true});
      $("steps").scrollIntoView({block:"start"});
    }
  }
  const tour = diagram("drawing", walk.map(item=>item[0]), step);
  $("steps").ariaLabel = t("Walkthrough", "راهنمای گام به گام");
  $("tabs").ariaLabel = $("steps").ariaLabel;
  for (const [i, [title]] of walk.entries()) {
    const tab = make("button");
    tab.id = "action-" + i;
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", "instructions");
    tab.append(make("i", key(i)), make("span", title));
    tab.onclick = () => step(i);
    tab.onkeydown = e => {
      const dir = fa ? -1 : 1;
      const next = {Home:0, End:2, ArrowRight:(i+dir+3)%3, ArrowLeft:(i-dir+3)%3}[e.key];
      if (next === undefined || e.isComposing) return;
      e.preventDefault();
      step(next);
      tabs[next].focus();
    };
    tour.link(tab,i);
    tabs.push(tab);
    $("tabs").append(tab);
  }
  step(Math.max(0, data.tour.findIndex(c => c.id === query.get("step"))));

  const parts = [
    [t("Sign-in and permissions", "ورود و دسترسی"),
     data.id==="core"
       ? t("Core signs users in through OpenID Connect. The selected workspace and the caller’s scopes determine which records and actions they can access.", "ورود در رسانا با OpenID Connect انجام می‌شود. فضای کاری و دسترسی‌های کاربر تعیین می‌کند چه داده‌ها و کارهایی در دسترس اوست.")
       : t("Sign in through Core for a connected workspace. The product checks the signed-in identity and access to the requested record. Local development sign-in is described below.", "برای محیط متصل از رسانا وارد شوید. محصول هویت کاربر و دسترسی او به رکورد درخواستی را بررسی می‌کند. روش ورود در محیط توسعه پایین‌تر آمده است."),
     "scopes", t("Permissions","دسترسی‌ها")],
    [t("Web app and API","برنامه و API"),
     t("The interface calls the product API. Open a route to inspect its parameters, request body and responses. The reference lists " + num(data.api.length) + " operations.",
       "رابط کاربری API محصول را فراخوانی می‌کند. برای دیدن ورودی، بدنهٔ درخواست و پاسخ‌ها یک مسیر را باز کنید. مرجع شامل " + num(data.api.length) + " عملیات است."),
     "api",t("API operations","عملیات API")],
    [local(data.store), local(data.data), "handbook", t("Product handbook","راهنمای محصول")],
    [t("Agent tools and approvals","ابزارها و تأییدها"),
     t("Core gives the assistant tools through MCP. The product enforces permissions. A proposed action can wait for a human decision. Check its receipt before repeating it.",
       "رسانا ابزارهای دستیار را از طریق MCP در اختیارش می‌گذارد. محصول دسترسی را بررسی می‌کند. ممکن است پیشنهادی منتظر تصمیم انسان باشد. پیش از تکرار، رسید آن را ببینید."),
     "tools", t("Agent tools","ابزارهای دستیار")]
  ];
  const systems = [];
  function pickPart(i, reveal=false) {
    schema.select(i);
    systems.forEach(({button, text}, j) => {
      button.setAttribute("aria-expanded", String(j===i));
      text.hidden = j!==i;
    });
    save("part", String(i+1));
    if (reveal) {
      systems[i].button.focus({preventScroll:true});
      if (matchMedia("(max-width:860px)").matches) systems[i].button.scrollIntoView({block:"nearest"});
    }
  }
  const schema = diagram("architecture",parts.map(p=>p[0]),pickPart);
  for (const [i, [title, description,section,action]] of parts.entries()) {
    const box=make("div"),button=make("button"),text=make("p",description), link=make("a",action);
    button.append(make("i",key(i)),make("span",title));
    text.id="part-"+i;
    button.setAttribute("aria-controls",text.id);
    link.href=route(section);
    text.append(link);
    button.onclick=()=>pickPart(i);
    schema.link(button,i);
    systems.push({button,text});
    box.append(button,text);
    $("components").append(box);
  }
  pickPart(/^[1-4]$/.test(query.get("part")) ? Number(query.get("part"))-1 : 0);
  const dialog=$("full");
  dialog.ariaLabel=data.name[lang];
  $("preview").ariaLabel=t("Enlarge screenshot","بزرگ کردن تصویر");
  let invoker;
  for (const trigger of [$("preview"),$("expand")]) {
    trigger.onclick=()=>showImage(trigger, $("preview").querySelector("img").src, data.name[lang]);
  }
  function showImage(trigger, path, label) {
    invoker = trigger;
    dialog.querySelector("strong").textContent = label;
    const image = dialog.querySelector("img");
    image.src = path;
    image.alt = label;
    dialog.ariaLabel = label;
    dialog.showModal();
    $("close").focus();
  }
  $("close").onclick=()=>dialog.close();
  dialog.addEventListener("close",()=>invoker?.focus({preventScroll:true}));
  function instruction(title, note) {
    const node = make("div");
    node.append(make("h3", title), make("p", note));
    $("commands").append(node);
    return node;
  }
  function command(text, target=$("commands"), caption=t("Terminal", "پایانه"), syntax="shell") {
    const box = make("div"), head = make("div"), code = make("pre", text);
    box.className = "command";
    code.dir = "ltr";
    code.tabIndex = 0;
    const copy = t("Copy","کپی"), button = make("button", copy);
    const state = make("span", caption);
    state.setAttribute("role", "status");
    if (syntax !== "shell") {
      box.classList.add("prose-command");
      code.dir = fa ? "rtl" : "ltr";
    }
    button.setAttribute("aria-label", t("Copy ", "کپی ") + caption);
    let reset;
    button.onclick = async () => {
      try {
        await navigator.clipboard.writeText(text);
        state.textContent = t("Copied","کپی شد");
      } catch {
        const selection = getSelection();
        if (selection) {
          const range = document.createRange();
          range.selectNodeContents(code);
          selection.removeAllRanges();
          selection.addRange(range);
        }
        state.textContent = t("Use Ctrl+C or ⌘C","با Ctrl+C یا ⌘C کپی کنید");
      }
      clearTimeout(reset);
      reset = setTimeout(() => state.textContent = caption, 3200);
    };
    head.append(state, button);
    box.append(head, code);
    target.append(box);
    return box;
  }
  // Compare development Compose publications, never scan the reader's computer.
  const compare = $("compare");
  compare.append(new Option(t("This stack only","فقط این محصول"),""));
  for (const [id, name] of data.compare) {
    compare.append(new Option(name[lang],id));
  }
  function ports() {
    const other = data.compare.find(([id])=>id===compare.value);
    const list = other ? data.host_ports.filter(port=>other[2].includes(port)) : data.host_ports;
    const out = $("comparison");
    if (other && !list.length) {
      out.textContent = t("No shared host ports in the documented setup. Check your overrides before starting.",
        "در پیکربندی راهنما، درگاه مشترکی وجود ندارد. تغییرات خود را پیش از اجرا بررسی کنید.");
      return;
    }
    const ports=make("code",list.join(", "));
    ports.dir="ltr";
    out.replaceChildren(other ? t("Host ports in use by both","درگاه‌های مشترک روی میزبان")
      : t("Host ports for this setup","درگاه‌های میزبان در این پیکربندی"),ports);
    if(other) out.append(t("Run these stacks separately or change the host mappings and the corresponding URLs.",
      "محیط‌ها را جداگانه اجرا کنید یا نگاشت درگاه‌های میزبان و نشانی‌های مربوط به آن‌ها را تغییر دهید."));
  }
  compare.onchange=ports;
  ports();
  const account = ["account","jaryan","network"].includes(data.setup);
  const deps = ["Docker", "Compose v2"];
  if (data.run.startsWith("make")) deps.push("Make");
  if (data.setup === "core") deps.push("OpenSSL");
  if (["sourcing","seed"].includes(data.setup) || data.id === "tavan") deps.push("uv");
  instruction(t("Prerequisites","پیش‌نیازها"), deps.join(" · ") + ". " + (account
    ? t("Start Resana Core on port 8080 and register the product’s callback and service client. Keep the client secret in the backend.",
        "رسانا را روی درگاه ۸۰۸۰ اجرا کنید. نشانی بازگشت محصول و سرویس آن را ثبت کنید. کلید سرویس را فقط در سمت سرور نگه دارید.")
    : t("Run one development stack at a time if web, database or sign-in ports overlap.",
        "اگر درگاه‌های وب، پایگاه داده یا ورود یکسان‌اند، هر بار فقط یک محیط توسعه اجرا کنید.")));
  if (account || data.setup === "niroo") {
    if (data.setup !== "jaryan") command("test -f .env || cp .env.example .env");
    if (account) {
      const vars = ["CORE_CLIENT_SECRET","SESSION_SECRET"];
      if (data.id === "vitrin") vars.push("POSTGRES_PASSWORD");
      if (data.id === "tajrobe") vars.push("CALENDAR_FEED_SECRET");
      if (data.id === "separ") vars.push("SEPAR_DATA_KEY");
      const item = instruction(t("Configure the environment","تنظیم محیط"),
        t("Use the secret issued by Core and generate independent random values for the other settings. Keep them out of Git.",
          "کلید سرویس را از رسانا بگیرید و برای بقیهٔ تنظیمات مقادیر تصادفی جداگانه بسازید. این مقادیر را در گیت ثبت نکنید."));
      const keys = make("p");
      keys.dir = "ltr";
      vars.forEach((value,i) => {
        if (i) keys.append(" · ");
        keys.append(make("code",value));
      });
      item.append(keys);
    }
  }
  const notes = {
    core: t("Make stores a local signing secret in var/. Reuse it to preserve local sessions. Start a product separately to use its tools.",
      "دستور راه‌اندازی کلید محلی را در var/ نگه می‌دارد. برای حفظ نشست‌ها کلید را نگه دارید. برای دسترسی به ابزار هر محصول، خود آن را هم راه بیندازید."),
    seed: t("The development target loads sample records after startup. Use a disposable database.",
      "پس از راه‌اندازی، دادهٔ تمرینی بارگذاری می‌شود. یک پایگاه دادهٔ موقت در نظر بگیرید."),
    niroo: t("Development mode allows local sign-in codes. Start with the default rules. Real messaging and model calls need separate configuration.",
      "در حالت توسعه کد ورود محلی در دسترس است. با قواعد پیش‌فرض شروع کنید. ارسال پیام و فراخوانی مدل تنظیمات جداگانه می‌خواهند."),
    sourcing: t("Allow outbound access for the free model catalogue. Provider credentials are configured separately.",
      "برای دریافت فهرست مدل‌های رایگان دسترسی خروجی لازم است. کلیدهای ارائه‌دهندگان را جداگانه تنظیم کنید."),
    bundled: t("Compose runs the development services. Wait for the database, API and web app to finish starting.",
      "سرویس‌های توسعه با کامپوز اجرا می‌شوند. برای آماده شدن پایگاه داده، API و وب صبر کنید."),
    devIdentity: t("The development identity service is for local accounts only. Use Core for a connected workspace.",
      "سرویس هویت توسعه فقط برای حساب‌های محلی است. برای فضای کاری متصل از رسانا استفاده کنید."),
    jaryan: t("Reserve a different PostgreSQL host port from Core. Start the API, source directory and web before enabling delivery workers.",
      "برای پایگاه داده یک درگاه میزبان متفاوت از رسانا انتخاب کنید. ابتدا API، فهرست منابع و وب را راه بیندازید و سپس ارسال را فعال کنید."),
    network: t("Compose joins resana-core_default. Set RESANA_NETWORK if Core uses another Docker network.",
      "کامپوز به شبکهٔ resana-core_default می‌پیوندد. اگر شبکهٔ رسانا متفاوت است RESANA_NETWORK را تنظیم کنید."),
    account: t("Verify that the browser and API can reach the same Core issuer. Keep the backend address accessible inside Compose.",
      "نشانی صادرکنندهٔ هویت را در وب و API یکسان نگه دارید. نشانی داخلی سرویس باید از شبکهٔ کامپوز در دسترس باشد.")
  };
  instruction(t("Project prerequisites","نیازهای این محصول"),local(data.ops.prepare));
  instruction(t("Start the stack","راه‌اندازی"),notes[data.setup]);
  command(data.run);
  const verify = instruction(t("Open the application","باز کردن برنامه"),
    t("Check that the landing page loads. Sign in with a test account before trying the first step above.",
      "نمایش صفحهٔ نخست را بررسی کنید. پیش از اجرای گام اول، با حساب آزمایشی وارد شوید."));
  const port = Number(data.port);
  if (!Number.isInteger(port) || port < 1 || port > 65535) throw new RangeError("Invalid local port");
  const address = "http://localhost:" + port;
  const launch = make("a",address);
  launch.dir = "ltr";
  launch.href = address;
  launch.className = "inline";
  verify.append(launch);

  // Keys match the offline reference viewer. All labels remain text nodes.
  const catalog = {
    handbook: [t("Guides","راهنما"), data.guides.map(([id,en,fa],i) => [id,key(i),t(en,fa),"",en+" "+fa])],
    workflows: [t("Workflows","گردش‌کارها"),data.flows.map(row =>
      [row.id,t("Flow","گردش‌کار"),row.title[lang],row.steps.join(" → "),row.agent+" "+row.id])],
    events: [t("Events","رویدادها"),
      ["publishes","consumes","webhooks"].flatMap((kind,i)=>data[kind].map(name=>[
        kind+" "+name,
        [t("Out","خروجی"),t("In","ورودی"),t("Hook","وب‌هوک")][i],
        name,
        [t("Published event","رویداد منتشرشده"),t("Subscribed event","رویداد دریافتی"),t("Webhook","وب‌هوک")][i],
        kind
      ]))],
    api: ["API",data.api.map(([method,path,summary])=>[method.toLowerCase()+" "+path,method,path,summary])],
    tools: [t("Agent tools","ابزارهای دستیار"),data.tools.map(([kind,name,gated])=>
      [kind+" "+name,kind,name,gated ? t("Requires activation","نیازمند فعال‌سازی") : ""])]
  };
  let active = catalog[query.get("category")]?.[1]?.length && Object.hasOwn(catalog,query.get("category")) ? query.get("category") : "handbook";
  let limit = 8;
  const categories = new Map();
  const search = $("query");
  search.ariaLabel = search.placeholder = t("Search this section","جست‌وجو در این بخش");
  search.value = (query.get("filter") || "").slice(0,180);
  search.maxLength = 180;
  function fold(value) {
    return value.normalize("NFKC").toLowerCase().replace(/[يى]/g,"ی").replace(/ك/g,"ک")
      .replace(/[\u064B-\u065F\u200C\u200D]/g,"").trim();
  }
  function update() {
    const terms = fold(search.value).split(/\s+/);
    const matches = catalog[active][1].filter(row => {
      const haystack = fold(row.join(" "));
      return terms.every(term => haystack.includes(term));
    });
    for (const [name,b] of categories) marked(b,name === active);
    $("open-ref").href = route(active);
    $("reset").hidden = !search.value;
    $("result-count").textContent = num(matches.length)+" "+t(matches.length===1?"result":"results","نتیجه");
    const list = $("results");
    const fragment = document.createDocumentFragment();
    for (const [id, badge,title,summary] of matches.slice(0,limit)) {
      const link = make("a"), kind = make("i",badge), field = make("span");
      link.href = route(active,id);
      kind.dir = "auto";
      if (["api","tools","events"].includes(active)) {
        const technical = make("code",title);
        technical.dir = "ltr";
        field.append(technical);
      } else field.append(make("bdi",title));
      if (summary && summary!==title) {
        const detail=make("small",summary);
        detail.dir="auto";
        field.append(detail);
      }
      const open = make("span", fa?"←":"→");
      open.setAttribute("aria-hidden","true");
      open.className = "navigate";
      link.append(kind,field,open);
      fragment.append(link);
    }
    if (!matches.length) fragment.append(make("p",t("Try a shorter term or switch sections.","عبارت کوتاه‌تری وارد کنید یا بخش دیگری را انتخاب کنید.")));
    list.replaceChildren(fragment);
    $("more").hidden = matches.length<=limit;
  }
  for(const [name,[label,rows]] of Object.entries(catalog)) {
    if (!rows.length) continue;
    const b = make("button",label+" · "+num(rows.length));
    b.onclick = ()=>{
      active=name;
      limit=8;
      save("category",name);
      update();
    };
    categories.set(name,b);
    $("categories").append(b);
  }
  search.oninput=()=>{limit=8;save("filter",search.value||null);update();};
  $("reset").onclick=()=>{search.value="";search.oninput();search.focus();};
  $("more").onclick=()=>{
    const first = limit;
    limit+=12;
    update();
    $("results").children[first]?.focus();
  };
  update();
  renderManual({ $, data, lang, fa, t, local, root, num, make, key, fold, route, command, showImage, catalog, save, watchStep });
})();
