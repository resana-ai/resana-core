(() => {
  const editor=document.getElementById("plan-editor");
  if (!editor) return;
  const form=document.getElementById("plan-form");
  const save=document.getElementById("plan-publish");
  const starter=document.getElementById("plan-starter");
  const status=document.getElementById("plan-status");
  const tools=new Map([...editor.querySelectorAll("[data-add]")].map(b=>[b.dataset.add,b]));
  const lanes=new Map([...form.querySelectorAll("[data-lane]")].map(s=>[s.dataset.lane,s.querySelector(".lane-list")]));
  const byId=id=>document.getElementById(id);
  const fa=document.documentElement.lang.startsWith("fa");
  const number=n=>n.toLocaleString(fa?"fa":"en");
  const jumps=[...document.querySelectorAll("[data-plan-jump]")];
  const past=[],future=[];
  let batching=true, current;
  function snapshot(){
    return [...form.querySelectorAll(".step-edit")].map(row=>Object.fromEntries(
      ["phase","product","rule","title"].map(name=>[name,row.querySelector("[name="+name+"]").value])
    ));
  }
  function update(){
    if(batching)return;
    const values=snapshot();
    const next=JSON.stringify(values);
    if(save){
      if(current!==undefined&&current!==next){
        past.push(current);
        if(past.length>40)past.shift();
        future.length=0;
      }
      current=next;
      byId("plan-undo").disabled=!past.length;
      byId("plan-redo").disabled=!future.length;
      byId("plan-export").disabled=!values.length||values.some(v=>!v.title.trim()||tools.get(v.product).disabled);
    }
    for(const jump of jumps){
      const rows=values.filter(v=>v.phase===jump.dataset.planJump);
      const required=number(rows.filter(v=>v.rule==="required").length);
      const total=number(rows.length);
      jump.querySelector("small").textContent=fa?required+" از "+total+" اجباری":required+" of "+total+" required";
    }
    const count=form.querySelectorAll(".step-edit").length;
    document.getElementById("plan-count").textContent=count.toLocaleString(document.documentElement.lang);
    if(save) save.disabled=!count||!!form.querySelector("[data-offline]");
    if(starter) starter.hidden=count>0;
    status.textContent=count>=24 ? editor.dataset.limit : "";
    for(const row of form.querySelectorAll(".step-edit")){
      row.querySelector('[data-move="up"]').disabled=!save||!row.previousElementSibling;
      row.querySelector('[data-move="down"]').disabled=!save||!row.nextElementSibling;
    }
  }
  function add(key,existing){
    const source=tools.get(key);
    if(!source||form.querySelectorAll(".step-edit").length>=24)return;
    const row=document.getElementById("step-editor").content.firstElementChild.cloneNode(true);
    const phase=row.querySelector("[name=phase]");
    const title=row.querySelector("[name=title]");
    const evidence=row.querySelector(".plan-evidence");
    if(source.dataset.available==="1")evidence.href=source.dataset.play;
    else evidence.remove();
    title.onchange=update;
    row.querySelector("[name=rule]").onchange=update;
    row.querySelector("img").src=source.querySelector("img").src;
    row.querySelector("strong").textContent=source.querySelector("small").textContent;
    row.querySelector("[name=product]").value=key;
    title.value=existing?.title??source.dataset.label;
    phase.value=existing?.phase||source.dataset.phase;
    if(key==="pazira")for(const o of phase.options)o.disabled=o.value!=="hired";
    row.querySelector("[name=rule]").value=existing?.rule||"required";
    if(!save)row.querySelectorAll("button,select,input").forEach(el=>el.disabled=true);
    if(save&&source.disabled)row.dataset.offline="true";
    function place(){
      lanes.get(phase.value).append(row);
      update();
    }
    phase.onchange=()=>{place();phase.focus()};
    row.querySelectorAll("[data-move]").forEach(b=>{
      b.onclick=()=>{
        if(b.dataset.move==="remove"){row.remove();source.focus()}
        else if(b.dataset.move==="up")row.previousElementSibling.before(row);
        else row.nextElementSibling.after(row);
        update();
        if(row.isConnected)title.focus();
      };
    });
    place();
    if(!existing&&save)title.focus();
  }
  tools.forEach((b,key)=>{if(!save)b.disabled=true;b.onclick=()=>add(key)});
  if(save&&starter)starter.onclick=()=>{
    batching=true;
    for(const key of ["core","vaght","tavan","sohbat","tik","shafaf","kadr","pazira"]){
      if(!tools.get(key).disabled)add(key);
    }
    batching=false;
    update();
    form.querySelector("[name=title]")?.focus();
  };
  form.addEventListener("submit",e=>{
    if((form.elements.version.value!=="0"||e.submitter?.value==="clear")&&!confirm(editor.dataset.confirm))e.preventDefault();
  });
  for(const jump of jumps)jump.onclick=()=>{
    jumps.forEach(b=>b.removeAttribute("aria-current"));
    jump.setAttribute("aria-current","step");
    const heading=lanes.get(jump.dataset.planJump).parentElement.querySelector("h3");
    heading.focus({preventScroll:true});
    heading.scrollIntoView({block:"start"});
  };
  const search=byId("plan-filter"), available=byId("plan-available");
  function filter(){
    let count=0;
    const needle=search.value.toLowerCase().trim();
    for(const [key,button] of tools){
      button.hidden=(available.checked&&button.dataset.available!=="1")||
        !(key+" "+button.textContent).toLowerCase().includes(needle);
      if(!button.hidden) count++;
    }
    byId("plan-found").textContent=number(count)+(fa?" ابزار":" tools");
  }
  search.oninput=available.onchange=filter;
  filter();
  function replace(steps){
    batching=true;
    lanes.forEach(list=>list.replaceChildren());
    for(const item of steps)add(item.product,item);
    batching=false;
    update();
  }
  replace(JSON.parse(editor.dataset.initial));
  if(!save)return;
  const feedback=byId("plan-feedback");
  const preview=byId("plan-suggestion");
  const goal=byId("plan-goal");
  function restore(source,target){
    if(!source.length)return;
    target.push(current);
    current=source.pop();
    replace(JSON.parse(current));
    feedback.textContent="";
  }
  byId("plan-undo").onclick=()=>restore(past,future);
  byId("plan-redo").onclick=()=>restore(future,past);
  byId("plan-export").onclick=()=>{
    const file=new Blob([JSON.stringify({version:1,steps:snapshot()},null,2)],{type:"application/json"});
    const link=document.createElement("a");
    link.download="resana-pipeline.json";
    link.href=URL.createObjectURL(file);
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),30000);
  };
  function validate(steps){
    if(!Array.isArray(steps)||steps.length<1||steps.length>24)throw new Error();
    return steps.map(({product,phase,rule,title})=>{
      if(!tools.has(product)||tools.get(product).disabled||!lanes.has(phase)||
        (product==="pazira"&&phase!=="hired")||!["required","optional"].includes(rule)||
        typeof title!=="string"||!title.trim()||title.length>100||/[\r\n]/.test(title))throw new Error();
      return {product,phase,rule,title:title.trim()};
    });
  }
  function offer(steps,source,reason){
    const list=preview.querySelector("ol");
    list.replaceChildren();
    for(const step of steps){
      const item=document.createElement("li");
      const meta=document.createElement("small");
      const phase=jumps.find(b=>b.dataset.planJump===step.phase).querySelector("b").textContent;
      const rule=step.rule==="required"?(fa?"اجباری":"Required"):(fa?"اختیاری":"Optional");
      meta.textContent=[phase,tools.get(step.product).querySelector("small").textContent,rule].join(" · ");
      item.append(step.title,meta);
      list.append(item);
    }
    byId("plan-model").textContent=source;
    byId("plan-rationale").textContent=reason;
    feedback.textContent=fa?"پیشنهاد را نگاه کنید. هنوز چیزی ذخیره نشده است.":"Look at these steps. Nothing is saved yet.";
    preview.hidden=false;
    function use(append){
      const next=append?snapshot().concat(steps):steps;
      if(next.length>24){feedback.textContent=editor.dataset.limit;return}
      replace(next);
      preview.hidden=true;
      feedback.textContent=fa?"پیش‌نویس آماده است. پیش از انتشار مرحله‌ها را ببینید.":"Draft ready. Check each step before publishing.";
      byId("plan-undo").focus();
    }
    byId("plan-use").onclick=()=>use(false);
    byId("plan-extend").onclick=()=>use(true);
    byId("plan-dismiss").onclick=()=>{preview.hidden=true;feedback.textContent=""};
    preview.scrollIntoView({block:"nearest"});
  }
  const picker=byId("plan-file");
  byId("plan-import").onclick=()=>picker.click();
  picker.onchange=async()=>{
    const file=picker.files[0];
    if(!file)return;
    picker.value="";
    preview.hidden=true;
    try{
      if(file.size>65536)throw new Error();
      const data=JSON.parse(await file.text());
      if(data.version!==1)throw new Error();
      offer(validate(data.steps),fa?"نمونهٔ آماده":"Ready example",file.name);
    }catch{
      feedback.textContent=fa?"این فایل درست نیست یا یکی از محصولات لازم فعال نیست.":"This file is not right, or a product it needs is off.";
    }
  };
  if(!goal)return;
  const assistant=byId("plan-assist");
  const compose=byId("plan-compose");
  for(const button of assistant.querySelectorAll("[data-goal]"))button.onclick=()=>{
    goal.value=button.dataset.goal;
    goal.focus();
  };
  assistant.onsubmit=async event=>{
    event.preventDefault();
    if(compose.disabled)return;
    preview.hidden=true;
    const data=new FormData(assistant);
    const controls=[...assistant.querySelectorAll("button,textarea"),byId("plan-import")];
    controls.forEach(b=>b.disabled=true);
    assistant.setAttribute("aria-busy","true");
    feedback.textContent=fa?"در حال چیدن مرحله‌ها با محصولات فعال شما…":"Arranging the stages with the products you use…";
    try{
      const response=await fetch(assistant.action,{method:"POST",body:data,signal:AbortSignal.timeout(72000)});
      if(!response.ok)throw new Error();
      const plan=await response.json();
      offer(validate(plan.steps),plan.model,plan.rationale);
    }catch{
      feedback.textContent=fa?"پیشنهاد درستی نرسید. دوباره تلاش کنید یا خودتان مرحله‌ها را بچینید.":"No usable suggestion came back. Try again or set the stages yourself.";
    }finally{
      controls.forEach(b=>b.disabled=false);
      assistant.removeAttribute("aria-busy");
    }
  };
})();
