// Called by product-guide.js in both the exported guide and the CSP-compatible web reader.
function renderManual(api) {
  "use strict";
  const { $, data, lang, fa, t, local, root, num, make, fold, route, command, showImage, catalog } = api;
  const {book, ops, chapters} = data;
  const name = data.name[lang];
  const screenTitle = t(name+" workspace", "محیط کار "+name);
  const circle = "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0";
  const paths = {
    language:"M3 5h12M9 3v2m3 0c-1 7-4 9-9 12M5 9c1 3 4 5 7 6m0 6 5-12 5 12m-8-4h6",
    home:"m3 10 9-7 9 7v10h-6v-6H9v6H3z",
    intro:"M3 5h7l2 2 2-2h7v14h-7l-2 2-2-2H3zM12 7v14",
    features:"M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
    ai:"M12 6V3h-2M4 6h16v14H4zM1.5 11v4m21-4v4M9 11v2m6-2v2m-5 3h4",
    tools:"M4 3h5v5H4zM15 16h5v5h-5zM9 5.5h8a3.25 3.25 0 0 1 0 6.5H7a3.25 3.25 0 0 0 0 6.5h8",
    access:"M12 2 3 6v6q0 6 9 10 9-4 9-10V6zM8 12l3 3 5-6",
    plans:"M2 6h20v13H2zM2 10h20M6 15h4",
    connections:"M11 6h-2a6 6 0 0 0 0 12h2m2-12h2a6 6 0 0 1 0 12h-2M8 12h8",
    library:"M4 4v16m5-16v16m5-15 6 14",
    docker:"m12 2 9 5-9 5-9-5zM3 7v10l9 5 9-5V7M12 12v10M7.5 4.5l9 5",
    kubernetes:"m12 1.8 8 4 2 8.6-5.6 7.1H7.6L2 14.4l2-8.6zM18 12a6 6 0 1 1-12 0 6 6 0 0 1 12 0M12 4v16M4 12h16M6.4 6.4l11.2 11.2M6.4 17.6 17.6 6.4",
    ansible:circle+"M8 17l4-11 5 11-7-5",
    infra:"M5 17a4 4 0 1 1 1-8 6 6 0 0 1 12 0 4 4 0 1 1 1 8M10 12l-3 4 3 4m4-8 3 4-3 4",
    tofu:"M3 7l9-5 9 5v10l-9 5-9-5zM3 7l9 5 9-5m-9 5v10M6 12v1m3 1v1",
    terraform:"M2 3l6 3v7l-6-3zM10 7l5 3v7l-5-3zM17 10l5-3v7l-5 3zM10 16l5 3v4l-5-3z",
    vagrant:"M2 6l4-3 3 2 3 9 3-9 3-2 4 3-6 14-4 2-4-2zM2 6l4 2 6 14 6-14 4-2",
    flux:"M6 3a3 3 0 1 1 0 6 3 3 0 1 1 0-6M6 9v6m0 0a3 3 0 1 1 0 6 3 3 0 1 1 0-6M15 6h-4m4 0a3 3 0 1 1 6 0 3 3 0 1 1-6 0m3 3v2q0 7-9 7",
    system:"M3 2h18v6H3zM6 5h.1M12 8v4M6 16v-4h12v4M3 16h6v6H3zM15 16h6v6h-6z",
    api:"M8 3v5m8-5v5M6 8h12v4a5 5 0 0 1-5 5h-2a5 5 0 0 1-5-5zM12 17v4",
    page:"M5 2h9l5 5v15H5zM14 2v6h5M8 12h8m-8 4h6",
    steps:"M3 6l2 2 4-5M3 13l2 2 4-5M3 20l2 2 4-5M13 6h8m-8 7h8m-8 7h8",
    check:circle+"M8 12l3 3 5-6",
    alert:"M12 3 1.5 21h21zM12 9v5m0 3h.1",
    play:circle+"M10 8v8l6-4z",
    search:"M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 6 6",
    people:"M15 20v-2a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v2M12.5 7.5a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0m4-3a3.5 3.5 0 0 1 0 6.5m1 3a4 4 0 0 1 3.5 4v2",
    job:"M3 6h18v14H3zM9 6V3h6v3M3 11q9 5 18 0M12 12v3",
    feedback:"M3 4h18v13H9l-6 4zM7 9h10m-10 4h6",
    mail:"M3 5h18v14H3zM3 6l9 7 9-7",
    calendar:"M4 5h16v16H4zM8 2v5m8-5v5M4 10h16m-12 5h.1m4 0h.1m4 0h.1",
    time:circle+"M12 7v5l4 2",
    stats:"M4 3v17h17M8 16v-5m5 5V5m5 11V9",
    flag:"M5 22V3m0 1q4-3 8 0t7 0v10q-3 3-7 0t-8 0",
    edit:"M4 15 16 3l5 5L9 20l-6 1zM13 6l5 5",
    key:"M14 14a6 6 0 1 0-4-4l-8 8v4h4v-3h3v-3h3zM16.5 7.5h.1",
    bell:"M4 17h16c-4-3 1-13-8-13S8 14 4 17M12 2v2m-2 16q2 3 4 0",
    next:"M4 12h16m-7-7 7 7-7 7",
    back:"M20 12H4m7-7-7 7 7 7",
    open:"M6 18 18 6M8 6h10v10",
    down:"m6 9 6 6 6-6",
    erase:"M3 14 14 3a2 2 0 0 1 3 0l4 4a2 2 0 0 1 0 3L11 20H7l-4-4a1.4 1.4 0 0 1 0-2ZM8 9l8 8m-7 3h12",
    download:"M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5",
    copy:"M8 8h12v13H8zM4 16V3h12",
    close:"M6 6l12 12M18 6 6 18",
    zoom:"M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 6 6M7 10h6m-3-3v6",
    code:"m7 6-6 6 6 6m10-12 6 6-6 6M14 3l-4 18",
    sort:"M3 6h9m4 0h5M3 12h3m4 0h11M3 18h11m4 0h3M12 4h4v4h-4zM6 10h4v4H6zM14 16h4v4h-4z",
  };
  function icon(id, size=18) {
    const ns="http://www.w3.org/2000/svg";
    const el=document.createElementNS(ns,"svg"), path=document.createElementNS(ns,"path");
    el.setAttribute("viewBox","0 0 24 24");
    el.setAttribute("aria-hidden","true");
    el.setAttribute("width",size);
    el.setAttribute("height",size);
    el.classList.add("manual-icon");
    if(["open","back","next"].includes(id)) el.classList.add("arrow");
    path.setAttribute("d",paths[id] || paths.page);
    el.append(path);
    return el;
  }
  const kinds = [
    [/copilot|assistant|ai-|bot|agent/,"ai"],
    [/calendar|agenda|book|availability|meeting|zoom|jitsi|google-|video|event|reschedule|interview-time/,"calendar"],
    [/approv|decision|review|consent|verify|access|claim|privacy|permission|dispute|appeal|request|exclusion/,"access"],
    [/email|invit|campaign|broadcast|letter|reply|channel|outreach|share-link/,"mail"],
    [/pay|reward|budget|billing|credit|quota|plan$|seat|price|offer-comparison|real-value/,"plans"],
    [/search|filter|views|find-|hunt|compare|lookup|import/,"search"],
    [/connection|other-|handoff|kadr-|transfer|integrat|export/,"connections"],
    [/key|role|network-profile|private-link/,"key"],
    [/check|task|practice|milestone|score|assess|submit|badge/,"steps"],
    [/publish|job|hire|vacancy|project|branch|careers|staffing|hiring/,"job"],
    [/question|practice|comment|chat|ask-|interview|mentor|session|rehearsal|discuss/,"feedback"],
    [/candidate|profile|member|team|applican|referr|pool|cohort|people/,"people"],
    [/report|benchmark|distribution|history|progress|compare|insight|activity/,"stats"],
    [/time|follow|date|schedule|waiting|day-|week|expire/,"time"],
    [/notice|alert|destinations|remind/,"bell"],
    [/goal|start|choose|roadmap|first/,"flag"],
    [/edit|improve|new-|create|write|draft|record/,"edit"],
    [/workflow|pipeline|automations|program|steps/,"tools"],
  ];
  const glyph = id => kinds.find(([re])=>re.test(id))?.[1] || "page";
  const node = (tag, cls, ...children) => {
    const el=make(tag);
    if(cls) el.className=cls;
    el.append(...children);
    return el;
  };
  const label = (id, text, tag="span", cls="") => node(tag,cls,icon(id),make("span",text));
  const mono = value => {const code=make("code",value);code.dir="ltr";return code;};
  const a = (href,text,sign,cls="manual-link") => {
    const link=sign ? label(sign,text,"a",cls) : node("a",cls,make("span",text));
    link.href=href;
    return link;
  };
  function ref(section,text,sign,id,product=data.id) {
    const url = new URL(route(section,id));
    if (product !== data.id) url.searchParams.set("product",product);
    const link=a(url.href,text,sign);
    link.dataset.manualLink="";
    link.append(icon("open",16));
    return link;
  }
  function chapterHref(code, page="tour") {
    if(data.combined) return code+"-"+lang+".html?theme="+root.dataset.theme+"#"+page;
    if(data.suite) return "guide-"+code+".html?lang="+lang+"&theme="+root.dataset.theme+"#"+page;
    return "#"+page;
  }
  const mapped = new Map(chapters.map(ch=>[ch.id,ch]));
  const chapterWords = ch => [...ch.en,...ch.fa,...ch.tip,...ch.case.example,...ch.case.check,...ch.case.api,...ch.case.tools].join(" ");
  const featurePages = chapters.map((ch,i)=>["guide/"+ch.id,ch[lang][0],glyph(ch.id),chapterWords(ch),i]);
  const topics = [
    [t("Start here","شروع کار"),[
      ["tour",t("Overview","معرفی محصول"),"home"],
      ["steps",t("Quick start","شروع سریع"),"play"],
      ["features",t("All features","همهٔ امکانات"),"features","handbook راهنما امکانات"],
    ]],
    [t("AI and automation","هوش مصنوعی و خودکارسازی"),[
      ["ai",t("Use the AI assistant","کار با دستیار هوشمند"),"ai","AI Copilot prompt instructions نمونه درخواست عامل هوش مصنوعی"],
      ["tools",t("Workflows and MCP","گردش کار و MCP"),"tools",data.tools.map(r=>r[1]).join(" ")+" tools ابزارها"],
      ["access",t("Consent and approvals","رضایت و تأییدها"),"access",data.scopes.map(r=>r.name).join(" ")+" امنیت دسترسی permissions"],
    ]],
    [t("Feature guides","راهنمای امکانات"),featurePages],
    [t("Setup and operations","نصب و راه‌اندازی"),[
      ["system",t("System design","معماری سیستم"),"system","design architecture طراحی معماری"],
      ["docker",t("Docker Compose","نصب با داکر"),"docker","install setup راه‌اندازی نصب compose"],
      ["kubernetes",t("Kubernetes and Helm","کوبرنتیز و هلم"),"kubernetes","helm kubernetes k8s requests CPU RAM estimate planning capacity replica pods deployment برآورد منابع حافظه "+ops.components.join(" ")],
      ["ansible",t("Ansible releases","انتشار با انسیبل"),"ansible","ansible playbook کنترل انتشار"],
      ["infrastructure",t("OpenTofu and Terraform","اوپن‌توفو و ترافورم"),"infra","infrastructure release pipeline IaC tofu terraform plan provider HCL state زیرساخت"],
      ["vagrant",t("Vagrant lab","آزمایشگاه وگرنت"),"vagrant","virtualbox Vagrant QEMU Ubuntu Debian linux ماشین مجازی"],
      ["flux",t("GitOps with Flux","گیت‌آپس با فلاکس"),"flux","GitOps FluxCD Kubernetes GitRepository HelmRelease git sync همگام‌سازی"],
    ]],
    [t("Developers","توسعه‌دهندگان"),[
      ["connections",t("Integrations and events","اتصال‌ها و رویدادها"),"connections","webhook events API integrations "+[...data.publishes,...data.consumes,...data.webhooks].join(" ")],
      ["library",t("API reference","مرجع API"),"api","endpoints developer عملکرد توسعه‌دهنده "+data.api.map(op=>op[1]).join(" ")]
    ]],
  ];
  const pages = new Map(topics.flatMap(([group,entries])=>entries.map(entry=>[entry[0],{group,entry}])));
  const deep = id=>pages.has(id)&&!["tour","system","steps","library"].includes(id);
  const layout=$("reader"), overview=$("overview"), drawer=$("chapters"), find=$("find-topic");
  const toggle=$("chapters-toggle"), close=$("drawer-close"), veil=$("veil"), bar=$("rail-list");
  const compact=matchMedia("(max-width: 960px)");
  const drawerLabel=t("Guide chapters","فصل‌های راهنما");
  const findLabel=t("Search the docs","جست‌وجوی مستندات");
  drawer.ariaLabel=toggle.ariaLabel=drawerLabel;
  find.placeholder=find.ariaLabel=$("mobile-find").ariaLabel=findLabel;
  close.ariaLabel=t("Close menu","بستن فهرست");
  let activePage="tour", target, pending, savedOpener;
  const rows=[], groups=[];
  for (const [title,entries] of topics) {
    const group=make("details");
    const summary=node("summary","",make("span",title),icon("down",15));
    group.open=true;
    group.append(summary);
    groups.push(group);
    for(const [id,text,sign,keywords] of entries){
      const anchor=a("#"+id,text,sign,"chapter-link");
      const badge=({features:chapters.length,library:data.api.length,tools:data.flows.length})[id];
      if(badge) anchor.append(make("small",num(badge)));
      group.append(anchor);
      rows.push({anchor,id,group,terms:fold([id,title,text,keywords||""].join(" "))});
    }
    bar.append(group);
  }
  const noTopics=node("p","empty-topic",t("No matching chapters. Try a role, tool or product action.","فصلی پیدا نشد. نام نقش، ابزار یا اقدام را امتحان کنید."));
  noTopics.hidden=true;
  bar.append(noTopics);
  function setDrawer(open, focus=false, opener=document.activeElement) {
    const shown=open&&compact.matches;
    if(shown && !drawer.classList.contains("visible")) savedOpener=opener;
    drawer.classList.toggle("visible",shown);
    toggle.setAttribute("aria-expanded",String(shown));
    $("mobile-find").setAttribute("aria-expanded",String(shown));
    veil.hidden=!shown;
    document.querySelector("header").inert=shown;
    $("content").inert=shown;
    document.body.classList.toggle("drawer-open",shown);
    if(shown){
      const current=bar.querySelector("a[aria-current]");
      if(current)revealChapter(current);
    }
    if(focus) (open ? find : savedOpener || toggle).focus({preventScroll:true});
  }
  $("mobile-find").setAttribute("aria-controls",drawer.id);
  $("mobile-find").setAttribute("aria-expanded","false");
  toggle.onclick=$("mobile-find").onclick=event=>setDrawer(true,true,event.currentTarget);
  close.onclick=veil.onclick=()=>setDrawer(false,true);
  compact.addEventListener("change",()=>setDrawer(false));
  find.addEventListener("input",()=>{
    const terms=fold(find.value).split(/\s+/);
    let n=0;
    for(const item of rows){
      item.anchor.hidden=!terms.every(term=>item.terms.includes(term));
      if(!item.anchor.hidden)n++;
    }
    for(const group of groups){
      group.hidden=!group.querySelector("a:not([hidden])");
      if(find.value) group.open=true;
    }
    noTopics.hidden=n>0;
    $("rail-count").textContent=t(num(n)+" matching pages",num(n)+" صفحه پیدا شد");
    bar.scrollTop=0;
  });
  function resetFind() {
    if(find.value) {
      find.value="";
      find.dispatchEvent(new Event("input"));
    }
  }
  drawer.addEventListener("click",event=>{
    const link=event.target.closest("a");
    if(!link||event.button!==0||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;
    setDrawer(false);
    resetFind();
    if(link.hash===location.hash) navigate(true);
  });
  find.onkeydown=event=>{
    if(event.isComposing)return;
    const first=bar.querySelector("a:not([hidden])");
    if(event.key==="Enter" && first) {event.preventDefault();first.click();}
    if(event.key==="ArrowDown" && first) {event.preventDefault();first.focus();}
  };
  document.addEventListener("keydown",event=>{
    if(event.defaultPrevented||event.isComposing||$("full").open)return;
    if(event.key==="Escape" && drawer.contains(event.target)) {
      event.preventDefault();
      if(find.value){resetFind();find.focus();}
      else if(compact.matches)setDrawer(false,true);
      else $("content").focus({preventScroll:true});
      return;
    }
    if(event.key==="Tab" && !veil.hidden) {
      const nodes=[find,close,...bar.querySelectorAll("details:not([hidden]) > summary,details[open]:not([hidden]) > a:not([hidden])")];
      if(event.shiftKey && document.activeElement===find){event.preventDefault();nodes.at(-1).focus();}
      else if(!event.shiftKey && document.activeElement===nodes.at(-1)){event.preventDefault();find.focus();}
      return;
    }
    const slash=event.key==="/"&&!event.metaKey&&!event.ctrlKey&&!event.altKey;
    const shortcut=(event.ctrlKey||event.metaKey)&&!event.altKey&&(event.code==="KeyK"||event.key.toLowerCase()==="k");
    if(!shortcut&&(!slash||event.target.closest?.("input,select,textarea,[contenteditable]")))return;
    event.preventDefault();
    if(slash && !overview.hidden && (event.target.closest?.("#library,#commands") || activePage==="library")){
      $("query").focus();
      $("query").select();
    } else {
      setDrawer(true,true);
      find.select();
    }
  });

  function copyBlock(parent, text, title, type) {
    const box=command(text,parent,title,type);
    box.querySelector("button").prepend(icon("copy",15));
  }
  function note(parent,title,text,sign="alert") {
    const el=node("div","watch",label(sign,title,"strong"),make("p",text));
    parent.append(el);
    return el;
  }
  function nextLink(id,title,cls="route-row") {
    const [,text,sign]=pages.get(id).entry;
    const link=a("#"+id,title||text,sign,cls);
    link.append(icon("next",16));
    return link;
  }
  function embedScreen(parent, image=data.workspace, caption=screenTitle) {
    const picture=make("img");
    picture.src=image;
    picture.loading="lazy";
    picture.alt=caption;
    const control=node("button","preview",picture);
    control.type="button";
    control.ariaLabel=t("Enlarge ","نمای بزرگ ")+caption;
    control.onclick=()=>showImage(control,image,caption);
    const fig=node("figure","shot",control,node("figcaption","",icon("zoom",16),make("span",caption)));
    parent.append(fig);
  }
  function list(parent,values,ordered=true) {
    const container=make(ordered?"ol":"ul");
    container.className=ordered?"step-list":"bullet-list";
    values.forEach((entry,i)=>{
      const mark=ordered?make("span",num(i+1)):icon("check",17);
      mark.setAttribute("aria-hidden","true");
      container.append(node("li","",mark,node("div","",entry)));
    });
    parent.append(container);
    return container;
  }
  function lines(text) {
    return text.split(/(?<=[.!?؟])\s+(?=[A-Z0-9\u0600-\u06FF«])/u);
  }
  function card(id,description){
    const [,title,sign]=pages.get(id).entry;
    const headline=node("span","card-heading",icon(sign,20),make("strong",title),icon("next",16));
    const link=node("a","card-link",headline,make("span",description));
    link.href="#"+id;
    return link;
  }
  function getHelp(text) {
    return text.trim().length>141 ? text.slice(0,138).replace(/\s+\S*$/,"")+"…" : text;
  }
  const grid=() => node("div","chapter-grid");
  function changePage(title,entry,lead){
    window.ResanaArt?.release(layout);
    layout.replaceChildren();
    document.title=title+" · "+name;
    const article=node("article","read-page");
    const sectionNav=node("aside","outline");
    sectionNav.ariaLabel=t("On this page","در این صفحه");
    const toc=node("div","toc",make("strong",sectionNav.ariaLabel));
    sectionNav.append(toc);
    const crumb=node("div","crumbs",a("#tour",name,"home",""),icon("next",14),make("span",entry.group));
    if(entry.entry[0].startsWith("guide/")){
      crumb.lastChild.replaceWith(a("#features",entry.group,null,""));
    }
    const heading=make("h1",title);
    heading.tabIndex=-1;
    const intro=node("div","read-title",heading,make("p",lead));
    const head=node("div","page-head",intro);
    head.append(guideIllustration({data,id:entry.entry[0],t,num,jump:key=>{
      const area=sections.find(([section])=>section.id==="section-"+key);
      area?.[1].click();
    }}));
    article.append(crumb,head);
    layout.append(article,sectionNav);
    const sections=[];
    function section(id,sign,title) {
      const h=label(sign,title,"h2");h.tabIndex=-1;
      const area=node("section","chapter-section",h);
      area.id="section-"+id;
      article.append(area);
      const button=make("button",title);
      button.type="button";
      button.onclick=()=>{
        h.focus({preventScroll:true});
        area.scrollIntoView({block:"start"});
      };
      toc.append(button);
      sections.push([area,button]);
      return area;
    }
    function finish(id,previous,next){
      const nav=node("div","turn-pages");
      for(const [to,desc,sign] of [[previous,t("Previous","قبلی"),"back"],[next,t("Next","بعدی"),"next"]]){
        if(!to)continue;
        const link=node("a","",label(sign,desc,"small"),make("strong",pages.get(to).entry[1]));
        link.href="#"+to;
        nav.append(link);
      }
      article.append(nav);
      const related = node("div","outline-links");
      related.append(nextLink(id==="ai"?"tools":"ai"),nextLink(id==="kubernetes"?"ansible":"kubernetes"),nextLink("library"));
      sectionNav.append(related);
      target=sections;
    }
    return {article,section,finish};
  }

  const reviewedSteps=new Map();
  function stepReview(parent,id,values) {
    const key=lang+"/"+id;
    if(!reviewedSteps.has(key))reviewedSteps.set(key,new Set());
    const reviewed=reviewedSteps.get(key);
    const summary=node("span","read-count");
    summary.setAttribute("role","status");
    const reset=label("back",t("Reset","از نو"),"button");
    reset.type="button";
    const progress=make("progress");
    progress.max=values.length;
    progress.ariaLabel=t("Guide steps reviewed","گام‌های مرورشده در راهنما");
    const controls=node("div","review-meter",summary,progress,reset);
    const entries=node("ol","review-steps");
    const items=values.map((value,index)=>{
      const field=make("input");
      field.type="checkbox";
      field.checked=reviewed.has(index);
      const count=node("span","step-count",make("span",num(index+1)),icon("check",15));
      count.setAttribute("aria-hidden","true");
      const text=make("span",value);
      const line=node("label","",field,count,text);
      field.addEventListener("change",()=>{
        if(field.checked)reviewed.add(index);
        else reviewed.delete(index);
        update();
      });
      entries.append(node("li","",line));
      return field;
    });
    function update(){
      progress.value=reviewed.size;
      summary.textContent=t(num(reviewed.size)+" of "+num(values.length)+" reviewed",
        num(reviewed.size)+" از "+num(values.length)+" گام مرور شد");
      reset.disabled=!reviewed.size;
    }
    reset.onclick=()=>{
      reviewed.clear();
      for(const item of items)item.checked=false;
      items[0]?.focus({preventScroll:true});
      update();
    };
    update();
    const notice=node("small","review-local",icon("intro",15),make("span",
      t("Check steps as you read. Marks stay in this guide until you reload.",
        "هر گام را پس از خواندن علامت بزنید. علامت‌ها فقط تا بارگذاری دوباره در همین راهنما می‌مانند.")));
    parent.append(controls,entries,notice);
  }
  const toolIndex=new Map(data.tools.map(row=>[row[1],row]));
  function referenceLinks(area,example) {
    const paths=node("div","feature-paths");
    for(const operation of example.api){
      const [verb,path]=operation.split(" ");
      const link=ref("api",verb,"code",verb.toLowerCase()+" "+path);
      link.querySelector("span").className="verb";
      link.insertBefore(mono(path),link.lastChild);
      paths.append(link);
    }
    for(const name of example.tools){
      const [kind,,gated]=toolIndex.get(name);
      const link=ref("tools","MCP","ai",kind+" "+name);
      link.querySelector("span").className="verb";
      link.insertBefore(mono(name),link.lastChild);
      const mode=gated?t("Requires activation","نیازمند فعال‌سازی"):toolLabels[kind]||kind;
      link.insertBefore(make("small",mode),link.lastChild);
      paths.append(link);
    }
    area.append(make("p",t(
      "Open an operation for its parameters and responses, or inspect a tool’s inputs. Access depends on the active account and the connected product.",
      "با انتخاب یک مسیر، پارامترها و پاسخ‌ها را ببینید یا ورودی‌های ابزار را بررسی کنید. دسترسی به حساب فعال و محصول متصل بستگی دارد."
    )),paths);
  }
  function feature(entry) {
    const id=entry.entry[0], index=entry.entry[4], row=mapped.get(id.slice(6));
    const [title,before,doing,after]=row[lang];
    const {section,finish}=changePage(title,entry,before);
    const steps=section("steps","steps",t("How to do it","مراحل انجام"));
    stepReview(steps,id,lines(doing));
    const practice=section("example","play",t("Worked example","نمونهٔ عملی"));
    practice.append(make("p",local(row.case.example)));
    const details=node("details","example-outcome");
    const reveal=node("summary","",icon("check"),make("span",t("What should you see?","چه نتیجه‌ای باید ببینید؟")),icon("down",16));
    details.append(reveal, make("p",local(row.case.check)));
    practice.append(details);
    const verify=section("verify","check",t("Verify the result","بررسی نتیجه"));
    verify.append(make("p",after));
    note(verify,t("What to watch for","نکتهٔ کاربردی"),local(row.tip));
    if(row.case.api.length || row.case.tools.length){
      const reference=section("interfaces","code",t("API and tools for this task","رابط‌ها و ابزارهای این کار"));
      referenceLinks(reference,row.case);
    }
    const see=section("workspace","features",t("Find your way around "+name,"آشنایی با محیط "+name));
    see.append(make("p",local(data.data)));
    embedScreen(see);
    const links=section("related","connections",t("Keep exploring","در ادامه"));
    const actions=grid();
    const other=chapters[(index+1)%chapters.length];
    actions.append(card("guide/"+other.id,getHelp(other[lang][1])),card("ai",getHelp(local(book.prompt))));
    links.append(actions,ref("handbook",t("Open the reference entry","نمایش مدخل در مرجع"),"intro",row.id));
    finish(id,index?featurePages[index-1][0]:"features",featurePages[index+1]?.[0]||"connections");
  }
  function inputSearch(title,callback){
    const field=make("input");
    field.type="search";
    field.placeholder=field.ariaLabel=title;
    field.autocomplete="off";
    field.oninput=()=>callback(fold(field.value).split(/\s+/));
    const wrapper=node("label","filter-search",icon("search"),field);
    return wrapper;
  }
  function featureIndex(entry) {
    const {section,finish}=changePage(entry.entry[1],entry,local(book.hook));
    const start=section("start","play",t("Try a first task","اولین کار را امتحان کنید"));
    start.append(make("p",local(book.example)));
    const line=node("div","first-route");
    data.tour.forEach((ch,i)=>{
      if(i)line.append(icon("next",16));
      line.append(a("#guide/"+ch.id,ch[lang][0],glyph(ch.id)));
    });
    start.append(line);
    const all=section("all","library",t("Browse all "+num(chapters.length)+" guides","مرور "+num(chapters.length)+" راهنما"));
    const entries=grid(), result=node("p","search-status");
    result.setAttribute("role","status");
    const items=chapters.map(ch=>{
      const link=card("guide/"+ch.id,getHelp(ch[lang][1]));
      entries.append(link);
      return {link,text:fold(chapterWords(ch))};
    });
    const field=inputSearch(t("Find a feature or a question…","نام قابلیت یا پرسش را بنویسید…"),terms=>{
      let count=0;
      for(const {link,text} of items){
        link.hidden=!terms.every(word=>text.includes(word));
        if(!link.hidden)count++;
      }
      result.textContent=count?num(count)+" "+t("guides","راهنما"):t("No matches. Try a shorter term.","نتیجه‌ای پیدا نشد. واژهٔ کوتاه‌تری را امتحان کنید.");
    });
    all.append(field,result,entries);
    const last=section("advanced","ai",t("Plan a workflow with AI","برنامه‌ریزی با هوش مصنوعی"));
    last.append(make("p",local(book.checkpoint)),nextLink("ai"));
    finish("features","tour",featurePages[0][0]);
  }
  function stepsFor(parent,flow) {
    const details=node("div","flow-meta",mono(flow.agent),make("span",flow.model?
      t("Includes model output","شامل پاسخ مدل"):t("Tool sequence","توالی ابزارها")));
    parent.append(details);
    if(flow.inputs?.length){
      const block=label("edit",t("Inputs","ورودی‌ها"),"div","tokens");
      for(const input of flow.inputs)block.append(mono(input));
      parent.append(block);
    }
    const out=list(parent,flow.steps.map(tool=>{
      const code=tool.split(".")[0];
      const match=data.tools.find(row=>row[1]===tool);
      const block=node("div","tool-line",mono(tool));
      if(match) {
        const l=ref("tools",toolLabels[match[0]]||match[0],"api",match[0]+" "+tool);
        l.ariaLabel=t("Inspect tool ","مشاهدهٔ ابزار ")+tool;
        block.append(l);
      } else {
        const other=data.compare.find(([c])=>c===code);
        if(other && (data.combined||data.suite)){
          const link=a(chapterHref(code,"tools"),other[1][lang],"connections");
          link.dataset.manualLink="";
          block.append(link);
        } else block.append(make("span",other?.[1][lang]||code));
      }
      return block;
    }));
    out.classList.add("flow-tools");
    parent.append(ref("workflows",t("Read the workflow definition","دیدن جزئیات گردش کار"),"tools",flow.id));
  }
  const toolLabels={
    read:t("Read","خواندن"),
    write:t("Write","ثبت تغییر"),
    outward:t("External action","اقدام بیرونی"),
    critical:t("Critical action","اقدام حساس")
  };
  function assistant(entry) {
    const task=data.flows.find(flow=>flow.id===book.flow);
    const {section,finish}=changePage(entry.entry[1],entry,local(book.example));
    const ask=section("ask","feedback",t("Start a conversation","شروع گفت‌وگو"));
    ask.append(make("p",t("Open Copilot in the intended account and check the workspace. Try this request with a record you can inspect. Use the output as a draft for your review.",
      "دستیار را در حساب مدنظر باز کنید و فضای کار را ببینید. درخواست زیر را با پرونده‌ای که می‌توانید بررسی کنید امتحان کنید. پاسخ اولیه را پیش از استفاده بخوانید.")));
    copyBlock(ask,local(book.prompt),t("Example request","درخواست نمونه"),"prompt");
    const flow=section("run","tools",task.title[lang]);
    flow.append(make("p",t("For a repeatable starting point, choose this registered workflow. Its preview lists the tools and inputs in order. Check the values before you start.",
      "برای شروع قابل تکرار، این گردش کار ثبت‌شده را انتخاب کنید. ترتیب ابزارها و ورودی‌ها در پیش‌نمایش دیده می‌شود. پیش از شروع مقادیر را بررسی کنید.")));
    stepsFor(flow,task);
    const review=section("review","access",t("Read the evidence","بررسی شواهد"));
    list(review,[local(book.checkpoint),
      t("Open the tool result and the original record. Look for missing sources, a different account or an earlier time window.",
        "خروجی ابزار و پروندهٔ اصلی را باز کنید. منبع غایب، حساب اشتباه و بازهٔ زمانی قدیمی را بررسی کنید."),
      t("If an approval appears, check the recipient, proposed change and cost. Decline an inaccurate request and ask for a corrected proposal.",
        "اگر تأیید خواسته شد، گیرنده، تغییر و هزینه را ببینید. درخواست اشتباه را رد کنید و پیشنهاد اصلاح‌شده بخواهید."),
      t("Read the final receipt before repeating a write. A draft, an approval and a completed action are different states.",
        "پیش از تکرار تغییر، رسید نهایی را بخوانید. پیش‌نویس، تأیید و اجرای کامل سه وضعیت جدا هستند.")]);
    const service=section("provider","system",t("Connect a model","اتصال مدل"));
    service.append(make("p",t("Configure the model gateway on the server that runs the assistant. Keep provider keys out of browser variables and repository files. In a Core-connected deployment, check the organization’s AI allowance and the delegated scopes of the signed-in member.",
     "درگاه مدل را روی سرور دستیار تنظیم کنید. کلید ارائه‌دهنده را در متغیرهای مرورگر یا فایل مخزن ننویسید. در استقرار متصل به هسته، بودجهٔ هوش مصنوعی سازمان و دسترسی‌های واگذارشده به عضو را بررسی کنید.")));
    note(service,t("Free-model evaluation","آزمون مدل رایگان"),t("For a zero-cost trial, select a permitted model with current zero pricing. Check the model ID, usage and cost receipt for each call. If pricing is missing, stop and inspect the run before treating it as free.",
      "برای آزمون بدون هزینه مدلی مجاز با قیمت فعلی صفر انتخاب کنید. شناسهٔ مدل، مصرف و رسید هزینه را برای هر فراخوانی بخوانید. اگر قیمت معلوم نیست، اجرای کار را متوقف و رسید را بررسی کنید."),"plans");
    const retry=section("retry","time",t("When a run stops","اگر اجرا متوقف شد"));
    retry.append(make("p",t("A missing permission, a disconnected product or a model timeout needs a different response. Review access first. Open the product to confirm whether a record was saved. If the model is unavailable, continue from the original page and keep the existing draft.",
      "کمبود مجوز، قطع ارتباط محصول و تأخیر مدل راه‌حل یکسان ندارند. ابتدا دسترسی را ببینید. برای بررسی ثبت تغییر، محصول را باز کنید. اگر مدل پاسخ نمی‌دهد، از همان صفحه و با پیش‌نویس موجود ادامه دهید.")));
    retry.append(nextLink("guide/"+data.tour[0].id));
    finish("ai","features","tools");
  }
  function toolBrowser(entry){
    const {section,finish}=changePage(entry.entry[1],entry,t(
      "See which tools each registered workflow uses. Open the MCP reference for exact input names, types and required fields.",
      "ابزارهای هر گردش کار ثبت‌شده را ببینید. برای نام دقیق ورودی‌ها، نوع و موارد الزامی، مرجع MCP را باز کنید."));
    const choose=section("flows","tools",t("Choose a workflow","انتخاب گردش کار"));
    const control=make("select"), path=node("div","flow-panel");
    const selected=new URL(location.href).searchParams.get("workflow");
    const fallback=data.flows.some(x=>x.id===selected)?selected:book.flow;
    control.ariaLabel=t("Workflow","گردش کار");
    for(const row of data.flows)control.append(new Option(row.title[lang],row.id,false,row.id===fallback));
    const setFlow=()=>{
      const flow=data.flows.find(v=>v.id===control.value);
      path.replaceChildren();
      stepsFor(path,flow);
      const url=new URL(location.href);
      if(flow.id===book.flow)url.searchParams.delete("workflow");
      else url.searchParams.set("workflow",flow.id);
      try {history.replaceState(null,"",url);} catch { /* Offline file view. */ }
    };
    choose.append(node("label","choice",icon("tools"),control),path);
    control.onchange=setFlow;
    setFlow();
    const tools=section("classes","api",t("Inspect "+num(data.tools.length)+" registered tools","بررسی "+num(data.tools.length)+" ابزار ثبت‌شده"));
    tools.append(make("p",t("Tool registration describes what this product implements. Availability in a conversation also depends on the agent, workspace, permissions and consent.",
      "ثبت ابزار، توان محصول را مشخص می‌کند. دسترسی در گفت‌وگو به دستیار، فضای کار، مجوزها و رضایت فرد هم وابسته است.")));
    const filters=node("div","categories"), out=node("div","object-list");
    const status=node("div","search-status");
    status.setAttribute("role","status");
    let current="",words=[""],limit=10;
    const more=make("button",t("Show more tools","ابزارهای بیشتر"));
    more.className="manual-link";
    more.prepend(icon("down"));
    const fields=new Map();
    const paint=()=>{
      const items=data.tools.filter(([kind,id])=>(!current||current===kind)&&words.every(word=>fold(id).includes(word)));
      status.textContent=items.length?num(items.length)+" "+t("matching tools","ابزار پیدا شد"):t("No matching tools. Clear the search or choose another action.","ابزاری پیدا نشد. جست‌وجو را پاک یا نوع دیگری را انتخاب کنید.");
      fields.forEach((button,id)=>button.setAttribute("aria-pressed",String(id===current)));
      out.replaceChildren();
      for(const [kind,id,gated] of items.slice(0,limit)){
        const link=ref("tools","", "code",kind+" "+id);
        link.querySelector("span").replaceWith(mono(id));
        link.insertBefore(make("small",gated?t("Requires activation","نیازمند فعال‌سازی"):toolLabels[kind]),link.lastChild);
        out.append(link);
      }
      more.hidden=items.length<=limit;
    };
    const searchBox=inputSearch(t("Filter tool names","فیلتر نام ابزار"),terms=>{words=terms;limit=10;paint();});
    for(const [id,label] of Object.entries({"":t("All","همه"),...toolLabels})){
      if(id && !data.tools.some(v=>v[0]===id))continue;
      const button=make("button",label);
      button.prepend(icon(({read:"search",write:"edit",outward:"open",critical:"access"})[id]||"features",15));
      button.onclick=()=>{current=id;limit=10;paint();};
      fields.set(id,button);
      filters.append(button);
    }
    more.onclick=()=>{const first=limit;limit+=20;paint();out.children[first]?.focus();};
    tools.append(searchBox,filters,status,out,more);
    paint();
    const verify=section("verify","check",t("Check one tool call","بررسی یک فراخوانی"));
    verify.append(make("p",local(book.checkpoint)),ref("tools",t("Open tool schemas","باز کردن مشخصات ابزارها"),"code"));
    finish("tools","ai","access");
  }

  function permissions(entry) {
    const {section,finish}=changePage(entry.entry[1],entry,t(
      "Choose who can see a record, who can ask for a change and who can approve it. Check all three against the same account.",
      "مشخص کنید چه کسی می‌تواند پرونده را ببیند، تغییر بخواهد و آن را تأیید کند. هر سه را با همان حساب بررسی کنید."));
    const rights=section("consent","key",t("Read the consent screen","خواندن صفحهٔ رضایت"));
    rights.append(make("p",local(book.connect)));
    const instructions={
      core:t("For a role proposal in Hire Copilot, verify the member ID, old and new roles and the named manager. Only that manager may decide. An administrator cannot transfer ownership.",
        "در پیشنهاد تغییر نقش دستیار استخدام، شناسهٔ عضو، نقش قبلی و تازه و مدیر مشخص‌شده را بررسی کنید. فقط همان مدیر می‌تواند تصمیم بگیرد. مدیر عادی نمی‌تواند مالکیت را واگذار کند."),
      fori:t("High-impact local agent actions require two distinct, eligible managers. The requester and tracked editors cannot supply either vote. A refusal in Core ends the request.",
        "اقدام حساس دستیار در فوری به دو مدیر مجاز و متفاوت نیاز دارد. درخواست‌کننده و ویرایشگران ثبت‌شده نمی‌توانند رأی بدهند. با رد هسته، درخواست پایان می‌یابد."),
      pazira:t("New template reviews default to two independent legal reviewers. Authors, editors and submitters cannot count as independent votes. Returning a version for changes clears its votes.",
        "بررسی الگوی تازه به‌طور پیش‌فرض با دو ارزیاب حقوقی مستقل است. نویسنده، ویرایشگر و ارسال‌کننده حق رأی مستقل ندارند. بازگشت برای اصلاح رأی‌ها را پاک می‌کند."),
      vitrin:t("The assistant can work with authorized résumé data, facts and imports. Check the current version before applying an edit. Review the audience separately before publishing or sharing.",
        "دستیار با مجوز شما روی رزومه، سوابق و فایل‌های ورودی کار می‌کند. نسخهٔ جاری را پیش از تغییر بررسی کنید. پیش از انتشار یا اشتراک‌گذاری مخاطبان را جدا ببینید."),
      jooya:t("Allowing the assistant to work with applications and settings gives it access to those tasks under your account. Check the draft and sender before taking a delivery decision.",
        "دسترسی به درخواست‌ها و تنظیمات به دستیار اجازه می‌دهد این کارها را در حساب شما انجام دهد. پیش از تصمیم ارسال، پیش‌نویس و فرستنده را بررسی کنید."),
      sohbat:t("Workspace search exposes titles, status and links for authorized rounds. A kit also needs kit read permission. Questions, answers, evaluations and media stay in Sohbat.",
         "در جست‌وجوی فضای کار فقط عنوان، وضعیت و پیوند دور مجاز دیده می‌شود. برای بسته، مجوز خواندن بسته هم لازم است. سؤال، پاسخ، ارزیابی و فایل در صحبت می‌مانند.")
    };
    const optIn=["tik","vaght"].includes(data.id);
    note(rights,t("Before accepting","پیش از پذیرش"),instructions[data.id]||(optIn?
      t("The sign-in request includes optional Core approval access. If you decline it, review a waiting step through the link to Core. Use an account authorized for that request.",
      "درخواست ورود شامل دسترسی اختیاری تأیید در هسته است. اگر آن را نپذیرفتید، مرحلهٔ منتظر را با پیوند هسته و با حساب مجاز همان درخواست بررسی کنید."):
      local(book.checkpoint)),"access");
    const scopes=section("scopes","key",t("Permission directory","فهرست دسترسی‌ها"));
    const output=node("div","permission-list");
    const results=node("p","search-status");
    results.setAttribute("role","status");
    const fields=data.scopes.map(right=>{
      const explanation=right.description?.[lang]||right.name;
      const row=node("div","right",mono(right.name),make("p",explanation));
      if(right.staff_only)row.append(label("key",t("Staff only","فقط کارکنان مجاز"),"small"));
      if(right.agent)row.append(label("ai",t("Eligible for delegation","قابل واگذاری به دستیار"),"small"));
      output.append(row);
      return [row,fold([right.name,explanation,right.description?.en,right.description?.fa].join(" "))];
    });
    const search=inputSearch(t("Search permissions","جست‌وجوی مجوزها"),terms=>{
      let n=0;
      for(const [row,words] of fields){row.hidden=!terms.every(term=>words.includes(term));if(!row.hidden)n++;}
      results.textContent=num(n)+" "+t("permissions","مجوز");
    });
    scopes.append(search,results,output,ref("scopes",t("All registered permissions","همهٔ مجوزهای ثبت‌شده"),"key"));
    const refusal=section("decline","access",t("Decline or correct a request","رد یا اصلاح درخواست"));
    list(refusal,[
      t("Compare the product, organization and intended recipient. For a personal record, confirm which account owns it.",
        "محصول، سازمان و گیرنده را تطبیق دهید. برای پروندهٔ شخصی، حساب صاحب آن را ببینید."),
      t("Decline a request with a changed target or stale version. Reopen the source and prepare a new proposal.",
        "اگر مقصد تغییر کرده یا نسخه قدیمی است، درخواست را رد کنید. منبع را دوباره باز کنید و پیشنهاد تازه بسازید."),
      t("Check the original record after a refusal. If you lost access, ask the workspace administrator to review your role.",
        "پس از رد، پروندهٔ اصلی را بررسی کنید. اگر دیگر دسترسی ندارید، از مدیر فضا بخواهید نقش شما را بازبینی کند.")]);
    finish("access","tools","connections");
  }
  function connect(entry) {
    const {section,finish}=changePage(entry.entry[1],entry,local(book.connect));
    const hand=section("handoff","connections",t("Trace a handoff","دنبال کردن انتقال"));
    hand.append(make("p",local(data.data)),make("p",local(book.checkpoint)));
    const related=node("div","first-route");
    for(const id of book.peers) {
      const product=data.compare.find(([key])=>key===id);
      if(!product)continue;
      if(data.combined||data.suite) {
        const link=a(chapterHref(id,"features"),product[1][lang],"intro");
        link.dataset.manualLink="";
        related.append(link);
      } else related.append(label("connections",product[1][lang]));
    }
    hand.append(related);
    const api=section("contract","api",t("Read the API contract","خواندن قرارداد API"));
    api.append(make("p",t("Choose a public operation and check the path parameters, identity requirements and response in the reference. Use a private development account and a record it owns. Inspect the returned scope and status before writing anything.",
      "یک عملیات عمومی را انتخاب کنید. پارامترهای مسیر، نیازهای هویتی و پاسخ را در مرجع ببینید. از حساب توسعه و پروندهٔ خود آن استفاده کنید. پیش از ثبت تغییر، سطح دسترسی و وضعیت برگشتی را بررسی کنید.")));
    const selector=make("select"), linkHolder=node("div","chosen-route");
    selector.ariaLabel=t("API operation","عملیات API");
    selector.dir="ltr";
    data.api.forEach(([method,path],i)=>selector.append(new Option(method+" "+path,i)));
    selector.onchange=()=>{
      const [method,path,summary]=data.api[Number(selector.value)];
      linkHolder.replaceChildren(mono(method+" "+path));
      if(summary){const hint=make("p",summary);hint.dir="auto";linkHolder.append(hint);}
      linkHolder.append(ref("api",t("Parameters and responses","پارامترها و پاسخ‌ها"),"code",method.toLowerCase()+" "+path));
    };
    selector.onchange();
    api.append(node("label","choice",icon("code"),selector),linkHolder);
    const events=section("events","tools",t("Events and webhooks","رویدادها و وب‌هوک‌ها"));
    const types=[
      ["publishes",t("Published events","رویدادهای ارسالی")],
      ["consumes",t("Received events","رویدادهای دریافتی")],
      ["webhooks",t("Webhook topics","موضوع وب‌هوک")]];
    if(!types.some(([kind])=>data[kind].length)){
      events.append(make("p",t("The current catalogue declares no event topics. Use the listed API operations to read the saved state.","فهرست جاری رویدادی اعلام نکرده است. وضعیت ثبت‌شده را از مسیرهای API بخوانید.")));
    }else{
      events.append(make("p",t("Select a topic to open its entry. Before retrying a delivery, match its identifier with the receiving system. A published event can still be waiting for processing.",
        "برای دیدن مدخل یک موضوع را انتخاب کنید. پیش از تکرار تحویل، شناسه را با سامانهٔ گیرنده تطبیق دهید. ممکن است رویداد ارسال شده باشد و هنوز پردازش نشده باشد.")));
      for(const [kind,title] of types) {
        if(!data[kind].length)continue;
        const group=node("details","event-group",node("summary","",icon("connections"),make("strong",title),make("small",num(data[kind].length)),icon("down",16)));
        for(const value of data[kind]){
          const link=ref("events",value,"code",kind+" "+value);
          link.querySelector("span").dir="ltr";
          group.append(link);
        }
        events.append(group);
      }
    }
    const check=section("verify","check",t("Confirm the outcome","تطبیق نتیجه"));
    check.append(make("p",local(book.example)),nextLink("access"));
    finish("connections","access","docker");
  }
  function docker(entry) {
    const {section,finish}=changePage(entry.entry[1],entry,local(ops.prepare));
    const environment=section("environment","system",t("Prepare a checkout","آماده‌سازی مخزن"));
    const needs=["ahanroba","tavan"].includes(data.id)?" · uv":data.id==="core"?" · OpenSSL":"";
    environment.append(mono("Docker · Compose v2 · Make"+needs));
    environment.append(make("p",t("Run the commands from the root of the "+name+" checkout. Use a disposable development environment and reserve these published host ports.",
     "فرمان‌ها را از ریشهٔ مخزن "+name+" در محیط توسعهٔ جدا اجرا کنید. درگاه‌های میزبان زیر باید آزاد باشند.")));
    environment.append(node("div","tokens",...data.host_ports.map(port=>mono(port))));
    copyBlock(environment,"docker version\ndocker compose version",t("Check prerequisites","بررسی پیش‌نیازها"));
    if(ops.prepareCommand)copyBlock(environment,ops.prepareCommand,t("Prepare development settings","آماده‌سازی تنظیمات توسعه"));
    const configuration=section("config","key",t("Check identity and configuration","بررسی هویت و پیکربندی"));
    if(data.group==="Talent"){
      configuration.append(make("p",t("Start Resana Core on port 8080 first. Set the registered redirect URL and keep the application’s service secret on the server. The public issuer must match the sign-in URL. Use a container-reachable address for backend calls.",
       "ابتدا هستهٔ رسانا را روی درگاه ۸۰۸۰ اجرا کنید. نشانی بازگشت ثبت‌شده را تنظیم کنید و کلید سرویس را فقط در سرور بگذارید. نشانی صادرکنندهٔ عمومی با نشانی ورود یکی باشد. برای تماس داخلی از نشانی در دسترس کانتینر استفاده کنید.")));
      const env=["CORE_CLIENT_SECRET","SESSION_SECRET"];
      if(data.id==="vitrin")env.push("POSTGRES_PASSWORD");
      if(data.id==="tajrobe")env.push("CALENDAR_FEED_SECRET");
      if(data.id==="separ")env.push("SEPAR_DATA_KEY");
      configuration.append(node("div","tokens",...env.map(mono)));
    } else {
      configuration.append(make("p",t("Review compose.yaml and its development environment references. Keep generated settings private. For a connected installation, register the client and check the public issuer, browser callback and service URL together.",
        "فایل compose.yaml و ارجاع‌های محیط توسعه را بررسی کنید. تنظیمات ساخته‌شده را خصوصی نگه دارید. برای نسخهٔ متصل، کارخواه را ثبت کنید و نشانی صادرکننده، بازگشت مرورگر و سرویس را با هم بسنجید.")));
    }
    copyBlock(configuration,ops.config,t("List configured services","فهرست سرویس‌ها"));
    const startup=section("start","play",t("Build and start "+name,"ساخت و اجرای "+name));
    startup.append(make("p",t("Run the repository’s startup command. Leave an attached Compose process running. Use another terminal in the same checkout for status and logs.",
      "فرمان راه‌اندازی مخزن را اجرا کنید. اگر کامپوز در پایانه فعال ماند، برای بررسی وضعیت و گزارش یک پایانهٔ دیگر در همان مخزن باز کنید.")));
    copyBlock(startup,data.run,t("Start","اجرا"));
    copyBlock(startup,ops.inspect,t("Inspect the services","بررسی سرویس‌ها"));
    const url="http://localhost:"+data.port;
    const browser=a(url,url,"open");browser.dir="ltr";
    startup.append(browser);
    const success=section("verify","check",t("Verify a first task","آزمون اولین کار"));
    success.append(make("p",local(book.example)),nextLink("guide/"+data.tour[0].id));
    note(success,t("If sign-in loops","اگر ورود تکرار می‌شود"),t(
      "Compare the issuer and callback with the address in the browser. A host port already assigned to another stack can open the wrong product. Review the port comparison before changing a callback.",
      "نشانی صادرکننده و بازگشت را با مرورگر تطبیق دهید. اگر محیط دیگری همان درگاه را دارد ممکن است محصول نادرست باز شود. پیش از تغییر نشانی بازگشت، درگاه‌ها را مقایسه کنید."));
    const compare=a("#setup",t("Compare development ports","مقایسهٔ درگاه‌ها"),"sort");
    success.append(compare);
    const stop=section("stop","time",t("Stop without deleting data","توقف با حفظ داده‌ها"));
    stop.append(make("p",t("Run in the same Compose project. Keep volumes and generated secrets if you intend to return to this data. Check the checkout’s reset targets before running them. Some remove volumes.",
     "در همان پروژهٔ کامپوز اجرا کنید. اگر به داده‌ها برمی‌گردید، حجم‌ها و کلیدهای ساخته‌شده را نگه دارید. پیش از اجرای دستور بازنشانی مخزن آن را بخوانید. بعضی دستورها حجم‌ها را حذف می‌کنند.")));
    copyBlock(stop,ops.stop,t("Stop services","توقف سرویس‌ها"));
    stop.append(a("https://docs.docker.com/compose/reference/config/",t("Docker Compose configuration","پیکربندی داکر کامپوز"),"open"));
    finish("docker","connections","kubernetes");
  }

  function clusterIntro(section){
    const prep=section("values","edit",t("Prepare environment values","آماده‌سازی مقادیر محیط"));
    prep.append(mono("deploy/helm/"+ops.chart+"/values.yaml"));
    list(prep,[
      t("Start with a reviewed container image version and the existing namespace. Confirm the ingress or gateway hostname, TLS and the callback registered in Core.",
       "نسخهٔ بازبینی‌شدهٔ تصویر و فضای نام موجود را مشخص کنید. نام میزبان، TLS و نشانی بازگشت ثبت‌شده در هسته را بررسی کنید."),
      data.id==="core"?t("Set existingSecret to a Secret in this namespace. Check signing material, database and storage configuration, and the credentials for enabled model calls before rollout.",
        "نام Secret همین فضای نام را در existingSecret بگذارید. کلید امضا، تنظیمات پایگاه داده، ذخیره‌ساز و مجوز مدل‌های فعال را پیش از انتشار بررسی کنید."):
       t("Review the chart’s secrets section. Match each referenced Secret or external store to the target namespace. Check the database, the Core service credential and any enabled delivery channels.",
        "بخش secrets چارت را بخوانید. نام هر Secret یا ذخیره‌ساز بیرونی را با فضای نام مقصد تطبیق دهید. پایگاه داده، کلید سرویس هسته و مسیرهای فعال تحویل را بررسی کنید."),
      t("Read the migration plan and test data restoration separately. Confirm that the cluster supports every resource kind in the rendered output. Review storage classes, application requests and network policy.",
        "برنامهٔ مهاجرت را بخوانید و بازیابی داده را جدا بسنجید. پشتیبانی خوشه از همهٔ نوع‌های منبع خروجی را بررسی کنید. ردهٔ ذخیره‌سازی، درخواست منابع و سیاست شبکه را مرور کنید.")]);
    prep.append(node("div","tokens",...ops.values.map(mono)));
    note(prep,t("Controller settings","تنظیمات کنترل‌گر"),t(
      "Set CONTEXT to the exact kubeconfig context, NAMESPACE to an existing namespace and VALUES to the absolute path of your reviewed values file. Store the file outside the checkout. Keep provider keys in the secret store.",
      "متغیر CONTEXT را برابر با نام دقیق بافت کوبرنتیز، NAMESPACE را برابر با فضای نام موجود و VALUES را مسیر کامل فایل مقادیر بازبینی‌شده بگذارید. فایل را بیرون مخزن و کلیدها را در مخزن اسرار نگه دارید."),"key");
  }
  function rollout(section) {
    const status=section("rollout","check",t("Verify a release","بررسی انتشار"));
    status.append(make("p",t("These read-only commands contact the selected cluster. Run them after an authorized change. Compare the release revision, workload readiness and migration jobs. Inspect a private workflow with a test account.",
        "این فرمان‌های خواندنی به خوشهٔ انتخابی وصل می‌شوند. پس از تغییر مجاز آن‌ها را اجرا کنید. نسخه، آمادگی اجزا و کارهای مهاجرت را بررسی کنید. یک گردش کار خصوصی را با حساب آزمایشی بسنجید.")));
    copyBlock(status,ops.status,t("Cluster checks","بررسی خوشه"));
    status.append(make("p",local(ops.observe)),nextLink("guide/"+data.tour[0].id));
    const back=section("recovery","time",t("If a rollout stalls","اگر انتشار متوقف شد"));
    back.append(make("p",t("Pause further changes. Inspect failed jobs, image pulls, missing secret references and readiness events. Compare against a known working revision. Before a rollback, confirm the previous image can read the migrated schema and that queued messages remain compatible.",
       "تغییرهای بعدی را متوقف کنید. کار ناموفق، دریافت تصویر، ارجاع کلیدها و رویداد آمادگی را ببینید. با نسخهٔ سالم مقایسه کنید. پیش از بازگشت مطمئن شوید تصویر قبلی ساختار تازهٔ داده را می‌خواند و با پیام‌های صف سازگار است.")));
    note(back,t("Stateful changes","تغییرهای ماندگار"),t(
      "Helm’s atomic option cannot undo a payment, a sent message or a committed database migration. Reconcile each affected record and use the appropriate data recovery procedure.",
      "گزینهٔ اتمی هلم پرداخت، پیام ارسال‌شده و مهاجرت ثبت‌شدهٔ پایگاه داده را به عقب برنمی‌گرداند. هر پرونده را تطبیق دهید و روش بازیابی مناسب داده را اجرا کنید."));
  }
  function capacity(section){
    const area=section("capacity","stats",t("Plan application capacity","برآورد منابع برنامه‌ها"));
    const charts=Object.entries(ops.capacity);
    const suite=charts.length>1;
    area.append(make("p",t(
      "Count the pods and add up their CPU and memory requests. The minimum and maximum use the chart’s autoscaler bounds. Fixed workloads keep their configured replica count.",
      "تعداد پادها و مجموع پردازنده و حافظهٔ درخواستی آن‌ها را ببینید. حداقل و حداکثر از تنظیمات مقیاس خودکار خوانده می‌شود. برای اجزای ثابت تعداد نمونه‌های تعریف‌شده در چارت ملاک است."
    )));
    const plan=node("div","request-plan");
    const controls=node("div","request-presets");
    const modes=[
      ["single",t("One per workload","یکی از هر جزء")],
      ["minimum",t("Chart minimum","حداقل چارت")],
      ["maximum",t("Chart maximum","حداکثر چارت")]
    ];
    const choice=(title,id,options)=>{
      const picker=make("select");
      picker.id=id;
      for(const [value,name] of options){
        const item=make("option",name);
        item.value=value;
        picker.append(item);
      }
      const caption=label(id==="plan-mode"?"stats":"system",title,"label","request-label");
      caption.htmlFor=picker.id;
      controls.append(node("div","",caption,picker));
      return picker;
    };
    const mode=choice(t("Replica counts","تعداد نمونه‌ها"),"plan-mode",modes);
    mode.value="minimum";
    const selected=new Set([data.id]);
    let family, summary;
    const checks=[];
    const filters=node("details","request-filters");
    if(suite){
      family=choice(t("Products","محصولات"),"plan-products",[
        ["core",t("Core only","فقط هسته")],["Hire",t("Core + Hire","هسته و استخدام")],
        ["Talent",t("Core + Talent","هسته و کارجو")],["Shared",t("Core + Shared","هسته و محصولات مشترک")],
        ["all",t("All products","تمام محصولات")],["custom",t("Choose products","انتخاب محصول‌ها")]
      ]);
      summary=label("sort",t("Choose products","انتخاب محصول‌ها"),"summary");
      filters.append(summary);
      const list=node("div","request-options");
      for(const [id,row] of charts){
        const input=make("input");
        input.type="checkbox";
        input.value=id;
        input.checked=selected.has(id);
        input.onchange=()=>{
          if(input.checked) selected.add(id); else selected.delete(id);
          family.value="custom";
          repaint();
        };
        checks.push(input);
        list.append(node("label","",input,make("span",row.name[lang])));
      }
      filters.append(list);
      family.onchange=()=>{
        const preset=family.value;
        if(preset==="custom"){
          filters.open=true;
          checks[0].focus();
          return;
        }
        selected.clear();
        for(const [id,row] of charts){
          if(id==="core"||preset==="all"||row.group===preset)selected.add(id);
        }
        for(const box of checks)box.checked=selected.has(box.value);
        repaint();
      };
    }
    const stats=node("dl","request-numbers");
    stats.setAttribute("aria-live","polite");
    stats.setAttribute("aria-atomic","true");
    const summaryText=make("p");
    const download=label("download",t("Download estimate","دریافت برآورد"),"a","manual-link");
    const chartRows=node("div","request-charts");
    const breakdown=node("details","request-filters",
      label("stats",t("Requests by product","درخواست هر محصول"),"summary"),chartRows);
    const columns=[
      ["pods",t("Pods","پادها"),1],
      ["milliCPU",t("CPU cores","هستهٔ پردازنده"),1000],
      ["memoryMiB",t("RAM · GiB","حافظه · گیبی‌بایت"),1024]
    ];
    const fmt=quantity=>quantity.toLocaleString(lang,{maximumFractionDigits:3});
    function repaint(){
      const chosen=charts.filter(([id])=>selected.has(id));
      const items=chosen.map(([,row])=>({chart:row.chart,...row[mode.value]}));
      if(summary) summary.lastChild.textContent=t("Select products","انتخاب محصولات")+" · "+num(chosen.length);
      const totals={};
      stats.replaceChildren();
      chartRows.replaceChildren();
      for(const [key,unit,divisor] of columns){
        const amount=items.reduce((n,item)=>n+item[key],0);
        totals[key]=amount;
        const value=make("dd",fmt(amount/divisor));
        value.dataset.metric=key;
        value.dataset.total=String(amount);
        const level=make("progress");
        level.setAttribute("aria-hidden","true");
        level.max=Math.max(1,amount,chosen.reduce((n,[,row])=>n+row.maximum[key],0));
        level.value=amount;
        stats.append(node("div","",make("dt",unit),value,level));
      }
      if(suite){
        for(const [,row] of chosen){
          const item=row[mode.value];
          const values=columns.map(([key,unit,divisor])=>
            node("small","",make("bdi",fmt(item[key]/divisor))," ",make("span",unit)));
          chartRows.append(node("div","",make("strong",row.name[lang]),...values));
        }
      }
      const empty=!chosen.length;
      breakdown.hidden=!suite||empty;
      summaryText.textContent=empty?t("Select a product to start the estimate.","برای برآورد، یک محصول را انتخاب کنید."):
        mode.value==="single"?t("This example uses a single replica of each enabled workload. It has no redundant application pods.",
          "در این نمونه هر جزء فعال فقط یک پاد دارد و پاد جایگزینی برای آن در نظر گرفته نشده است."):
        mode.value==="minimum"?t("This is the starting request if every autoscaler is at its lower bound.",
          "این برآورد برای حالتی است که همهٔ مقیاس‌گرها در حداقل خود هستند."):
        t("Every enabled autoscaler is at its upper bound. Allow extra room for rolling updates.",
          "همهٔ مقیاس‌گرهای فعال در بالاترین حد خود هستند. برای به‌روزرسانی تدریجی منابع بیشتری کنار بگذارید.");
      download.hidden=empty;
      if(empty){
        download.removeAttribute("href");
        return;
      }
      const report={version:1,scope:"application-requests",mode:mode.value,totals,products:items};
      download.href="data:application/json;charset=utf-8,"+encodeURIComponent(JSON.stringify(report,null,2)+"\n");
      download.download=ops.chart+"-"+mode.value+"-requests.json";
    }
    plan.append(controls);
    if(suite)plan.append(filters);
    plan.append(stats,summaryText,breakdown,download);
    area.append(plan,make("p",t(
      "Only enabled application workloads count here. Budget separately for databases, networking, storage, observability, batch jobs and the cluster itself. Compare with your rendered values before choosing a node.",
      "فقط اجزای فعال برنامه در این برآورد آمده‌اند. منابع پایگاه داده، شبکه، ذخیره‌سازی، پایش، کارهای زمان‌بندی‌شده و خود خوشه را جدا حساب کنید. پیش از انتخاب سرور اعداد را با خروجی هلم محیط خود تطبیق دهید."
    )));
    mode.onchange=repaint;
    repaint();
  }

  function kubernetes(entry){
    const {section,finish}=changePage(entry.entry[1],entry,t(
      "Trace the "+num(ops.components.length)+" components in the "+name+" chart. Render manifests offline, choose an installation path and check a real workflow after release.",
      "چارت هلم "+name+" شامل "+num(ops.components.length)+" جزء است. مانیفست‌ها را بدون اتصال به خوشه بسازید، روش نصب را انتخاب کنید و پس از انتشار یک گردش کار واقعی را بیازمایید."));
    const map=section("resources","system",t("Workloads and resources","اجزا و منابع"));
    map.append(make("p",local(ops.observe)));
    map.append(make("p",t("Choose a component to see its exact values path. The figures are defaults for a single replica in the checked-in chart. Overrides, autoscaling and auxiliary services can change the total.",
      "هر جزء را انتخاب کنید تا مسیر تنظیمات آن در فایل مقادیر چارت را ببینید. اعداد جدول، منابع درخواستی یک نمونه با تنظیمات پیش‌فرض مخزن هستند. تعداد نمونه‌ها، مقیاس‌گذاری خودکار و سرویس‌های جانبی روی مجموع منابع اثر می‌گذارند.")));
    const units=node("div","unit-pick"), display=node("div","unit-values");
    display.setAttribute("aria-live","polite");
    function choose(unit) {
      const v=ops.resources[unit];
      for(const pod of layout.querySelectorAll("[data-workload]")){
        pod.classList.toggle("selected", ops.components[Number(pod.dataset.workload)]===unit);
      }
      for(const btn of units.children)btn.setAttribute("aria-pressed",String(btn.dataset.unit===unit));
      const definition=node("dl","unit-scale");
      for(const [term,value] of [
        [t("Replicas","تعداد نمونه"),v.replicas==null?"—":num(v.replicas)],
        [t("CPU request","درخواست پردازنده"),v.cpu||"—"],
        [t("Memory request","درخواست حافظه"),v.memory||"—"]]){
        definition.append(node("div","",make("dt",term),node("dd","",mono(value))));
      }
      const hints=node("div","unit-state",mono(v.key));
      if(v.scaling){
        const scale=label("stats",t("Autoscaling","مقیاس‌دهی خودکار"),"small");
        scale.append(mono(v.controller+" "+num(v.minimum)+"–"+num(v.maximum)));
        hints.append(scale);
      }
      if(v.containers){
        const detail=label("docker",t("Combined requests for","مجموع درخواست‌های"),"small");
        detail.append(mono(v.containers.join(", ")));
        hints.append(detail);
      }
      if(!v.enabled)hints.append(label("alert",t("Off by default","پیش‌فرض غیرفعال"),"small"));
      display.replaceChildren(hints,definition);
    }
    for(const name of ops.components){
      const button=node("button","",icon(name==="api"?"api":name.includes("agent")?"ai":"docker",15),mono(name));
      button.dataset.unit=name;
      button.onclick=()=>choose(name);
      units.append(button);
    }
    map.append(units,display);
    choose("api");
    capacity(section);
    const preview=section("render","code",t("Render without a cluster","ساخت خروجی بدون اتصال به خوشه"));
    preview.append(make("p",t("Use Helm 3 from the repository root. Review the generated resource kinds and inspect the private temporary file. A successful render proves that the templates expand with these values.",
       "از ریشهٔ مخزن هلم ۳ را اجرا کنید. نوع منابع و فایل موقت خصوصی را بررسی کنید. ساخت موفق نشان می‌دهد الگوها با همین مقادیر به خروجی تبدیل می‌شوند.")));
    if(ops.local)preview.append(make("p",t("This chart uses a library next to it. Keep the deploy/helm directory intact when building dependencies.",
      "چارت کتابخانه در پوشهٔ مجاور قرار دارد. برای ساخت وابستگی‌ها ساختار پوشهٔ deploy/helm را حفظ کنید.")));
    if(data.id==="core")note(preview,t("Preview values","مقادیر پیش‌نمایش"),t("The CI file supplies a test secret name to render Core. Prepare your own reviewed settings before installing.","فایل آزمون برای ساخت خروجی هسته نام آزمایشی کلید را می‌دهد. پیش از نصب مقادیر واقعی بازبینی‌شده را آماده کنید."));
    copyBlock(preview,ops.render,t("Offline preview","پیش‌نمایش آفلاین"));
    preview.append(a("https://helm.sh/docs/v3/helm/helm_template/",t("Helm template reference","راهنمای ساخت خروجی هلم"),"open"));
    clusterIntro(section);
    const apply=section("apply","kubernetes",t("Install or upgrade with Helm","نصب یا ارتقا با هلم"));
    note(apply,t("Changes a cluster","خوشه را تغییر می‌دهد"),t(
      "Choose this command or the Ansible path for the same release. Run only against an approved destination. The namespace must already exist. The command waits up to 15 minutes.",
      "برای همین انتشار یک روش، هلم یا انسیبل، انتخاب کنید. تنها در مقصد تأییدشده اجرا کنید. فضای نام باید از قبل وجود داشته باشد. فرمان تا ۱۵ دقیقه منتظر می‌ماند."));
    copyBlock(apply,ops.upgrade,t("Apply to cluster","اعمال روی خوشه"));
    apply.append(nextLink("ansible",t("Use Ansible for this release","انتشار همین نسخه با انسیبل")));
    rollout(section);
    apply.append(nextLink("infrastructure"),nextLink("flux"));
    finish("kubernetes","docker","ansible");
  }
  function ansible(entry) {
    const {section,finish}=changePage(entry.entry[1],entry,t(
      "Use a controller to prepare and review the "+name+" chart. Start in check mode. Applying a release requires an explicit context, namespace and values file.",
      "چارت "+name+" را از کنترل‌گر آماده و بررسی کنید. با حالت بررسی شروع کنید. برای انتشار، بافت، فضای نام و فایل مقادیر را صریح تعیین کنید."));
    const install=section("controller","ansible",t("Set up the controller","آماده‌سازی کنترل‌گر"));
    install.append(make("p",t("Use a controller with Python 3.13, Helm 3 and the checked-out repository. The pinned Ansible distribution includes kubernetes.core. If your environment uses ansible-core alone, install the collection from the repository’s requirements instead.",
      "کنترل‌گری با پایتون ۳٫۱۳، هلم ۳ و مخزن محصول لازم است. نسخهٔ مشخص‌شدهٔ انسیبل مجموعهٔ kubernetes.core را دارد. اگر فقط ansible-core دارید، مجموعه را از فهرست نیازهای همین مخزن نصب کنید.")));
    copyBlock(install,ops.install,t("Controller environment","محیط کنترل‌گر"));
    copyBlock(install,"ansible-galaxy collection install -r deploy/ansible/requirements.yml",t("For ansible-core only","فقط برای ansible-core"));
    const dry=section("check","check",t("Rehearse the release","تمرین انتشار"));
    dry.append(make("p",t("The playbook locates the application chart, stages a private copy and runs Helm lint and template. Check mode skips the cluster write even when a caller supplied the apply flag.",
      "پلی‌بوک چارت برنامه را پیدا می‌کند، نسخه‌ای خصوصی می‌سازد و بررسی و ساخت خروجی هلم را اجرا می‌کند. در حالت بررسی حتی با گزینهٔ اعمال هم تغییری به خوشه فرستاده نمی‌شود.")));
    copyBlock(dry,ops.check,t("Check the bundled defaults","بررسی پیش‌فرض‌ها"));
    dry.append(make("p",t("Look for failed=0 and changed=0. The controller removes its staged copy when the render ends. Check mode cannot confirm cluster credentials or readiness.",
      "در نتیجه، failed=0 و changed=0 را ببینید. کنترل‌گر پس از پایان، نسخهٔ موقت را حذف می‌کند. این بررسی اعتبار دسترسی یا آمادگی خوشه را تأیید نمی‌کند.")));
    clusterIntro(section);
    const publish=section("publish","play",t("Use reviewed settings","استفاده از مقادیر بازبینی‌شده"));
    copyBlock(publish,ops.validate,t("Preview environment values","پیش‌نمایش مقادیر محیط"));
    note(publish,t("Changes a cluster","خوشه را تغییر می‌دهد"),t(
      "After approval, use the same controller, context and reviewed values. The playbook uses the chart name as the release name, resets values to the reviewed configuration, and waits for readiness.",
      "پس از تأیید، از همان کنترل‌گر، بافت و مقادیر استفاده کنید. نام انتشار همان نام چارت است. پلی‌بوک مقادیر را با پیکربندی بررسی‌شده جایگزین می‌کند و منتظر آمادگی می‌ماند."));
    copyBlock(publish,ops.apply,t("Apply with Ansible","اعمال با انسیبل"));
    publish.append(a("https://docs.ansible.com/ansible/latest/collections/kubernetes/core/helm_module.html",t("Ansible Helm module","ماژول هلم در انسیبل"),"open"));
    rollout(section);
    finish("ansible","kubernetes","infrastructure");
  }

  function inventoryReview(preview, picker) {
    const base=ops.cloud.baseline;
    const panel=node("div","inventory-review");
    const title=label("stats",t("Compare your preview","مقایسهٔ پیش‌نمایش"),"h3");
    const intro=make("p",t(
      "For "+base.chart+" on Kubernetes "+base.kube_version+", the sample values render "+num(base.total)+" objects without test hooks. Different values can change these counts.",
      "در کوبرنتیز "+numVersion(base.kube_version)+" با مقادیر نمونه، چارت "+base.chart+" بدون هوک‌های آزمون "+num(base.total)+" منبع می‌سازد. با تغییر مقادیر ممکن است تعداد منابع تغییر کند."
    ));
    function numVersion(v){return v.split(".").map(n=>num(Number(n))).join(".");}
    const list=make("details");
    const summary=label("system",t("Objects by kind","منابع به تفکیک نوع"),"summary");
    summary.append(icon("down",16));
    const rows=node("div","inventory-rows");
    list.append(summary,rows);
    const help=make("p",t(
      "Paste only the single JSON line printed by the preview command above. Keep manifests, saved plans and credentials out of this field. The comparison runs in this tab.",
      "فقط همان یک خط JSON از خروجی دستور پیش‌نمایش بالا را وارد کنید. مانیفست، فایل برنامه یا اطلاعات ورود را اینجا نگذارید. مقایسه در همین زبانه انجام می‌شود."
    ));
    help.id="inventory-help";
    const field=make("textarea");
    field.id="inventory-input";
    field.dir="ltr";
    field.spellcheck=false;
    field.rows=3;
    field.maxLength=8192;
    field.autocomplete="off";
    field.setAttribute("aria-describedby",help.id);
    const caption=label("code",t("Preview JSON","خروجی JSON پیش‌نمایش"),"label");
    caption.htmlFor=field.id;
    const run=label("stats",t("Compare counts","مقایسهٔ تعداد"),"button");
    const clear=label("erase",t("Clear","پاک کردن"),"button");
    const feedback=node("p","inventory-result");
    feedback.setAttribute("role","status");
    const actions=node("div","inventory-actions",run,clear);
    function render(actual){
      const changed=[];
      const names=[...new Set([...Object.keys(base.kinds),...Object.keys(actual??{})])].sort();
      if(actual){
        const differs=k=>Number((base.kinds[k]??0)!==(actual[k]??0));
        names.sort((a,b)=>differs(b)-differs(a));
      }
      const table=make("table");
      const head=make("tr");
      for(const text of [t("Kind","نوع"),t("Guide","راهنما"),...(actual?[t("Your preview","پیش‌نمایش شما")]:[])]){
        const cell=make("th",text);cell.scope="col";head.append(cell);
      }
      const body=make("tbody");
      for(const k of names){
        const expected=base.kinds[k]??0;
        const row=make("tr"),cell=node("th","",mono(k));
        cell.scope="row";
        row.append(cell,make("td",num(expected)));
        if(actual){
          const found=actual[k]??0;
          const val=make("td",num(found));
          if(found!==expected){
            changed.push(k);
            const delta=make("bdi",(found>expected?"+":"−")+num(Math.abs(found-expected)));
            delta.dir="ltr";
            val.append(" ",delta);
            row.classList.add("inventory-difference");
          }
          row.append(val);
        }
        body.append(row);
      }
      table.append(node("thead","",head),body);
      rows.replaceChildren(table);
      return changed;
    }
    function reset(){
      field.value="";
      field.removeAttribute("aria-invalid");
      feedback.replaceChildren();
      list.open=false;
      render(null);
    }
    function fail(text){
      field.setAttribute("aria-invalid","true");
      feedback.replaceChildren(icon("alert"),make("span",text));
      field.focus();
    }
    field.oninput=()=>{
      if(feedback.hasChildNodes()){
        field.removeAttribute("aria-invalid");
        feedback.replaceChildren();
        render(null);
      }
    };
    run.onclick=()=>{
      const text=field.value.trim();
      const error=t("Use the complete preview line, including its counts. Other JSON formats are unsupported.",
        "خط کامل پیش‌نمایش را با تعداد منابع وارد کنید. قالب‌های دیگر JSON پشتیبانی نمی‌شوند.");
      let item;
      if(!text||text.length>8192||text.includes("\n"))return fail(error);
      try {item=JSON.parse(text);} catch {return fail(error);}
      const keys=["chart","engine","kinds","kube_version","mode","namespace","total"];
      if(!item||typeof item!=="object"||Object.keys(item).length!==keys.length||!keys.every(k=>Object.hasOwn(item,k))||item.mode!=="preview"||
        typeof item.kinds!=="object"||!item.kinds||Array.isArray(item.kinds)||
        !["tofu","terraform"].includes(item.engine)||typeof item.chart!=="string"||
        typeof item.namespace!=="string"||!/^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$/.test(item.namespace)||
        typeof item.kube_version!=="string"||!/^1\.\d{1,2}\.\d{1,3}$/.test(item.kube_version)||
        Object.keys(item.kinds).length>128||!Number.isSafeInteger(item.total)||item.total<1||
        !Object.entries(item.kinds).every(([k,n])=>/^[A-Z][a-zA-Z0-9.-]{0,100}$/.test(k)&&Number.isSafeInteger(n)&&n>0&&n<=1e6)||
        Object.values(item.kinds).reduce((n,m)=>n+m,0)!==item.total)return fail(error);
      if(item.chart!==base.chart)return fail(t("Choose the guide for that chart or paste a "+base.chart+" preview.",
        "راهنمای چارت مربوط را باز کنید یا پیش‌نمایش "+base.chart+" را وارد کنید."));
      if(item.engine!==picker.querySelector("[aria-pressed=true]").dataset.engine)return fail(t(
        "Select the engine that produced this preview and compare again.",
        "ابزاری را انتخاب کنید که این پیش‌نمایش را ساخته است و دوباره مقایسه کنید."));
      if(item.kube_version!==base.kube_version)return fail(t(
        "Use Kubernetes "+base.kube_version+" to compare against this sample.",
        "برای مقایسه با این نمونه از نسخهٔ "+numVersion(base.kube_version)+" کوبرنتیز استفاده کنید."));
      const changed=render(item.kinds);
      const result=changed.length?t(
        (changed.length===1?"The count differs for "+changed[0]+". ":"Counts differ for "+num(changed.length)+" resource kinds. ")+
        "Review the chart settings and dependencies.",
        "تعداد منابع برای "+num(changed.length)+" نوع متفاوت است. تنظیمات چارت و وابستگی‌ها را بررسی کنید."):t(
        "All "+num(base.total)+" objects match by kind. Review the actual values before a release.",
        "تعداد هر نوع از "+num(base.total)+" منبع یکسان است. پیش از انتشار، مقادیر واقعی را بررسی کنید.");
      field.removeAttribute("aria-invalid");
      field.value="";
      feedback.replaceChildren(icon(changed.length?"alert":"check"),make("span",result));
      list.open=changed.length>0;
    };
    clear.onclick=()=>{reset();field.focus();};
    panel.append(title,intro,caption,help,field,actions,feedback,list);
    preview.append(panel);
    reset();
    return ()=>{
      if(feedback.hasChildNodes()&&!field.value)reset();
      else {field.removeAttribute("aria-invalid");feedback.replaceChildren();}
    };
  }

  function infrastructure(entry){
    const {section,finish}=changePage(entry.entry[1],entry,t(
      "Preview the "+name+" chart with either tool and compare the resources with Helm. Choose one tool to manage the release on Kubernetes.",
      "با یکی از دو ابزار، پیش‌نمایش چارت "+name+" را بسازید و منابع آن را با خروجی هلم مقایسه کنید. مدیریت هر انتشار روی کوبرنتیز را به یک ابزار بسپارید."
    ));
    const preview=section("preview","infra",t("Render without cluster access","آزمون بدون اتصال به خوشه"));
    preview.append(make("p",t(
      "Use Python 3.10 or later, Helm 3 and your choice of OpenTofu or Terraform 1.10 or later in the 1.x series. Run commands from the repository root. The first initialization downloads the locked Helm provider from the engine’s registry. A configured provider mirror can serve it instead.",
      "پایتون ۳٫۱۰ به بالا، هلم ۳ و یکی از دو ابزار با نسخهٔ ۱٫۱۰ یا جدیدتر از شاخهٔ ۱ لازم است. دستورها را از ریشهٔ مخزن اجرا کنید. راه‌اندازی نخست، نسخهٔ ثبت‌شدهٔ افزونهٔ هلم را از مخزن ابزار یا آینهٔ تنظیم‌شده دریافت می‌کند."
    )));
    const picker=node("div","unit-pick engine-pick");
    picker.setAttribute("role","group");
    picker.ariaLabel=t("Select an infrastructure tool","انتخاب ابزار زیرساخت");
    const selection=make("div");
    selection.setAttribute("aria-live","polite");
    preview.append(picker,selection);
    preview.append(make("p",t(
      "The preview runs Helm lint, renders the chart and compares resource counts by kind with a read-only plan. It includes "+num(ops.components.filter(c=>ops.resources[c].enabled).length)+" enabled application workloads with the supplied defaults. Test hooks are excluded. Replace 1.35.0 with your target Kubernetes version. The check exercises templates and cannot establish cluster health.",
      "در پیش‌نمایش، هلم ابتدا چارت را بررسی و مانیفست‌ها را تولید می‌کند. سپس تعداد منابع هر نوع با خروجی دستور plan مقایسه می‌شود. با مقادیر پیش‌فرض، "+num(ops.components.filter(c=>ops.resources[c].enabled).length)+" جزء برنامه فعال است و آزمون‌های هلم شمرده نمی‌شوند. به جای 1.35.0 نسخهٔ کوبرنتیز مقصد را وارد کنید. این تطبیق سلامت خوشه را نشان نمی‌دهد."
    )));
    if(data.id==="core")note(preview,t("Core preview","پیش‌نمایش هسته"),t("The bundled CI values supply a test Secret name. For release preparation, select a complete file outside this checkout with the real Secret references.","فایل آزمون هسته نام آزمایشی یک سکرت را در اختیار پیش‌نمایش می‌گذارد. برای انتشار، تنظیمات کامل و ارجاع واقعی به سکرت‌ها را بیرون مخزن آماده کنید."));
    const clearResult=inventoryReview(preview,picker);
    const plan=section("plan","system",t("Prepare an isolated release","آماده‌سازی انتشار در پوشهٔ جدا"));
    plan.append(make("p",t(
      "Use an existing namespace and an operator with access to the release. Store state in a separate namespace with restricted Secrets and Lease permissions. Keep the same backend, engine and default workspace for every revision. Enabling two release managers on the same name risks undoing the other’s changes.",
      "فضای نام مقصد باید موجود باشد و مسئول انتشار به آن دسترسی داشته باشد. وضعیت را در فضای نام جدا با دسترسی محدود به سکرت و Lease نگه دارید. در نسخه‌های بعد همان ابزار، محل ذخیره و فضای کاری پیش‌فرض را به کار ببرید. مدیریت هم‌زمان با دو ابزار می‌تواند تغییرات قبلی را برگرداند."
    )));
    const settings=node("dl","cloud-target");
    for(const [key,meaning] of [
      ["CONTEXT",t("Exact context from the reviewed kubeconfig.","نام دقیق زمینه در فایل اتصال به خوشه.")],
      ["KUBE_CONFIG",t("Trusted kubeconfig file outside the repository.","فایل معتبر اتصال، بیرون مخزن.")],
      ["NAMESPACE",t("Existing namespace for the "+ops.chart+" release.","فضای نام موجود برای نصب "+name+".")],
      ["STATE_NAMESPACE",t("Restricted namespace for remote state and the lock.","فضای نام محدود برای وضعیت و قفل نوشتن.")],
      ["VALUES",t("Complete values file outside the checkout, including image pins and Secret references.","فایل کامل مقادیر بیرون مخزن، شامل نسخهٔ دقیق تصویرها و ارجاع به سکرت‌ها.")],
      ["STAGE",t("An unused private directory path outside the checkout. Its parent must exist.","مسیر پوشه‌ای تازه بیرون مخزن. پوشهٔ والد باید موجود باشد.")]
    ])settings.append(node("div","",node("dt","",mono(key)),make("dd",meaning)));
    const prepare=make("div");
    plan.append(settings,prepare,make("p",t(
      "Preparation copies the chart and values into the private directory, verifies the provider lock and runs configuration validation with the backend disabled. Review target.json, state.hcl and values.yaml there. Keep that directory private through apply. It can contain confidential material.",
      "در مرحلهٔ آماده‌سازی، چارت و مقادیر در پوشه‌ای خصوصی کپی می‌شوند. نسخهٔ افزونه و پیکربندی بدون اتصال به محل ذخیرهٔ وضعیت بررسی می‌شوند. فایل‌های target.json و state.hcl و values.yaml را همان‌جا بازبینی کنید. این پوشه می‌تواند اطلاعات محرمانه داشته باشد."
    )));
    const release=section("release","check",t("Review the live plan and apply","بررسی برنامهٔ واقعی و اجرا"));
    note(release,t("Cluster access starts here","از این مرحله به خوشه متصل می‌شوید"),t(
      "Initialization can read or create remote state. Review the existing release owner and state backup first. If the release already exists, stop and plan an explicit migration before proceeding. Never copy state or plan output into a public ticket.",
      "راه‌اندازی ممکن است وضعیت را در خوشه بخواند یا بسازد. ابتدا مسئول نصب قبلی و نسخهٔ پشتیبان وضعیت را بررسی کنید. اگر این نصب وجود دارد، برای انتقال آن برنامه‌ریزی کنید. وضعیت و خروجی برنامه را در تیکت عمومی قرار ندهید."
    ));
    const diff=make("div"),apply=make("div");
    release.append(diff,make("p",t(
      "Check the namespace, image revisions, migrations, storage changes and resource counts. The following command immediately executes the saved plan. Run it only after approval. The release waits up to 15 minutes for operations including jobs. A failed migration may still require database recovery.",
      "فضای نام، نسخهٔ تصویرها، تغییرات پایگاه داده و ذخیره‌سازی و تعداد منابع را بررسی کنید. دستور بعدی برنامهٔ ذخیره‌شده را بلافاصله اجرا می‌کند. فقط پس از تأیید اجرا کنید. برای عملیات از جمله کارهای پس‌زمینه تا ۱۵ دقیقه انتظار در نظر گرفته شده است. تغییر ناموفق داده‌ها ممکن است به بازیابی پایگاه داده نیاز داشته باشد."
    )),apply);
    const engines=[["tofu","OpenTofu"],["terraform","Terraform"]];
    const select=key=>{
      clearResult();
      const url=new URL(location.href);
      if(key==="terraform")url.searchParams.set("engine",key);
      else url.searchParams.delete("engine");
      try {history.replaceState(null,"",url);} catch { /* File preview in an offline reader. */ }
      const commands=ops.cloud.engines[key];
      for(const button of picker.children)button.setAttribute("aria-pressed",String(button.dataset.engine===key));
      const engine=engines.find(item=>item[0]===key)[1];
      for(const [el,cmd,action] of [
        [selection,"preview",t("Local plan","آزمون محلی")],
        [prepare,"prepare",t("Prepare","آماده‌سازی")],
        [diff,"plan",t("Connected plan","برنامهٔ متصل به خوشه")],
        [apply,"apply",t("Approved release","انتشار تأییدشده")]
      ]){
        el.replaceChildren();
        copyBlock(el,commands[cmd],engine+" · "+action);
      }
    };
    for(const [key,title] of engines){
      const button=label(key,title,"button");
      button.dataset.engine=key;
      button.onclick=()=>select(key);
      picker.append(button);
    }
    select(new URL(location.href).searchParams.get("engine")==="terraform"?"terraform":"tofu");
    rollout(section);
    finish("infrastructure","ansible","vagrant");
  }

  function vagrant(entry){
    const {section,finish}=changePage(entry.entry[1],entry,t(
      "Give a teammate a clean room for the "+ops.chart+" chart. The guest checks the committed files with both engines, without sharing a home directory or cluster credentials.",
      "برای آزمون چارت "+name+" یک ماشین مجازی تازه بسازید. مهمان با هر دو ابزار فایل‌های ثبت‌شده را بررسی می‌کند و به پوشهٔ شخصی و مشخصات اتصال خوشه نیازی ندارد."
    ));
    const host=section("host","vagrant",t("Package the checked-in chart","بسته‌بندی چارت ثبت‌شده"));
    host.append(make("p",t(
      "Use a Git checkout, Vagrant 2.4, a POSIX shell and a compatible VM provider. The default VirtualBox guest uses two CPUs and 2 GiB of RAM. Allow space for the OS image, provider cache and working directories. Network access is needed for the first downloads.",
      "یک نسخه از مخزن گیت، وگرنت ۲٫۴، پوستهٔ سازگار با POSIX و ابزار اجرای ماشین مجازی لازم است. مهمان پیش‌فرض VirtualBox دو پردازنده و ۲ گیبی‌بایت حافظه می‌خواهد. برای تصویر سیستم، حافظهٔ نهان افزونه‌ها و فایل‌های موقت فضای کافی و برای دریافت نخست به شبکه دسترسی داشته باشید."
    )));
    copyBlock(host,ops.cloud.lab,t("Prepare and validate","آماده‌سازی و بررسی"));
    note(host,t("Which revision is inside?","کدام نسخه بسته‌بندی می‌شود؟"),t(
      "The package comes from Git HEAD. Uncommitted edits stay on the host. Check the printed commit and inspect preview.tar.gz before sharing it. Repeat this step after changing the chart.",
      "بسته از آخرین ثبت گیت ساخته می‌شود. تغییرهای ثبت‌نشده روی میزبان می‌مانند. شناسهٔ نسخه و محتوای preview.tar.gz را پیش از انتقال بررسی کنید. پس از هر تغییر چارت بسته را دوباره بسازید."
    ),"check");
    const guest=section("guest","play",t("Boot one guest","اجرای ماشین مهمان"));
    guest.append(make("p",t(
      "Start each command block in the repository root. Choose one provider. Provisioning installs the pinned Linux tools in the guest user’s home, verifies the downloads and renders the chart. The application and databases stay offline.",
      "هر کادر را از ریشهٔ مخزن اجرا و فقط یک میزبان انتخاب کنید. ابزارهای لینوکس با نسخهٔ مشخص در پوشهٔ کاربر مهمان نصب می‌شوند، دریافت‌ها بررسی می‌شوند و چارت ساخته می‌شود. برنامه و پایگاه داده اجرا نمی‌شوند."
    )));
    copyBlock(guest,ops.cloud.boot,"VirtualBox · Ubuntu 24.04");
    guest.append(make("p",t(
      "On a Linux x86-64 host with Bash, QEMU and qemu-img, use the Debian guest. Its SSH port is bound to host loopback. When hardware virtualization is unavailable, set RESANA_LAB_TCG=1 for software emulation. It is slower and uses the same chart checks.",
      "روی لینوکس x86-64 مجهز به QEMU و qemu-img از مهمان دبیان استفاده کنید. اگر مجازی‌سازی سخت‌افزاری در دسترس نیست، برای شبیه‌سازی نرم‌افزاری RESANA_LAB_TCG=1 را تنظیم کنید. این روش کندتر است و همان بررسی‌ها را انجام می‌دهد."
    )));
    copyBlock(guest,ops.cloud.qemu,"QEMU · Debian 12");
    const audit=section("audit","check",t("Read the inventory and stop","بررسی فهرست و توقف"));
    audit.append(make("p",t(
      "Find the two inventory lines. Confirm the chart name, compare resource counts by kind and check "+ops.components.join(", ")+". Inspect the individual component settings in the Kubernetes guide. If one tool fails to initialize, check guest networking and the provider lock for that architecture.",
      "دو سطر فهرست را بیابید. نام چارت و تعداد هر نوع منبع را تطبیق دهید و اجزای برنامه را در راهنمای کوبرنتیز بازبینی کنید. اگر راه‌اندازی یکی از ابزارها ناموفق بود، شبکهٔ مهمان و نسخهٔ ثبت‌شده برای معماری آن را بررسی کنید."
    )));
    copyBlock(audit,ops.cloud.guest,t("Repeat a preview","تکرار پیش‌نمایش"));
    copyBlock(audit,ops.cloud.halt,t("Keep the guest disk","توقف با حفظ دیسک"));
    audit.append(make("p",t(
      "After repackaging, start the same guest with vagrant up --provision from deploy/cloud. Use vagrant destroy there only when the guest disk and all of its outputs can be discarded.",
      "پس از ساخت دوبارهٔ بسته، از مسیر deploy/cloud مهمان را با vagrant up --provision اجرا کنید. فقط زمانی از vagrant destroy استفاده کنید که دیسک مهمان و تمام خروجی‌هایش دیگر لازم نیست."
    )),nextLink("kubernetes"));
    finish("vagrant","infrastructure","flux");
  }

  function flux(entry){
    const {section,finish}=changePage(entry.entry[1],entry,t(
      "Track a reviewed Git revision of "+ops.chart+" with Flux. Generate the release in a suspended state and decide when synchronization should begin.",
      "با فلاکس نسخهٔ بازبینی‌شدهٔ "+name+" در گیت را دنبال کنید. انتشار در حالت تعلیق ساخته می‌شود تا زمان شروع همگام‌سازی را خودتان تعیین کنید."
    ));
    const source=section("source","flux",t("Connect a reviewed source","اتصال منبع بازبینی‌شده"));
    source.append(make("p",t(
      "Use a cluster with Flux source-controller and helm-controller, the v2 HelmRelease API and a dedicated namespace. If another tool already owns the release, plan a migration before enabling Flux. Give the release service account only the chart permissions it needs.",
      "خوشه باید کنترل‌گر منبع و کنترل‌گر هلم فلاکس، رابط نسخهٔ ۲ برای HelmRelease و فضای نام اختصاصی داشته باشد. اگر ابزار دیگری مسئول نصب است، پیش از فعال کردن فلاکس برای انتقال آن برنامه‌ریزی کنید. دسترسی حساب سرویس را به نیازهای چارت محدود کنید."
    )));
    const objects=node("dl","cloud-target");
    for(const [key,desc] of [
      ["GitRepository / "+ops.chart,t("Track this repository at a reviewed revision with deploy/helm included.","این مخزن را در نسخه‌ای بازبینی‌شده همراه پوشهٔ deploy/helm دنبال کنید.")],
      ["ServiceAccount / "+ops.chart+"-release",t("The identity used for the Helm operation.","هویتی که هلم برای نصب استفاده می‌کند.")],
      ["Secret / "+ops.chart+"-values",t("Store the complete values in the values.yaml key. Keep credentials out of Git.","مقادیر کامل را در کلید values.yaml بگذارید. اطلاعات محرمانه را وارد گیت نکنید.")]
    ])objects.append(node("div","",node("dt","",mono(key)),make("dd",desc)));
    source.append(objects);
    const sync=section("sync","tools",t("Generate a suspended release","ساخت انتشار در حالت تعلیق"));
    sync.append(make("p",t(
      "Set NAMESPACE to the namespace containing all three objects. Adjust the names in this command to match your installation. It writes one JSON manifest in the checkout. It sends no requests to your cluster.",
      "متغیر NAMESPACE را برابر فضای نام این سه منبع قرار دهید. نام‌ها را در دستور با محیط خود تطبیق دهید. یک فایل JSON در مخزن محلی ایجاد می‌شود و درخواستی به خوشه ارسال نمی‌شود."
    )));
    copyBlock(sync,ops.cloud.flux,t("Create a review copy","نسخهٔ قابل بازبینی"));
    note(sync,t("First synchronization","اولین همگام‌سازی"),t(
      "Review the chart path and revision, dependency locations, Secret key and release name. Add this HelmRelease to your delivery repository. Review a separate change to spec.suspend before setting it to false. Each later source revision can trigger an upgrade, even at an unchanged chart version.",
      "مسیر و نسخهٔ چارت، محل وابستگی‌ها، کلید سکرت و نام انتشار را بازبینی کنید. فایل را به مخزن انتشار بیفزایید. پیش از تغییر spec.suspend به false آن را جداگانه بررسی کنید. پس از فعال‌سازی، هر ثبت جدید می‌تواند حتی با نسخهٔ ثابت چارت به ارتقا منجر شود."
    ));
    const inspect=section("inspect","check",t("Trace a rollout","پیگیری انتشار"));
    copyBlock(inspect,ops.cloud.inspect,t("Inspect controller status","وضعیت کنترل‌گر"));
    inspect.append(make("p",t(
      "Compare the source revision, release conditions and observed generation. A suspended resource waits for a decision. If reconciliation fails, inspect the source artifact, permissions and values reference, then correct the Git revision and check it again. Review any migration before reverting.",
      "نسخهٔ منبع، وضعیت انتشار و آخرین تغییر دیده‌شده را با هم بسنجید. منبع معلق منتظر تصمیم می‌ماند. اگر تطبیق ناموفق بود، خروجی منبع، مجوزها و ارجاع به مقادیر را بررسی کنید. تنظیمات را در گیت اصلاح و نتیجه را دوباره بررسی کنید. پیش از بازگردانی، تغییرات پایگاه داده را بازبینی کنید."
    )),make("p",local(ops.observe)),a("https://fluxcd.io/flux/components/helm/helmreleases/",t("Flux HelmRelease reference","مرجع انتشار هلم در فلاکس"),"open"));
    finish("flux","vagrant","connections");
  }

  // Keep a reader's route in the URL, including in the downloadable handbook.
  function startingPoints() {
    const roles=[
      {id:"user",sign:"people",title:t("Using "+name,"کار با "+name),text:local(book.example),
       links:["steps","guide/"+data.tour[0].id,"features"]},
      {id:"agent",sign:"ai",title:t("AI assistant","دستیار هوشمند"),text:local(book.prompt),
       links:["ai","tools","access"]},
      {id:"developer",sign:"code",title:t("API developer","توسعه‌دهندهٔ API"),text:local(book.connect),
       links:["connections","library","access"]},
      {id:"operator",sign:"kubernetes",title:t("Deployment","راه‌اندازی"),text:local(ops.observe),
       links:["docker","kubernetes","ansible","infrastructure","vagrant","flux"]}
    ];
    const tabs=$("path-tabs"), panel=$("path-detail");
    const select=(index,focus=false)=>{
      const role=roles[index];
      for (const [i,button] of [...tabs.children].entries()) {
        button.setAttribute("aria-selected",String(index===i));
        button.tabIndex=i===index ? 0 : -1;
      }
      panel.setAttribute("aria-labelledby",tabs.children[index].id);
      const description=node("div","path-description");
      if(role.id==="agent"){
        copyBlock(description,role.text,t("Try this request","این درخواست را امتحان کنید"),"prompt");
      }else {
        description.append(make("p",role.text));
      }
      const links=node("div","path-links",...role.links.map(id=>nextLink(id)));
      panel.replaceChildren(description,links);
      api.save("audience",index?role.id:null);
      if(focus)tabs.children[index].focus();
    };
    roles.forEach((role,index)=>{
      const button=label(role.sign,role.title,"button");
      button.type="button";
      button.id="path-"+role.id;
      button.setAttribute("role","tab");
      button.setAttribute("aria-controls",panel.id);
      button.onclick=()=>select(index);
      button.onkeydown=e=>{
        const dir=fa?-1:1, size=roles.length;
        const dest={Home:0,End:size-1,ArrowRight:(index+dir+size)%size,ArrowLeft:(index-dir+size)%size}[e.key];
        if(!Number.isInteger(dest)||e.isComposing)return;
        e.preventDefault();
        select(dest,true);
      };
      tabs.append(button);
    });
    const choice=new URL(location.href).searchParams.get("audience");
    select(Math.max(0,roles.findIndex(r=>r.id===choice)));
  }
  startingPoints();
  function decorateWalkthrough(index) {
    const chapter=mapped.get(data.tour[index].id);
    for(const [i,h] of [...$("step-body").querySelectorAll("h3")].entries()){
      h.prepend(icon(["key","steps","check"][i],18));
    }
    $("step-note").querySelector("strong").prepend(icon("alert",17));
    const example=$("step-case");
    example.replaceChildren(label("play",t("Worked example","نمونهٔ عملی"),"h3"), make("p",local(chapter.case.example)));
    $("progress").prepend(icon("flag",16));
  }
  api.watchStep(decorateWalkthrough);
  for (const heading of $("commands").querySelectorAll("h3")) {
    const group=heading.parentElement;
    heading.prepend(icon(group.querySelector("a")?"open":group=== $("commands").firstElementChild?"steps":"sort",18));
  }
  for(const id of ["docker","kubernetes","ansible","infrastructure","vagrant","flux"]) $("install-routes").append(nextLink(id));
  const nav=[...$("nav").querySelectorAll("a")];
  for(const link of nav)link.prepend(icon(pages.get(link.hash.slice(1)).entry[2],16));
  for(const [selector,sign] of [
    [".lead a[href='#features']","features"],[".lead a[href='#ai']","ai"],
    ["#language","language"],["#step-link","library"],["#feature-page","page"],
    ["#manual","intro"],["#open-ref","code"],["#reset","close"],["#more","down"],
    [".ports label","sort"],["#system>.eyebrow","system"],["#library>.eyebrow","api"],["#setup .eyebrow","docker"],
    ["#product h2","features"],["#close","close"],["#commands .command button","copy"]
  ]) for(const el of document.querySelectorAll(selector))el.prepend(icon(sign,16));
  for (const [i,button] of [...$("tabs").children].entries()){
    button.prepend(icon(glyph(data.tour[i].id),18));
  }
  for(const [i,b] of [...$("components").querySelectorAll("button")].entries())b.prepend(icon(["access","api","docker","ai"][i]));
  for(const [index,id] of Object.keys(catalog).filter(k=>catalog[k][1].length).entries()){
    $("categories").children[index]?.prepend(icon(({handbook:"intro",workflows:"tools",events:"connections",api:"api",tools:"ai"})[id],16));
  }
  // Reveal complete labels when the guide scrolls the chapter list automatically.
  // Leave ordinary wheel and touch scrolling alone.
  function revealChapter(link){
    if(!link.hasAttribute("aria-current")||find.value||!bar.clientHeight)return;
    const viewport=bar.getBoundingClientRect();
    const active=link.getBoundingClientRect();
    if(active.top<viewport.top||active.bottom>viewport.bottom){
      bar.scrollTop+=active.top-viewport.top-bar.clientHeight/3;
    }
    if(bar.scrollTop<=0)return;
    const end=link.getBoundingClientRect().bottom;
    for(const row of bar.querySelectorAll("summary,details[open] a")){
      const rect=row.getBoundingClientRect();
      if(!rect.height||rect.bottom<=viewport.top)continue;
      if(rect.top<viewport.top&&end+viewport.top-rect.top<=viewport.bottom){
        bar.scrollTop+=Math.floor(rect.top-viewport.top);
      }
      break;
    }
  }
  function highlight(id,reveal=false) {
    activePage=id;
    for(const anchor of nav){
      const part=id.startsWith("guide/")?"features":["tools","access"].includes(id)?"ai":["infrastructure","vagrant","flux"].includes(id)?"infrastructure":
        id==="ansible"?"kubernetes":
        ["library","connections"].includes(id)?"library":["tour","steps","system","setup","product"].includes(id)?"tour":id;
      if(anchor.hash==="#"+part) anchor.setAttribute("aria-current","page");
      else anchor.removeAttribute("aria-current");
    }
    for(const item of rows){
      if(item.id===id){
        item.anchor.setAttribute("aria-current","page");
        if(reveal){
          item.group.open=true;
          revealChapter(item.anchor);
          if(document.fonts?.status==="loading")document.fonts.ready.then(()=>revealChapter(item.anchor));
        }
      } else item.anchor.removeAttribute("aria-current");
    }
  }
  function schedule(){
    if(pending!=null)return;
    pending=requestAnimationFrame(()=>{
      pending=null;
      const line=document.querySelector("header").getBoundingClientRect().bottom+65;
      if(overview.hidden && target) {
        let index=0;
        target.forEach(([el],i)=>{if(el.getBoundingClientRect().top<line)index=i;});
        target.forEach(([,button],i)=>{
          if(i===index)button.setAttribute("aria-current","location");
          else button.removeAttribute("aria-current");
        });
      } else if(!overview.hidden) {
        let id="tour";
        for(const area of ["steps","product","system","setup","library"]){
          if($(area).getBoundingClientRect().top<line)id=area;
        }
        if(id!==activePage)highlight(id==="setup"?"docker":id==="product"?"steps":id);
      }
    });
  }
  const renderers={features:featureIndex,ai:assistant,tools:toolBrowser,access:permissions,
    docker,kubernetes,ansible,infrastructure,vagrant,flux,connections:connect};
  function navigate(initiated=false) {
    const id=location.hash.slice(1)||"tour";
    if(id==="content"){ $("content").focus();return; }
    setDrawer(false);
    resetFind();
    const entry=pages.get(id);
    if(deep(id)){
      overview.hidden=true;
      layout.hidden=false;
      if(id.startsWith("guide/"))feature(entry);
      else renderers[id](entry);
      window.scrollTo({top:0,behavior:"instant"});
      if(initiated)layout.querySelector("h1")?.focus({preventScroll:true});
      highlight(id,true);
    }else{
      window.ResanaArt?.release(layout);
      layout.replaceChildren();
      layout.hidden=true;
      overview.hidden=false;
      document.title=name+t(" · Product guide"," · راهنمای محصول");
      const part=entry?id:(["product","setup"].includes(id)?id:"tour");
      highlight(part==="setup"?"docker":part==="product"?"steps":part,true);
      const section=$(part);
      if(initiated || part!=="tour"){
        section.tabIndex=-1;
        if(initiated)section.focus({preventScroll:true});
        section.scrollIntoView({block:"start",behavior:"instant"});
      }
    }
    schedule();
  }
  addEventListener("hashchange",()=>navigate(true));
  addEventListener("scroll",schedule,{passive:true});
  addEventListener("resize",schedule);
  addEventListener("load",schedule);
  navigate();
}

