(() => {
  const messenger = document.querySelector(".provider-pick select");
  if (messenger) {
    const refreshMark = () => document.querySelectorAll("[data-messenger]").forEach(img => {
      img.hidden = img.dataset.messenger !== messenger.value;
    });
    messenger.addEventListener("change",refreshMark);
    window.addEventListener("pageshow",refreshMark);
    refreshMark();
  }
  const toAscii = (value) => value.replace(/[۰-۹]/g, (d) => String("۰۱۲۳۴۵۶۷۸۹".indexOf(d))).replace(/[٠-٩]/g, (d) => String("٠١٢٣٤٥٦٧٨٩".indexOf(d)));

  document.querySelectorAll("[data-reveal]").forEach((button) => {
    const input = document.getElementById(button.dataset.reveal);
    if (!input) return;
    button.addEventListener("click", () => {
      const shown = input.type === "text";
      input.type = shown ? "password" : "text";
      button.textContent = shown ? button.dataset.show : button.dataset.hide;
    });
  });

  document.querySelectorAll("[data-code]").forEach((group) => {
    const target = document.getElementById(group.dataset.code);
    const boxes = Array.from(group.querySelectorAll("input"));
    const sync = () => {
      target.value = boxes.map((b) => b.value).join("");
      if (target.value.length === boxes.length && group.dataset.autosubmit !== undefined) {
        target.form.requestSubmit();
      }
    };
    boxes.forEach((box, index) => {
      box.addEventListener("input", () => {
        box.value = toAscii(box.value).replace(/\D/g, "").slice(-1);
        if (box.value && boxes[index + 1]) boxes[index + 1].focus();
        sync();
      });
      box.addEventListener("keydown", (event) => {
        if (event.key === "Backspace" && !box.value && boxes[index - 1]) boxes[index - 1].focus();
      });
      box.addEventListener("paste", (event) => {
        const text = toAscii((event.clipboardData || window.clipboardData).getData("text")).replace(/\D/g, "");
        if (!text) return;
        event.preventDefault();
        boxes.forEach((b, i) => { b.value = text[i] || ""; });
        (boxes[Math.min(text.length, boxes.length) - 1] || box).focus();
        sync();
      });
    });
    group.hidden = false;
    target.type = "hidden";
    if (boxes[0]) boxes[0].focus();
  });

  document.querySelectorAll("[data-copy]").forEach((button) => {
    button.addEventListener("click", async () => {
      const source = document.getElementById(button.dataset.copy);
      if (!source) return;
      try {
        await navigator.clipboard.writeText(source.value || source.textContent || "");
        if (button.dataset.busy) return;
        const label = [...button.childNodes];
        button.dataset.busy = "1";
        button.replaceChildren(button.dataset.done || "✓");
        setTimeout(() => { button.replaceChildren(...label); delete button.dataset.busy; }, 1600);
      } catch (error) {
        if (typeof source.select === "function") {
          source.focus();
          source.select();
        } else {
          const selection = window.getSelection();
          const range = document.createRange();
          range.selectNodeContents(source);
          selection?.removeAllRanges();
          selection?.addRange(range);
        }
        if (button.dataset.copyFallback) {
          const hint = document.getElementById(button.dataset.copyFallback);
          if (hint) hint.hidden = false;
        }
      }
    });
  });

  document.querySelectorAll("form[data-confirm]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (!window.confirm(form.dataset.confirm)) event.preventDefault();
    });
  });

  document.querySelectorAll("select[data-autosubmit]").forEach((select) => {
    select.addEventListener("change", () => select.form.requestSubmit());
  });

  document.querySelectorAll("input.input[type=file]").forEach((input) => {
    const fa = document.documentElement.lang === "fa";
    const shell = document.createElement("span"), button = document.createElement("span"), name = document.createElement("bdi"), size = document.createElement("span");
    shell.className = "input file-field"; button.className = "file-button"; name.className = "file-name"; size.className = "file-size";
    button.innerHTML = '<svg viewBox="0 0 24 24" class="ico" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="M12 16V4m-5 5 5-5 5 5M4 15v4q0 1 1 1h14q1 0 1-1v-4"/></svg>';
    button.append(fa ? "انتخاب فایل" : "Choose a file");
    const megabytes = (n) => `${(n / 1048576).toLocaleString(document.documentElement.lang, { maximumFractionDigits: n < 1048576 ? 2 : 1 })} ${fa ? "مگابایت" : "MB"}`;
    const most = Number(input.dataset.most || document.body.dataset.uploadMost);
    const show = () => { name.textContent = [...input.files].map((file) => file.name).join(fa ? "، " : ", ") || (fa ? "فایلی انتخاب نشده است" : "No file chosen"); const picked = [...input.files].reduce((sum, file) => sum + file.size, 0); size.textContent = picked ? megabytes(picked) : fa ? `تا ${megabytes(most)}` : `up to ${megabytes(most)}`; };
    input.replaceWith(shell);
    input.classList.remove("input");
    shell.append(button, name, size, input);
    input.addEventListener("change", show);
    show();
  });

  document.querySelectorAll("form").forEach((form) => {
    form.addEventListener("submit", event => {
      const button = form.querySelector("button[type=submit]:not([data-keep])");
      if (button) setTimeout(() => {
        if (!event.defaultPrevented) button.disabled = true;
      }, 0);
    });
  });
})();

