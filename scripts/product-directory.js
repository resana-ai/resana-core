(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const guide = JSON.parse($("directory-data").textContent);
  const root = document.documentElement;
  const url = new URL(location.href);
  const q = url.searchParams;
  const fa = q.get("lang") === "fa";
  const lang = fa ? "fa" : "en";
  const t = (en, persian) => fa ? persian : en;
  const count = n => n.toLocaleString(lang);
  const paper = () => root.dataset.theme === "light";
  root.lang = lang;
  root.dir = fa ? "rtl" : "ltr";
  document.title = t("Resana product guides", "راهنمای محصولات رسانا");
  const text = (tag,content) => {
    const node = document.createElement(tag);
    node.textContent = content;
    return node;
  };
  const families = [
    ["all",t("All","همه")],["Core",t("Core","هسته")],["Hire",t("Hire","استخدام")],
    ["Talent",t("Talent","کارجو")],["Shared",t("Shared","مشترک")]
  ];
  const family = new Map(families);
  let selected = family.has(q.get("group")) ? q.get("group") : "all";
  let limit = 24;
  const entry = $("lookup");
  const results = $("results-list");
  const parts = [...document.querySelectorAll("[data-pin]")];
  const scene = $("art").querySelector("svg[data-iso]");
  const pickers = [];
  function remember(key,value) {
    if (value) q.set(key,value); else q.delete(key);
    url.hash=location.hash;
    try {history.replaceState(null,"",url);} catch { /* A local reader may disallow history writes. */ }
  }
  function theme(light) {
    root.dataset.theme = light ? "light" : "dark";
    $("theme").ariaLabel = $("theme").title = light ? t("Use dark mode","حالت تیره") : t("Use light mode","حالت روشن");
    $("start").href="core-"+lang+".html"+(light?"?theme=light":"")+"#setup";
  }
  theme(q.get("theme")==="light");
  $("theme").onclick=()=>{theme(!paper());remember("theme",paper()?"light":"");draw();};
  $("language").onclick=()=>{q.set("lang", t("fa","en"));url.hash=location.hash;location.assign(url);};
  $("language").setAttribute("aria-label",t("Switch to Persian","English"));
  $("groups").ariaLabel=t("Product family","گروه محصول");
  entry.ariaLabel=entry.placeholder=t("Search all guides","جست‌وجو در راهنماها");
  entry.value=(q.get("q")||"").slice(0,144);
  function fold(s) {
    return s.normalize("NFKD").toLowerCase().replace(/\p{Mark}/gu,"")
      .replace(/[يى]/g,"ی").replace(/ك/g,"ک").replace(/\u200c/g,"")
      .replace(/[۰-۹]/g,n=>String(n.charCodeAt(0)-1776)).trim();
  }
  function logo(item) {
    const img=new Image(38,38);
    img.src="static/img/"+item.icon;
    img.alt="";
    return img;
  }
  // These pages use the reader's fragments, while endpoints and tools live
  // in the separate, filterable API reference in the exported archive.
  const chapters=[
    ["ai","Use the AI assistant","کار با دستیار هوش مصنوعی","agents approvals AI MCP دستیار عامل"],
    ["docker","Docker Compose","داکر کامپوز","containers install نصب کانتینر"],
    ["kubernetes","Kubernetes and Helm","کوبرنتیز و هلم","k8s workloads resources capacity requests CPU RAM chart rollout کوبرنتیز منابع پردازنده حافظه"],
    ["ansible","Ansible releases","انتشار با انسیبل","playbook inventory انسیبل"],
    ["infrastructure","OpenTofu and Terraform","اوپن‌توفو و ترافورم","IaC tofu tf remote state اوپن توفو ترافورم"],
    ["vagrant","Vagrant lab","آزمایشگاه وگرنت","VM qemu virtualbox مجازی وگرنت"],
    ["flux","GitOps with Flux","گیت‌اپس با فلاکس","HelmRelease reconcile GitOps فلاکس"]
  ];
  const records=[];
  for (const product of guide) {
    const {id,name}=product;
    const prefix = [id, name.en, name.fa].join(" ");
    const add = (section, key, badge, title, index) => records.push({
      product, section, key, badge, title,
      searchable: fold([prefix,key,section,title,badge,index].join(" ")), label:fold(title),
    });
    add("guide","",t("Product guide","راهنما"),name[lang],
      [product.group, family.get(product.group),...product.headline,product.summary.en,product.summary.fa].join(" "));
    for(const [slug,en,persian,terms] of chapters) {
      const badge=slug==="ai"?t("AI guide","راهنمای هوش مصنوعی"):t("Deployment","استقرار");
      add("guide",slug,badge,t(en,persian),en+" "+persian+" "+terms);
    }
    for(const [key,en,persian] of product.guides) add("handbook",key,t("Feature","امکانات"),t(en,persian),en+" "+persian);
    for(const [key,en,persian] of product.flows) add("workflows",key,t("Workflow","گردش‌کار"),t(en,persian),en+" "+persian);
    for(const [access,name] of product.tools) add("tools",access+" "+name,t("Tool","ابزار"),name,access+" MCP");
    for(const [dir,name] of product.events) add("events",dir+" "+name,t("Event","رویداد"),name,dir);
    for(const [verb,path,description] of product.api) add("api",verb.toLowerCase()+" "+path,verb,path,description);
  }
  function linkTo(item,section,key) {
    const dest = new URL(section==="guide" ? item.id+"-"+lang+".html" : "static/reference/index.html",location.href);
    if (section!=="guide") {
      for(const [k,v] of Object.entries({product:item.id,lang,section,item:key}))dest.searchParams.set(k,v);
    }
    if (section==="guide"&&key) dest.hash=key;
    dest.searchParams.set("theme",root.dataset.theme);
    return dest;
  }
  function showResult(r) {
    const link=document.createElement("a");
    link.className="match";
    link.href=linkTo(r.product,r.section,r.key);
    const label = text("span", r.badge);
    label.dir="auto";
    const title=text(["events","tools","api"].includes(r.section)?"code":"strong",r.title);
    title.dir="auto";
    const name=text("small",r.product.name[lang]);
    const group=document.createElement("div");
    group.append(name,title);
    const arrow=text("span",fa?"←":"→");
    arrow.ariaHidden="true";
    link.append(logo(r.product),group,label,arrow);
    return link;
  }
  function productRow(product) {
    const article=document.createElement("article");
    const link=document.createElement("a");
    link.href=linkTo(product,"guide","");
    link.className="walk";
    const frame=document.createElement("div");
    const picture=new Image(1440,1000);
    picture.alt="";
    picture.loading="lazy";
    picture.src="static/previews/"+product.id+".png";
    frame.append(picture);
    const head=document.createElement("div");
    head.append(logo(product),text("h3",product.name[lang]),text("small",family.get(product.group)));
    const title=text("p",product.headline[Number(fa)]);
    link.append(frame,head,title);
    const refs=document.createElement("div");
    refs.className="refs";
    for (const [part,rows,label] of [
        ["handbook",product.guides,t("Features","امکانات")],
        ["api",product.api,"API"],
        ["tools",product.tools,t("Tools","ابزارها")],
    ]) {
      if (!rows.length)continue;
      const a=document.createElement("a");
      a.href=linkTo(product,part,"");
      a.append(text("bdi",label)," ",text("bdi",count(rows.length)));
      a.ariaLabel=product.name[lang]+" · "+a.textContent;
      refs.append(a);
    }
    article.append(link,refs);
    return article;
  }
  function draw() {
    const needle=fold(entry.value);
    const tokens=needle.split(/\s+/);
    const inGroup=item=>selected==="all"||item.group===selected;
    const slots=document.createDocumentFragment();
    let length=0;
    if (needle) {
      const rank=r=>r.label===needle?0:r.label.startsWith(needle)?1:r.label.includes(needle)?2:r.section==="guide"?3:4;
      const matches=records.filter(r=>inGroup(r.product)&&tokens.every(w=>r.searchable.includes(w)))
        .sort((a,b)=>rank(a)-rank(b));
      length=matches.length;
      for (const r of matches.slice(0,limit)) slots.append(showResult(r));
      if (!length) slots.append(text("p",t("No results. Try a shorter term or select All.",
        "نتیجه‌ای پیدا نشد. عبارت کوتاه‌تری بنویسید یا «همه» را انتخاب کنید.")));
    } else {
      const visible=guide.filter(inGroup);
      length=visible.length;
      for (const product of visible) slots.append(productRow(product));
    }
    $("subtitle").textContent=needle?t("Search results","نتایج جست‌وجو"):t("Product guides","راهنمای محصولات");
    $("total").textContent=count(length)+" "+(needle?t(length===1?"match":"matches","نتیجه"):t(length===1?"guide":"guides","راهنما"));
    $("more").hidden=!needle||limit>=length;
    $("reset").hidden=!needle&&selected==="all";
    results.className=needle?"matches":"shelf";
    results.replaceChildren(slots);
    for(const [i,[id]] of families.entries()) {
      pickers[i].setAttribute("aria-pressed",String(id===selected));
      if (i) parts[i-1].setAttribute("aria-pressed",String(id===selected));
    }
  }
  function choose(id,scroll) {
    selected=id;
    remember("group",id==="all"?"":id);
    limit=24;
    draw();
    if (scroll) {
      pickers[families.findIndex(([code])=>code===id)].focus({preventScroll:true});
      $("browse").scrollIntoView({block:"start"});
    }
  }
  for (const [i,[id,name]] of families.entries()) {
    const b=document.createElement("button");
    const number = guide.filter(p=>id==="all"||p.group===id).length;
    b.append(text("span",name),text("small",count(number)));
    b.onclick=()=>choose(id,false);
    $("groups").append(b);
    pickers.push(b);
    if (!i) continue;
    const pin=parts[i-1];
    pin.textContent=count(i);
    pin.ariaLabel=pin.title=count(i)+" · "+name;
    pin.onclick=()=>choose(id,true);
    const focus=on=>scene.dispatchEvent(new CustomEvent("iso-focus",{detail:on?pin.dataset.pin:null}));
    for (const event of ["focus","pointerenter"]) b.addEventListener(event,()=>focus(true));
    for (const event of ["blur","pointerleave"]) b.addEventListener(event,()=>focus(false));
  }
  scene.addEventListener("iso-press",e=>{
    const idx=parts.findIndex(p=>p.dataset.pin===e.detail);
    if(idx>=0) choose(families[idx+1][0],true);
  });
  function find() {
    limit=24;
    remember("q",entry.value);
    draw();
  }
  entry.oninput=find;
  $("searchbox").onsubmit=e=>{e.preventDefault();find();$("browse").scrollIntoView({block:"start"});results.querySelector("a")?.focus({preventScroll:true});};
  for(const b of document.querySelectorAll("[data-example]")){
    b.onclick=()=>{entry.value=b.innerText;choose("all",false);$("searchbox").requestSubmit();};
  }
  $("reset").onclick=()=>{entry.value="";remember("q","");choose("all",false);entry.focus();};
  $("more").onclick=()=>{const from=limit;limit+=24;draw();results.children[from]?.focus();};
  document.addEventListener("keydown",e=>{
    if (e.defaultPrevented||e.isComposing||e.key!=="/"||e.altKey||e.metaKey||e.ctrlKey||e.target===entry) return;
    e.preventDefault();entry.focus();
  });
  draw();
})();
