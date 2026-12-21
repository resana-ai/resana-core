// Local, read-only views of measured tool output. Never parse commands, paths or
// HTML from a chat message. Links use the run's authenticated workspace only.
(() => {
  "use strict";
  const {copy} = window.resanaRich;
  const locale = document.documentElement.lang === "fa" ? "fa" :
    JSON.parse(document.getElementById("copilot-config").textContent).locale;
  const format = n => n.toLocaleString(locale);
  function node(tag, cls, value) {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (value != null) el.textContent = value;
    return el;
  }
  function toggle(label, pressed, click) {
    const el = node("button", "", label);
    el.type = "button";
    el.setAttribute("aria-pressed", String(pressed));
    el.addEventListener("click", click);
    return el;
  }
  const stages = {
    submitted: [copy("Submitted","ثبت‌شده"), copy("Check new applications and give each one an owner.","درخواست‌های تازه را بررسی و مسئول هر کدام را مشخص کنید.")],
    viewed: [copy("Viewed","دیده‌شده"), copy("Check which applications still need a first response.","ببینید کدام درخواست‌ها هنوز به پاسخ اولیه نیاز دارند.")],
    in_review: [copy("In review","در حال بررسی"), copy("Confirm the next review date with the team.","زمان بررسی بعدی را با تیم هماهنگ کنید.")],
    interview: [copy("Interview","مصاحبه"), copy("Check interview times, hosts and pending feedback.","زمان مصاحبه‌ها، میزبان‌ها و بازخوردهای مانده را بررسی کنید.")],
    offer: [copy("Offer","پیشنهاد"), copy("Check who needs to review the offer and when it expires.","مهلت پیشنهاد و مسئول بررسی را ببینید.")],
    hired: [copy("Hired","استخدام‌شده"), copy("Confirm start dates and onboarding handoffs with HR.","تاریخ شروع و هماهنگی ورود را با منابع انسانی مرور کنید.")],
    rejected: [copy("Declined","ردشده"), copy("Review the outcome and whether the person has received an update.","نتیجه و وضعیت اطلاع‌رسانی به متقاضی را بررسی کنید.")],
    open_roles: [copy("Open roles","موقعیت‌های باز"), copy("Check publication dates and which roles are still accepting applications.","تاریخ انتشار و امکان ارسال درخواست برای هر موقعیت را بررسی کنید.")],
  };
  const follow = {
    help_requested: [copy("Waiting for help","درخواست کمک"), copy("Read the person’s request before preparing a response.","قبل از آماده کردن پاسخ، درخواست متقاضی را بخوانید."),"view=help"],
    due_reviews: [copy("Reviews due","موعد بررسی"), copy("Open the records due for review and confirm the next step.","پرونده‌های رسیده به موعد بررسی را باز و مرحلهٔ بعد را مشخص کنید."),"view=due"],
    expired_links: [copy("Expired invitations","دعوت‌های منقضی"), copy("Verify the invitation is still needed before sending a new one.","قبل از دعوت دوباره، نیاز به ارسال دعوت‌نامه را بررسی کنید."),"view=all&deadline=expired"],
    unassigned: [copy("Without an owner","بدون مسئول"), copy("Choose a reviewer for the unassigned records.","برای پرونده‌های بدون مسئول، بررسی‌کننده انتخاب کنید."),"view=free"],
  };
  const count = n => Number.isSafeInteger(n) && n >= 0;
  // Layers reflect the selected category. No height is used to suggest counts.
  function mark() {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns,"svg");
    svg.setAttribute("viewBox","0 0 96 94");
    svg.setAttribute("fill","none");
    svg.setAttribute("aria-hidden","true");
    for (const y of [35,19,3]) {
      const layer = document.createElementNS(ns,"g");
      const face = document.createElementNS(ns,"path");
      layer.setAttribute("transform","translate(0 " + y + ")");
      face.setAttribute("d","M4 24 48 2 92 24V31L48 53 4 31ZM4 24 48 46 92 24M48 46V53");
      layer.append(face);
      const lines = document.createElementNS(ns,"path");
      lines.setAttribute("d",y === 3 ? "M23 24 48 11 73 24 48 37ZM36 24 45 28 61 20" : "M25 24 48 12 71 24");
      layer.append(lines);
      svg.append(layer);
    }
    return svg;
  }

  function pipeline(org, snapshots) {
    if (typeof org !== "string" || !/^org_[A-Za-z0-9_-]+$/.test(org)) return null;
    const windows = snapshots.map(s => s.metrics).filter(m =>
      [7,30,90].includes(m?.days) && count(m.received));
    if (!windows.length) return null;
    const base = "/orgs/" + encodeURIComponent(org);
    const root = node("section", "rw-pipeline");
    root.dataset.widget = "pipeline";
    root.setAttribute("aria-label", copy("Hiring activity","وضعیت استخدام"));
    const controls = node("div","rw-controls");
    const modes = node("div","rw-modes");
    const periods = node("div","rw-periods");
    const summary = node("div","rw-summary");
    const list = node("div","rw-breakdown");
    const inspect = node("div","rw-detail");
    inspect.setAttribute("aria-live","polite");
    const footer = node("p","rw-note");
    const countLabel = node("div");
    const icon = mark();
    const headline = node("strong");
    const dimension = node("span");
    countLabel.append(headline,dimension);
    summary.append(countLabel,icon);
    controls.append(modes,periods);
    root.append(controls, summary, list, inspect, footer);
    let active = windows[0];
    let mode = "stage";
    const hasFollow = () => count(active.followups) && Object.keys(follow).some(key=>count(active[key]));
    const stagesButton = toggle(copy("Applications","درخواست‌ها"),true,() => {mode = "stage"; draw();});
    const followButton = toggle(copy("Follow-ups","پیگیری‌ها"),false,()=> {mode = "follow"; draw();});
    stagesButton.dataset.mode="stage";
    followButton.dataset.mode="follow";
    modes.append(stagesButton,followButton);
    for (const metrics of windows) {
      const b = toggle(format(metrics.days)+copy("d"," روز"),active === metrics,()=>{
        active=metrics; draw();
      });
      b.dataset.window = metrics.days;
      b.setAttribute("aria-label", format(metrics.days)+copy(" days"," روز"));
      periods.append(b);
    }
    function show(key) {
      const data = mode === "stage" ? stages : follow;
      const [label,help,filter] = data[key];
      for (const row of list.children) row.setAttribute("aria-pressed", String(row.dataset.inspect===key));
      const link = node("a", "", filter ? copy("Review queue","بررسی صف پیگیری") : copy("Open hiring inbox","ورود به صندوق استخدام"));
      link.dataset.next = "";
      link.href = base + (filter ? "/follow-ups?" + filter : "/jobs?days="+active.days) + "&lang=" + locale;
      const pointer = node("span","",locale === "fa" ? " ↖" : " ↗");
      pointer.setAttribute("aria-hidden","true");
      link.append(pointer);
      inspect.dataset.selectedMetric=key;
      const detail = count(active[key]) && active[key]===0 ? copy("No records in this group.","پرونده‌ای در این گروه نیست.") : help;
      inspect.replaceChildren(node("strong","",label+" · "+format(active[key])),node("p","",detail),link);
    }
    function draw() {
      const followUp = hasFollow();
      if (!followUp) mode = "stage";
      const queue = mode === "follow";
      root.dataset.mode = mode;
      for (let i=0;i<windows.length;i++) periods.children[i].setAttribute("aria-pressed",String(windows[i]===active));
      // Follow-ups are workspace-wide. Reporting windows do not narrow the queue.
      periods.hidden = queue || windows.length < 2;
      followButton.hidden = !followUp;
      stagesButton.setAttribute("aria-pressed",String(!queue));
      followButton.setAttribute("aria-pressed",String(queue));
      const key = queue ? "followups" : "received";
      headline.dataset.count=key;
      headline.textContent=format(active[key]);
      dimension.textContent=queue ? copy("Follow-ups · all dates","پیگیری‌ها · همهٔ تاریخ‌ها")
        : copy("Applications · last "+format(active.days)+" days","درخواست در "+format(active.days)+" روز گذشته");
      footer.textContent=queue ? copy("Groups can overlap. Open the queue to check its current state.","گروه‌ها ممکن است هم‌پوشانی داشته باشند. برای دیدن وضعیت فعلی، صف را باز کنید.")
        : copy("Current stages in this window. Open roles are counted separately.","مرحلهٔ فعلی درخواست‌های این بازه. شمار موقعیت‌های باز جداست.");
      const data = queue ? follow : stages;
      const keys = Object.keys(data).filter(k=>count(active[k]));
      const max = Math.max(1,active[key],...keys.filter(k=>k!=="open_roles").map(k=>active[k]));
      list.replaceChildren();
      for (const k of keys) {
        const label=data[k][0];
        const button=toggle(null,false,()=>show(k));
        button.dataset.inspect=k;
        const meter = node("progress");
        meter.max = max;
        meter.value = Math.min(max,active[k]);
        meter.setAttribute("aria-hidden","true");
        button.append(node("span","",label),k==="open_roles"?node("span","rw-line"):meter,node("bdi","",format(active[k])));
        list.append(button);
      }
      inspect.hidden=!keys.length;
      if (keys.length) show(keys.find(k=>active[k]>0) || keys[0]);
    }
    draw();
    return root;
  }
  function priorities(org, selected, period) {
    if (typeof org !== "string" || !/^org_[A-Za-z0-9_-]+$/.test(org) ||
        !Array.isArray(selected) || selected.length!==2 || selected[0]===selected[1]) return [];
    const days = [7,30,90].includes(Number(period)) ? "days="+Number(period)+"&" : "";
    const paths = {
      support: [copy("Requests for help","درخواست‌های کمک"),"/follow-ups?view=help&"],
      links: [copy("Expired invitations","دعوت‌های منقضی"),"/follow-ups?view=all&deadline=expired&"],
      handoff: [copy("Unassigned work","پیگیری‌های بدون مسئول"),"/follow-ups?view=free&"],
      review: [copy("Reviews due","بررسی‌های سررسیدشده"),"/follow-ups?view=due&"],
      interviews: [copy("Review interviews","مرور مصاحبه‌ها"),"/jobs?"+days],
      offers: [copy("Review offers","مرور پیشنهادها"),"/jobs?"+days],
      inbox: [copy("Applications","درخواست‌ها"),"/jobs?"+days],
      verify_intake: [copy("Review open positions","مرور موقعیت‌های باز"),"/jobs?"+days],
      opening_brief: [copy("Prepare an opening","آماده کردن آگهی"),"/jobs?edit=true&"],
      check_scope: [copy("Check reporting window","بررسی بازهٔ گزارش"),"?"+days],
      publication: [copy("Review job listings","مرور آگهی‌ها"),"/jobs?"+days],
    };
    if (!selected.every(id=>typeof id==="string" && Object.hasOwn(paths,id))) return [];
    return selected.map((id,i)=>{
      const [text,route]=paths[id];
      const link=node("a");
      link.href = "/orgs/"+encodeURIComponent(org)+route+"lang="+locale;
      link.dataset.priority=id;
      const arrow=node("span","",locale==="fa"?"↖":"↗");
      arrow.setAttribute("aria-hidden","true");
      link.append(node("bdi","",format(i+1)), node("span","",text),arrow);
      return link;
    });
  }
  window.resanaWidgets = {pipeline, priorities};
})();