(() => {
  const form = document.getElementById("vacancy");
  const draft = document.getElementById("draft");
  if (draft) draft.addEventListener("click", async () => {
    if (!form.elements.title.reportValidity()) return;
    const box = document.getElementById("proposal");
    const use = box.querySelector("button");
    const text = box.querySelector("blockquote");
    const note = box.querySelector("p");
    box.hidden = false;
    use.hidden = true;
    text.textContent = "";
    draft.disabled = true;
    note.textContent = draft.dataset.wait;
    try {
      const reply = await fetch(draft.dataset.path, {method:"POST",body:new FormData(form),headers:{Accept:"application/json"}});
      const value = await reply.json();
      if (!reply.ok || !value.draft) { note.textContent = value.error || draft.dataset.error; return; }
      note.textContent = value.model;
      text.textContent = value.draft;
      use.hidden = false;
      use.onclick = () => {
        form.elements.description.value = value.draft;
        form.elements.description.focus();
        box.hidden = true;
      };
    } catch { note.textContent = draft.dataset.error; }
    finally { draft.disabled = false; }
  });
  document.querySelector("#pick-job")?.addEventListener("change", e => location.search = "?job="+encodeURIComponent(e.target.value));
  const byId = id => document.getElementById(id);
  const filters = [...document.querySelectorAll("[data-filter]")];
  const search = byId("find");
  const review = byId("review");
  const sort = byId("sort-apps");
  const list = document.querySelector(".applicants");
  const rows = Array.from(list?.querySelectorAll(".candidate") || []);
  const tags = byId("active-criteria");
  const stack = byId("stack-stages");
  const criteria = [...document.querySelectorAll("[data-criterion]")];
  const stages = () => filters.filter(b => b.getAttribute("aria-pressed")==="true").map(b=>b.dataset.filter);
  const normalizeTerm = text => text.toLocaleLowerCase().replaceAll("ك","ک").replaceAll("ي","ی").replace(/[\s\u200c]+/g," ").trim();
  function tag(text,remove) {
    const button=document.createElement("button");
    button.type="button";
    button.textContent=text+" ×";
    button.onclick=()=>{ remove();update(); };
    tags.append(button);
  }
  function update() {
    const stage = stages();
    const q = normalizeTerm(search.value).split(" ");
    let seen = 0;
    const active = review.getAttribute("aria-pressed") === "true";
    const order = sort.value;
    const ranked = [...rows].sort((a,b) => {
      if (order === "name") return a.dataset.name.localeCompare(b.dataset.name,document.documentElement.lang);
      if (order === "waiting") return Number(b.dataset.age)-Number(a.dataset.age);
      return (Number(a.dataset.index)-Number(b.dataset.index))*(order==="oldest" ? -1 : 1);
    });
    const empty = byId("nothing");
    const picks=Object.fromEntries(criteria.map(c=>[c.dataset.criterion,c.value]));
    ranked.forEach(row => {
      list.insertBefore(row,empty);
      const d = row.dataset;
      const invites=d.links.trim().split(/\s+/).filter(Boolean).map(link=>link.split("/"));
      const matchesInvite = !picks.invitation && !picks.response || (picks.invitation==="none"
        ? !invites.length && !picks.response
        : invites.some(([src,state])=>(!picks.invitation || src===picks.invitation) && (!picks.response || state===picks.response)));
      row.hidden = Boolean(stage.length && !stage.includes(d.status)) ||
        (active && ["hired","rejected"].includes(d.status)) || !matchesInvite ||
        ["cv","letter","answers","pending"].some(f=>picks[f] && d[f]!==picks[f]) ||
        Number(d.age)<Number(picks.age) || !q.every(word=>normalizeTerm(d.name).includes(word));
      if (!row.hidden) seen++;
    });
    empty.hidden = seen > 0;
    byId("found").textContent = seen.toLocaleString(document.documentElement.lang);
    tags.replaceChildren();
    for(const c of criteria) if(c.value) tag(c.getAttribute("aria-label")+" · "+c.selectedOptions[0].textContent,()=>c.value="");
    for(const b of filters) if(stage.includes(b.dataset.filter)) tag(b.dataset.caption,()=>b.setAttribute("aria-pressed","false"));
    if(active)tag(review.textContent.trim(),()=>review.setAttribute("aria-pressed","false"));
    if(search.value)tag(search.value.slice(0,48),()=>search.value="");
    const n=tags.childElementCount;
    byId("active-filter-count").textContent=n ? n.toLocaleString(document.documentElement.lang) : "";
    if(n || order!=="newest")tag(tags.dataset.reset,()=>apply({}));
  }
  function apply(saved) {
    for(const b of filters)b.setAttribute("aria-pressed",String(saved.stages?.includes(b.dataset.filter) || false));
    review.setAttribute("aria-pressed",String(Boolean(saved.active)));
    stack.checked=Boolean(saved.stack);
    search.value="";
    for(const c of criteria)c.value=saved.picks?.[c.dataset.criterion] || "";
    sort.value=saved.order || "newest";
  }
  if(tags){
    const key="resana.filters."+tags.dataset.key;
    const saved=byId("view-status");
    const fa=document.documentElement.lang==="fa";
    function read(){
      try{return JSON.parse(sessionStorage.getItem(key));}catch{return null;}
    }
    function sync(){
      byId("restore-view").disabled=byId("forget-view").disabled=!read();
    }
    byId("keep-view").onclick=()=>{
      try {
        sessionStorage.setItem(key, JSON.stringify({picks:Object.fromEntries(criteria.map(c=>[c.dataset.criterion,c.value])),
          stack:stack.checked,stages:stages(),order:sort.value,active:review.getAttribute("aria-pressed")==="true"}));
        sync();
        saved.textContent=fa?"فیلتر ذخیره شد؛ متن جست‌وجو را نگه نمی‌داریم.":"Filter saved, without the search text.";
      }catch{saved.textContent=fa?"مرورگرتان اجازهٔ ذخیره نمی‌دهد.":"Your browser does not allow saving.";}
    };
    byId("restore-view").onclick=()=>{apply(read()||{});update();saved.textContent=fa?"فیلتر برگشت.":"Filter restored.";};
    byId("forget-view").onclick=()=>{sessionStorage.removeItem(key);sync();saved.textContent=fa?"فیلتر پاک شد.":"Filter cleared.";};
    sync();
    stack.onchange=()=>{
      if (!stack.checked && stages().length>1) {
        const first=stages()[0];
        for(const b of filters)b.setAttribute("aria-pressed",String(b.dataset.filter===first));
      }
      update();
    };
    for(const c of criteria)c.addEventListener("change",update);
    sort.addEventListener("change",update);
    review.addEventListener("click", () => {
      review.setAttribute("aria-pressed",String(review.getAttribute("aria-pressed") !== "true"));
      update();
    });
    search.addEventListener("input", update);
    filters.forEach(b => b.addEventListener("click", () => {
      const enable = b.getAttribute("aria-pressed") !== "true";
      if(!stack.checked)filters.forEach(f=>f.setAttribute("aria-pressed","false"));
      b.setAttribute("aria-pressed",String(enable));
      update();
    }));
    const stage = new URLSearchParams(location.search).get("stage");
    if (stage) filters.find(b=>b.dataset.filter===stage)?.click();
  }
  document.querySelectorAll("[data-final]").forEach(f => f.addEventListener("submit", e => {
    if (["hired","rejected"].includes(f.elements.stage.value) && !confirm(f.dataset.final)) {
      e.preventDefault();

    }
  }));
})();

