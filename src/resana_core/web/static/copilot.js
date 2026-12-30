// Copilot: a Resana OIDC client in the browser. It signs in with the authorization code flow and
// PKCE (client "resana-copilot"), then works only through the Platform API with the access token:
// /me/orgs, /agents/definitions, /agents/runs (and its SSE stream), /approvals. Nothing here
// trusts data it shows: every value from the API is set as text, never as markup.
(() => {
  "use strict";

  const root = document.getElementById("copilot");
  const configNode = document.getElementById("copilot-config");
  if (!root || !configNode) return;
  const cfg = JSON.parse(configNode.textContent);
  const messages = cfg.messages || {};
  const session = window.sessionStorage;
  const TOKEN = "resana.copilot.token";
  const PKCE = "resana.copilot.pkce";
  const ORG = "resana.copilot.org";
  const ACTIVE = ["queued", "running", "awaiting_approval"];
  const OUTCOME_TONE = { ok: "green", pending_approval: "amber", skipped: "", denied: "red", rejected: "red", error: "red", unknown: "amber" };
  const RUN_TONE = { queued: "", running: "sky", awaiting_approval: "amber", succeeded: "green", failed: "red", cancelled: "", budget_exhausted: "red" };
  const CLASS_TONE = { read: "", write: "sky", outward: "amber", critical: "red" };

  // decided: approval id -> its run, so a list fetched before a decision cannot bring its form back
  const state = { orgs: [], org: null, agents: new Map(), run: null, lastSeq: 0, stream: null, focus: null, decided: new Map() };

  class Redirecting extends Error {}

  function t(key, values) {
    let text = messages[key] ?? key;
    for (const [name, value] of Object.entries(values || {})) text = text.replaceAll(`{${name}}`, String(value));
    return text;
  }

  function el(tag, props, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props || {})) {
      if (value === undefined || value === null || value === false) continue;
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key === "dataset") Object.assign(node.dataset, value);
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value === true ? "" : value);
    }
    for (const child of children.flat()) {
      if (child === undefined || child === null || child === false) continue;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return node;
  }

  const $ = (id) => document.getElementById(id);
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const when = (iso) => (iso ? new Intl.DateTimeFormat(cfg.locale === "fa" ? "fa-IR" : "en-GB", { dateStyle: "medium", timeStyle: "short" }).format(new Date(iso)) : "");
  const badge = (text, tone) => el("span", { class: `badge ${tone || ""}`.trim(), text });

  function showError(message) {
    const box = $("cp-error");
    box.textContent = message;
    box.hidden = !message;
  }

  // A revision identifies one view. Late responses from a previous organization or
  // a run that was closed must never replace the next conversation or its approvals.
  let revision = 0;
  const fa = cfg.locale === "fa";

  function notifyTeam() {
    window.resanaTeam?.({org: state.org, run: state.run, steps: state.steps, api, selectRun: openRun, agents: state.agents});
  }

  function pane(name) {
    $("cp-work").dataset.pane = name;
    for (const tab of document.querySelectorAll(".studio-switch button")) {
      tab.setAttribute("aria-pressed", String(tab.dataset.pane === name));
    }
  }

  const { compose, split } = window.resanaCompose;
  const { markdown, result: resultCard, save, button: act, copy } = window.resanaRich;
  const FILTERS = { q: "cp-search", status: "cp-status", kind: "cp-kind", product: "cp-product", days: "cp-age" };

  function filters() {
    const out = {};
    for (const [name, id] of Object.entries(FILTERS)) if ($(id).value.trim()) out[name] = $(id).value.trim();
    if ($("cp-has-tools").checked) out.used_tools = "true";
    if ($("cp-mine").checked) out.mine = "true";
    return out;
  }
  function setFilters(values) {
    for (const [name, id] of Object.entries(FILTERS)) $(id).value = values[name] || "";
    $("cp-has-tools").checked = values.used_tools === "true";
    $("cp-mine").checked = values.mine === "true";
    return loadRuns();
  }
  const clearHistoryFilters = () => setFilters({});

  // Legacy browser-wide filters have no recorded owner. Never guess who saved them.
  const viewsKey = () => me() && state.org ? "resana.copilot.views." + me() + "." + state.org : null;
  function views() {
    try {
      const key = viewsKey();
      const saved = key && JSON.parse(localStorage.getItem(key));
      return Array.isArray(saved) ? saved.filter(v => typeof v?.name === "string" && v.filters) : [];
    } catch { return []; }
  }
  function storeViews(list) {
    const key = viewsKey();
    if (!key) return showError(copy("Sign in to save filters.", "برای ذخیرهٔ فیلتر وارد شوید."));
    try {
      localStorage.setItem(key, JSON.stringify(list));
      $("cp-view-name").value = "";
      showError("");
      drawViews();
    } catch { showError(copy("This browser could not save your filters.", "ذخیرهٔ فیلتر در این مرورگر ممکن نشد.")); }
  }
  function drawViews() {
    const drop = (view) => storeViews(views().filter((v) => v.name !== view.name));
    $("cp-views").replaceChildren(...views().map((view) => {
      const remove = act("×", () => drop(view));
      remove.setAttribute("aria-label", copy("Delete the filter ", "حذف فیلتر ") + view.name);
      return el("span", {}, act(view.name, () => setFilters(view.filters).catch(report)), remove);
    }));
  }
  function saveView() {
    const name = $("cp-view-name").value.trim().slice(0, 40);
    const now = filters();
    if (!name || !Object.keys(now).length) return showError(copy("Choose a filter and write its name.", "یک فیلتر انتخاب کنید و نامش را بنویسید."));
    storeViews([...views().filter((v) => v.name !== name), { name, filters: now }].slice(-12));
  }
  function selectHistory() {
    for (const button of $("cp-runs").querySelectorAll(".cp-run")) {
      const current = button.dataset.run === state.run?.id;
      button.classList.toggle("active", current);
      button.setAttribute("aria-current", String(current));
    }
  }

  function traceCount() {
    const steps = $("cp-steps");
    const filtered = $("cp-filter").getAttribute("aria-pressed") === "true";
    const count = steps.children.length;
    const tools = steps.querySelectorAll("[data-kind=tool_result]").length;
    steps.classList.toggle("studio-filtered", filtered);
    $("cp-no-tools").hidden = !filtered || tools > 0;
    $("cp-count").textContent = (filtered ? tools : count).toLocaleString(cfg.locale);
    $("cp-tab-count").textContent = count.toLocaleString(cfg.locale);
    $("cp-tab-count").hidden = !count;
  }

  function clearView() {
    ++revision;
    stopFollowing();
    state.focus = null;
    state.run = null;
    state.lastSeq = 0;
    for (const id of ["cp-follow-text","cp-message"]) $(id).value = "";
    for (const box of [state.start, state.follow]) box?.clear();
    for (const id of ["cp-approvals","cp-steps","cp-messages","cp-answer","cp-live","cp-run-title","cp-run-meta","cp-run-reason"]) $(id).replaceChildren();
    $("cp-export").onclick = null;
    showSources(null);
    for (const link of [$("cp-reserve"),$("cp-calendar")]) {
      link.hidden = true;
      link.removeAttribute("href");
    }
    $("cp-filter").setAttribute("aria-pressed", "false");
    for (const id of ["cp-run","cp-trace","cp-approvals-wrap","cp-follow-up","cp-brief"]) $(id).hidden = true;
    for (const id of ["cp-empty","cp-start","cp-plan"]) $(id).hidden = false;
    showError("");
    showAgent();
    pane("chat");
    selectHistory();
    traceCount();
    history.replaceState(null, "", cfg.home);
    $("cp-thread").scrollTop = 0;
    $("cp-canvas").scrollTop = 0;
    notifyTeam();
  }

  function workflow(run) {
    return state.agents.get(run?.agent)?.playbooks.find(p => p.id === run?.input?.playbook);
  }

  // Preparing a new workflow fills only the definition. Arguments (including recipients)
  // and previous decisions are never copied, and Start always requires a separate action.
  function prepare(agent, playbook) {
    if (continuation(agent, playbook)) playbook = mentorSearch;
    if (!state.agents.get(agent)?.playbooks.some(p => p.id === playbook)) return;
    clearView();
    $("cp-agent").value = agent;
    showAgent();
    $("cp-playbook").value = playbook;
    showPlaybook();
    ($("cp-inputs").querySelector("[data-input]") || $("cp-playbook")).focus();
  }

  function replayButton(payload) {
    if (payload.tool_class !== "read" || !payload.tool) return null;
    const agent = state.agents.get(state.run?.agent);
    const matches = agent?.playbooks.filter(p => !continuation(agent.id, p.id) && p.steps?.length === 1 && p.steps[0] === payload.tool);
    if (matches?.length !== 1) return null;
    const playbook = matches[0];
    return el("button", {
      type:"button", class:"btn sm secondary studio-prepare",
      text:playbook.title,
      title:copy("Review the inputs before starting this task", "پیش از شروع، ورودی‌ها را مرور کنید"),
      onclick: () => prepare(agent.id, playbook.id),
    });
  }

  function showStep(seq, origin) {
    const row = $("cp-steps").querySelector('[data-seq="' + CSS.escape(String(seq)) + '"]');
    if (!row) return;
    pane("canvas");
    $("cp-filter").setAttribute("aria-pressed", "false");
    traceCount();
    row.tabIndex = -1;
    row.focus({preventScroll:true});
    row.scrollIntoView({block:"nearest"});
    row.onkeydown = event => {
      if (event.key !== "Escape" || !origin.isConnected) return;
      event.preventDefault();
      pane("chat");
      origin.focus();
    };
  }

  // Only a verified response can point back to a personal decision. A title,
  // model answer or typed URL remains ordinary text, even when it looks like one.
  function jooyaReview(body) {
    if (!cfg.jooya_url || typeof body !== "string") return null;
    const lines = body.split("\n");
    if (lines.length !== 2 || !lines[0]) return null;
    const base = cfg.jooya_url.replace(/\/+$/, "");
    const path = lines[1].slice(base.length);
    const today = path === "/today";
    if (!lines[1].startsWith(base) || (!today &&
        !/^\/approvals\/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(path))) return null;
    const href = productAddress(base, path);
    if (!href) return null;
    const label = today ? copy("Open Jooya dashboard","باز کردن پیشخوان جویا")
      : copy("Review in Jooya","بررسی در جویا");
    return el("div", {class:"cp-personal-review"},
      el("p",{class:"cp-text",dir:"auto",text:lines[0]}),
      el("a",{class:"btn secondary",href,target:"_blank",rel:"noopener noreferrer",
        dataset:{jooyaReview: today ? "dashboard" : "application"}},
        productMark("jooya"), el("span",{text:label}), el("span",{"aria-hidden":true,text:"↗"})));
  }

  function message(step) {
    const p = step.payload || {};
    const user = step.kind === "user_message";
    const plan = p.author === "playbook" || p.source === "plan";
    const report = p.source === "model" && (state.run?.input?.guidance || state.run?.input?.playbook === "pipeline_insights");
    if (report || (!user && step.kind !== "assistant")) return;
    const body = user && plan ? runLabel(state.run) : p.content;
    const calls = p.tool_calls || [];
    if (!body && !calls.length) return;
    if (body && !plan) $("cp-messages").querySelectorAll(".studio-next,.cp-time-draft").forEach(n => n.remove());
    const parts = user && !plan ? split(body) : { own: body, files: [] };
    const author = user ? t(plan ? "step.playbook" : "step.you") : agentName(state.run.agent);
    const review = !user && !plan && !calls.length && p.source === "receipt" &&
      state.run?.agent === "resana.talent_copilot" && jooyaReview(body);
    const line = el("article", {class:"studio-message " + (user ? "studio-human" : "studio-agent")},
      el("header", {}, !user && productMark("core"), el("strong", {text:author}), el("time", {text:when(step.at)})),
      !body ? null : review ? review : user || plan || p.source === "receipt"
        ? el("p", {class:"cp-text", dir:"auto", text:plan && !user ? t("step.plan",{title:runLabel(state.run)}) : parts.own})
        : markdown(body),
      parts.files.map((file) => el("details", {class:"studio-file"}, el("summary", {}, el("bdi", {text:file.name})), el("pre", {class:"cp-pre", dir:"auto", tabindex:0, text:file.text})))
    );
    if (user && p.answer_only === true) {
      line.append(el("small", {class:"faint", text:copy("Answer without tools", "پاسخ بدون ابزار")}));
    }
    if (!user && p.source === "model" && !calls.length && state.run?.agent === "resana.talent_copilot" &&
        typeof body === "string" && body.includes("/settings/rules")) {
      const link = jooyaLink("/settings/rules", copy("Open rules in Jooya", "قوانین من در جویا"));
      if (link) line.append(el("div", {class:"cp-job-links"}, link));
    }
    if (body && !plan) line.append(messageActions(parts.own, user));
    if (calls.length) {
      line.append(el("button", {
        class:"studio-jump", type:"button",
        text:(fa ? "دیدن ابزارها در نقشهٔ کار" : "See the tools on the work map") + " · " + calls.length.toLocaleString(cfg.locale),
        onclick:event => showStep(step.seq, event.currentTarget),
      }));
    }
    $("cp-messages").append(line);
    if (!user && !plan && !calls.length) {
      if (p.source === "clarification" && ["meeting","mentor","interview"].includes(p.details)) {
        $("cp-messages").append(schedulingDraft(p.details));
      } else if (!state.run?.input?.playbook) $("cp-messages").append(nextSteps());
    }
  }

  function messageActions(text, user) {
    const done = (button, word) => { const old = button.textContent; button.textContent = word; setTimeout(() => { button.textContent = old; }, 1800); };
    const bar = el("div", {class:"studio-acts"});
    bar.append(act(copy("Copy", "کپی"), async ({currentTarget:b}) => {
      try { await navigator.clipboard.writeText(text); done(b, copy("Copied", "کپی شد")); } catch { done(b, copy("Copying is blocked", "کپی نشد")); }
    }));
    if (user) {
      bar.append(act(copy("Edit and ask again", "ویرایش و پرسش دوباره"), () => reuse(text)));
      bar.append(act(copy("Save for next time", "ذخیره برای دفعهٔ بعد"), async ({currentTarget:b}) => {
        b.disabled = true;
        try {
          await api("/workspace/prompts", {method:"POST", body:{title:text.replace(/\s+/g," ").slice(0,80), text}});
          done(b, copy("Saved", "ذخیره شد"));
          await loadPrompts(true);
        } catch (error) { b.disabled = false; report(error); }
      }));
    }
    return bar;
  }

  // Only the message box changes; the person reads it and sends it.
  function reuse(text) {
    const field = $("cp-follow-up").hidden ? $("cp-message") : $("cp-follow-text");
    if (field.id === "cp-message" && ($("cp-start").hidden || $("cp-message-field").hidden)) return false;
    const current = field.value;
    const draft = current.trim() ? current + "\n\n" + text : text;
    if (draft.length > field.maxLength) {
      showError(copy("Your draft is full. Shorten it before adding details.",
        "پیش‌نویس طولانی است. پیش از افزودن جزئیات آن را کوتاه کنید."));
      field.focus();
      return false;
    }
    field.value = draft;
    field.focus();
    field.setSelectionRange(draft.length, draft.length);
    field.dispatchEvent(new Event("input", {bubbles:true}));
    return true;
  }

  // The clarification is a draft helper only. It never reads a calendar,
  // submits the chat, selects a person or assumes the browser's time zone.
  function schedulingDraft(kind) {
    const run = state.run?.id;
    const interview = kind === "interview";
    const mentor = kind === "mentor";
    const prompt = copy("Add scheduling details", "افزودن جزئیات زمان‌بندی");
    const field = (name, title, input) => el("label", {},
      el("span", {text:title}), input || el("input", {
        class:"input", name, type:"text", dir:"auto", maxlength:180,
        required:true, pattern:".*\\S.*", autocomplete:"off"
      }));
    const zones = new Set(["Asia/Tehran","UTC","Europe/Berlin",...(Intl.supportedValuesOf?.("timeZone") || [])]);
    const zone = el("select", {class:"input",name:"zone",required:true,dir:"ltr"},
      el("option", {value:"",text:copy("Choose a time zone","انتخاب منطقهٔ زمانی")}),
      Array.from(zones, tag => el("option", {value:tag,text:tag.replaceAll("_"," ")})));
    const topic = interview ? copy("Role","عنوان شغلی") : copy("Topic","موضوع جلسه");
    const who = interview ? copy("Candidate and interviewers","متقاضی و مصاحبه‌کنندگان")
      : mentor ? copy("Mentor","منتور") : copy("Participants","شرکت‌کنندگان");
    const form = el("form", {class:"cp-time-fields",autocomplete:"off","aria-label":prompt},
      field("topic", topic),
      field("participants", who),
      field("slot", copy("Preferred date and time","تاریخ و ساعت پیشنهادی")),
      field("zone", copy("Time zone","منطقهٔ زمانی"), zone),
      el("small",{class:"muted",text:copy(
        "Add a proposal to your draft, then review it before sending. Nothing is booked.",
        "پیشنهاد را به پیش‌نویس اضافه و پیش از فرستادن بررسی کنید. هنوز چیزی رزرو نمی‌شود."
      )}),
      el("button", {class:"btn sm", type:"submit", text:copy("Add to reply", "افزودن به پاسخ")}));
    const summary = el("summary", {text:prompt});
    const panel = el("details", {class:"cp-time-draft"}, summary, form);
    panel.addEventListener("keydown", e => {
      if (e.key !== "Escape" || !panel.open || e.isComposing || e.keyCode === 229) return;
      e.preventDefault();
      e.stopPropagation();
      panel.open = false;
      summary.focus();
    });
    form.addEventListener("submit", event => {
      event.preventDefault();
      if (!run || run !== state.run?.id || $("cp-follow-up").hidden || !panel.open) return;
      const values = new FormData(form);
      const get = name => String(values.get(name) || "").trim();
      const text = [
        topic + " — " + get("topic"),
        who + " — " + get("participants"),
        get("slot") + " · " + get("zone"),
        copy("Please propose a time and wait for my confirmation before booking.",
          "لطفاً زمان را پیشنهاد بده و پیش از رزرو منتظر تأیید من بمان.")
      ].join("\n");
      if (reuse(text)) {
        form.reset();
        panel.open = false;
      }
    });
    return panel;
  }

  function nextSteps() {
    const ideas = [
      [copy("Shorter", "کوتاه‌تر"), copy("Make that answer shorter. Keep the numbers and names.", "پاسخ را کوتاه‌تر کن. عددها و نام‌ها بمانند.")],
      [copy("As a table", "به شکل جدول"), copy("Show the same facts as a table.", "همین اطلاعات را در یک جدول نشان بده.")],
      [copy("What needs me?", "چه کاری با من است؟"), copy("From this, list only what I have to decide or do, the most urgent first.", "از میان این‌ها فقط کارهایی را بنویس که من باید انجام دهم یا تصمیم بگیرم، فوری‌ترین اول.")],
      [copy("How do you know?", "از کجا می‌دانی؟"), copy("Say which tool or record each fact came from, and what you could not check.", "بگو هر نکته از کجا آمده و چه چیزی را نتوانستی بررسی کنی.")],
    ];
    return el("div", {class:"studio-next"}, ideas.map(([label, text]) => act(label, () => reuse(text))));
  }

  const mentorSearch = "tajrobe_choose_mentor", mentorTimes = "tajrobe_open_times", mentorRequest = "tajrobe_request_session";
  const continuation = (agent, task) => agent === "resana.talent_copilot" && [mentorTimes,mentorRequest].includes(task);

  function sessionLink(url, id) {
    if (typeof url !== "string" || !id || !URL.canParse(url)) return null;
    const href = new URL(url);
    if (!["https:","http:"].includes(href.protocol) || href.username || href.password ||
        href.search || href.hash || href.pathname !== "/sessions/" + id) return null;
    return el("a",{class:"btn",href:href.href,target:"_blank",rel:"noopener noreferrer nofollow",
      text:copy("Open session","مشاهدهٔ جلسه")});
  }

  // Offering and time are picked from authenticated product results. Core verifies the
  // source run against the participant again. This can only prepare a pending review.
  function mentorCard(run, tool, result) {
    if (!result || run?.agent !== "resana.talent_copilot" || run.on_behalf_of !== me()) return null;
    const task = run.input?.playbook;
    const card = el("section",{class:"studio-card cp-mentor-guide","aria-live":"polite"});
    const rows = value => Array.isArray(value) ? value : [];
    const hint = text => el("span",{class:"hint",text});
    const heading = text => card.append(el("strong",{class:"row"},productMark("tajrobe"),text));
    const next = (playbook, values, label, className) => {
      let key, attempt;
      const button = el("button",{type:"button",class:"btn "+className,text:label});
      button.onclick = async () => {
        if (button.disabled || state.org !== run.org_id || state.run?.id !== run.id) return;
        const inputs = values();
        if (!inputs) return;
        const view = revision;
        if (key !== JSON.stringify(inputs)) {
          key = JSON.stringify(inputs);
          attempt = crypto.randomUUID();
        }
        button.disabled = true;
        try {
          const made = await api("/agents/runs",{method:"POST",body:{agent:run.agent,
            playbook,locale:cfg.locale,inputs:{from_run:run.id,...inputs},idempotency_key:attempt}});
          if (view !== revision) return;
          showError("");
          await loadRuns();
          if (revision === view) await openRun(made.id);
        } catch (error) {
          if (revision === view && !(error instanceof Redirecting)) showError(error.message);
        } finally {
          button.disabled = false;
        }
      };
      return button;
    };
    if (task === mentorSearch && tool === "tajrobe.find_mentors") {
      heading(copy("One-to-one sessions","جلسه‌های فردی"));
      for (const mentor of rows(result.mentors)) {
        for (const offer of rows(mentor?.offerings)) {
          if (offer?.type !== "session_1on1" || !offer.offering_id ||
              !Number.isInteger(offer.price_toman) || !Number.isInteger(offer.minutes)) continue;
          const price = offer.price_toman === 0 ? copy("Free","رایگان") : offer.price_toman.toLocaleString(cfg.locale)+copy(" toman"," تومان");
          card.append(el("div",{class:"cp-booking-details"},
            el("div",{},el("strong",{dir:"auto",text:mentor.name}),el("span",{dir:"auto",text:offer.title}),
              hint([offer.minutes.toLocaleString(cfg.locale)+copy(" min"," دقیقه"),price].join(" · "))),
            next(mentorTimes,()=>({offering_id:offer.offering_id}),copy("See open times","مشاهدهٔ وقت‌های خالی"),"cp-opening")));
        }
      }
      if (!card.querySelector(".cp-opening")) card.append(hint(copy("No one-to-one sessions found. Try another topic.","جلسهٔ فردی پیدا نشد. موضوع دیگری را جستجو کنید.")));
    } else if (task === mentorTimes && tool === "tajrobe.get_mentor_slots" && result.timezone === "Asia/Tehran") {
      heading(copy("Choose a time in Tehran","انتخاب وقت به ساعت تهران"));
      const previous = el("button",{type:"button",class:"btn secondary",
        text:copy("Back to mentors","بازگشت به فهرست منتورها"),onclick:() => {
          if (state.run?.id === run.id && state.org === run.org_id) openRun(run.input.inputs.from_run).catch(report);
        }});
      const date = new Intl.DateTimeFormat(fa?"fa-IR":"en-GB",{dateStyle:"full",timeZone:result.timezone});
      const time = el("select",{class:"input",required:true},el("option",{text:copy("Choose a time","انتخاب وقت"),value:""}));
      for (const day of rows(result.days)) {
        for (const clock of rows(day?.times)) {
          const instant = day.day+"T"+clock+day.utc_offset;
          if (Number.isFinite(Date.parse(instant))) time.add(new Option(date.format(new Date(instant))+" · "+clock,instant));
        }
      }
      if (time.length === 1) {
        card.append(hint(copy("No available times. Choose a different mentor.","وقت خالی پیدا نشد. منتور دیگری انتخاب کنید.")),previous);
        return card;
      }
      const goal = el("textarea",{class:"input cp-mentor-goal",dir:"auto",rows:3,required:true,minlength:10,maxlength:4000});
      goal.oninput = () => goal.setCustomValidity("");
      card.append(el("label",{},copy("Date and time","روز و ساعت"),time),
        el("label",{},copy("What would you like to achieve? (10–4,000 characters)","هدف شما از جلسه چیست؟ (۱۰ تا ۴۰۰۰ نویسه)"),goal),
        hint(copy("No time is reserved. You’ll see the current price and time before approving.","هنوز زمانی رزرو نشده است. پیش از تأیید، قیمت و زمان فعلی را می‌بینید.")),
        el("div",{class:"row"},next(mentorRequest,()=>{
          goal.setCustomValidity(goal.value.trim().length < 10 ? copy("Write at least 10 characters.","دست‌کم ۱۰ نویسه بنویسید.") : "");
          if (!time.reportValidity() || !goal.reportValidity()) return null;
          return {offering_id:result.offering_id,start:time.value,goal:goal.value.trim()};
        },copy("Review session","بررسی جلسه"),"cp-prepare"),previous));
    } else if (task === mentorRequest && tool === "tajrobe.book_session" && result.session_id &&
        ["confirmed","awaiting_payment"].includes(result.status)) {
      card.classList.add("cp-mentor-receipt");
      heading(result.status === "confirmed" ? copy("Session confirmed","جلسه تأیید شد") : copy("Payment required to confirm","برای تأیید جلسه، پرداخت لازم است"));
      card.append(el("div",{class:"cp-booking-details"},
        el("strong",{},copy("Booking code · ","کد رزرو · "),el("bdi",{text:result.code})),sessionLink(result.link,result.session_id)));
    } else return null;
    return card;
  }

  // The booking is stored as an instant. Never infer the viewer's zone from the browser.
  function meetingAgenda(result) {
    const card = Array.isArray(result?.lists) && result.lists.find(row => row?.id === "meetings");
    if (!card || !Number.isSafeInteger(card.count) || card.count < 0 || !Array.isArray(card.items)) return null;
    const rows = card.items;
    const zone = rows[0]?.timezone;
    if (rows.length > card.count || (card.count > 0 && (!rows.length || typeof zone !== "string"))) return null;
    const valid = rows.every(row => row?.timezone === zone && typeof row.title === "string" &&
      typeof row.local_start === "string" && typeof row.local_end === "string" &&
      Date.parse(row.at) === Date.parse(row.local_start) && Date.parse(row.local_start) < Date.parse(row.local_end));
    if (!valid) return null;
    const locale = cfg.locale === "fa" ? "fa-IR" : "en-GB";
    const n = value => value.toLocaleString(locale);
    const title = copy("Meetings in the next 7 days", "جلسه‌های هفت روز آینده");
    const head = el("h3", {text:title});
    const link = el("a", {href:"/account/calendar", text:copy("Open my calendar", "تقویم من")});
    const block = el("section", {class:"cp-meetings", "aria-label":title}, head);
    if (!rows.length) {
      block.append(el("p",{text:copy("No upcoming meetings in this company.", "در این شرکت جلسه‌ای برای هفت روز آینده ندارید.")}),link);
      return block;
    }
    const size = rows.length < card.count
      ? copy(`First ${n(rows.length)} of ${n(card.count)}`, `${n(rows.length)} جلسهٔ اول از ${n(card.count)}`)
      : copy(`${n(card.count)} ${card.count === 1 ? "meeting" : "meetings"}`, `${n(card.count)} جلسه`);
    const total = el("span",{class:"cp-agenda-total",text:size});
    const clocks = el("div",{class:"cp-agenda-clocks",role:"group","aria-label":copy("Display time zone","منطقهٔ زمانی نمایش")});
    const list = el("ol", {"aria-live":"polite","aria-atomic":"true"});
    const zones = [...new Set([zone, "UTC"])];
    const select = el("select",{
      class:"input cp-zone-other",dir:"ltr",
      "aria-label":copy("Show times in another zone","نمایش زمان در منطقه‌ای دیگر")
    },el("option",{value:"",text:copy("Another zone","منطقهٔ دیگر")}));
    const options = {hour:"2-digit",minute:"2-digit",hourCycle:"h23"};
    const formats = new Map();
    function formatZone(tz) {
      if (!formats.has(tz)) formats.set(tz,{
        date:new Intl.DateTimeFormat(locale,{timeZone:tz,weekday:"short",day:"numeric",month:"short"}),
        clock:new Intl.DateTimeFormat(locale,{...options,timeZone:tz}),
        precise:new Intl.DateTimeFormat(locale,{...options,timeZone:tz,timeZoneName:"shortOffset"})
      });
      return formats.get(tz);
    }
    try {
      for (const tz of zones) formatZone(tz);
    } catch { return null; }
    const assigned = rows.map(row => ({
      start:new Date(row.local_start), end:new Date(row.local_end), title:row.title
    }));
    function draw(tz) {
      for (const choice of clocks.querySelectorAll("button")) {
        choice.setAttribute("aria-pressed",String(choice.textContent === tz));
      }
      select.value = zones.includes(tz) ? "" : tz;
      const {date,clock,precise} = formatZone(tz);
      const offset = instant => precise.formatToParts(instant).find(p => p.type === "timeZoneName")?.value;
      const time = (instant,full) => el("time",{
        datetime:instant.toISOString(),dir:"ltr",title:tz,
        "aria-label":precise.format(instant),
        text:(full ? precise : clock).format(instant)
      });
      list.replaceChildren(...assigned.map(row => {
        const {start,end} = row;
        const day = date.format(start);
        const overnight = day !== date.format(end);
        const full = offset(start) !== offset(end);
        const minutes = Math.round((end - start)/60000);
        const overlaps = assigned.some(other => other !== row && other.start < end && other.end > start);
        return el("li",{},
          el("div", {class:"cp-agenda-label"},
            el("bdi",{text:row.title}),
            el("small",{},day,minutes > 0 ? copy(` · ${n(minutes)} min`,` · ${n(minutes)} دقیقه`) : "",
              overlaps && el("strong",{class:"cp-overlap",text:copy("Time conflict","تداخل زمانی")}))),
          el("div",{class:"cp-agenda-interval"},
            time(start,full),el("span",{text:copy("to","تا")}),
            overnight && el("small",{text:date.format(end)}),time(end,full)));
      }));
    }
    for (const tz of zones) clocks.append(el("button",{
      type:"button",dir:"ltr",text:tz,onclick:() => draw(tz)
    }));
    if (typeof Intl.supportedValuesOf === "function") {
      for (const tz of Intl.supportedValuesOf("timeZone")) {
        if (!zones.includes(tz)) select.append(new Option(tz.replaceAll("_"," "),tz));
      }
      select.addEventListener("change",() => draw(select.value || zone));
      clocks.append(select);
    }
    draw(zone);
    block.append(el("div",{class:"cp-agenda-tools"},total,clocks),list,link);
    return block;
  }

  // A tool's answer in the conversation itself; the canvas keeps the full record.
  function productAddress(base, path) {
    if (!base || !URL.canParse(base)) return null;
    const home = new URL(base);
    if (!["http:", "https:"].includes(home.protocol) || home.username || home.password) return null;
    return new URL((fa ? "" : "/en") + path, home.origin).href;
  }

  function jooyaLink(path, label) {
    const url = productAddress(cfg.jooya_url, path);
    return url ? el("a",{href:url,text:label}) : null;
  }

  // Keep an application in review distinct from one the person actually submitted.
  function jobTracker(tool, data) {
    const applications = tool === "jooya.list_jooya_applications";
    const group = applications ? "applications" : "opportunities";
    const id = applications ? "application_id" : "opportunity_id";
    const rows = data?.[group];
    const validId = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
    if (!Array.isArray(rows) || !Number.isSafeInteger(data.total) || data.total < rows.length ||
        (!rows.length && data.total) || !rows.every(r => r && validId.test(r[id]) &&
          typeof r.title === "string" && typeof r.status === "string" &&
          (r.company_name == null || typeof r.company_name === "string"))) return null;
    const label = applications ? copy("My applications", "درخواست‌های من")
      : copy("Matches from the last 7 days", "فرصت‌های هفت روز گذشته");
    const stages = {
      draft:copy("Draft","پیش‌نویس"), queued:copy("Queued","در صف"),
      veto_window:copy("Can still cancel","قابل لغو"), awaiting_user:copy("Needs my action","نیاز به اقدام من"),
      submitted:copy("Submitted","ارسال‌شده"), cancelled:copy("Cancelled","لغوشده"),
      failed:copy("Failed","ناموفق"), discovered:copy("Found","یافت‌شده"),
      saved:copy("Saved","ذخیره‌شده"), preparing:copy("Preparing","در حال آماده‌سازی"),
      interview:copy("Interview","مصاحبه"), rejected:copy("Rejected","ردشده"),
      dismissed:copy("Dismissed","کنار گذاشته‌شده"), closed:copy("Closed","بسته‌شده")
    };
    const stage = status => Object.hasOwn(stages,status) ? stages[status] : copy("Review in Jooya","بررسی در جویا");
    const n = value => value.toLocaleString(fa ? "fa-IR" : "en-GB");
    const block = el("section", {class:"cp-job-tracker","aria-label":label,dataset:{group}},
      el("h3",{},label,el("span",{class:"muted",text:n(data.total)})));
    if (rows.length) {
      const input = el("input", {class:"input",dir:"auto",type:"search",autocomplete:"off",maxlength:100,
        "aria-label":copy("Filter by title or company","فیلتر بر اساس عنوان یا شرکت"),
        placeholder:copy("Title or company","عنوان یا شرکت")});
      const options = [...new Set(rows.map(row => row.status))];
      const select = el("select",{class:"input","aria-label":copy("Filter by status","فیلتر بر اساس وضعیت")},
        el("option",{value:"",text:copy("All statuses","همهٔ وضعیت‌ها")}),
        options.map(status => el("option", {value:status,text:stage(status)})));
      const count = el("small", {role:"status",class:"muted","aria-atomic":"true"});
      const list = el("ol");
      const normalized = s => s.normalize("NFKC").toLowerCase().replaceAll("ي","ی").replaceAll("ك","ک").replace(/[\s\u200c]+/g," ").trim();
      function filter() {
        const terms = normalized(input.value).split(" ");
        const chosen = rows.filter(row => {
          if (select.value && row.status !== select.value) return false;
          const text = normalized(row.title + " " + (row.company_name || ""));
          return terms.every(term => text.includes(term));
        });
        count.textContent = chosen.length
          ? copy(`Showing ${n(chosen.length)} of ${n(rows.length)}`, `نمایش ${n(chosen.length)} مورد از ${n(rows.length)} مورد`)
          : copy("No matches in this list.", "در این فهرست موردی پیدا نشد.");
        list.replaceChildren(...chosen.map(row => {
          const title = el("bdi",{text:row.title});
          const url = productAddress(cfg.jooya_url, "/" + group + "/" + row[id]);
          const information = el("div",{},title,row.company_name && el("small",{},el("bdi",{text:row.company_name})));
          const status = el("span",{text:stage(row.status)});
          return el("li",{},url ? el("a",{href:url},information,status) : el("div",{},information,status));
        }));
      }
      input.addEventListener("input", filter);
      select.addEventListener("change", filter);
      if (data.total > rows.length) block.append(el("p", {text:copy(
        `Filters apply to the latest ${n(rows.length)} items. Open Jooya for the full list.`,
        `فیلترها مربوط به ${n(rows.length)} مورد اخیرند. فهرست کامل را در جویا ببینید.`
      )}));
      block.append(el("div",{class:"cp-job-filters"},input,select),count,list);
      filter();
    } else {
      block.append(el("p", {text:applications
        ? copy("No applications yet. Review a match in Jooya to get started.","هنوز درخواستی ندارید. برای شروع یکی از فرصت‌ها را در جویا بررسی کنید.")
        : copy("No new matches this week. Review your saved search criteria in Jooya.","این هفته فرصت تازه‌ای ندارید. معیارهای جست‌وجو را در جویا بررسی کنید.")}));
    }
    const destination = jooyaLink("/" + group, applications
      ? copy("All applications in Jooya","همهٔ درخواست‌ها در جویا")
      : copy("All matches in Jooya","همهٔ فرصت‌ها در جویا"));
    const secondary = applications
      ? jooyaLink("/approvals",copy("Review approvals","بررسی تأییدها"))
      : jooyaLink("/settings/rules",copy("Manage exclusion rules","مدیریت قوانین حذف"));
    if (destination) block.append(el("div",{class:"cp-job-links"},destination,secondary));
    return block;
  }

  // Read exactly the fields returned by Masir's private progress projection.
  // Link to the registered product. Never navigate to addresses in library items.
  function libraryProgress(data) {
    const counts = data?.progress;
    const rows = data?.result;
    const keys = ["not_started", "in_progress", "finished"];
    if (!counts || !Array.isArray(rows) || counts.part !== 1 ||
        !Number.isSafeInteger(counts.page_size) || counts.page_size < 1 || counts.page_size > 20 ||
        !keys.every(k => Number.isSafeInteger(counts[k]) && counts[k] >= 0) ||
        counts.total !== keys.reduce((n,k) => n + counts[k], 0) ||
        rows.length !== Math.min(counts.total, counts.page_size) ||
        !rows.every(r => r && typeof r.title === "string" &&
          (r.author === null || typeof r.author === "string") &&
          Number.isInteger(r.progress) && r.progress >= 0 && r.progress <= 100)) return null;

    const locale = fa ? "fa-IR" : "en-GB";
    const n = value => value.toLocaleString(locale);
    const percent = new Intl.NumberFormat(locale, {style:"percent"});
    const title = copy("My reading progress", "پیشرفت مطالعهٔ من");
    const block = el("section",{class:"cp-library", "aria-label":title},
      el("h3", {text:title}), el("dl", {class:"cp-library-totals"},
        keys.map((key,i) => el("div", {},
          el("dt", {text:[copy("Not started","شروع‌نشده"),copy("In progress","در حال مطالعه"),copy("Finished","تمام‌شده")][i]}),
          el("dd", {text:n(counts[key])})))));
    if (rows.length) {
      const filters = el("div", {class:"cp-library-filters",role:"group",
        "aria-label":copy("Filter the displayed items","فیلتر موارد نمایش داده‌شده")});
      const note = el("p", {class:"muted",role:"status","aria-atomic":"true"});
      const list = el("ol");
      const choices = [
        [copy("All","همه"), () => true],
        [copy("Reading","در حال مطالعه"), r => r.progress > 0 && r.progress < 100],
        [copy("To start","برای شروع"), r => r.progress === 0],
        [copy("Finished","تمام‌شده"), r => r.progress === 100]
      ];
      function show(i) {
        Array.from(filters.children).forEach((control,j) => control.setAttribute("aria-pressed", String(j===i)));
        const selected = rows.filter(choices[i][1]);
        note.textContent = selected.length
          ? copy(`Showing ${n(selected.length)} of ${n(rows.length)}`,`نمایش ${n(selected.length)} مورد از ${n(rows.length)} مورد`)
          : copy("No items match in this list.","در این فهرست موردی با این وضعیت نیست.");
        list.replaceChildren(...selected.map(row => el("li", {},
          el("div", {}, el("bdi", {text:row.title}), row.author && el("small",{},el("bdi",{text:row.author}))),
          el("div", {class:"cp-library-meter"},
            el("progress", {max:100,value:row.progress,"aria-label":row.title}),
            el("bdi",{text:percent.format(row.progress/100)})))));
      }
      choices.forEach(([label],i) => filters.append(el("button",{type:"button",text:label,onclick:() => show(i)})));
      if (rows.length !== counts.total) block.append(el("p", {class:"muted",text:copy(
        `Totals include all ${n(counts.total)} items. Filter the ${n(rows.length)} most recently updated below.`,
        `آمار برای هر ${n(counts.total)} مورد است. فیلترها روی ${n(rows.length)} موردی که اخیراً تغییر کرده‌اند اعمال می‌شوند.`
      )}));
      block.append(filters, note, list);
      show(0);
    } else {
      block.append(el("p", {text:copy("Add a book or course in Masir to track your progress.",
        "برای پیگیری پیشرفت، کتاب یا دوره‌ای به کتابخانهٔ مسیر اضافه کنید.")}));
    }
    const library = productAddress(cfg.masir_url, "/saved?view=own");
    if (library) block.append(el("a",{href:library, text:copy("Open my library in Masir","کتابخانهٔ من در مسیر")}));
    return block;
  }

  function toolCard(step) {
    const p = step.payload || {};
    if (step.kind !== "tool_result" || p.status !== "ok" || state.run?.input?.guidance) return;
    // A reviewed invitation has its own localized receipt and recovery link.
    if (p.tool === "core.invite_member" && state.run?.input?.playbook === "invite_teammate") return;
    // An authenticated pipeline read has a dedicated, interactive evidence panel.
    if (state.run?.input?.playbook === "pipeline_snapshot" && state.run?.agent === "resana.hire_copilot" &&
        p.tool === "core.hiring_overview" && state.run?.facts?.some(f=>f.tool === p.tool && f.metrics?.days)) return;
    if (state.run?.agent === "resana.talent_copilot" && state.run.input?.playbook === "jooya_applications" &&
        ["jooya.list_jooya_applications","jooya.list_jooya_opportunities"].includes(p.tool) && p.tool_class === "read") {
      const tracker = jobTracker(p.tool, p.outcome?.result);
      if (tracker) { $("cp-messages").append(tracker); return; }
    }
    if (state.run?.agent === "resana.talent_copilot" && state.run.input?.playbook === "masir_library" &&
        p.tool === "masir.list_my_library" && p.tool_class === "read") {
      const progress = libraryProgress(p.outcome?.result);
      $("cp-messages").append(progress || el("p", {role:"status",
        text:copy("Reopen your library to refresh this report.", "برای به‌روزرسانی گزارش، کتابخانه را دوباره باز کنید.")}));
      return;
    }
    if (p.tool === "core.my_work" && p.tool_class === "read") {
      const agenda = meetingAgenda(p.outcome?.result);
      if (agenda) {
        $("cp-messages").append(agenda);
        if (p.outcome.result.lists.length === 1) return;
      }
    }
    const guide = mentorCard(state.run, p.tool, p.outcome?.result);
    if (guide) { $("cp-messages").append(guide); return; }
    if (p.tool === "tajrobe.search_records" && state.run?.agent === "resana.talent_copilot") {
      const result = p.outcome?.result;
      const row = result?.exact_session_id && Array.isArray(result.items) &&
        result.items.find(item => item.kind === "session" && item.id === result.exact_session_id);
      const byCode = state.run.input?.playbook === "tajrobe_find_session";
      // Only the product's participant-filtered exact result confirms this code.
      // Keep the receipt visible even if a later model response is unusable.
      if (row || byCode) {
        const invocation = state.steps.flatMap(s => s.kind === "assistant" ? s.payload?.tool_calls || [] : [])
          .find(c => c.id === p.call_id && c.name === p.tool);
        const code = invocation?.arguments?.q || (byCode && state.run.input?.inputs?.code);
        const label = row ? copy("Exact session match", "جلسهٔ مطابق با کد رزرو")
          : copy("No session with this code is visible to you.", "جلسه‌ای با این کد در سوابق در دسترس شما پیدا نشد.");
        const card = el("details",{class:"studio-card cp-session-match",open:true},
          el("summary",{},productMark(p.tool),el("strong",{text:label}),
             row && typeof code === "string" && /^[A-Za-z0-9][-A-Za-z0-9]{1,15}$/.test(code) ? el("bdi",{dir:"ltr",text:code}) : null));
        if (row) {
          const info = el("div",{class:"cp-booking-details"},
            el("div",{},el("strong",{dir:"auto",text:row.title}),
              row.note ? el("span",{dir:"auto",text:row.note}) : null));
          const link = sessionLink(row.url,row.id);
          if (link) info.append(link);
          card.append(info);
        }
        $("cp-messages").append(card);
        return;
      }
    }
    const personal = state.run?.agent === "resana.talent_copilot" && state.run.on_behalf_of === me();
    const body = resultCard(p.outcome?.result, personal ? p : null);
    if (!body) return;
    $("cp-messages").append(el("details", {class:"studio-card", open:true},
      el("summary", {}, productMark(p.tool), el("bdi", {class:"ltr", text:p.tool})), body));
  }

  function exportChat() {
    if (!state.run) return;
    const lines = ["# " + runLabel(state.run), when(state.run.created_at)];
    for (const step of state.steps) {
      const p = step.payload || {};
      if (step.kind === "user_message" && p.author !== "playbook") lines.push("## " + t("step.you"), p.content || "");
      if (step.kind === "assistant" && ["model", "receipt", "clarification"].includes(p.source) && p.content) {
        const content = p.source === "model" ? p.content : p.content.split("\n").map(line => "    " + line).join("\n");
        lines.push("## " + agentName(state.run.agent), content);
      }
      if (step.kind === "tool_result") lines.push("- " + p.tool + ": " + t(`outcome.${p.status}`));
    }
    save("resana-conversation.md", "text/markdown;charset=utf-8", lines.join("\n\n") + "\n");
  }

  function rename() {
    const form = $("cp-rename");
    form.hidden = false;
    form.elements.title.value = state.run.title || "";
    form.elements.title.focus();
  }
  async function saveName(event) {
    event.preventDefault();
    const id = state.run?.id;
    if (!id) return;
    const run = await api(`/agents/runs/${encodeURIComponent(id)}/title`, {method:"PUT", body:{title:event.target.elements.title.value}});
    event.target.hidden = true;
    if (state.run?.id !== id) return;
    state.run.title = run.title;
    $("cp-run-title").textContent = runLabel(state.run);
    await loadRuns();
  }

  // Everything that waits for this person, from every conversation and product.
  let waitingRequest = 0;
  const pendingLabel = total => total.toLocaleString(cfg.locale) + copy(" pending", " مورد در انتظار تصمیم");
  async function loadWaiting(limit = 1, before = "", product = "") {
    const org = state.org;
    const request = product ? null : ++waitingRequest;
    const query = new URLSearchParams({ actionable: "true", limit: String(limit) });
    if (before) query.set("before", before);
    if (product) query.set("product", product);
    const page = await api(`/approvals?${query}`);
    if (org !== state.org) return null;
    if (request === waitingRequest) {
      $("cp-waiting-count").textContent = page.total.toLocaleString(cfg.locale);
      $("cp-waiting-count").hidden = !page.total;
    }
    return page;
  }
  async function openWaiting() {
    clearView();
    const view = revision;
    const box = $("cp-approvals");
    const picker = el("select", {class: "input", id: "cp-waiting-product", "aria-label": copy("Filter requests by product", "فیلتر درخواست‌ها بر اساس محصول")},
      new Option(copy("All products", "همهٔ محصولات"), ""),
      new Option(copy("Resana Core", "هستهٔ رسانا"), "core"),
      ...(state.products || []).filter(p => p.id !== "core").map(p => new Option(p.name[cfg.locale] || p.id, p.id)));
    const found = el("output", {class:"muted", "aria-live":"polite"});
    const toolbar = el("div", {class:"cp-waiting-tools"}, picker, found);
    const more = el("button", { type: "button", class: "btn secondary", id: "cp-waiting-more",
      text: copy("Show more requests", "نمایش درخواست‌های بیشتر") });
    let before = "";
    async function appendPage() {
      more.disabled = true;
      picker.disabled = true;
      try {
        const page = await loadWaiting(12, before, picker.value);
        if (!page || view !== revision) return;
        if (!before) box.replaceChildren(toolbar);
        found.textContent = pendingLabel(page.total);
        const cards = page.items.filter((a) => a.can_decide && !state.decided.has(a.id)).map(approvalCard);
        more.remove();
        box.append(...cards);
        if (before && cards.length) {
          cards[0].tabIndex = -1;
          cards[0].focus();
        }
        before = page.next;
        if (before) box.append(more);
        if (box.childElementCount === 1) box.append(el("p", {class:"muted", text:copy("No requests need your decision.", "درخواستی برای تصمیم‌گیری شما وجود ندارد.")}));
      } finally {
        more.disabled = false;
        picker.disabled = false;
      }
    }
    let selected = "";
    picker.addEventListener("change", async () => {
      const previous = before;
      before = "";
      try {
        await appendPage();
        selected = picker.value;
        picker.focus();
      } catch (error) {
        before = previous;
        picker.value = selected;
        report(error);
      }
    });
    more.addEventListener("click", () => appendPage().catch(report));
    await appendPage();
    if (view !== revision) return;
    for (const id of ["cp-empty","cp-start"]) $(id).hidden = true;
    $("cp-approvals-wrap").hidden = false;
  }

  // ---- what "/" and "@" offer ------------------------------------------------------------------

  const has = (text, word) => String(text || "").toLocaleLowerCase().includes(word.toLocaleLowerCase());
  const RECORDS = {jobs:copy("Jobs", "شغل‌ها"), candidates:copy("Candidates", "متقاضیان"), people:copy("People", "همکاران"), automations:copy("Automations", "خودکارسازی‌ها"), agents:copy("Agents", "دستیارها")};
  async function offer(kind, word, area) {
    if (kind === "/") {
      const commands = [
        [copy("New conversation", "گفت‌وگوی جدید"), () => { clearView(); $("cp-message").focus(); }],
        [copy("What waits for me", "کارهای منتظر من"), () => openWaiting().catch(report)],
        ...(state.run ? [[copy("Rename this conversation", "تغییر نام گفت‌وگو"), rename], [copy("Download this conversation", "دریافت گفت‌وگو"), exportChat]] : []),
      ].map(([title, run]) => ({group:copy("Commands", "کارها"), title, run}));
      const plays = [...state.agents.values()].flatMap((agent) => agent.playbooks
        .filter(p => !continuation(agent.id, p.id))
        .map((p) => ({group:agent.name, title:p.title, run:() => prepare(agent.id, p.id)})));
      const prompts = (state.prompts || []).map((p) => ({group:copy("Saved prompts", "دستورهای آماده"), title:p.title, run:() => usePrompt(p, area)}));
      return [...commands, ...prompts, ...plays].filter((i) => has(i.title, word) || has(i.group, word)).slice(0, 40);
    }
    const products = (state.products || []).map((p) => ({group:copy("Products", "محصول‌ها"), title:p.name[cfg.locale] || p.id, note:p.id, insert:"@" + p.id}))
      .filter((i) => has(i.title, word) || has(i.note, word));
    if (word.length < 2) return products;
    const found = await api("/workspace/search?" + new URLSearchParams({q:word.replaceAll("_", " ")}));
    const rows = Object.entries(found.groups || {}).filter(([name]) => RECORDS[name])
      .flatMap(([name, items]) => items.map((i) => ({group:RECORDS[name], title:i.title, note:i.note, insert:`«${i.title.replace(/[«»\n]/g, " ")}» (${name.replace(/s$/, "")} ${i.id})`})));
    return [...products, ...rows];
  }

  function showTrace(run) {
    const usage = $("cp-usage");
    usage.replaceChildren();
    for (const [key, title] of [["tool_calls", fa ? "استفاده از ابزار" : "Tools used"], ["model_calls", fa ? "درخواست از هوش مصنوعی" : "AI requests"], ["tokens", fa ? "میزان مصرف" : "Usage"]]) {
      const value = run.usage?.[key];
      if (Number.isFinite(value)) {
        usage.append(el("div", {}, el("dt", {text:title}), el("dd", {text:value.toLocaleString(cfg.locale)})));
      }
    }
    $("cp-workflow").hidden = true;
    $("cp-live").textContent = t(`run_status.${run.status}`);
    $("cp-live").dataset.status = run.status;
    $("cp-draft").hidden = ACTIVE.includes(run.status) || !workflow(run);
    $("cp-start").hidden = true;
    $("cp-plan").hidden = true;
    $("cp-trace").hidden = false;
  }

  function bindStudio() {
    for (const tab of document.querySelectorAll(".studio-switch button")) {
      tab.addEventListener("click", () => pane(tab.dataset.pane));
    }
    $("cp-filter").addEventListener("click", (event) => {
      const button = event.currentTarget;
      button.setAttribute("aria-pressed", String(button.getAttribute("aria-pressed") !== "true"));
      traceCount();
    });
    $("cp-view-plan").addEventListener("click", () => {
      pane("canvas");
      const preview = $("cp-preview");
      preview.tabIndex = -1;
      preview.focus({preventScroll:true});
      preview.scrollIntoView({block:"nearest"});
    });
    let typing;
    $("cp-search").addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(() => loadRuns().catch(report), 250); });
    $("cp-more").addEventListener("click", () => loadRuns(true).catch(report));
    $("cp-save-view").addEventListener("click", saveView);
    $("cp-waiting").addEventListener("click", () => openWaiting().catch(report));
    $("cp-rename-open").addEventListener("click", rename);
    $("cp-rename").addEventListener("submit", (event) => saveName(event).catch(report));
    $("cp-rename").addEventListener("keydown", (event) => { if (event.key === "Escape") { $("cp-rename").hidden = true; $("cp-rename-open").focus(); } });
    $("cp-download").addEventListener("click", exportChat);
    // before the Enter handlers below: with a menu open, Enter chooses and does not send
    offer.read = readFile;
    state.start = compose($("cp-message"), offer);
    state.follow = compose($("cp-follow-text"), offer);
    $("cp-clear").addEventListener("click", () => clearHistoryFilters().catch(report));
    for (const key of ["cp-status","cp-age","cp-kind","cp-product","cp-has-tools","cp-mine"]) $(key).addEventListener("change", () => loadRuns().catch(report));
    $("cp-new").addEventListener("click", () => {
      clearView();
      $("cp-message").focus();
    });
    $("cp-draft").addEventListener("click", () => {
      const book = workflow(state.run);
      if (book) prepare(state.run.agent, book.id);
    });
    for (const field of [$("cp-message"), $("cp-follow-text")]) {
      field.addEventListener("keydown", event => {
        if (event.key !== "Enter" || event.shiftKey || event.isComposing || event.keyCode === 229) return;
        event.preventDefault();
        const submit = field.form.querySelector("button[type=submit]");
        if (!submit.disabled) field.form.requestSubmit(submit);
      });
    }
  }

  // ---- sign-in: authorization code + PKCE against Core's own OIDC endpoints ----------------------

  const b64url = (bytes) => btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

  async function signIn() {
    const verifier = b64url(crypto.getRandomValues(new Uint8Array(48)));
    const nonce = b64url(crypto.getRandomValues(new Uint8Array(16)));
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
    const back = location.pathname === cfg.callback_path ? cfg.home : location.pathname + location.search + location.hash;
    session.setItem(PKCE, JSON.stringify({ verifier, state: nonce, back }));
    const query = new URLSearchParams({
      response_type: "code",
      client_id: cfg.client_id,
      redirect_uri: cfg.redirect_uri,
      scope: cfg.scope,
      state: nonce,
      code_challenge: b64url(new Uint8Array(digest)),
      code_challenge_method: "S256",
      ui_locales: cfg.locale,
    });
    location.assign(`${cfg.authorize}?${query}`);
    throw new Redirecting();
  }

  async function finishSignIn() {
    const query = new URLSearchParams(location.search);
    const saved = JSON.parse(session.getItem(PKCE) || "null");
    session.removeItem(PKCE);
    if (query.get("error")) throw new Error(t("error.signin", { reason: query.get("error_description") || query.get("error") }));
    if (!saved || !query.get("code") || query.get("state") !== saved.state) throw new Error(t("error.state"));
    const response = await fetch(cfg.token, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({
        grant_type: "authorization_code",
        code: query.get("code"),
        redirect_uri: cfg.redirect_uri,
        client_id: cfg.client_id,
        code_verifier: saved.verifier,
      }),
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(t("error.signin", { reason: body.error_description || body.error || response.status }));
    session.setItem(TOKEN, JSON.stringify({ access: body.access_token, until: Date.now() + (body.expires_in - 30) * 1000 }));
    history.replaceState(null, "", saved.back || cfg.home);
  }

  function accessToken() {
    const saved = JSON.parse(session.getItem(TOKEN) || "null");
    return saved && saved.until > Date.now() ? saved.access : null;
  }

  // the person this page's token was given to: only for what to show, the server decides
  function me() {
    try { return JSON.parse(atob(accessToken().split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))).sub; } catch { return null; }
  }

  async function headers(extra) {
    const token = accessToken();
    if (!token) await signIn();
    const out = { Authorization: `Bearer ${token}`, Accept: "application/json", ...extra };
    if (state.org) out["X-Resana-Org"] = state.org;
    return out;
  }

  async function api(path, options = {}) {
    const init = { method: options.method || "GET", headers: await headers(options.body !== undefined ? { "Content-Type": "application/json" } : {}) };
    if (options.body !== undefined) init.body = JSON.stringify(options.body);
    if (options.signal) init.signal = options.signal;
    if (init.method === "GET") init.cache = "no-store";
    const response = await fetch(cfg.api + path, init);
    if (response.status === 401) {
      session.removeItem(TOKEN);
      await signIn();
    }
    const body = response.status === 204 ? null : await response.json().catch(() => null);
    if (!response.ok) throw new Error((body && (body.detail || body.title)) || t("error.generic"));
    return body;
  }

  function signOut() {
    session.removeItem(TOKEN);
    const query = new URLSearchParams({ client_id: cfg.client_id, post_logout_redirect_uri: cfg.home_url });
    location.assign(`${cfg.logout}?${query}`);
  }

  // ---- organizations and agents ---------------------------------------------------------------

  // Keep decisions bound to the company the person reviewed, including across tabs.
  const workspaceKey = () => ORG + "." + me();
  function rememberWorkspace() {
    window.localStorage.setItem(workspaceKey(), state.org);
    $("cp-view-name").value = "";
    drawViews();
  }
  function closeDecisions(card) {
    if (card.dataset.stale) return;
    card.dataset.stale = "true";
    card.querySelectorAll("[data-decision]").forEach(button => { button.disabled = true; });
    const warning = el("p", { role: "alert", class: "cp-company-warning", text: copy(
      "Company changed in another tab. Select this company again and reopen the request before deciding.",
      "شرکت در زبانهٔ دیگری تغییر کرد. برای تصمیم‌گیری، این شرکت را دوباره انتخاب کنید و درخواست را باز کنید."
    ) });
    card.querySelector(".cp-approval-context").after(warning);
  }
  window.addEventListener("storage", event => {
    if (event.key !== workspaceKey() || event.newValue === state.org) return;
    for (const card of document.querySelectorAll("#cp-approvals [data-company]")) closeDecisions(card);
  });

  async function loadOrgs() {
    state.org = null;
    state.orgs = (await api("/me/orgs")).items || [];
    const picker = $("cp-org");
    picker.replaceChildren(...state.orgs.map((org) => el("option", { value: org.id, text: cfg.locale === "en" && org.name_en ? org.name_en : org.name })));
    if (!state.orgs.length) {
      $("cp-no-org").hidden = false;
      $("cp-work").hidden = true;
      return false;
    }
    const requested = new URLSearchParams(location.search).get("org");
    const saved = requested || window.localStorage.getItem(workspaceKey()) || window.localStorage.getItem(ORG);
    state.org = state.orgs.some((org) => org.id === saved) ? saved : state.orgs[0].id;
    rememberWorkspace();
    picker.value = state.org;
    return true;
  }

  function setOrg(orgId) {
    if (!orgId || orgId === state.org || !state.orgs.some((org) => org.id === orgId)) return;
    state.org = orgId;
    $("cp-org").value = orgId;
    rememberWorkspace();
  }

  // Prompts the team saved; choosing one fills the message, the person edits its blanks and sends.
  function usePrompt(prompt, field) {
    field.value = prompt.text;
    field.focus();
    const blank = prompt.text.search(/\{[^{}\n]{1,40}\}/);
    if (blank >= 0) field.setSelectionRange(blank, prompt.text.indexOf("}", blank) + 1);
  }
  async function loadPrompts(again = false) {
    const box = $("cp-saved");
    let items = [];
    try { items = (await api("/workspace/prompts")).items || []; } catch (error) { console.warn(error); }
    state.prompts = items;
    box.hidden = !items.length;
    const picker = box.querySelector("select");
    picker.replaceChildren(el("option", { value: "", text: fa ? "انتخاب دستور" : "Choose a prompt" }), ...items.map((item) => el("option", { value: item.id, text: item.title })));
    const use = (id) => {
      const chosen = items.find((item) => item.id === id);
      if (!chosen) return;
      $("cp-playbook").value = "";
      showPlaybook();
      usePrompt(chosen, $("cp-message"));
    };
    picker.onchange = () => use(picker.value);
    const wanted = !again && new URLSearchParams(location.search).get("prompt");
    if (wanted) { picker.value = wanted; use(wanted); }
  }

  async function loadProducts() {
    state.products = (await api("/products?status=active")).items || [];
    const picker = $("cp-product");
    picker.replaceChildren(new Option(copy("Any", "همه"), ""), ...state.products.map((p) => new Option(p.name[cfg.locale] || p.id, p.id)));
  }

  async function loadAgents() {
    const items = (await api(`/agents/definitions?locale=${encodeURIComponent(cfg.locale)}`)).items || [];
    const company = state.orgs.find(o => o.id === state.org);
    if (!["owner", "admin"].includes(company?.role)) {
      const hire = items.find(a => a.id === "resana.hire_copilot");
      if (hire) hire.playbooks = hire.playbooks.filter(p => p.id !== "invite_teammate");
    }
    state.agents = new Map(items.filter((agent) => agent.executor === "core").map((agent) => [agent.id, agent]));
    const picker = $("cp-agent");
    picker.replaceChildren(...[...state.agents.values()].map((agent) => el("option", { value: agent.id, text: agent.name })));
    const asked = new URLSearchParams(location.search).get("agent");
    picker.value = state.agents.has(asked) ? asked : state.agents.has(cfg.default_agent) ? cfg.default_agent : picker.value;
    showAgent();
  }

  function showAgent() {
    const agent = state.agents.get($("cp-agent").value);
    $("cp-agent-name").textContent = agent?.name || "";
    $("cp-agent-about").textContent = agent ? agent.description : "";
    const picker = $("cp-playbook");
    const visible = (agent?.playbooks || []).filter(p => !continuation(agent.id, p.id));
    picker.replaceChildren(el("option", { value: "", text: t("free_chat") }), ...visible.map((p) => el("option", { value: p.id, text: p.title })));
    showPlaybook();
  }

  function productMark(tool) {
    const product = String(tool || "").split(".")[0];
    if (!["core","ahanroba","niroo","kadr","fori","pazira","moaref","tik","vaght","sohbat","shafaf","tavan","jaryan","vitrin","separ","jooya","masir","tajrobe"].includes(product)) return null;
    const name = product === "core" ? "resana-mark" : product+"-icon";
    return el("img",{src:"/static/img/"+name+".svg",alt:"",width:22,height:22,class:"step-mark"});
  }
  function teamRoles() {
    return {
      recruiter: copy("Recruiter", "کارشناس جذب"), hiring_manager: copy("Hiring manager", "مدیر استخدام"),
      interviewer: copy("Interviewer", "مصاحبه‌کننده"), viewer: copy("Viewer", "مشاهده‌گر"),
      employee: copy("Employee", "کارمند"), admin: copy("Admin", "مدیر"), owner: copy("Owner", "مالک"),
    };
  }

  function showPlaybook() {
    const agent = state.agents.get($("cp-agent").value);
    const playbook = agent && agent.playbooks.find((p) => p.id === $("cp-playbook").value);
    const fields = $("cp-inputs");
    fields.replaceChildren();
    $("cp-preview").replaceChildren();
    $("cp-instructions").hidden = Boolean(playbook?.steps?.length);
    $("cp-empty").hidden = Boolean(playbook);
    $("cp-workflow").hidden = !playbook;
    if (playbook) {
      $("cp-workflow").querySelector("h2").textContent = playbook.title;
      const products = new Set((playbook.steps || []).map(tool => tool.split(".")[0]));
      const logos = [...products].map(productMark).filter(Boolean);
      $("cp-workflow").querySelector(".studio-logos").replaceChildren(...(logos.length ? logos : [productMark("core")]));
      $("cp-view-plan").hidden = !playbook.steps?.length;
    }
    $("cp-chat").classList.toggle("studio-planning", Boolean(playbook));
    if (playbook) {
      $("cp-preview").append(el("h3", {text:playbook.title}));
    }
    if (playbook?.steps?.length) {
      const links = playbook.steps.map(tool => {
        const product = tool.split(".")[0];
        const link = new URL("/static/reference/index.html", location.origin);
        link.search = new URLSearchParams({ product, lang: cfg.locale, section: "tools", tool: tool.slice(product.length+1) });
        return el("li", {}, el("a", { href: link.href, target: "_blank", rel: "noopener" }, productMark(tool), el("span",{text:tool==="core.invite_member" ? copy("Review email invitation", "بررسی دعوت‌نامهٔ ایمیلی") : tool})));
      });
      $("cp-preview").append(el("small", { class: "muted", text: t("preview") }),el("ol",{class:"cp-steps",dir:"ltr"},links));
    }
    if (playbook?.id === "masir_library" && agent?.id === "resana.talent_copilot") {
      fields.append(el("p", {class:"hint",text:copy(
        "See your totals and up to 20 recent books and courses. Notes and links stay in Masir. Only you can open this report. No AI model is used.",
        "آمار کتابخانه و ۲۰ کتاب یا دورهٔ اخیر را ببینید. یادداشت‌ها و پیوندها در مسیر می‌مانند. فقط شما به این گزارش دسترسی دارید و از مدل هوش مصنوعی استفاده نمی‌شود."
      )}));
    }
    if (playbook?.id === "my_meetings" && agent?.id === "resana.hire_copilot") {
      fields.append(el("p", {class:"hint",text:copy(
        "See your next five meetings at this company in your account time zone. Only you can open this report. No AI model is used.",
        "پنج جلسهٔ بعدی خود را در این شرکت به وقت حساب کاربری‌تان ببینید. فقط شما به این گزارش دسترسی دارید. از مدل هوش مصنوعی استفاده نمی‌شود."
      )}));
    }
    if (playbook?.id === "market_comparison") fields.append(el("p",{class:"hint", text:t("market_notice")}));
    const invitation = playbook?.id === "invite_teammate" && agent?.id === "resana.hire_copilot";
    fields.classList.toggle("cp-invitation", invitation);
    if (invitation) {
      const current = state.orgs.find(o => o.id === state.org);
      fields.append(el("p", {class:"hint"}, el("strong", {}, el("bdi", {text:(!fa && current?.name_en) || current?.name})),
        copy(" · Review the email address and role before sending. No model is needed.",
             " · پیش از ارسال، ایمیل و نقش را بررسی کنید. این کار به مدل نیازی ندارد.")));
    }
    const rights = agent?.id === "resana.talent_copilot" && playbook?.id === "separ_rights";
    const bookingCode = agent?.id === "resana.talent_copilot" && playbook?.id === "tajrobe_find_session";
    const searchMentor = agent?.id === "resana.talent_copilot" && playbook?.id === mentorSearch;
    for (const name of playbook?.inputs || []) {
      const props = { class: "input", id: "cp-in-"+name, name, required: true, dataset: { input: name } };
      const label = rights ? copy("Your pay or workplace question", "پرسش شما دربارهٔ دستمزد یا حقوق کار")
        : searchMentor ? copy("What would you like help with?","برای چه موضوعی راهنمایی می‌خواهید؟")
        : bookingCode ? copy("Tajrobe booking code", "کد رزرو تجربه") : invitation
        ? (name === "role" ? copy("Teammate’s role", "نقش همکار") : copy("Teammate’s email", "ایمیل همکار"))
        : messages["fields."+name] || name.replaceAll("_"," ");
      const field = rights ? el("textarea", {...props, dir:"auto", rows:3, maxlength:1000, minlength:3, "aria-describedby":"cp-law-hint"})
        : name === "days" || (invitation && name === "role") ? el("select",props) : el("input",{...props, dir:"auto"});
      if (searchMentor) {
        field.maxLength = 100;
        field.setAttribute("aria-describedby","cp-mentor-hint");
      }
      if (bookingCode) {
        field.dir = "ltr";
        field.maxLength = 16;
        field.minLength = 2;
        field.pattern = "[A-Za-z0-9][A-Za-z0-9\\-]{1,15}";
        field.autocomplete = "off";
        field.spellcheck = false;
      }
      if (invitation && name === "role") {
        const current = state.orgs.find(o => o.id === state.org);
        field.add(new Option(copy("Choose a role", "نقش را انتخاب کنید"), "", true, true));
        for (const [key,title] of Object.entries(teamRoles())) {
          if (key !== "owner" || current?.role === "owner") field.add(new Option(title, key));
        }
      }
      if (invitation && name === "email") {
        field.type = "email";
        field.dir = "ltr";
        field.autocomplete = "off";
        field.maxLength = 320;
      }
      if (name === "days") {
        const days = new URLSearchParams(location.search).get("days");
        const value = ["7","30","90"].includes(days) ? Number(days) : 30;
        for (const n of [7,30,90]) field.add(new Option(n.toLocaleString(cfg.locale), n, false, n===value));
      }
      if (playbook.id === "market_comparison" && name === "job") field.maxLength = 100;
      fields.append(el("div", { class: "field" }, el("label", { for: props.id, text: label }), field));
      if (bookingCode) fields.append(el("p",{class:"hint",text:copy(
        "Only your own sessions are searched. No model or calendar change is involved.",
        "فقط جلسه‌های خودتان جستجو می‌شود. این کار به مدل نیازی ندارد و تقویم را تغییر نمی‌دهد."
      )}));
      if (searchMentor) fields.append(el("p",{class:"hint",id:"cp-mentor-hint",text:copy(
        "Choose a mentor and a time. Booking requires your approval.",
        "منتور و زمان جلسه را انتخاب کنید. رزرو به تأیید شما نیاز دارد."
      )}));
      if (rights) fields.append(el("p",{class:"hint",id:"cp-law-hint",text:copy(
        "Leave out personal details. Separ uses approved sources only. Each answered question counts toward your monthly allowance. No case will be opened.",
        "مشخصات شخصی را ننویسید. سپر فقط از منابع تأییدشده پاسخ می‌دهد. هر پاسخ از سهمیهٔ ماهانه کم می‌کند. پرونده‌ای باز نمی‌شود."
      )}));
    }
    if (["resana.hire_copilot", "resana.talent_copilot"].includes(agent?.id) && cfg.guidance?.includes(playbook?.id)) {
      const modes = el("select",{id:"cp-mode",class:"input",disabled:!cfg.model});
      for (const option of ["actions","risks","handover","raw"]) {
        modes.add(new Option(t(option), option, false, option===(cfg.model?"actions":"raw")));
      }
      const hint = el("span",{class:"hint",text:t(cfg.model?"limited":"model_off")});
      modes.onchange = () => { hint.hidden = modes.value==="raw"; };
      fields.append(el("div",{class:"field cp-choice"},el("label",{for:"cp-mode",text:t("guide_mode")}),modes,hint));
    }
    $("cp-inputs-hint").hidden = rights || bookingCode || searchMentor || agent?.id==="resana.hire_copilot" || !(playbook && playbook.inputs.length);
    $("cp-message-field").hidden = Boolean(playbook);
    $("cp-message").required = !playbook && !state.start?.hasFiles;
  }

  // Opaque references and public role titles stay in the URL fragment through PKCE.
  // Only a matching, explicitly requested organisation can receive the optional input.
  function prefill(play, org, fragment) {
    if (!org || org !== state.org || !fragment) return;
    const name = ["kadr_roles","moaref_roles","channel_review","shafaf_salary","offer_checks"].includes(play)
      ? "job" : ({fori_branch:"branch_id",niroo_hire:"hire_id",onboarding_preview:"onboarding_template_id"})[play];
    const control = name && $("cp-in-"+name);
    if (!control) return;
    const value = new URLSearchParams(fragment.slice(1)).get(name)?.trim();
    if (!value || value.length > 100 || /[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/u.test(value)) return;
    if (name !== "job" && !/^[A-Za-z0-9_-]+$/.test(value)) return;
    control.value = value;
  }

  // a value typed in a field: numbers, lists and objects as such, anything else as text
  function typed(text) {
    const raw = text.trim();
    if (/^(-?\d+(\.\d+)?|\[.*\]|\{.*\}|true|false)$/s.test(raw)) {
      try {
        return JSON.parse(raw);
      } catch (error) {
        return text;
      }
    }
    return text;
  }

  async function startRun(event) {
    event.preventDefault();
    const button = event.submitter || $("cp-start-button");
    if (button.disabled) return;
    const view = revision;
    button.disabled = true;
    try {
      const body = { agent: $("cp-agent").value, locale: cfg.locale };
      const playbook = $("cp-playbook").value;
      if (playbook) {
        body.playbook = playbook;
        const mode = $("cp-mode")?.value;
        if (mode && mode !== "raw") body.input = {guidance:mode};
        body.inputs = Object.fromEntries([...document.querySelectorAll("[data-input]")].map((input) => [
          input.dataset.input,
          ["separ_rights","tajrobe_find_session",mentorSearch].includes(body.playbook) ? input.value.trim() : body.agent !== "resana.hire_copilot"
            ? typed(input.value) : input.dataset.input === "days" ? Number(input.value) : input.value.trim(),
        ]));
      } else {
        body.message = state.start.message();
        if (!body.message) { $("cp-message").focus(); return; }
        if (state.start.answerOnly) body.answer_only = true;
      }
      if (playbook === "invite_teammate") {
        const input = $("cp-in-email");
        if (!input.dataset.attempt) input.dataset.attempt = crypto.randomUUID();
        body.idempotency_key = input.dataset.attempt;
        input.oninput = $("cp-in-role").onchange = () => { delete input.dataset.attempt; };
      }
      const acknowledge = playbook ? null : state.start.acknowledgement();
      const run = await api("/agents/runs", { method: "POST", body });
      if (view !== revision) return;
      acknowledge?.();
      const canOpen = () => {
        if (body.agent !== $("cp-agent").value || playbook !== $("cp-playbook").value) return false;
        if (!playbook && state.start.drafting) {
          state.start.saved();
          return false;
        }
        return true;
      };
      if (playbook === "invite_teammate" && canOpen()) showPlaybook();
      showError("");
      await loadRuns();
      if (revision === view && canOpen()) await openRun(run.id, canOpen);
    } catch (error) {
      if (revision === view && !(error instanceof Redirecting)) showError(error.message);
    } finally {
      button.disabled = false;
    }
  }

  // ---- runs -----------------------------------------------------------------------------------

  function agentName(id) {
    const agent = state.agents.get(id);
    return agent ? agent.name : id;
  }

  function runLabel(run) {
    const agent = state.agents.get(run.agent);
    const playbook = agent && run.input && agent.playbooks.find((p) => p.id === run.input.playbook);
    const period = run.agent === "resana.hire_copilot" && Number.isInteger(run.input?.inputs?.days)
      ? " · " + run.input.inputs.days.toLocaleString(cfg.locale) + (fa ? " روز" : " days") : "";
    const message = run.input?.message ? split(run.input.message) : null;
    return run.title || (playbook ? playbook.title + period : null) || message?.own ||
      (message?.files.length ? copy("File review", "بررسی فایل") : agentName(run.agent));
  }

  function dayOf(iso) {
    const age = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(iso).setHours(0, 0, 0, 0)) / 86400000);
    if (age <= 0) return copy("Today", "امروز");
    if (age === 1) return copy("Yesterday", "دیروز");
    if (age < 7) return copy("This week", "این هفته");
    return new Intl.DateTimeFormat(fa ? "fa-IR" : "en-GB", { month: "long", year: "numeric" }).format(new Date(iso));
  }

  let listing = 0;
  async function loadRuns(more = false) {
    const org = state.org;
    const turn = ++listing;
    const chosen = filters();
    const query = new URLSearchParams({ limit: 40, roots_only: "true", ...chosen });
    if (more && state.next) query.set("before", state.next);
    const page = await api("/agents/runs?" + query);
    if (org !== state.org || turn !== listing) return; // a later filter already asked
    const items = page.items || [];
    state.next = page.next;
    const list = $("cp-runs");
    if (!more) list.replaceChildren();
    let day = [...list.querySelectorAll("h3")].pop()?.textContent;
    list.append(
      ...items.flatMap((run) => [
        dayOf(run.created_at) !== day && el("h3", { text: (day = dayOf(run.created_at)) }),
        el(
          "button",
          { type: "button", class: `cp-run ${state.run && state.run.id === run.id ? "active" : ""}`, dataset: { run: run.id, status:run.status, started:run.created_at, tools:run.usage?.tool_calls||0,
            agent:run.agent,playbook:run.input?.playbook||"",kind:run.input?.guidance || run.input?.playbook==="pipeline_insights" ? "brief" : run.input?.playbook ? "plan" : "chat" }, onclick: () => openRun(run.id).catch(report) },
          el("span", { class: "cp-run-title", dir: "auto", text: runLabel(run) }),
          el("span", { class: "row" }, badge(t(`run_status.${run.status}`), RUN_TONE[run.status]), el("span", { class: "faint", text: when(run.created_at) })),
        ),
      ].filter(Boolean)),
    );
    const filtered = Object.keys(chosen).length > 0;
    const shown = list.querySelectorAll(".cp-run").length;
    $("cp-more").hidden = !page.next;
    $("cp-found").textContent = filtered ? shown.toLocaleString(cfg.locale) + (page.next ? "+" : "") : "";
    $("cp-no-runs").hidden = shown > 0 || filtered;
    $("cp-no-results").hidden = shown > 0 || !filtered;
    selectHistory();
    loadWaiting().catch(report);
  }

  function stopFollowing() {
    if (state.stream) state.stream.abort();
    state.stream = null;
  }

  async function traceTo(run, after, view, signal) {
    const page = (run.step_list || []).filter(step => step.seq > after);
    let cursor = page.at(-1)?.seq ?? after;
    while (cursor < run.steps && view === revision) {
      const more = await api(`/agents/runs/${encodeURIComponent(run.id)}/steps?after=${cursor}`, { signal });
      const rows = more.items.filter(step => step.seq > cursor && step.seq <= run.steps);
      if (!rows.length || rows.at(-1).seq <= cursor) throw new Error(t("error.generic"));
      page.push(...rows);
      cursor = rows.at(-1).seq;
    }
    return page;
  }

  function recovery(run) {
    const section = $("cp-recovery");
    const reason = run.status === "awaiting_approval" ? "approval_required"
      : run.status === "failed" ? run.stop_reason || "other"
      : run.status === "budget_exhausted" ? "budget_exhausted" : null;
    if (!reason) {
      section.hidden = true;
      section.replaceChildren();
      delete section.dataset.reason;
      return;
    }
    const guidance = {
      missing_proof: [
        copy("Evidence needed", "نیاز به مدرک"),
        copy("Check the requested document or record in the source product. Add the missing evidence there before continuing.",
          "مدرک یا سابقهٔ خواسته‌شده را در محصول مربوط بررسی و تکمیل کنید، سپس ادامه دهید."),
      ],
      approval_required: [
        copy("Waiting for a decision", "در انتظار تصمیم"),
        copy("Review the exact changes and recipients below. Only the designated reviewer can approve or decline.",
          "تغییرات و دریافت‌کنندگان را پایین بخوانید. فقط بررسی‌کنندهٔ تعیین‌شده می‌تواند تأیید یا رد کند."),
      ],
      provider_rejected: [
        copy("The provider declined this request", "سرویس درخواست را نپذیرفت"),
        copy("Ask your workspace administrator to check access and provider policy before trying again.",
          "پیش از تلاش دوباره، از مدیر فضای کار بخواهید دسترسی و سیاست‌های سرویس را بررسی کند."),
      ],
      rate_limited: [
        copy("Request limit reached", "سقف درخواست‌ها پر شده است"),
        copy("Wait for the limit to reset. Check the saved results before starting another request.",
          "تا آزاد شدن سهمیه صبر کنید. پیش از درخواست تازه، نتایج ثبت‌شده را بررسی کنید."),
      ],
      unavailable: [
        copy("Service unavailable", "سرویس در دسترس نیست"),
        copy("Check the status here when the service returns. Verify any pending change in the source product before resubmitting.",
          "پس از بازگشت سرویس، وضعیت را اینجا بررسی کنید. پیش از ارسال دوباره، تغییرهای معلق را در محصول مربوط بررسی کنید."),
      ],
      delivery_unconfirmed: [
        copy("Delivery unconfirmed", "نتیجهٔ ارسال مشخص نیست"),
        copy("This action may already have happened. Check the destination record and delivery history before taking any further action. Resana will not resend it.",
          "ممکن است این اقدام انجام شده باشد. پیش از هر اقدام دیگری، پروندهٔ مقصد و سابقهٔ ارسال را بررسی کنید. رسانا آن را دوباره ارسال نمی‌کند."),
      ],
      budget_exhausted: [
        copy("Run limit reached", "ظرفیت این اجرا تمام شد"),
        copy("Check what finished. Ask for only the unfinished step in a new conversation.",
          "نتایج ثبت‌شده را ببینید. فقط مرحلهٔ ناتمام را در گفت‌وگویی تازه درخواست کنید."),
      ],
      other: [
        copy("This run stopped", "این اجرا متوقف شد"),
        copy("Review completed steps and confirm any pending action in its product before starting again.",
          "مراحل انجام‌شده را ببینید و پیش از شروع دوباره، نتیجهٔ اقدام‌های معلق را در محصول مربوط بررسی کنید."),
      ],
    };
    const key = Object.hasOwn(guidance, reason) ? reason : "other";
    const [title, instruction] = guidance[key];
    // Re-open only a supported read workflow of this user. Preparing it clears
    // old arguments, attachments and decisions. Submission is a separate action.
    const mode = run.input?.guidance;
    const canPrepare = run.status === "failed" && run.on_behalf_of === me() &&
      run.org_id === state.org && ["unavailable","other","rate_limited"].includes(key) &&
      ["actions","risks","handover"].includes(mode) &&
      ["resana.hire_copilot","resana.talent_copilot"].includes(run.agent) &&
      cfg.guidance?.includes(run.input.playbook) && workflow(run);
    const prepareReport = canPrepare ? el("button", {
      type:"button", class:"btn sm secondary", "data-prepare-report":true,
      text:copy("Prepare a new report", "آماده‌سازی گزارش تازه"),
      onclick: () => {
        if (state.run?.id !== run.id || state.org !== run.org_id) return;
        prepare(run.agent,run.input.playbook);
        const picker = $("cp-mode");
        if (picker && !picker.disabled) {
          picker.value = mode;
          picker.dispatchEvent(new Event("change"));
        }
      },
    }) : null;
    // Only this request's results belong in recovery. An earlier successful change
    // must never look like a receipt for the last message in the conversation.
    const start = state.steps.findLastIndex(s => s.kind === "user_message");
    const done = state.steps.slice(start + 1).filter(s => s.kind === "tool_result" && s.payload?.status === "ok");
    const actions = done.filter(({payload:p}) => ["write", "outward", "critical"].includes(p.tool_class)
      && p.outcome?.status === "ok" && p.tool && p.outcome.tool === p.tool);
    const pending = actions.some(s => s.payload.outcome.result?.status === "pending_approval");
    const warning = actions.length ? el("p", {
      "data-action-reply": pending ? "pending" : "received",
      text: pending
        ? copy("The product is waiting for approval. Check the request there before taking another action.",
          "محصول در انتظار تأیید است. پیش از اقدام بعدی، درخواست را در همان محصول بررسی کنید.")
        : copy("A product replied to a change request. Check the recorded result before repeating the action.",
          "پاسخ محصول به درخواست تغییر ثبت شد. پیش از تکرار اقدام، نتیجه را بررسی کنید."),
    }) : null;
    const details = el("details", {open:Boolean(warning)}, el("summary", {text:
      copy("Results for this request", "نتایج این درخواست") + " · " + done.length.toLocaleString(cfg.locale)}),
      el("ul", {}, ...done.map(s => el("li", {}, productMark(s.payload.tool),
        el("bdi", {dir:"ltr",text:s.payload.tool}), el("time", {text:when(s.at)}),
        el("button", {type:"button", class:"btn sm secondary", "data-show-step":s.seq,
          "aria-controls":"cp-steps", text:copy("View step", "دیدن مرحله"),
          "aria-label":copy("View step", "دیدن مرحله") + " " + s.seq.toLocaleString(cfg.locale) + " · " + s.payload.tool,
          onclick:event => showStep(s.seq, event.currentTarget),
        })))));
    const status = el("span", {role:"status"});
    const check = el("button", {type:"button", class:"btn sm secondary", "data-refresh":true,
      text:copy("Check status", "بررسی وضعیت")});
    check.onclick = async () => {
      // Keep keyboard focus in place while the read is in flight.
      if (check.getAttribute("aria-disabled") === "true") return;
      const view = revision;
      const timeout = new AbortController();
      const timer = setTimeout(() => timeout.abort(), 9000);
      check.setAttribute("aria-disabled", "true");
      status.textContent = copy("Checking…", "در حال بررسی…");
      try {
        const latest = await api(`/agents/runs/${encodeURIComponent(run.id)}?steps=${Boolean(run.input?.guidance)}`, { signal:timeout.signal });
        if (view !== revision || state.run?.id !== latest.id || state.org !== latest.org_id) return;
        const more = await traceTo(latest, state.lastSeq, view, timeout.signal);
        if (view !== revision || state.run?.id !== latest.id || state.org !== latest.org_id) return;
        if (more.length || latest.status !== run.status || latest.stop_reason !== run.stop_reason) {
          await openRun(run.id);
          if (state.run?.id === run.id) {
            const updated = section.querySelector("button[data-refresh]") || $("cp-run-title");
            if (updated.tagName !== "BUTTON") updated.tabIndex = -1;
            updated.focus();
          }
        } else {
          status.textContent = copy("Unchanged. No actions repeated.", "تغییری نکرد. هیچ اقدامی تکرار نشد.");
        }
      } catch {
        status.textContent = copy("Could not check. Earlier results are still here.", "بررسی ممکن نشد. نتایج قبلی همچنان در دسترس‌اند.");
      } finally {
        clearTimeout(timer);
        check.removeAttribute("aria-disabled");
      }
    };
    section.dataset.reason = key;
    section.replaceChildren(
      el("h3", {id:"cp-recovery-title",text:title}),
      el("p", {text:instruction}), ...(warning ? [warning] : []), ...(done.length ? [details] : []),
      el("div", {class:"cp-check-state"}, check, prepareReport, status),
    );
    section.hidden = false;
  }

  async function openRun(runId, canOpen = () => true) {
    const view = ++revision;
    const run = await api(`/agents/runs/${encodeURIComponent(runId)}`);
    if (view !== revision || run.org_id !== state.org) return;
    const historySteps = await traceTo(run, 0, view);
    if (view !== revision || run.org_id !== state.org || !canOpen()) return;
    stopFollowing();
    showError("");
    pane("chat");
    $("cp-messages").replaceChildren();
    $("cp-approvals").replaceChildren();
    $("cp-approvals-wrap").hidden = true;
    if (state.run?.id !== run.id) {
      $("cp-follow-text").value = "";
      state.follow.clear();
    }
    $("cp-filter").setAttribute("aria-pressed", "false");
    $("cp-chat").classList.remove("studio-planning");
    setOrg(run.org_id);
    state.run = run;
    state.lastSeq = 0;
    $("cp-empty").hidden = true;
    $("cp-run").hidden = false;
    $("cp-steps").replaceChildren();
    state.steps = [];
    $("cp-rename").hidden = true;
    for (const step of historySteps) addStep(step, true);
    traceCount();
    showRun(run);
    history.replaceState(null, "", `${cfg.home}?run=${encodeURIComponent(run.id)}`);
    selectHistory();
    notifyTeam();
    $("cp-thread").scrollTop = 0;
    $("cp-canvas").scrollTop = 0;
    await loadApprovals();
    if (view !== revision) return;
    // On small screens, open a finished chat at its answer. Keep approvals
    // and error recovery in charge of focus, and never scroll a different run.
    if (run.status === "succeeded" && !run.input?.playbook && !state.focus &&
        $("cp-approvals-wrap").hidden && matchMedia("(max-width: 640px)").matches) {
      const answer = $("cp-messages").querySelector(".studio-message.studio-agent:last-of-type");
      const thread = $("cp-thread");
      if (answer && thread.scrollTop === 0 && thread.scrollHeight > thread.clientHeight) {
        thread.scrollTop = Math.max(0, answer.getBoundingClientRect().top - thread.getBoundingClientRect().top - 16);
      }
    }
    if (ACTIVE.includes(run.status) && run.status !== "awaiting_approval") follow(run.id);
  }

  function showSources(run) {
    const box = $("cp-sources");
    const records = run?.guided_sources;
    if (!Array.isArray(records) || !records.length || run.org_id !== state.org) {
      box.hidden = true;
      box.open = false;
      box.replaceChildren();
      delete box.dataset.run;
      return;
    }
    // A repeated status poll must not steal focus or reopen a closed panel.
    if (box.dataset.run === run.id) return;
    const fa = cfg.locale === "fa";
    const words = pair => pair[Number(fa)];
    const fmt = new Intl.NumberFormat(cfg.locale);
    const title = copy("Source figures","آمار منابع");
    const summary = el("summary", {},
      el("span",{text:title}),
      el("span",{class:"source-count",text:fmt.format(records.length)}),
    );
    const picker = el("div",{class:"source-picker",role:"group","aria-label":copy("Result to inspect","انتخاب گزارش")});
    const detail = el("div",{id:"cp-source-details","aria-live":"polite","aria-atomic":"true"});
    function select(index, move) {
      const record = records[index];
      const product = record.product;
      for (const [k,button] of Array.from(picker.children).entries()) {
        button.setAttribute("aria-pressed",String(k === index));
      }
      const list = el("dl",{"aria-label":words(record.caption)});
      for (const field of record.fields) {
        list.append(el("div",{},el("dt",{text:words(field.label)}),el("dd",{text:fmt.format(field.value)})));
      }
      const guide = el("a", {href:"/products/"+encodeURIComponent(product)+"?lang="+cfg.locale, "data-guide":product},
        copy("Product guide","راهنمای محصول"),el("span",{"aria-hidden":"true",text:fa?"←":"→"}));
      const pageNote = copy(
        "More results are available. These figures cover only the page that was read.",
        "نتایج بیشتری وجود دارد. این آمار فقط مربوط به صفحهٔ بررسی‌شده است.");
      const note = record.note && el("p",{class:"source-note",text:words(record.note)});
      const more = record.more_pages && el("p",{class:"source-note","data-pages":true,text:pageNote});
      const body = [list, note, more, guide].filter(Boolean);
      detail.replaceChildren(...body);
      if (move) picker.children[index].focus();
    }
    for (const [i,record] of records.entries()) {
      const button = el("button",{
        type:"button","aria-controls":detail.id,"data-source":i,
        onclick:()=>select(i,false),
        onkeydown:event=>{
          if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
          const delta = fa ? -1 : 1;
          const next = {
            Home:0, End:records.length-1, ArrowLeft:i-delta, ArrowRight:i+delta, ArrowUp:i-1, ArrowDown:i+1,
          };
          if (!Object.hasOwn(next,event.key)) return;
          event.preventDefault();
          select((next[event.key]+records.length)%records.length,true);
        },
      },productMark(record.product),el("span",{text:words(record.caption)}));
      picker.append(button);
    }
    box.replaceChildren(summary);
    if (run.status !== "succeeded") {
      box.append(el("p",{class:"source-status",text:copy(
        "The summary is incomplete. These figures came from the completed reads.",
        "خلاصه آماده نشد. آمار زیر از بررسی‌های کامل‌شده به دست آمده است.")}));
    }
    box.append(picker,detail);
    box.dataset.run = run.id;
    box.hidden = false;
    box.open = run.status !== "succeeded";
    select(0,false);
  }

  function showRun(run) {
    showTrace(run);
    $("cp-run-title").textContent = runLabel(run);
    $("cp-run-meta").replaceChildren(
      badge(t(`run_status.${run.status}`), RUN_TONE[run.status]),
      el("span", { class: "faint", text: `${agentName(run.agent)} · ${t("run.started", { when: when(run.created_at) })}` }),
    );
    $("cp-run").dataset.status = run.status;
    const answer = run.output?.answer;
    showSources(run);
    const reserve = $("cp-reserve"), calendar = $("cp-calendar");
    for (const link of [reserve,calendar]) {
      link.hidden = true;
      link.removeAttribute("href");
    }
    const report = $("cp-brief");
    report.hidden = !(run.status === "succeeded" && answer && (run.input?.guidance || run.input?.playbook === "pipeline_insights"));
    const priorities = $("cp-priorities");
    priorities.hidden = true;
    priorities.replaceChildren();
    if (!report.hidden) {
      $("cp-answer").textContent = answer;
      if (run.org_id === state.org && run.agent === "resana.hire_copilot" &&
          run.input?.playbook === "pipeline_snapshot" && run.input?.guidance === "actions") {
        const model = state.steps.findLast(s=>s.kind==="assistant" && s.payload?.source==="model");
        const links = window.resanaWidgets.priorities(run.org_id,model?.payload?.priorities,run.input?.inputs?.days);
        if (links.length) {
          priorities.append(...links);
          priorities.hidden = false;
        }
      }
      if (run.org_id === state.org && run.on_behalf_of === me() && run.requested_by === me()) {
        if (run.agent === "resana.hire_copilot") {
          reserve.href = "/orgs/"+encodeURIComponent(run.org_id)+"/focus/"+encodeURIComponent(run.id)+"?lang="+cfg.locale;
          reserve.hidden = false;
        } else if (run.agent === "resana.talent_copilot") {
          calendar.href = "/account/calendar?lang="+cfg.locale;
          calendar.hidden = false;
        }
      }
      $("cp-export").onclick = () => {
        const content = [runLabel(run),when(run.created_at),answer].join("\n\n");
        const url = URL.createObjectURL(new Blob([content],{type:"text/plain;charset=utf-8"}));
        el("a",{href:url,download:"resana-brief.txt"}).click();
        setTimeout(()=>URL.revokeObjectURL(url),5000);
      };
    }
    $("cp-cancel").hidden = !ACTIVE.includes(run.status);
    $("cp-follow-up").hidden = run.status === "cancelled" || !run.input || Boolean(run.input.playbook)
      || (run.executor === "core" && run.on_behalf_of !== me());
    $("cp-rename-open").hidden = run.on_behalf_of !== me() && run.requested_by !== me();
    const reason = run.error || (run.status === "awaiting_approval" ? null : run.status_reason);
    const failures = cfg.failure_messages || {};
    const known = Object.hasOwn(failures, reason) ? failures[reason] : null;
    $("cp-run-reason").textContent = known || "";
    $("cp-run-reason").hidden = !known;
    recovery(run);
    if (run.agent === "resana.talent_copilot" && run.input?.playbook === mentorRequest &&
        run.output?.results?.[0]?.status === "rejected") {
      $("cp-run-reason").textContent = copy("Booking declined. No session was booked.","درخواست رزرو رد شد. جلسه‌ای رزرو نشد.");
      $("cp-run-reason").hidden = false;
    }
    const receipt = $("cp-invite-result");
    receipt.hidden = true;
    receipt.replaceChildren();
    if (run.input?.playbook === "invite_teammate" && run.agent === "resana.hire_copilot" &&
        run.org_id === state.org && !ACTIVE.includes(run.status)) {
      const rejected = run.output?.results?.[0]?.status === "rejected";
      const message = run.status === "succeeded"
        ? copy("Invitation created.", "دعوت‌نامه ایجاد شد.")
        : rejected ? copy("Invitation declined. No email was sent.", "دعوت‌نامه رد شد و ایمیلی ارسال نشد.")
        : copy("Check pending invitations before trying again.", "پیش از تلاش دوباره، دعوت‌های در انتظار را بررسی کنید.");
      receipt.append(el("span", {text:message}));
      if (run.status === "succeeded") {
        const status = el("span", {class:"cp-mail-state"});
        const retry = el("button", {type:"button", class:"btn sm secondary", text:copy("Refresh email status", "به‌روزرسانی وضعیت ایمیل")});
        receipt.append(status, retry);
        const labels = {
          queued:copy("Email queued.", "ایمیل در صف ارسال است."),
          retrying:copy("The mail service will retry automatically.", "سامانه به‌طور خودکار دوباره برای ارسال ایمیل تلاش می‌کند."),
          accepted:copy("The mail server accepted the email. Inbox delivery is unconfirmed.", "سرور ایمیل پیام را پذیرفت. دریافت در صندوق ورودی هنوز تأیید نشده است."),
          failed:copy("Email delivery failed. Check the invitation before sending again.", "ارسال ایمیل ناموفق بود. پیش از ارسال دوباره دعوت‌نامه را بررسی کنید."),
          unsent:copy("Email was not sent. Review the invitation.", "ایمیل ارسال نشد. دعوت‌نامه را بررسی کنید.")
        };
        retry.onclick = async () => {
          retry.disabled = true;
          const timer = new AbortController();
          const timeout = setTimeout(() => timer.abort(), 8000);
          try {
            const response = await fetch("/orgs/"+encodeURIComponent(run.org_id)+"/copilot/"+encodeURIComponent(run.id)+"/invitation-status",
              {cache:"no-store", redirect:"error", signal:timer.signal});
            const result = response.ok ? await response.json() : {};
            status.textContent = Object.hasOwn(labels, result.state) ? labels[result.state]
              : copy("Email status unavailable.", "وضعیت ایمیل در دسترس نیست.");
          } catch {
            status.textContent = copy("Could not check email status. Try refreshing it.", "بررسی وضعیت ایمیل ممکن نشد. دوباره تلاش کنید.");
          } finally {
            clearTimeout(timeout);
            retry.disabled = false;
          }
        };
        void retry.onclick();
      }
      receipt.append(el("a", { href:"/orgs/"+encodeURIComponent(run.org_id)+"/members",
        text:copy("Review members and invitations", "بررسی اعضا و دعوت‌نامه‌ها") }));
      receipt.hidden = false;
    }
  }

  async function refreshRun() {
    if (!state.run) return;
    const view = revision;
    const withSources = Boolean(state.run.input?.guidance);
    const run = await api(`/agents/runs/${encodeURIComponent(state.run.id)}?steps=${withSources}`);
    if (view !== revision || state.run?.id !== run.id) return;
    state.run = run;
    showRun(run);
    notifyTeam();
    await loadApprovals();
    await loadRuns();
    return run;
  }

  // the run's server-sent events, read with fetch so the token goes in a header
  async function follow(runId) {
    stopFollowing();
    const control = new AbortController();
    state.stream = control;
    while (!control.signal.aborted) {
      let ended = null;
      try {
        const response = await fetch(`${cfg.api}/agents/runs/${encodeURIComponent(runId)}/stream?after=${state.lastSeq}`, {
          headers: { ...(await headers({ Accept: "text/event-stream" })), "Last-Event-ID": String(state.lastSeq) },
          signal: control.signal,
        });
        if (response.status === 401) {
          session.removeItem(TOKEN);
          await signIn();
        }
        if (!response.ok) throw new Error(t("error.generic"));
        const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
        let buffer = "";
        for (;;) {
          const { value, done } = await reader.read();
          if (control.signal.aborted || state.run?.id !== runId) return;
          if (done) break;
          buffer += value;
          let cut;
          while ((cut = buffer.indexOf("\n\n")) >= 0) {
            const block = buffer.slice(0, cut);
            buffer = buffer.slice(cut + 2);
            let event = "message";
            let data = "";
            for (const line of block.split("\n")) {
              if (line.startsWith("event: ")) event = line.slice(7);
              else if (line.startsWith("data: ")) data += line.slice(6);
            }
            if (event === "step" && data) addStep(JSON.parse(data));
            else if (event === "end" && data) ended = JSON.parse(data).status;
          }
        }
      } catch (error) {
        if (control.signal.aborted || error instanceof Redirecting) return;
        await sleep(2000);
        continue;
      }
      if (ended) {
        if (state.stream === control) state.stream = null;
        await refreshRun().catch(report);
        return;
      }
      await sleep(500);
    }
  }

  function addStep(step, replay = false) {
    if (step.seq <= state.lastSeq) return;
    state.lastSeq = step.seq;
    state.steps.push(step);
    const node = renderStep(step);
    const thread = $("cp-thread");
    const pinned = thread.scrollHeight - thread.scrollTop - thread.clientHeight < 90;
    if (node) {
      $("cp-steps").append(node);
      message(step);
      toolCard(step);
      if (!replay) traceCount();
    }
    if (!replay && pinned) {
      const result = $("cp-messages").lastElementChild;
      if (result?.matches(".cp-meetings,.cp-library,.cp-applications")) {
        // Keep a long interactive result readable from its heading. Do not steal
        // focus or scroll the person away from a previous step they are inspecting.
        const top = result.getBoundingClientRect().top - thread.getBoundingClientRect().top;
        thread.scrollTop += top - 14;
      } else {
        thread.scrollTop = thread.scrollHeight;
      }
    }
    if (!replay && step.kind === "status" && state.run) {
      state.run.status = step.payload.status;
      state.run.stop_reason = step.payload.stop_reason;
      showRun(state.run);
    }
  }

  async function readFile(file) {
    const body = new FormData();
    body.append("file", file, file.name);
    const response = await fetch(`${cfg.api}/documents/text`, { method: "POST", headers: await headers(), body });
    if (response.status === 401) { session.removeItem(TOKEN); await signIn(); }
    const out = await response.json().catch(() => null);
    if (!response.ok) throw new Error(t(response.status === 429 ? "file.wait" : response.status === 413 ? "file.large" : response.status === 503 ? "file.off" : "file.unreadable"));
    return out;
  }

  // the steps show the start of an answer as plain words; the conversation shows it whole
  function gist(text) {
    const plain = text
      .split("\n")
      .filter((line) => !/^\s*\|?[\s:|-]+\|?\s*$/.test(line))
      .map((line) => line.replace(/^\s*(#{1,6}|>|[-*+])\s+/, "").replace(/^\s*\|\s*|\s*\|\s*$/g, "").replace(/\s*\|\s*/g, " · "))
      .join("\n")
      .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/\*\*|__|`/g, "")
      .trim();
    return plain.length > 240 ? `${plain.slice(0, 240).trimEnd()}…` : plain;
  }

  function preview(value) {
    const text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
    return text.length > 1200 ? `${text.slice(0, 1200)}…` : text;
  }

  function renderStep(step) {
    const p = step.payload || {};
    const item = (who, ...body) => el("li", { class: `cp-step cp-${step.kind}`, dataset: { seq: step.seq, kind: step.kind } }, el("div", { class: "cp-step-head" }, el("strong", { text: who }), el("span", { class: "faint", text: when(step.at) })), ...body);
    switch (step.kind) {
      case "user_message":
        if (p.author==="playbook" && state.run?.input?.guidance) return item(t("guide_mode"),t(state.run.input.guidance));
        return item(p.author === "playbook" ? t("step.playbook") : t("step.you"), el("p", { class: "cp-text", text: p.content || "" }));
      case "assistant": {
        if (p.source==="model" && (state.run?.input?.guidance || state.run?.input?.playbook==="pipeline_insights")) return item(t("report"),badge(p.model));
        const calls = (p.tool_calls || []).map((call) => el("li", {}, productMark(call.name),el("code", { class: "ltr", text: call.name }), call.reason ? ` · ${call.reason}` : ""));
        const head = p.source === "plan" ? t("step.plan", { title: state.run?.input?.guidance ? runLabel(state.run) : p.content || "" }) : gist(p.content || "");
        return item(t("step.agent"), head ? el("p", { class: "cp-text", text: head }) : null, calls.length ? el("ul", { class: "cp-calls" }, calls) : null);
      }
      case "tool_result": {
        const outcome = p.outcome || {};
        if (state.run?.input?.guidance && p.status==="ok" && outcome.result) {
          const list = el("dl",{class:"cp-metrics"});
          const metric = (key, value) => {
            if (value && typeof value === "object") {
              for (const [sub,number] of Object.entries(value)) metric(key+" "+sub,number);
              return;
            }
            const label = messages["metric."+key] || key.replaceAll("_"," ");
            list.append(el("div",{},el("dt",{text:label}),el("dd",{text:typeof value==="number"?value.toLocaleString(cfg.locale):typeof value==="boolean"?t(value?"yes":"no"):String(value)})));
          };
          for (const [key,value] of Object.entries(outcome.result)) metric(key,value);
          return item(t("facts")+" · "+p.tool,productMark(p.tool),list,replayButton(p));
        }
        if (p.status === "rejected") {
          return item(
            t("step.result", {tool:p.tool || ""}),
            badge(t("outcome.rejected"), OUTCOME_TONE.rejected),
          );
        }
        const detail = outcome.message || (outcome.result !== undefined ? preview(outcome.result) : "");
        return item(
          t("step.result", { tool: p.tool || "" }),
          el("div", { class: "row" }, badge(t(`outcome.${p.status}`), OUTCOME_TONE[p.status]), badge(t(`class.${p.tool_class}`), CLASS_TONE[p.tool_class])),
          outcome.message ? el("p", { class: "cp-text", text: outcome.message }) : null,
          detail && !outcome.message ? el("details", { class: "cp-data" }, el("summary", { text: t("raw_data") }), el("pre", { class: "cp-pre ltr", text: detail })) : null,
          replayButton(p),
        );
      }
      case "status":
        return item(t("step.status", { status: t(`run_status.${p.status}`) }), Object.hasOwn(cfg.failure_messages || {}, p.reason) ? el("p", { class: "faint", text: cfg.failure_messages[p.reason] }) : null);
      case "recovered":
        return item(t("step.recovered"));
      case "error":
        return item(t("step.error", { message: p.message || "" }));
      default:
        return null;
    }
  }

  async function cancelRun() {
    if (!state.run || !window.confirm(t("confirm.cancel"))) return;
    const id = state.run.id;
    await api(`/agents/runs/${encodeURIComponent(id)}/cancel`, { method: "POST" });
    if (state.run?.id !== id) return;
    await openRun(id);
    await loadRuns();
  }

  async function sendMessage(event) {
    event.preventDefault();
    if (!state.run) return;
    const id = state.run.id;
    const submit = $("cp-follow-up").querySelector("button[type=submit]");
    if (submit.disabled) return;
    const content = state.follow.message();
    if (!content) return;
    const acknowledge = state.follow.acknowledgement();
    submit.disabled = true;
    try {
      const body = state.follow.answerOnly ? {content, answer_only:true} : {content};
      await api(`/agents/runs/${encodeURIComponent(id)}/messages`, { method: "POST", body });
      if (state.run?.id !== id) return;
      acknowledge();
      if (state.follow.drafting) state.follow.saved();
      showError("");
      await refreshRun();
      if (state.run?.id === id) follow(id);
    } finally {
      submit.disabled = false;
    }
  }

  // ---- approvals ------------------------------------------------------------------------------

  // Refreshing the run while an approver is editing must not silently replace
  // their draft with the original values. Never reuse a changed or stale card.
  const renderedApprovals = new WeakMap();
  let approvalRequest = 0;
  async function loadApprovals() {
    const box = $("cp-approvals");
    if (!state.run) return;
    const ticket = ++approvalRequest;
    const view = revision;
    const runId = state.run.id;
    const current = () => ticket === approvalRequest && view === revision && state.run?.id === runId;
    const query = new URLSearchParams({ run_id: runId, status: "pending" });
    const page = await api(`/approvals?${query}`);
    const items = page.items || [];
    if (!current()) return;
    if (state.focus && !items.some(a => a.id === state.focus)) {
      const selected = await api(`/approvals/${encodeURIComponent(state.focus)}`);
      if (!current()) return;
      if (selected.run_id === runId && selected.status === "pending") items.unshift(selected);
    }
    const pending = items.filter((approval) => !state.decided.has(approval.id)).map(approval => {
      const prior = box.querySelector(`[data-approval="${CSS.escape(approval.id)}"]`);
      const key = JSON.stringify(approval);
      if (prior && !prior.dataset.stale && renderedApprovals.get(prior) === key) return prior;
      const card = approvalCard(approval);
      renderedApprovals.set(card, key);
      return card;
    });
    const decided = [...state.decided].filter(([, run]) => run === runId).map(([id]) => decidedCard(id));
    if (decided.length || page.next || box.childElementCount !== pending.length ||
        pending.some((card,i) => box.children[i] !== card)) {
      box.replaceChildren(...pending, ...decided);
    }
    if (page.next) {
      const more = el("button", {type:"button", class:"btn secondary", text:copy("Show more requests", "نمایش درخواست‌های بیشتر")});
      box.append(more);
      more.addEventListener("click", async () => {
        more.disabled = true;
        try {
          query.set("before", page.next);
          const batch = await api(`/approvals?${query}`);
          if (!more.isConnected || state.run?.id !== runId) return;
          const present = new Set(Array.from(box.querySelectorAll("[data-approval]"), node => node.dataset.approval));
          const cards = batch.items.filter(a => !present.has(a.id) && !state.decided.has(a.id)).map(approvalCard);
          more.before(...cards);
          page.next = batch.next;
          if (!page.next) more.remove();
          if (cards.length) {
            cards[0].tabIndex = -1;
            cards[0].focus();
          }
        } catch (error) { report(error); }
        finally { more.disabled = false; }
      });
    }
    $("cp-approvals-wrap").hidden = !box.childElementCount;
    if (state.focus) {
      const card = box.querySelector(`[data-approval="${CSS.escape(state.focus)}"]`);
      if (card) {
        card.classList.add("focus");
        card.scrollIntoView({ block: "center" });
      }
      state.focus = null;
    }
  }

  function decidedCard(id) {
    return el(
      "article",
      { class: "card flat cp-approval decided", dataset: { approval: id } },
      el("p", { class: "muted", text: t("approval.decided") }),
    );
  }

  function approvalCard(approval) {
    const company = state.orgs.find(org => org.id === approval.org_id);
    const companyName = company && ((!fa && company.name_en) || company.name);
    const roles = teamRoles();
    const summary = approval.summary || {};
    const editable = new Set(approval.editable || []);
    const payload = approval.payload || {};
    const inviting = approval.product === "core" && approval.action === "core.invite_member" &&
      approval.kind === "tool_call";
    const mentorActions = {
      "tajrobe.book_session": copy("Approve booking", "تأیید رزرو"),
      "tajrobe.cancel_session": copy("Approve cancellation", "تأیید لغو جلسه"),
      "tajrobe.ask_question": copy("Approve sending", "تأیید ارسال پرسش")
    };
    const mentoring = approval.product === "core" && approval.kind === "tool_call" &&
      approval.subject_only && !editable.size && Object.hasOwn(mentorActions, approval.action);
    const titles = inviting ? {
      email: copy("Email recipient", "ایمیل گیرنده"), role: copy("Invited role", "نقش همکار"),
      name: copy("Name", "نام")
    } : mentoring ? {
      offering_id: copy("Offering ID", "شناسهٔ خدمت"), session_id: copy("Session ID", "شناسهٔ جلسه"),
      start: copy("Start with UTC offset", "زمان شروع با اختلاف ساعت"),
      goal: copy("Session goal", "هدف جلسه"), question: copy("Your question", "پرسش شما"),
      reason: copy("Cancellation reason", "دلیل لغو"), answers: copy("Preparation answers", "پاسخ‌های پیش از جلسه")
    } : {};
    const references = [];
    const fields = Object.entries(payload).map(([name, value]) => {
      const shown = typeof value === "string" ? value : JSON.stringify(value);
      const label = Object.hasOwn(titles,name) ? titles[name] : name;
      if (mentoring && ["offering_id","session_id","start"].includes(name)) {
        references.push(el("div", {class:"cp-field"}, el("span",{class:"cp-key",text:label}),
          el("bdi",{class:"cp-value",dir:"ltr",text:shown})));
        return null;
      }
      let control = editable.has(name) && approval.can_decide
        ? (shown.length > 80 || shown.includes("\n")
            ? el("textarea", { class: "input ltr", rows: 4, dataset: { field: name }, "aria-label": name })
            : el("input", { class: "input", dataset: { field: name }, "aria-label": name }))
        : el("span", { class: "cp-value", dir: "auto", text: shown });
      if (inviting && control.dataset.field) {
        if (name === "role") {
          control = el("select", {class:"input", required:true, dataset:{field:name}});
          control.add(new Option(copy("Choose a role", "انتخاب نقش"), ""));
          for (const [key,title] of Object.entries(roles)) {
            if (key !== "owner" || company?.role === "owner") control.add(new Option(title, key));
          }
        } else if (name === "email") {
          control.type = "email";
          control.required = true;
          control.maxLength = 320;
          control.dir = "ltr";
        }
        control.setAttribute("aria-label",label);
      }
      if (control.dataset.field) control.value = shown;
      // money in words: "25 toman" stands out where "25" does not; gone once the value is edited
      const words = (approval.amounts || []).filter((a) => a.field === name).map((a) => a[cfg.locale] || a.en);
      const said = words.length ? el("small", { class: "cp-words", text: words.join(cfg.locale === "fa" ? "، " : ", ") }) : null;
      if (said) control.addEventListener("input", () => said.remove(), { once: true });
      // a default nobody asked for must be seen before a yes
      const left = (approval.not_said || []).some((f) => f.known && f.field === name) ? el("small", { class: "cp-unsaid", text: t("approval.not_said") }) : null;
      return el("div", { class: "cp-field" }, el("span", { class: "cp-key", dir:"auto", text: label }), said || left ? el("div", {}, left, control, said) : control);
    }).filter(Boolean);
    if (references.length) fields.push(el("details", {class:"cp-mentor-references"},
      el("summary", {text:approval.action === "tajrobe.book_session"
        ? copy("Check offering ID and time", "بررسی شناسهٔ خدمت و زمان")
        : copy("Check reference ID", "بررسی شناسه")}),
      references));
    const open = (approval.not_said || []).filter((f) => !f.known).map((f) => f.field);
    const question = approval.kind === "agent_question";
    if (question) fields.push(el("p", { class: "faint cp-question", text: t("approval.question_only") }));
    if (inviting && open.length===1 && open[0]==="name") {
      fields.push(el("p", {class:"faint cp-unsaid-rest", text:copy(
        "The invitation will use the email address without a personal name.",
        "دعوت‌نامه بدون نام شخص و با نشانی ایمیل ارسال می‌شود.")}));
    } else if (open.length) fields.push(el("p", { class: "faint cp-unsaid-rest", text: t("approval.not_said_rest", { fields: `\u2068${open.map(k=>Object.hasOwn(titles,k)?titles[k]:k).join(", ")}\u2069` }) }));
    const note = el("textarea", { class: "input", rows: 2, placeholder: t("approval.note"), "aria-label": t("approval.note") });
    const card = el(
      "article",
      { class: "card flat cp-approval", dataset: { approval: approval.id, company: approval.org_id } },
      el("div", { class: "cp-approval-context" },
        el("strong", {}, el("bdi", { text: companyName || copy("Company unavailable", "شرکت در دسترس نیست") })),
        company ? el("span", { text: copy("Your role · ", "نقش شما · ") + (roles[company.role] || company.role) }) : null),
      mentoring ? el("div", {class:"cp-mentor-review"},
        el("div",{class:"card-head"},el("h3",{class:"row"},productMark("tajrobe"),copy("Tajrobe", "تجربه")),
          badge(t(`class.${approval.tool_class}`), CLASS_TONE[approval.tool_class])),
        el("p",{}, (summary[cfg.locale] || summary.en || approval.title || approval.action)
          .split(" · ").map(part=>el("span",{text:part}))))
        : el("div", { class: "card-head" }, el("div", {}, el("h3", { text: inviting ? copy("Confirm email invitation", "تأیید دعوت‌نامهٔ ایمیلی") : summary[cfg.locale] || summary.en || approval.title || approval.action })), el("div", { class: "row" }, badge(t(`class.${approval.tool_class}`), CLASS_TONE[approval.tool_class]), productMark(approval.tool) || productMark(approval.product), approval.tool && !question && !inviting ? el("code", { class: "ltr", text: approval.tool }) : null)),
      el("div", { class: "cp-fields" }, fields),
      approval.expires_at ? el("p", { class: "faint", text: t("approval.expires", { when: when(approval.expires_at) }) }) : null,
    );
    if (!approval.can_decide || !company) {
      card.append(el("p", { class: "muted", text: t("approval.not_yours") }));
      return card;
    }
    if (editable.size) card.append(el("p", { class: "faint", text: t("approval.edit_hint") }));
    let reviewed = "";
    let version = 0;
    const preview = el("div", {class:"cp-invite-preview",role:"status",hidden:true});
    if (inviting) {
      card.append(preview);
      card.addEventListener("input", event => {
        if (!event.target.dataset.field) return;
        version++;
        reviewed = "";
        preview.replaceChildren();
        preview.hidden = true;
        const approve = card.querySelector("[data-decision=approve]");
        approve.textContent = copy("Review changes", "بررسی تغییرات");
      });
    }
    const isCurrent = () => !card.dataset.stale && approval.org_id === state.org &&
      window.localStorage.getItem(workspaceKey()) === approval.org_id;
    const decide = async (decision, button) => {
      if (!card.isConnected || !isCurrent()) return closeDecisions(card);
      const edits = {};
      try {
        for (const input of card.querySelectorAll("[data-field]")) {
          if (decision !== "approve" && inviting) continue;
          if (inviting && !input.reportValidity()) return;
          const name = input.dataset.field;
          const before = payload[name];
          const shown = typeof before === "string" ? before : JSON.stringify(before);
          if (input.value === shown) continue;
          if (typeof before === "string") edits[name] = input.value;
          else {
            try {
              edits[name] = JSON.parse(input.value);
            } catch (error) {
              throw new Error(t("error.bad_value", { field: name }));
            }
          }
        }
        if (inviting && decision === "approve" && reviewed !== JSON.stringify(edits)) {
          const target = {...payload, ...edits};
          const requested = ++version;
          card.querySelectorAll("[data-decision]").forEach(b => { b.disabled = true; });
          const mail = await api(`/approvals/${encodeURIComponent(approval.id)}/invitation-preview`,
            {method:"POST", body:{edits}});
          if (!card.isConnected || !isCurrent()) return closeDecisions(card);
          card.querySelectorAll("[data-decision]").forEach(b => { b.disabled = false; });
          if (version !== requested) return;
          reviewed = JSON.stringify(edits);
          preview.replaceChildren(el("strong", {text:companyName}), " · ",
            el("bdi", {text:mail.recipient,dir:"ltr"}), " · ",
            el("bdi", {text:roles[mail.role] || mail.role}));
          if (target.name) preview.append(" · ",el("bdi",{text:target.name}));
          preview.append(el("small", {class:"cp-mail-charge",text:copy(
            "Email · No additional Resana charge", "ایمیل · بدون هزینهٔ اضافه در رسانا")}),
            el("strong", {class:"cp-preview-subject",dir:"auto",text:mail.subject}),
            el("div", {class:"cp-preview-body",dir:"auto",text:mail.text}),
            el("small", {class:"faint",text:copy("The private link is created after approval.",
              "پیوند خصوصی پس از تأیید ساخته می‌شود.")}));
          preview.hidden = false;
          button.textContent = copy("Approve and invite", "تأیید و ارسال دعوت‌نامه");
          return;
        }
        version++;
        card.querySelectorAll("button").forEach((b) => { b.disabled = true; });
        const body = { decision };
        if (Object.keys(edits).length) body.edits = edits;
        if (note.value.trim()) body.note = note.value.trim();
        await api(`/approvals/${encodeURIComponent(approval.id)}/decision`, { method: "POST", body });
        const picker = card.closest("#cp-approvals")?.querySelector("#cp-waiting-product");
        state.decided.set(approval.id, approval.run_id || "");
        card.replaceWith(decidedCard(approval.id));
        const counts = loadWaiting();
        counts.catch(report);
        if (picker) {
          const selected = picker.value;
          (selected ? loadWaiting(1, "", selected) : counts).then(page => {
            if (page && picker.isConnected && picker.value === selected)
              picker.nextElementSibling.textContent = pendingLabel(page.total);
          }).catch(report);
        }
        showError("");
        if (state.run && approval.run_id === state.run.id) {
          await refreshRun();
          if (state.run?.id === approval.run_id) follow(approval.run_id);
        }
      } catch (error) {
        if (isCurrent()) card.querySelectorAll("button").forEach((b) => { b.disabled = false; });
        else closeDecisions(card);
        if (!(error instanceof Redirecting)) showError(error.message);
      }
      void button;
    };
    card.append(
      note,
      el(
        "div",
        { class: "row mt" },
        el("button", { type: "button", class: "btn sm", dataset: { decision: "approve" }, text: t(question ? "approval.yes" : "approval.approve"), onclick: (e) => decide("approve", e.currentTarget) }),
        el("button", { type: "button", class: "btn sm secondary", dataset: { decision: "request_changes" }, text: t("approval.changes"), onclick: (e) => decide("request_changes", e.currentTarget) }),
        el("button", { type: "button", class: "btn sm danger", dataset: { decision: "reject" }, text: t(question ? "approval.no" : "approval.reject"), onclick: (e) => decide("reject", e.currentTarget) }),
      ),
    );
    if (inviting) card.querySelector("[data-decision=approve]").textContent = copy("Review invitation", "بررسی دعوت‌نامه");
    if (mentoring) card.querySelector("[data-decision=approve]").textContent = mentorActions[approval.action];
    if (!isCurrent()) closeDecisions(card);
    return card;
  }

  // ?approval=<id>: the link a notification carries
  async function openApproval(approvalId) {
    const view = revision;
    const approval = await api(`/approvals/${encodeURIComponent(approvalId)}`);
    if (view !== revision) return;
    setOrg(approval.org_id);
    if (approval.run_id) {
      state.focus = approval.id;
      await openRun(approval.run_id);
      return;
    }
    $("cp-empty").hidden = true;
    $("cp-run").hidden = true;
    $("cp-start").hidden = true;
    $("cp-approvals-wrap").hidden = false;
    $("cp-approvals").replaceChildren(approvalCard(approval));
  }

  // ---- start ----------------------------------------------------------------------------------

  function report(error) {
    if (!(error instanceof Redirecting)) showError(error.message || t("error.generic"));
  }

  function suggest(node) {
    if (!node) return;
    if (state.agents.has(cfg.default_agent)) $("cp-agent").value = cfg.default_agent;
    showAgent();
    $("cp-message").value = node.querySelector("small").textContent;
    $("cp-message").focus();
    $("cp-message").select();
  }

  const suggestions = [...document.querySelectorAll("[data-suggestion]")];
  for(const node of suggestions) node.addEventListener("click",()=>suggest(node));

  async function boot() {
    if (location.pathname === cfg.callback_path) await finishSignIn();
    if (!accessToken()) await signIn();
    if (!(await loadOrgs())) {
      $("cp-signing-in").hidden = true;
      return;
    }
    await Promise.all([loadAgents(), loadPrompts(), loadProducts(), loadRuns()]);
    $("cp-signing-in").hidden = true;
    $("cp-work").hidden = false;
    $("cp-new").disabled = false;
    notifyTeam();
    const query = new URLSearchParams(location.search);
    const fragment = location.hash;
    if (fragment) history.replaceState(null, "", location.pathname+location.search);
    if (query.get("approval")) await openApproval(query.get("approval"));
    else if (query.get("run")) await openRun(query.get("run"));
    else if (query.get("org") && query.get("org") !== state.org) {
      showError(t("org_error"));
      return;
    } else {
      const play = query.get("playbook");
      // A guide links by playbook alone: the default agent first, then whichever agent owns it.
      const owner = play && [cfg.default_agent, ...state.agents.keys()]
        .find(id => state.agents.get(id)?.playbooks.some(p=>p.id===play));
      if (owner) {
        if ($("cp-agent").value !== owner) {
          $("cp-agent").value=owner;
          showAgent();
        }
        $("cp-playbook").value=continuation(owner,play) ? mentorSearch : play;
        showPlaybook();
        const mode = $("cp-mode");
        const guidance = query.get("guidance");
        if (query.get("org") === state.org && mode && !mode.disabled &&
            ["actions", "risks", "handover", "raw"].includes(guidance)) {
          mode.value = guidance;
          mode.dispatchEvent(new Event("change"));
        }
        prefill(play, query.get("org"), fragment);
        return;
      }
      suggest(suggestions.find(n=>n.dataset.suggestion===query.get("task")));
      const days=query.get("days");
      if (query.get("task")==="pipeline" && ["7","30","90"].includes(days)) {
        const local=cfg.locale==="fa"?"fa-IR":"en-US";
        $("cp-message").value=$("cp-message").value.replace(/30|۳۰/,Number(days).toLocaleString(local));
      }
    }
  }

  $("cp-org").addEventListener("change", (event) => {
    setOrg(event.target.value);
    $("cp-runs").replaceChildren();
    state.decided.clear();
    clearView();
    Promise.all([loadAgents(), loadPrompts(), loadProducts().then(clearHistoryFilters)]).catch(report);
  });
  $("cp-agent").addEventListener("change", showAgent);
  $("cp-playbook").addEventListener("change", showPlaybook);
  $("cp-start").addEventListener("submit", startRun);
  $("cp-cancel").addEventListener("click", () => cancelRun().catch(report));
  $("cp-follow-up").addEventListener("submit", (event) => sendMessage(event).catch(report));
  $("cp-signout").addEventListener("click", signOut);
  bindStudio();
  boot().catch(report);
})();
