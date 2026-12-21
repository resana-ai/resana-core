// Each check runs on the server. Changing conversations invalidates in-flight responses.
(() => {
  "use strict";
  const host = document.getElementById("cp-team");
  const cfg = JSON.parse(document.getElementById("copilot-config").textContent);
  const copy = (en, fa) => cfg.locale === "fa" ? fa : en;
  const number = n => n.toLocaleString(cfg.locale);
  const node = (tag, text, cls) => {
    const item = document.createElement(tag);
    if (text != null) item.textContent = text;
    if (cls) item.className = cls;
    return item;
  };
  function action(label, handler) {
    const button = node("button", label, "btn sm secondary");
    button.type = "button";
    button.addEventListener("click", handler);
    return button;
  }
  const active = item => ["running","queued","awaiting_approval"].includes(item.status);
  const evidence = document.getElementById("cp-evidence");
  const metricNames = {
    received:"درخواست‌ها", open_roles:"فرصت‌های باز", followups:"پیگیری", help_requested:"درخواست کمک", expired_links:"لینک تمام‌شده",
    due_reviews:"نیازمند بررسی", unassigned:"بدون مسئول", submitted:"ثبت شده", viewed:"مشاهده شده", in_review:"در حال بررسی",
    interview:"مصاحبه", offer:"پیشنهاد", hired:"استخدام", rejected:"رد شده", returned:"تعداد در پاسخ", with_tool_endpoint:"آمادهٔ کار با دستیار",
    headcount:"ظرفیت", hired_count:"استخدام", total:"کل", new:"جدید", needs_review:"نیازمند بررسی", members:"عضو",
    candidates_count:"متقاضیان", completed_count:"تکمیل شده", pending_approvals:"در انتظار تأیید", shortlists_ready:"فهرست‌های آماده",
    views:"بازدید", apply_started:"شروع درخواست", applied:"درخواست", eligible:"دارای شرایط", booked:"رزرو", attended:"حضور", offered:"پیشنهاد",
    accepted:"پذیرفته شده", started:"شروع به کار", starts:"شروع", completions:"تکمیل", shortlisted:"منتخب", interviews:"مصاحبه‌ها",
    count:"تعداد", required_count:"اجباری", with_personal_link:"دارای لینک شخصی", online:"آنلاین", confirmed:"تأیید", cancelled:"لغو", pending:"در انتظار",
    completed:"تکمیل", min_duration_min:"کمترین زمان (دقیقه)", max_duration_min:"بیشترین زمان (دقیقه)", min_max_minutes:"کمترین سقف (دقیقه)",
    max_max_minutes:"بیشترین سقف (دقیقه)", min_sla_days:"حداقل مهلت (روز)", max_sla_days:"حداکثر مهلت (روز)", pay_period:"دورهٔ پرداخت",
    currency:"واحد",basis:"مبنا",tasks:"کارها",documents:"مدارک",done:"انجام شده",overdue:"عقب‌افتاده",required:"اجباری",missing:"ناقص",
    median_range:"وسط بازار",min:"کمترین",max:"بیشترین",published:"منتشر شده",more_pages:"ادامه دارد"
  };
  const metricName = key => copy(key.replaceAll("_"," "),metricNames[key] || key);
  const daysLabel = days => number(days) + copy(" days"," روز");
  // A completed Core read is still useful if the later model call fails. Keep
  // only the numeric pipeline fields, never the raw tool or conversation payload.
  function withPipelineData(run,steps) {
    if (!["failed","budget_exhausted","succeeded"].includes(run.status) ||
        run.facts?.some(f => f.tool === "core.hiring_overview" && Number.isSafeInteger(f.metrics?.received)) ||
        !["pipeline_snapshot","pipeline_insights"].includes(run.input?.playbook)) return run;
    const read = steps.findLast(s => s.kind === "tool_result" && s.payload?.tool === "core.hiring_overview");
    const p = read?.payload;
    if (p?.status !== "ok" || p.tool_class !== "read" || p.outcome?.truncated || p.outcome?.cut) return run;
    const result = p.outcome?.result;
    if (![7,30,90].includes(result?.days) || result.truncated || result.cut) return run;
    const metrics = {days:result.days};
    const add = (source,keys) => {
      for (const key of keys) {
        const value = source?.[key];
        if (Number.isSafeInteger(value) && value >= 0) metrics[key] = value;
      }
    };
    add(result,["open_roles","received"]);
    add(result.follow_up ?? result,["followups","help_requested","expired_links","due_reviews","unassigned"]);
    add(result.totals ?? result,["submitted","viewed","in_review","interview","offer","hired","rejected"]);
    if (!("received" in metrics)) return run;
    return {...run, dataOnly:run.status!=="succeeded", facts:[{tool:p.tool,metrics}]};
  }
  function showEvidence(run, checks) {
    const rows = [run, ...checks].filter(r => r.facts?.some(f => Object.keys(f.metrics).length));
    // Polling an unchanged check must not take the keyboard away from its reader.
    const snapshotKey = JSON.stringify(rows.map(r => [r.id, r.status, r.dataOnly, r.facts]));
    if (!evidence.hidden && view.snapshotKey === snapshotKey) return;
    view.snapshotKey = snapshotKey;
    evidence.hidden = true;
    evidence.replaceChildren();
    if (!rows.length) return;
    const head = node("header");
    const download = action(copy("Export JSON","دریافت فایل داده"), () => {
      const data = rows.map(row => ({id:row.id, status:row.status, facts:row.facts}));
      const url = URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));
      const link = node("a");
      link.href = url;
      link.download = "resana-checks.json";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url),5000);
    });
    head.append(node("h3",copy("Findings","نتیجه‌ها")),download);
    evidence.append(head);
    if (run.dataOnly) {
      const note = node("p",copy(
        "The AI report could not be completed. These figures come from the saved pipeline check.",
        "گزارش هوش مصنوعی کامل نشد. این اعداد از بررسی ذخیره‌شدهٔ فرایند استخدام هستند."
      ),"hint");
      note.id = "cp-data-only";
      evidence.append(note);
    }
    const facts = rows.flatMap(r => r.facts);
    const snapshots = facts.filter(f=>f.tool === "core.hiring_overview" && Number.isInteger(f.metrics.days))
      .sort((a,b)=>a.metrics.days-b.metrics.days);
    if (snapshots.length) {
      const widget = window.resanaWidgets.pipeline(run.org_id, snapshots);
      if (widget) evidence.append(widget);
      const table = node("table");
      const titles = node("tr");
      titles.append(node("th",copy("Window","بازه")));
      for (const {metrics} of snapshots) {
        const title = node("th",daysLabel(metrics.days));
        title.dataset.days = metrics.days;
        title.scope = "col";
        titles.append(title);
      }
      const thead = node("thead");
      thead.append(titles);
      const body = node("tbody");
      for (const key of ["received","submitted","viewed","in_review","interview","offer","hired","rejected"]) {
        if (!snapshots.some(s => key in s.metrics)) continue;
        const row = node("tr");
        const label = node("th",metricName(key));
        label.scope = "row";
        row.append(label);
        for (const {metrics} of snapshots) row.append(node("td",key in metrics ? number(metrics[key]) : "—"));
        body.append(row);
      }
      table.append(thead,body);
      const scroll = node("div",null,"evidence-table");
      scroll.append(table);
      const raw = node("details", null, "rw-reference");
      raw.append(node("summary", copy("Compare all windows", "مقایسهٔ همهٔ بازه‌ها")));
      evidence.append(raw);
      raw.append(scroll,node("p",copy("Current stages of applications received in each window. Windows overlap. A dash means no value was returned.","مرحلهٔ فعلی درخواست‌های هر بازه. یک درخواست ممکن است در چند بازه شمرده شود. خط تیره یعنی داده‌ای نداریم."),"hint"));
    }
    const handled = new Set();
    for (const fact of facts) {
      if (handled.has(fact.tool) || (fact.tool === "core.hiring_overview" && snapshots.length)) continue;
      handled.add(fact.tool);
      const grid = node("dl");
      const add = (metrics,prefix="") => {
        for (const [key,value] of Object.entries(metrics)) {
          if (["days","received","submitted","viewed","in_review","interview","offer","hired","rejected"].includes(key) && fact.tool==="core.hiring_overview") continue;
          if (typeof value === "object" && value) { add(value,metricName(key)+" · "); continue; }
          const item = node("div");
          const display = typeof value === "boolean" ? (value ? copy("Yes","بله") : copy("No","خیر")) : number(value);
          item.append(node("dt",prefix+metricName(key)), node("dd",display));
          grid.append(item);
        }
      };
      add(fact.metrics);
      if (grid.childElementCount) {
        const source = node("small",fact.tool);
        source.dir = "ltr";
        evidence.append(source,grid);
      }
    }
    evidence.hidden = false;
  }
  let view;
  window.resanaTeam = ({org, run, steps = [], api, selectRun, agents}) => {
    const key = run && org === run.org_id && run.agent === "resana.hire_copilot" ? org + "/" + run.id : "";
    if (key) run = withPipelineData(run,steps);
    if (view?.key === key && key) {
      view.current = run;
      view.update?.(run.checks || []);
      return;
    }
    clearTimeout(view?.timer);
    host.replaceChildren();
    host.hidden = !key;
    const session = view = { key, current:run, sequence:0 };
    evidence.hidden = true;
    evidence.replaceChildren();
    if (!key) return;
    if (run.parent_run_id) {
      const back = action(copy("Return to conversation","بازگشت به گفت‌وگو"), () => selectRun(run.parent_run_id));
      back.id = "cp-return";
      host.append(back);
      session.update = () => showEvidence(session.current,[]);
      session.update();
      return;
    }
    const plans = (agents.get(run.agent)?.playbooks || []).filter(p => cfg.guidance?.includes(p.id));
    const details = node("details");
    const summary = node("summary");
    const cards = node("div");
    const feedback = node("p", "", "hint");
    feedback.setAttribute("role","status");
    const form = node("form");
    const select = node("select", null, "input");
    select.id = "cp-task";
    const label = node("label",copy("Delegate a read-only check","سپردن بررسی به دستیار (چیزی را تغییر نمی‌دهد)"));
    label.htmlFor = select.id;
    for (const p of plans) select.add(new Option(p.title,p.id));
    const fields = node("div");
    const preview = node("small");
    preview.dir = "ltr";
    const submit = node("button",copy("Run check","شروع بررسی"),"btn sm");
    submit.type = "submit";
    const plan = () => plans.find(p => p.id === select.value);
    const prepare = () => {
      fields.replaceChildren();
      preview.textContent = (plan()?.steps || []).join(" → ");
      for (const name of plan()?.inputs || []) {
        const days = name === "days";
        const input = node(days ? "select" : "input",null,"input");
        input.name = name;
        input.dir = "auto";
        input.required = true;
        if (days) {
          for (const n of [7,30,90]) input.add(new Option(number(n),n,false,n === 30));
        } else input.maxLength = 150;
        const wrapper = node("label",cfg.messages["fields."+name] || name.replaceAll("_"," "));
        wrapper.append(input);
        fields.append(wrapper);
      }
    };
    select.addEventListener("change",prepare);
    prepare();
    form.append(label,select,preview,fields,submit);
    details.append(summary,cards,form,feedback);
    host.append(details);
    const path = "/agents/runs/" + encodeURIComponent(run.id);
    async function refresh() {
      if (view !== session) return;
      const seq = ++session.sequence;
      try {
        const data = await api(path+"?steps=false");
        if (view === session && session.sequence === seq) render(data.checks || []);
      } catch (error) {
        if (view !== session || session.sequence !== seq) return;
        feedback.replaceChildren(error.message," ",action(copy("Retry","تلاش دوباره"),() => { feedback.replaceChildren(); refresh(); }));
      }
    }
    async function send(button, url, body) {
      if (view !== session) return;
      button.disabled = true;
      feedback.textContent = "";
      try {
        const result = await api(url,{method:"POST",body});
        if (view !== session) return;
        if (body && cards.querySelectorAll("article").length &&
            Array.from(cards.children).some(card => card.dataset.id === result.id)) {
          feedback.textContent = copy("Already assigned. Open the existing check above.","این بررسی را قبلاً شروع کرده‌اید. از فهرست بالا بازش کنید.");
        }
        await refresh();
      } catch (error) {
        if (view === session) feedback.textContent = error.message;
      } finally { button.disabled = false; }
    }
    form.addEventListener("submit",event => {
      event.preventDefault();
      const inputs = {};
      for (const [k,v] of new FormData(form)) inputs[k] = k === "days" ? Number(v) : v.trim();
      send(submit,"/agents/runs",{agent:run.agent, parent_run_id:run.id, playbook:select.value, inputs, locale:cfg.locale});
    });
    function render(items) {
      clearTimeout(session.timer);
      ++session.sequence;
      summary.textContent = copy("Parallel checks","بررسی هم‌زمان")+" · "+number(items.length)+" / "+number(6);
      form.hidden = !session.current.can_delegate || !plans.length || items.length >= 6 || session.current.status === "cancelled";
      if (items.some(active)) session.timer = setTimeout(refresh,1800);
      const signature = JSON.stringify([items,session.current.facts,session.current.status]);
      if (session.last === signature) return;
      session.last = signature;
      showEvidence(session.current,items);
      cards.replaceChildren();
      for (const item of items) {
        const card = node("article");
        card.dataset.taskStatus = item.status;
        card.dataset.id = item.id;
        const title = (plans.find(p => p.id === item.playbook)?.title || item.playbook) + (item.days ? " · "+daysLabel(item.days) : "");
        const open = action(title,() => selectRun(item.id));
        open.className = "task-link";
        card.append(open, node("span",cfg.messages["run_status."+item.status] || item.status,"badge"));
        if (active(item)) {
          const stop = action(copy("Cancel","لغو"),() => send(stop,"/agents/runs/"+encodeURIComponent(item.id)+"/cancel"));
          card.append(stop);
        }
        if (item.facts.length) {
          const data = JSON.stringify(item.facts,null,2);
          const facts = node("details");
          const raw = node("pre",data,"cp-pre");
          raw.dir = "ltr";
          facts.append(node("summary",copy("Inspect findings","دیدن نتیجه‌ها")),raw);
          card.append(facts);
          if (!run.input?.playbook && session.current.status !== "cancelled") {
            card.append(action(copy("Add to draft","افزودن به پیش‌نویس"),() => {
              const editor = document.getElementById("cp-follow-text");
              const draft = [editor.value,title,data].filter(Boolean).join("\n");
              if (draft.length > editor.maxLength) {
                feedback.textContent = copy("Shorten your draft first.","اول پیش‌نویس را کوتاه کنید.");
                return;
              }
              editor.value = draft;
              document.querySelector(".studio-switch [data-pane=chat]").click();
              editor.focus();
            }));
          }
        }
        cards.append(card);
      }
    }
    session.update = render;
    render(run.checks || []);
  };
})();