// The illustration, keyboard controls and detail caption share one selection.
(() => {
 const scene = document.querySelector(".studio");
 const steps = [...document.querySelectorAll("[data-stage]")];
 if (!scene || !steps.length) return;
 const items = steps;
 const markers = [...scene.parentElement.querySelectorAll("[data-marker]")];
 const order = steps.map(node => node.dataset.stage);
 const note = document.querySelector(".scene-note");
 const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
 const frame=scene.closest("figure");
 const expand=frame.querySelector(".scene-expand");
 let pin, focus, hover, timer, tick=0, visible=true;
 const silenced=new Set();
 function fullscreen(open){
   frame.classList.toggle("expanded",open);
   expand.setAttribute("aria-expanded",String(open));
   expand.setAttribute("aria-label",open?expand.dataset.close:expand.dataset.expand);
   if(open){
     for(let node=frame;node && node!==document.body;node=node.parentElement){
       for(const sibling of node.parentElement.children){
         if(sibling!==node && !sibling.inert){silenced.add(sibling);sibling.inert=true}
       }
     }
   }else{
     for(const sibling of silenced) sibling.inert=false;
     silenced.clear();
   }
   expand.focus({preventScroll:true});
 }
 expand.addEventListener("click",()=>fullscreen(!frame.classList.contains("expanded")));
 frame.dataset.zoomReady = "";
 document.addEventListener("keydown",e=>{
   if(e.key==="Escape" && frame.classList.contains("expanded")) fullscreen(false);
 });

 const id = node => node.dataset.stage;
 function draw(){
   clearTimeout(timer);
   const current = hover || focus || pin || order[tick];
   const chosen = steps[order.indexOf(current)];
   for(const node of items){
     node.classList.toggle("lit", id(node)===current);
     node.setAttribute("aria-pressed", String(id(node)===pin));
   }
   for(const marker of markers) marker.classList.toggle("active",marker.dataset.marker===current);
   if(scene.dataset.shown!==current){scene.dataset.shown=current;scene.dispatchEvent(new CustomEvent("iso-focus",{detail:current}))}
   note.querySelector("span").textContent=chosen.dataset.info;
   note.querySelector("a").href=chosen.dataset.destination||"#"+current;
   scene.classList.toggle("sleep",reduced.matches || document.hidden || !visible);
   if(!pin && !hover && !focus && !reduced.matches && visible && !document.hidden){
     timer=setTimeout(()=>{tick=(tick+1)%steps.length;draw()},4200);
   }
 }
 scene.addEventListener("iso-hover",e=>{hover=e.detail;draw()});
 scene.addEventListener("iso-press",e=>{pin=pin===e.detail?null:e.detail;draw()});
 for(const marker of markers){
   const show=()=>{hover=marker.dataset.marker;draw()};
   const reset=()=>{hover=null;draw()};
   marker.addEventListener("pointerenter",show);
   marker.addEventListener("focus",show);
   marker.addEventListener("pointerleave",reset);
   marker.addEventListener("blur",reset);
 }
 for (const node of items){
   const name = id(node);
   node.setAttribute("role","button");
   node.setAttribute("tabindex","0");
   node.addEventListener("pointerenter",e=>{if(e.pointerType!=="touch"){hover=name;draw()}});
   node.addEventListener("pointerleave",()=>{hover=null;draw()});
   node.addEventListener("focus",()=>{if(node.matches(":focus-visible")) focus=name;draw()});
   node.addEventListener("blur",()=>{focus=null;draw()});
   node.addEventListener("click",e=>{
     e.preventDefault();
     pin = pin===name ? null : name;
     focus=null;
     draw();
   });
   node.addEventListener("keydown",e=>{
     if(e.key==="Escape"){pin=focus=hover=null;draw();return}
     if(e.key===" " || e.key==="Enter"){
       e.preventDefault();
       node.dispatchEvent(new MouseEvent("click",{bubbles:true,cancelable:true}));
       return;
     }
     const start = order.indexOf(name);
     const direction = document.dir==="rtl" ? -1:1;
     const next={ArrowLeft:start-direction,ArrowRight:start+direction,Home:0,End:order.length-1}[e.key];
     if(next!==undefined){e.preventDefault();hover=null;steps[(next+steps.length)%steps.length].focus()}
   });
 }
 function locate(){
   const panel = document.getElementById(location.hash.slice(1));
   if (panel?.classList.contains("product")) {
     panel.open=true;
     panel.querySelector("summary").focus({preventScroll:true});
     panel.scrollIntoView({block:"center"});
   }
 }
 note.querySelector("a").addEventListener("click",()=>requestAnimationFrame(locate));
 window.addEventListener("hashchange",locate);
 reduced.addEventListener("change",draw);
 document.addEventListener("visibilitychange",draw);
 new IntersectionObserver(([entry])=>{visible=entry.isIntersecting;draw()}).observe(scene);
 draw(); locate();
})();

(() => {
  const theme=document.querySelector(".theme-switch");
  const html=document.documentElement;
  if(theme){
    function label(){
      const text=html.dataset.theme==="light"?theme.dataset.dark:theme.dataset.light;
      theme.setAttribute("aria-label",text);
      theme.title=text;
    }
    label();
    theme.addEventListener("click",()=>{
      html.dataset.theme=html.dataset.theme==="light"?"dark":"light";
      label();
      try{localStorage.setItem("resana.theme",html.dataset.theme)}catch{}
    });
  }
  const menu=document.querySelector(".nav-toggle");
  if(menu){
    const close=()=>menu.setAttribute("aria-expanded","false");
    menu.addEventListener("click",()=>menu.setAttribute("aria-expanded",String(menu.getAttribute("aria-expanded")==="false")));
    document.addEventListener("keydown",event=>{
      if(event.key==="Escape" && !document.querySelector(".features[open]") && menu.getAttribute("aria-expanded")==="true"){close();menu.focus()}
    });
    document.addEventListener("click",event=>{if(!menu.contains(event.target) && !event.target.closest(".features summary"))close()});
    document.addEventListener("focusin",event=>{if(!menu.contains(event.target)&&!event.target.closest("#topnav"))close()});
  }
})();

for(const atlas of document.querySelectorAll(".atlas")){
  const tiles=[...atlas.querySelectorAll("[data-hint]")];
  const hint=atlas.querySelector(".atlas-hint");
  const present=tile=>{
    if(!tile)return;
    hint.textContent=tile.dataset.hint;
    for (const other of tiles) other.classList.toggle("active",other===tile);
  };
  present(tiles[0]);
  for(const tile of tiles){
    tile.addEventListener("pointerenter",()=>present(tile));
    tile.addEventListener("focus",()=>present(tile));
  }
  const toggle=atlas.querySelector(".atlas-toggle");
  toggle.addEventListener("click",()=>toggle.setAttribute("aria-pressed",String(atlas.classList.toggle("compact"))));
}
(() => {
  const field = document.querySelector("#guide-filter");
  if (!field) return;
  const menu = field.closest(".manual-menu");
  const folders = [...menu.querySelectorAll(".guide-folders details")];
  const items = [...menu.querySelectorAll("[data-guide]")];
  const counter = menu.querySelector("#guide-count");
  const lang = document.documentElement.lang.startsWith("fa") ? "fa" : "en";
  let saved = null;
  let opener = null;
  const normalize = text => text.normalize("NFKC").toLowerCase()
    .replace(/[يى]/g, "ی").replace(/ك/g, "ک")
    .replace(/[\s\u0640\u064b-\u065f\u200c-\u200f]/gu, "");
  const entries = items.map(link => [link, normalize(link.textContent + link.dataset.guide)]);
  function filter() {
    const query = normalize(field.value);
    if (query && !saved) saved = folders.map(folder => folder.open);
    let count = 0;
    for (const [item, text] of entries) {
      item.hidden = !text.includes(query);
      if (!item.hidden) count++;
    }
    folders.forEach((folder, i) => {
      folder.hidden = !folder.querySelector("a:not([hidden])");
      if (query) folder.open = !folder.hidden;
      else if (saved) folder.open = saved[i];
    });
    if (!query) saved = null;
    menu.classList.toggle("filtered", Boolean(query));
    menu.querySelector("#guide-missing").hidden = count > 0 || !query;
    counter.textContent = query && count
      ? lang === "fa" ? count.toLocaleString("fa") + " راهنما" : count + (count === 1 ? " guide" : " guides")
      : "";
  }
  field.addEventListener("input", filter);
  document.addEventListener("keydown", event => {
    if (event.defaultPrevented || event.isComposing || event.keyCode === 229 ||
        event.altKey || event.metaKey || event.ctrlKey) return;
    const focus = document.activeElement;
    if (event.key === "/" && !event.repeat && !focus?.isContentEditable &&
        !focus?.closest("input,textarea,select,[role=textbox],dialog[open],[role=dialog],[role=alertdialog]")) {
      event.preventDefault();
      opener = focus;
      field.focus();
      return;
    }
    const link = focus?.closest(".guide-folders [data-guide]");
    if (focus !== field && !link) return;
    if (event.key === "Escape") {
      event.preventDefault();
      if (link) { field.focus(); return; }
      field.value = "";
      filter();
      if (opener?.isConnected && opener.getClientRects().length && opener !== document.body) opener.focus();
      else field.blur();
      opener = null;
      return;
    }
    const links = items.filter(item => !item.hidden && item.getClientRects().length);
    if (event.key === "Enter" && focus === field && !event.shiftKey &&
        normalize(field.value) && links.length === 1) {
      event.preventDefault();
      links[0].click();
    }
    if (!links.length || !["ArrowDown", "ArrowUp"].includes(event.key)) return;
    event.preventDefault();
    const index = links.indexOf(link);
    const next = event.key === "ArrowDown" ? index + 1 : index < 0 ? links.length - 1 : index - 1;
    (links[next] || field).focus();
  });
  filter();
})();
for (const trigger of document.querySelectorAll(".panel-menu[aria-controls]")) {
  const panel = document.getElementById(trigger.getAttribute("aria-controls"));
  if (!panel) continue;
  const inside = target => trigger.contains(target) || panel.contains(target);
  const shown = () => trigger.getAttribute("aria-expanded") === "true";
  const show = open => trigger.setAttribute("aria-expanded", String(open));
  trigger.addEventListener("click", () => show(!shown()));

  function navigate(event) {
    if (event.defaultPrevented || event.isComposing || event.altKey || event.ctrlKey ||
        event.metaKey || !trigger.getClientRects().length) return;
    if (event.key === "Escape" && shown()) {
      event.preventDefault();
      event.stopPropagation();
      show(false);
      trigger.focus();
      return;
    }
    const {key, target} = event;
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(key)) return;
    if (target === trigger) {
      if (key === "Home" || key === "End") return;
      show(true);
    } else if (!shown() || !target.closest("a[href]")) return;
    const links = [...panel.querySelectorAll("a[href]")].filter(link => link.getClientRects().length);
    if (!links.length) return;
    event.preventDefault();
    const current = links.indexOf(document.activeElement);
    const end = links.length - 1;
    const index = key === "Home" ? 0 : key === "End" ? end :
      key === "ArrowDown" ? (current + 1) % links.length : current <= 0 ? end : current - 1;
    links[index].focus();
  }
  trigger.addEventListener("keydown", navigate);
  panel.addEventListener("keydown", navigate);
  function dismiss(event) {
    if (shown() && !inside(event.target)) show(false);
  }
  document.addEventListener("focusin", dismiss);
  document.addEventListener("click", dismiss);
}
for(const menu of document.querySelectorAll(".features, .menu")){
  const trigger = menu.querySelector("summary");
  const options = () => [...menu.querySelectorAll("a[href],button:not(:disabled)")]
    .filter(item => item.getClientRects().length);
  menu.addEventListener("keydown", event => {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const key = event.key;
    if (key === "Escape" && menu.open) {
      event.preventDefault();
      event.stopPropagation();
      menu.open = false;
      trigger?.focus();
      return;
    }
    if (!["ArrowDown","ArrowUp","Home","End"].includes(key)) return;
    if (event.target === trigger) {
      if (key === "Home" || key === "End") return;
      menu.open = true;
    } else if (!menu.open || !event.target.closest("a[href], button")) return;
    const links = options();
    if (!links.length) return;
    event.preventDefault();
    const index = links.indexOf(document.activeElement);
    const end = links.length - 1;
    const next = key === "Home" ? 0 : key === "End" ? end :
      key === "ArrowDown" ? (index + 1) % links.length : index <= 0 ? end : index - 1;
    links[next].focus();
  });
  menu.addEventListener("focusout",event=>{
    if(event.relatedTarget&&!menu.contains(event.relatedTarget))menu.open=false;
  });
  document.addEventListener("click",e=>{if(!menu.contains(e.target)||e.target.closest("a")) menu.open=false});
  document.addEventListener("keydown",event=>{
    if (menu.open && event.key === "Escape") {
      menu.open = false;
      trigger?.focus();
    }
  });
}
for(const section of document.querySelectorAll(".workflow")){
  const tabs=[...section.querySelectorAll("[data-track]")];
  const maps=[...section.querySelectorAll("[data-track-body]")];
  function show(tab){
    for (const other of tabs) other.setAttribute("aria-pressed",String(other===tab));
    for (const map of maps) map.hidden=map.dataset.trackBody!==tab.dataset.track;
  }
  for(const tab of tabs){
    tab.addEventListener("click",()=>show(tab));
    tab.addEventListener("keydown",e=>{
      if(!["ArrowLeft","ArrowRight"].includes(e.key))return;
      e.preventDefault();
      const delta=(e.key==="ArrowRight"?1:-1)*(document.dir==="rtl"?-1:1);
      const next=tabs[(tabs.indexOf(tab)+tabs.length+delta)%tabs.length];
      next.focus();
      show(next);
    });
  }
}

// One set of stage names drives the chart, role filters and aggregate download.
(() => {
 const chart = document.querySelector(".breakdown");
 if (!chart) return;
 const keys = Array.from(chart.querySelectorAll("[data-index-stage]"));
 const arcs = Array.from(chart.querySelectorAll("[data-arc]"));
 const roles = Array.from(document.querySelectorAll(".role-line"));
 const total = chart.querySelector(".dial b");
 const caption = chart.querySelector(".dial span");
 const defaults = [total.textContent, caption.textContent];
 const clear = document.querySelector(".clear-stage");
 let selected = null;
 function highlight(stage) {
   const key = keys.find(b => b.dataset.indexStage === stage);
   total.textContent = key ? key.dataset.count : defaults[0];
   caption.textContent = key ? key.querySelector("span").textContent : defaults[1];
   for(const arc of arcs) arc.classList.toggle("dim",!!stage && arc.dataset.arc !== stage);
   for(const btn of keys) btn.classList.toggle("lit",btn === key);
 }
 function filter(stage) {
   selected = selected === stage ? null : stage;
   keys.forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.indexStage===selected)));
   clear.hidden=!selected;
   roles.forEach(r=>{
     const cells = Array.from(r.querySelectorAll("[data-cell]"));
     const match = cells.find(c=>c.dataset.cell===selected);
     r.hidden = !!selected && !Number(match?.querySelector("meter").value);
     cells.forEach(cell=>cell.classList.toggle("dim",!!selected && cell!==match));
     if (r.dataset.source==="core") {
       const link = r.querySelector("a"), url = new URL(link.href);
       if(selected) url.searchParams.set("stage",selected);
       else url.searchParams.delete("stage");
       link.href = url.toString();
     }
   });
   highlight(selected);
 }
 for (const node of [...keys,...arcs]) {
    const stage=node.dataset.indexStage||node.dataset.arc;
    node.addEventListener("click",()=>filter(stage));
    node.addEventListener("pointerenter",()=>highlight(stage));
    node.addEventListener("focus",()=>highlight(stage));
    node.addEventListener("pointerleave",()=>highlight(selected));
    node.addEventListener("blur",()=>highlight(selected));
 }
 document.querySelectorAll("[data-reset]").forEach(b=>b.addEventListener("click",()=>filter(null)));
 chart.addEventListener("keydown",e=>{if(e.key==="Escape")filter(null)});
 chart.querySelector(".export").addEventListener("click",()=>{
    const data=[["Position","Source","Days",...keys.map(k=>k.dataset.indexStage)]];
    for(const role of roles) {
      if(role.hidden)continue;
      data.push([role.querySelector("strong").textContent,role.dataset.source,chart.dataset.days,
        ...Array.from(role.querySelectorAll("meter"),m=>String(m.value))]);
    }
    // The vacancy title is supplied by the employer. Keep it text in spreadsheet apps.
    const cell = s => '"' + (/^[\s\u0000-\u001f]*[=+@-]/u.test(s) ? "'" : "") + s.replaceAll('"','""') + '"';
    const csv=data.map(row=>row.map(cell).join(",")).join("\r\n");
    const url=URL.createObjectURL(new Blob(["\ufeff",csv],{type:"text/csv;charset=utf-8"}));
    const a=document.createElement("a");
    a.href=url;
    a.download="resana-"+chart.dataset.days+"d.csv";
    a.click();
    setTimeout(()=>URL.revokeObjectURL(url),5000);
 });
})();

for(const audio of document.querySelectorAll(".job-audio audio")){
  const error=audio.parentElement.querySelector("[role=status]");
  audio.addEventListener("error",()=>{ error.hidden=false; });
  audio.addEventListener("playing",()=>{ error.hidden=true; });
}
// Only rendered plans are searched. Keep operator queries and partially edited fields local.
for (const filter of document.querySelectorAll("[data-plan-filter]")) {
  const list = [...document.querySelectorAll("form[data-product].edit-price")];
  const select = filter.querySelector("[data-plan-product]");
  const term = filter.querySelector("input[type=search]");
  const digits = new Intl.NumberFormat(document.documentElement.lang || "en");
  const normalize = value => value.normalize("NFKC").toLowerCase().replace(/ي/g, "ی")
    .replace(/ك/g, "ک").replace(/[\s_\-\u200c]+/g, " ").trim();
  const entries = list.map(el => ({
    el, search: normalize([el.dataset.product, el.dataset.names,
      ...[...el.querySelectorAll("label")].map(label => label.textContent),
      ...[...el.querySelectorAll("input[name^=limit_]")].map(field => field.name)
    ].join(" "))
  }));
  function showPlans() {
    const query = normalize(term.value);
    const match = query && list.find(el => normalize(el.id.slice(5)) === query);
    const tokens = query.split(" ");
    let count = 0;
    for (const {el, search} of entries) {
      el.hidden = (select.value && el.dataset.product !== select.value) ||
        (match ? el !== match : !tokens.every(word => search.includes(word)));
      if (!el.hidden) count++;
    }
    filter.querySelector("[data-plan-count]").textContent = digits.format(count);
    document.querySelector("[data-plan-empty]").hidden = count !== 0;
  }
  filter.addEventListener("input", showPlans);
  filter.addEventListener("change", showPlans);
  filter.addEventListener("submit", event => event.preventDefault());
  filter.addEventListener("reset", () => queueMicrotask(() => {
    showPlans();
    term.focus();
  }));
  filter.hidden = false;
  showPlans();
}

for(const form of document.querySelectorAll("[data-checkout]")){
  const seats=form.elements.namedItem("seats");
  const total=form.querySelector("[data-seat-total]");
  const updateTotal=()=>{
    if(!total || !seats) return;
    total.textContent="";
    if(!seats.validity.valid || !seats.value) return;
    const unit=form.elements.period.selectedOptions[0].dataset.irr;
    const amount=BigInt(unit)*BigInt(seats.valueAsNumber);
    const format=new Intl.NumberFormat(document.documentElement.lang||"en");
    total.textContent=total.dataset.label+" · "+format.format(amount)+" "+total.dataset.currency;
  };
  if(seats){
    form.addEventListener("input",updateTotal);
    form.addEventListener("change",updateTotal);
    updateTotal();
  }
  form.addEventListener("submit",event=>{
    updateTotal();
    const price=form.elements.period.selectedOptions[0]?.textContent;
    const product=form.closest(".plan").querySelector("h3").textContent;
    const review=[product,seats ? seats.value+" × "+price : price,total?.textContent,form.dataset.checkout];
    if(!window.confirm(review.filter(Boolean).join("\n"))) event.preventDefault();
  });
}

// Only a recruiter can transfer a question to the application form.
(() => {
  const form=document.getElementById("vacancy");
  if (!form) return;
  const byId=id=>document.getElementById(id);
  const launch=byId("prepare-kit"),draft=byId("draft"),status=byId("kit-status");
  const results=byId("kit-results"),list=byId("kit-list"),questions=byId("screening");
  const lines=()=>questions.value.split(/\r?\n/).map(v=>v.trim()).filter(Boolean);
  function refresh(){
    for(const item of list.children){
      const label=item.querySelector("strong").textContent;
      item.querySelector("button").disabled=lines().includes(label)||lines().length>=5;
    }
  }
  questions.addEventListener("input",refresh);
  launch.addEventListener("click",async()=>{
    if(!form.elements.title.reportValidity()) return;
    const data=new FormData(form);
    data.set("task","interview_kit");
    launch.disabled=true;
    results.hidden=true;
    status.textContent=draft.dataset.wait;
    try {
      const response=await fetch(draft.dataset.path,{method:"POST",body:data,headers:{Accept:"application/json"}});
      const value=await response.json();
      if(!response.ok || !value.kit){ status.textContent=value.error||draft.dataset.error;return; }
      const kit=value.kit;
      const summary=[data.get("title"),kit.review];
      list.replaceChildren();
      for(const [i,q] of kit.questions.entries()){
        const item=byId("kit-entry").content.firstElementChild.cloneNode(true);
        const label=q.question.replace(/\s+/g," ").trim();
        item.querySelector("strong").textContent=label;
        const ds=item.querySelectorAll("dd"),terms=item.querySelectorAll("dt");
        ds[0].textContent=q.follow_up;
        ds[1].textContent=q.evidence;
        summary.push([(i+1)+". "+label,terms[0].textContent+" — "+q.follow_up,terms[1].textContent+" — "+q.evidence].join("\n"));
        item.querySelector("button").addEventListener("click",()=>{
          if(lines().length>=5 || lines().includes(label))return;
          questions.value=[...lines(),label].join("\n");
          refresh();
        });
        list.append(item);
      }
      refresh();
      byId("kit-review").textContent=kit.review;
      byId("kit-download").onclick=()=>{
        const a=document.createElement("a");
        a.download="interview-guide.txt";
        a.href=URL.createObjectURL(new Blob(["\ufeff",summary.join("\n\n")],{type:"text/plain;charset=utf-8"}));
        a.click();
        setTimeout(()=>URL.revokeObjectURL(a.href),1500);
      };
      status.textContent=value.model;
      results.hidden=false;
    }catch{status.textContent=draft.dataset.error}
    finally{launch.disabled=false}
  });
})();

(() => {
  const query=document.getElementById("workflow-query");
  if(!query)return;
  const nav=[...document.querySelectorAll(".plan-index [data-type]")];
  const cards=[...document.querySelectorAll("[data-plan]")];
  let type="all";
  const ready=document.getElementById("workflow-ready"), product=document.getElementById("workflow-product");
  ready.onchange=product.onchange=applyFilter;
  document.getElementById("workflow-reset").onclick=()=>{type="all";query.value=product.value=ready.value="";applyFilter();};
  function applyFilter(){
    const needle=query.value.trim().toLowerCase();
    for(const btn of nav)btn.setAttribute("aria-pressed",String(type===btn.dataset.type));
    for(const card of cards){
      card.hidden=Boolean(ready.value && ready.value!==card.dataset.availability) ||
        Boolean(product.value && !card.dataset.products.split(" ").includes(product.value)) || (type!=="all"&&type!==card.dataset.kind)||!(card.dataset.plan+" "+card.textContent).toLowerCase().includes(needle);
    }
    document.getElementById("no-workflows").hidden=cards.some(c=>!c.hidden);
    document.getElementById("workflow-count").textContent=cards.filter(c=>!c.hidden).length.toLocaleString(document.documentElement.lang)+" / "+cards.length.toLocaleString(document.documentElement.lang);
  }
  applyFilter();
  query.addEventListener("input",applyFilter);
  for(const btn of nav)btn.addEventListener("click",()=>{type=btn.dataset.type;applyFilter()});
})();
document.getElementById("reload-delivery")?.addEventListener("click",event=>{
  event.preventDefault();
  location.reload();
});

/* Mutations always recheck membership on the server. Discard an old tab as soon
   as the server reports a change of account, role or organization access. */
(() => {
  const page = document.body.dataset;
  if (!page.workspaceAccess) return;
  let pending = false;
  const check = async () => {
    if (pending || document.hidden) return;
    pending = true;
    try {
      const result = await fetch(page.workspaceAccess, {
        method: "HEAD",
        credentials: "same-origin",
        mode: "same-origin",
        cache: "no-store",
        redirect: "error",
        headers: { "X-Page-User": page.pageUser, "X-Page-Role": page.pageRole },
        signal: AbortSignal.timeout(6000),
      });
      if (![401, 403, 404].includes(result.status)) return;
      const home = document.createElement("a");
      home.href = "/home";
      home.textContent = page.returnTitle;
      document.title = home.textContent;
      document.body.replaceChildren(home);
      location.replace("/workspace/access-changed?lang=" + document.documentElement.lang);
    } catch {
      // Offline and transient service errors are not evidence of a revoked role.
    } finally {
      pending = false;
    }
  };
  window.addEventListener("focus", check);
  document.addEventListener("visibilitychange", check);
  window.addEventListener("pageshow", event => { if (event.persisted) check(); });
  window.setInterval(check, 45000);
})();

(() => {
  const form = document.querySelector("#cover-options form");
  if (!form) return;
  const choices = Array.from(form.querySelectorAll('input[name="selection"]'));
  const substitute = form.elements.namedItem("substitute");
  const alternatives = Array.from(substitute.options).filter(option => option.value);
  const submit = form.querySelector("button[type=submit]");
  const count = form.querySelector("#cover-count");
  const numerals = new Intl.NumberFormat(document.documentElement.lang);
  const update = () => {
    const selected = choices.filter(option => option.checked);
    const owners = new Set(selected.map(option => option.dataset.owner));
    for (const option of alternatives) option.disabled = owners.has(option.value);
    if (owners.has(substitute.value)) substitute.value = "";
    count.value = numerals.format(selected.length);
    form.querySelector("[data-count-label]").hidden = false;
    form.querySelector("[data-no-substitute]").hidden = alternatives.some(option => !option.disabled);
    submit.disabled = !selected.length || !substitute.value;
  };
  form.addEventListener("change", update);
  window.addEventListener("pageshow", update);
  update();
})();
