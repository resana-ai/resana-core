// The reader includes this as source in offline and hosted guides. All drawings
// use the same 30-degree projection. Only the fixed vector vocabulary enters SVG.
function guideDrawing(input) {
  "use strict";
  const {data,id,t,num,rtl}=input;
  const k=.8660254;
  const ink="var(--edge)", detail="var(--wire)", signal="var(--signal)";
  const page="var(--paper)", top="var(--lid)", face="var(--face)", side="var(--side)";
  const n=v=>Number(v.toFixed(2));
  const group=(x,y,body,scale=1,cls="")=>`<g transform="translate(${x} ${y}) scale(${scale})" class="${cls}">${body}</g>`;
  const turn=(a,body)=>`<g transform="rotate(${a})">${body}</g>`;
  const floor=(x,y,body)=>`<g transform="matrix(${k} .5 -${k} .5 ${x} ${y})">${body}</g>`;
  const panel=(x,y,body,sign=-1)=>`<g transform="matrix(${k} ${.5*sign} 0 1 ${x} ${y})">${body}</g>`;
  const path=(d,fill="none",stroke=ink,w=1.5,css="")=>`<path d="${d}" fill="${fill}" stroke="${stroke}" stroke-width="${w}" class="${css}"/>`;
  const line=(d,stroke=ink,w=1.5,css="")=>path(d,"none",stroke,w,css);
  const disk=(x,y,r,fill=face,stroke=ink,w=1.4)=>`<circle cx="${x}" cy="${y}" r="${r}" fill="${fill}" stroke="${stroke}" stroke-width="${w}"/>`;
  const rect=(x,y,width,height,r=2,fill=face,stroke=ink,w=1.5)=>`<rect x="${x}" y="${y}" width="${width}" height="${height}" rx="${r}" fill="${fill}" stroke="${stroke}" stroke-width="${w}"/>`;
  const repeat=(count,fn)=>Array.from({length:count},(_,i)=>fn(i)).join("");
  const animate=(css,body)=>`<g class="${css}">${body}</g>`;
  const led=(x=0,y=0,r=2.4)=>animate("plate-led",disk(x,y,r,signal,"none"));
  const rows=(x,y,widths,dy=8,c=detail,w=2)=>widths.map((size,i)=>line(`M${x} ${y+i*dy}h${size}`,c,w)).join("");
  function plate(x,y,a,b,h,fill=top,left=face,right=side,lineColor=ink,w=1.5){
    const t=(a+b)*.25, l=n((a+b)*.5*k), d=n((a-b)*.5*k), v=(a-b)*.25;
    return group(x,y,path(`M-${l} ${-v}L${d} ${t}V${t+h}L-${l} ${h-v}Z`,left,lineColor,w)+
      path(`M${d} ${t}L${l} ${v}v${h}L${d} ${t+h}Z`,right,lineColor,w)+
      path(`M-${l} ${-v}L${-d} -${t}L${l} ${v}L${d} ${t}Z`,fill,lineColor,w));
  }
  function base(r=107){
    // Project the point where the rounded corner meets its vertical tangent.
    const a=n(r*k-(2-Math.SQRT2)*8*k), b=r/2;
    const rim=(y,fill,c=ink)=>floor(0,y,rect(-r/2,-r/2,r,r,8,fill,c,1.35));
    const shell=(y,h,fill,cap)=>rim(y+h,fill,detail)+
      path(`M${-a} ${y}h${2*a}v${h}h${-2*a}Z`,fill,"none")+
      line(`M${-a} ${y}v${h}M${a} ${y}v${h}`,detail,1.25)+rim(y,cap);
    return shell(8,7,side,face)+shell(1,4,face,top)+
      floor(0,1,rect(-r/2+6,-r/2+6,r-12,r-12,5,"none",detail,1)).replace("<rect",'<rect stroke-dasharray="7 4"')+
      panel(-a*.7,b*.3+10,led(0,0,1.5)+line("M6 0h14",detail,1.4),1);
  }
  // Join a single rear face to its front along the two tangent points. In
  // panel coordinates the offset is diagonal, including on a mirrored panel.
  function bevel(a,b,sign,depth){
    const dx=sign*depth;
    return path(`M${-sign*a} ${-b}l${dx} ${-depth}L${sign*a+dx} ${b-depth}l${-dx} ${depth}Z`,side,"none")+
      line(`M${-sign*a} ${-b}l${dx} ${-depth}M${sign*a} ${b}l${dx} ${-depth}`,ink,1.4);
  }
  function upright(x,y,w,h,body,sign=-1,fill=face,depth=6,r=5){
    const box=f=>rect(-w/2,-h/2,w,h,r,f,ink,1.65);
    const edge=r*(1-Math.SQRT1_2);
    return panel(x+sign*depth*k,y-depth*.5,box(side),sign)+
      panel(x,y,bevel(w/2-edge,h/2-edge,sign,depth)+box(fill)+body,sign);
  }
  const port=(x,y)=>line(`M${x} ${y}h15`,detail,3.2);
  function consoleScreen(body,sign=1){
    return plate(0,0,58,39,4,face)+plate(0,-23,14,11,23,side)+
      upright(0,-67,118,82,rect(-54,-36,108,64,3,page,detail,1.2)+body+led(0,34,1.6),sign,face,7)+
      floor(1,10,rect(-36,-6,72,20,3,face)+repeat(3,i=>repeat(10,j=>rect(-32+6.5*j,-3+5*i,4,2.5,.4,detail,"none"))));
  }
  const terminal=()=>consoleScreen(
    line("M-42 -20l10 8 -10 8 M-24 -4h15",signal,3.7)+rows(-42,9,[73,47],9,detail,2.2)+
    animate("plate-led",rect(-4,-15,6,13,1,ink,"none")));
  const avatar=(x,y,scale=1)=>group(x,y,disk(0,-7,7,ink,"none")+path("M-14 12Q-13 0 0 0T14 12Z",ink,"none"),scale);
  function pageIcon(body,sign=-1,h=105,w=78){
    return upright(-sign*6,-h/2-6,w,h,body,sign,face,4,4);
  }
  const sheet=(sign=-1,extra="")=>pageIcon(rect(-29,-41,23,26,3,top,detail)+avatar(-17.5,-27,.67)+rows(2,-36,[23,26,15],8,ink,2.1)+
    rows(-28,-4,[50,56,37,48,52],8)+line("M-26 39l9-6 -2 6 8-4 5 4 7-3",ink,1.7)+extra,sign);
  const board=(sign=-1)=>consoleScreen(
    repeat(3,i=>group(i*33-47,-26,line("M0 0h21",ink,2.3)+repeat(2,j=>
      animate(i===1&&j===1?"plate-slide":"",rect(0,7+j*21,26,16,2,j===0&&i===1?ink:top,detail,1.2)+
        line(`M4 ${12+j*21}h16m-16 5h10`,i===1&&j===0?side:detail,1.3))))),sign);
  function stamp(body,sign=-1,x=25,y=-24,r=23){
    const a=r*Math.SQRT1_2;
    return group(x,y,panel(sign*5*k,-2.5,disk(0,0,r,side,ink),sign)+
      panel(0,0,bevel(a,a,sign,5)+disk(0,0,r,face,ink,1.9)+disk(0,0,r-4,"none",detail,1)+body,sign));
  }
  const tick=()=>line("M-10 0l7 7 14-16",signal,4);
  function wheel(nr=7){
    return animate("plate-wheel",
      disk(0,0,34,"none",signal,6)+
      repeat(nr,i=>turn(i*360/nr,path("M-4 -7L-2.2 -36L-3 -44Q-3 -48 0 -48Q3 -48 3 -44L2.2 -36L4 -7Z",signal,"none")+
        disk(0,-34,3.6,signal,"none")))+
      disk(0,0,10,signal,"none")+disk(0,0,4.7,face,"none"));
  }
  function kubernetes(){
    const point=(i,r)=>[n(Math.sin(i*2*Math.PI/7)*r),n(-Math.cos(i*2*Math.PI/7)*r)];
    const badge=r=>"M"+Array.from({length:7},(_,i)=>point(i,r).join(" ")).join("L")+"Z";
    const edge=i=>{
      const [x,y]=point(i,65), [u,v]=point((i+1)%7,65);
      return path(`M${x} ${y}l-10 -10L${u-10} ${v-10}l10 10Z`,i===6?top:side,ink,1.45);
    };
    return plate(0,-2,46,32,4,face)+plate(-1,-38,14,11,37,side)+
      animate("plate-bob",panel(0,-78,[4,5,6,0].map(edge).join("")+path(badge(65),face,ink,2.4)+path(badge(59),"none",detail,1)+wheel()));
  }
  function cluster(){
    const units=data.ops.components, columns=units.length>6?3:2, depth=Math.ceil(units.length/columns);
    const step=Math.min(43,109/Math.max(columns,depth)), s=step-5;
    return repeat(units.length,i=>{
      const u=(i%columns-(columns-1)/2)*step;
      const v=(Math.floor(i/columns)-(depth-1)/2)*step;
      const h=data.ops.resources[units[i]].enabled?42:18;
      const x=n((u-v)*k),y=(u+v)*.5;
      const half=n(s*k*.5);
      const body=plate(0,-h,s,s,h,face,side,side)+
        animate("pod-cap",plate(0,-h-5,s,s,7,"currentColor",face,side)+
          floor(0,-h-5,rect(-s*.23,-s*.23,s*.46,s*.46,1,face,ink,1.2)))+
        panel(-half,-h+s*.25+7,led(0,0,1.7)+line(`M4 0h${s/2-7}`,detail,2),1)+
        (h>20?panel(half,-h+s*.25,repeat(4,j=>line(`M${j*3-5} 13v13`,detail,1.5))):"");
      return `<g data-workload="${i}" class="workload">${group(x,y-6,body)}</g>`;
    });
  }
  function reconcile(){
    const arrow=path("M-39 -8A40 40 0 0 1 28 -28L35 -36V-15H14L22 -23A31 31 0 0 0-30 -6Z",signal,"none");
    return plate(0,-2,60,43,5,face)+plate(0,-46,15,12,43,side)+
      animate("plate-bob",stamp(animate("plate-radar",arrow+turn(180,arrow))+
        group(0,0,wheel(),.46),-1,1,-74,55));
  }
  const chart=()=>plate(0,-1,80,57,7,side)+
    upright(-18,-58,74,88,rows(-24,-26,[24,36,48,24,44,30],9,detail),1,side)+
    upright(6,-50,79,86,line("M-25 -27h15m-7 9h37m-37 9h19m-26 9h24m-17 9h32m-32 9h9",ink,2.7),1)+
    stamp(group(0,0,wheel(8),.34),-1,32,-26,23);
  function container(x,y,c=face){
    return group(x,y,plate(0,0,51,26,26,c,face,side)+panel(-11,16,repeat(9,i=>line(`M${-18+i*4.5} -9v18`,detail,1.8)),1)+
      panel(22,20,line("M-9 -9h18v18H-9Z M0 -9V9M-5 -7V7M5 -7V7",detail,1.45)));
  }
  const containers=()=>container(-22,-38)+container(24,-11)+animate("plate-lift",container(-22,-68,ink));
  function docker(){
    let cargo="";
    for(const [x,y] of [[-54,-8],[-32,-8],[-10,-8],[12,-8],[34,-8],[-32,-30],[-10,-30],[12,-30],[-10,-52]]){
      cargo+=rect(x,y,19,18,1.5,ink,"none")+repeat(3,j=>line(`M${x+4+5*j} ${y+3}v12`,side,1.3));
    }
    const whale="M-62 15H32Q48 15 57 9Q48 0 52-14Q63-11 69 3Q80-1 91 6Q85 18 66 18Q46 57-7 57Q-54 56-62 15Z";
    return plate(0,-1,66,39,6)+animate("plate-bob",
      repeat(7,i=>panel(-12-(7-i)*k,-76-(7-i)*.5,path(whale,side,detail,1.4)))+
      panel(-12,-76,path(whale,face,ink,2)+cargo+disk(-33,28,3,signal,"none")+
        line("M-53 35Q-46 36-39 34",detail,2)));
  }
  function ansible(){
    return plate(0,-1,61,37,5)+plate(1,-35,15,9,33)+
      animate("plate-bob",stamp(path("M-19 16L-2 -23Q0 -28 3 -22L21 18Q22 23 17 21L-9 3L-15 16ZM-5 -2L10 9L0 -13Z",signal,"none").replace("<path",'<path fill-rule="evenodd"'),-1,0,-74,56));
  }
  const racks=()=>repeat(3,i=>group(0,-12-i*23,plate(0,-10,77,50,20,i===2?top:face)+
    panel(-22,11,led(-21,0)+port(-13,0)+line("M13 -3v6m4-6v6m4-6v6",detail,2.2),1)));
  const bridge=()=>plate(0,-3,96,68,5)+
    group(-32,-22,plate(0,0,26,26,20)+plate(0,-31,14,14,29,signal))+
    group(32,-22,plate(0,0,26,26,20)+plate(0,-31,14,14,29,signal))+
    upright(0,-65,109,45,line("M-39 0h27l-7 -7m7 7-7 7M39 0H12l7-7m-7 7 7 7",signal,3)+disk(0,0,4,ink,"none"),-1);
  const branch=()=>pageIcon(line("M-16 -28v58m32-58v10q0 18-16 18t-16 15",ink,4)+
    disk(-16,-31,7,face,signal,3)+disk(16,-31,7,face,signal,3)+disk(-16,30,7,signal,ink,3));
  const terraform=()=>plate(0,-2,54,36,5,face)+plate(1,-27,12,8,27,side)+
    animate("plate-bob",
      plate(-34,-123,35,5,35,face,ink,side)+plate(0,-103.4,35,5,35,face,ink,side)+
      plate(0,-63.4,35,5,35,face,ink,side)+plate(34,-103.4,5,35,35,face,side,top));
  const tofu=()=>plate(0,-59,68,68,59,top,face,side)+panel(-29.45,-12,disk(-14,-4,3.4,ink,ink)+
    disk(14,-4,3.4,ink,ink)+line("M-7 0q7 9 14 0",ink,3),1)+
    floor(0,-59,disk(-14,-14,5,face,detail)+disk(13,0,7,face,detail)+disk(-9,10,3,face,detail));
  const vagrant=()=>consoleScreen(path("M-27 -25l9-5 10 6 8 20 8-20 10-6 9 5-17 39-10 6-10-6Z",signal,"none")+
    line("M-26 -25l10 6 16 38m0 0 16-38 10-6",side,1.4));
  const ledger=()=>pageIcon(rows(-27,-40,[27,54,35,54,19],8)+rect(-28,5,56,32,2,top,detail)+
    line("M-28 15h56m-56 10h56M-5 5v32m19-32v32",detail,1.2),1);
  const shield=()=>pageIcon(path("M0-36Q14-25 29-24V-5Q29 23 0 39Q-29 23-29-5V-24Q-14-25 0-36Z",top,ink,2)+group(0,-1,tick(),1.38));
  const lock=()=>plate(0,-9,60,45,10)+
    upright(0,-44,68,56,disk(0,-5,7,signal,"none")+line("M0 1v11",signal,6),-1,face,17,8)+
    panel(-8,-76,line("M-20 0v-16a20 20 0 1 1 40 0V0",ink,10)+line("M-20 0v-16a20 20 0 1 1 40 0V0",side,5));
  const key=()=>upright(0,-56,91,47,disk(-22,0,13,top,ink,3.5)+disk(-22,0,5,face,ink,2)+
    line("M-9 0H31V9M18 0V7",ink,4),1,face,6,20);
  const calendar=(sign=-1)=>upright(0,-49,95,87,rect(-47,-43,94,20,4,ink,"none")+
    repeat(3,i=>repeat(5,j=>rect(-37+j*16,-14+i*16,10,10,2,i===1&&j===2?signal:top,detail,1)))+
    repeat(2,i=>rect(-28+i*49,-52,7,18,3,side,detail)),sign);
  const clock=()=>stamp(repeat(12,i=>turn(i*30,line("M0 -38v4",detail,1.8)))+
    line("M0 0l-16-10",ink,4)+animate("plate-sweep",line("M0 0v-29",signal,3))+
    disk(0,0,3.5,signal,"none"),1,0,-55,46);
  const mail=()=>upright(0,-44,104,68,
    path("M-51 -31L0 5L51 -31",top,ink,2)+line("M-51 31l40-34m22 0 40 34",ink,1.6)+led(0,6,3.8),1);
  const notebook=()=>sheet(1)+animate("plate-bob",panel(36,-52,turn(24,path("M-5 -42H5V30L0 43L-5 30Z",top,ink,2)+line("M-5 27H5M0 -35V22",detail,1.3)),1));
  const verified=()=>sheet(-1)+stamp(tick());
  const contract=()=>ledger()+stamp(tick(),1,-34,-25,21);
  const compare=()=>group(-22,-12,sheet(1),.9)+group(20,5,sheet(),.9)+stamp(line("M-8 -4h16m-16 8h16",signal,3),-1,28,-29,18);
  const lens=(x=15,y=-34)=>group(x,y,animate("plate-scan",
    panel(0,0,line("M18 18l21 21",ink,9)+line("M18 18l21 21",side,4)+
      disk(0,0,27,"none",face,8)+disk(0,0,30,"none",ink,1.7)+disk(0,0,23,"none",ink,1.7)+
      line("M-16 -7Q-12 -16 -1 -17",signal,2.4))));
  const search=()=>sheet(1)+lens(7,-54);
  const radar=()=>floor(0,-11,disk(0,0,54,side,ink,1.3)+repeat(3,i=>disk(0,0,14+i*16,"none",detail,1.2))+
    line("M-50 0H50M0 -50V50",detail)+animate("plate-radar",line("M0 0L26 -39",signal,3))+
    led(-24,10,3.1)+led(24,-34,3.1)+led(-8,34,2.9));
  const checklist=()=>pageIcon(rect(-15,-57,30,12,4,top,ink)+repeat(4,i=>group(-20,-31+i*20,
    rect(-6,-5,12,12,2,top,detail)+line("M14 1h32",detail,2.4)+(i<3?group(1,0,tick(),.5):""))));
  const resume=()=>plate(0,-6,79,45,6)+group(-7,-9,sheet(-1))+
    panel(22,-26,rect(-26,-16,52,32,4,top,ink)+avatar(-14,0,.72)+rows(0,-5,[19,16,10],5,detail,1.5));
  function stack(x,y,count,r=23){
    return group(x,y,repeat(count,i=>group(0,-i*8,`<ellipse rx="${r}" ry="${r*.58}" cy="7" stroke="${detail}" fill="${side}"/>`+
      path(`M-${r} 0v7a${r} ${r*.58} 0 0 0 ${2*r} 0v-7`,face,ink,1)+
      `<ellipse rx="${r}" ry="${r*.58}" fill="${top}" stroke="${ink}" stroke-width="1.2"/>`)));
  }
  const coins=()=>stack(2,-20,7)+stack(-27,0,4)+stack(22,13,3)+floor(22,-3,disk(0,0,10,face,detail));
  const graph=()=>repeat(4,i=>{const h=[28,62,47,91][i];
    return group((i-1.5)*23, (i-1.5)*-13.28,plate(0,-h,22,20,h,i===3?ink:top,face,side));});
  const person=(x,y,s,active=false)=>group(x,y,
    plate(0,0,25,24,4,face)+plate(0,-32,22,20,33,active?ink:top,face,side)+
    disk(0,-45,12,active?ink:top,ink,1.5)+line("M-8 -48q1-5 6-6",active?side:detail,1.45),s);
  const people=()=>person(-20,-18,.96)+person(30,-10,.91)+person(0,24,1.04,true);
  const talk=()=>person(-23,-6,1.05)+person(31,5,.92,true)+animate("plate-bob",panel(16,-87,
    path("M-31 -20H31V14H-7L-20 24V14H-31Z",face,ink,1.9)+repeat(3,i=>led(-12+i*12,-3,2.6))));
  const video=()=>consoleScreen(avatar(-20,-6,1.21)+avatar(22,-6,1.2)+
    line("M1 -32v52",detail,1.1)+animate("plate-led",rect(-8,14,16,7,3,ink,"none")),-1);
  const agent=()=>plate(0,-2,65,54,9)+plate(0,-21,25,27,18)+
    animate("plate-bob",upright(10,-69,94,66,rect(-37,-21,74,39,10,side,detail)+
      animate("plate-eyes",rect(-20,-11,7,17,3.5,signal,"none")+rect(12,-11,7,17,3.5,signal,"none"))+
      port(-7,25)+line("M0 -33v-17",ink,3)+disk(0,-54,5,ink,ink),-1,face,31,15)+
      panel(-45,-64,rect(-9,-9,18,20,6,top,ink)+led(0,0,3),1));
  const chip=()=>floor(0,0,repeat(4,i=>turn(90*i,repeat(6,j=>line(`M${-30+12*j} -37v-11`,detail,4)))))+
    plate(0,-16,78,78,16,face,side,face)+floor(0,-16,rect(-30,-30,60,60,4,side,ink)+
      line("M-20 13l11 -27 11 27m-17-9h12m17-16v25",signal,4)+led(23,-23,2));
  const database=()=>repeat(3,i=>group(0,-i*28-29,
    path("M-42 0v22A42 24.25 0 0 0 42 22V0",side,detail,1.5)+
    `<ellipse rx="42" ry="24.25" fill="${top}" stroke="${ink}" stroke-width="1.65"/>`+
    led(-27,29,2)+line("M-19 32l7 2",detail,1.5)));
  const roadmap=()=>repeat(4,i=>group((i-1.5)*19,(i-1.5)*-11,
    plate(0,-13*(i+1),42,21,13*(i+1),i===3?ink:top)))+
    group(30,-67,line("M0 1v-47",ink,2.2)+panel(0,-43,path("M0 0h26l-8 10 8 10H0Z",ink,ink,1.4),1));
  const pin=()=>plate(0,-5,59,59,7)+floor(0,-5,disk(0,0,18,"none",detail)+led())+
    animate("plate-bob",panel(0,-68,path("M0 51Q-34 9 -34 -7A34 34 0 1 1 34 -7Q34 9 0 51Z",face,ink,2.2)+disk(0,-6,13,ink,ink)));
  const bag=()=>upright(0,-43,93,66,line("M-15 -33v-10q0-4 4-4h22q4 0 4 4v10",ink,6)+
    line("M-46 -17v8l46 14 46-14v-8",detail,1.8)+rect(-6,-2,12,14,2,signal,ink),-1,face,17);
  const bell=()=>stamp(path("M-21 12Q-14 7-14-10A14 14 0 0 1 14-10Q14 7 21 12Z",top,ink,2.7)+
    line("M-5 18q5 7 10 0",ink,3)+led(0,-27,3),1,0,-53,43);
  const award=()=>upright(0,-37,40,46,path("M-20 29L0 14L20 29V-18H-20Z",top,ink,2),-1)+
    stamp(group(0,0,tick(),1.63),-1,0,-78,31);
  const phone=()=>upright(0,-59,60,113,rect(-24,-46,48,88,4,page,detail)+
    avatar(0,-24,.89)+rows(-16,-2,[31,22,29],6,detail,1.8)+rect(-16,23,32,10,2,signal,"none")+port(-7,49),1,face,7,9);
  const packageBox=()=>plate(0,-55,68,68,56,top)+
    floor(0,-55,rect(-8,-34,16,68,0,ink,ink,1))+panel(-29,-17,
      rect(-8,-21,16,14,0,ink,ink,1)+rect(-21,2,28,13,1,top,detail)+line("M-17 8h19",detail,2),1);
  const link=()=>panel(0,-58,turn(-28,rect(-15,-49,30,52,14,"none",ink,6)+rect(-15,-3,30,52,14,"none",ink,6)+line("M0 -17V17",signal,7)));
  const book=()=>panel(-35,-46,rect(-35,-44,72,88,3,face)+rows(-24,-29,[46,38,46,49,23,39],9),1)+
    panel(27,-46,rect(-35,-44,72,88,3,top)+rows(-25,-29,[35,46,22,47,49,36],9)+path("M10 -43v34l7-5 7 5v-34Z",ink,"none"));
  const applicantFiles=()=>{
    const identity=(x,y,active)=>upright(x,y,70,89,
      rect(-25,-33,22,25,3,top,detail)+avatar(-14,-20,.61)+
      rows(4,-29,[17,21,13],7,ink,1.9)+rows(-24,1,[39,46,30],7)+
      line("M-20 31h38",detail,1.5)+repeat(3,i=>disk(i*18-19,31,3.25,i===1&&active?signal:face,i===1&&active?signal:detail,1.35)),
      -1,active?face:top,4,5);
    return plate(-1,0,54,82,6,face)+identity(-18,-68,false)+
      animate("plate-slide",identity(5,-55,true))+
      stamp(line("M-10 0h20M2 -8l8 8 -8 8",signal,3.2),-1,34,-26,20);
  };
  const mentor=()=>{
    const course=line("M-30 -21h39",ink,2.5)+rows(-30,-12,[54,32],7,detail,1.7)+
      line("M-23 19l17-10 15 8 18-16",ink,2.3)+
      disk(-23,19,2.7,top)+disk(-6,9,2.7,top)+disk(9,17,2.7,top)+led(27,1,3.4);
    return plate(3,-11,24,72,4,face)+plate(4,-60,9,9,49,side)+
      upright(4,-81,85,65,course,-1,face,6)+
      person(-40,-5,1.07,true)+
      line("M-29 -35l26-33",ink,2)+disk(-3,-68,2,ink)+
      person(27,14,.87)+person(1,29,.76);
  };
  const products={
    core:chip, kadr:applicantFiles, niroo:bag, fori:pin, ahanroba:radar, moaref:people, pazira:contract,
    tavan:award, vaght:calendar, tik:shield, shafaf:coins, sohbat:video, jooya:mail, vitrin:resume,
    separ:ledger, masir:roadmap, tajrobe:mentor, jaryan:search
  };
  const product=products[data.id];
  const tasks={
    core: {
      "waiting": [bell, checklist, verified],
      "hiring-overview": [calendar, graph, board],
      "publish": [bag, board, mail],
      "screening": [resume, search, checklist],
      "pipeline": [people, board, graph],
      "plan-assistant": [talk, agent, roadmap],
      "checklist": [sheet, checklist, verified],
      "invitations": [people, mail, key],
      "followups": [calendar, bell, mail],
      "handoff": [board, bridge, resume],
      "broadcast": [notebook, mail, people],
      "bot": [phone, agent, talk],
      "notice": [bell, phone, mail],
      "calendar": [clock, calendar, video],
      "meetings": [people, video, calendar],
      "copilot": [talk, agent, checklist],
      "checks": [ledger, shield, verified],
      "destinations": [bell, bridge, phone],
      "vacancy-search": [bag, search, pin],
      "applicant-views": [people, board, resume],
      "queue-filter": [radar, checklist, clock],
      "execution-history": [terminal, ledger, clock],
      "automations": [clock, branch, agent],
      "own-agents": [chip, agent, key],
      "ai-guide": [notebook, agent, book],
      "home-brief": [bell, board, checklist],
      "keys-webhooks": [key, bridge, branch],
      "ai-limits": [agent, graph, coins],
      "member-change": [people, shield, key],
      "workspace-search": [database, search, board],
      "network-profile": [resume, lock, verified],
      "hire-usage": [coins, graph, ledger],
    },
    kadr: {
      "copilot-review": [board, agent, checklist],
      "job-drafts": [bag, notebook, board],
      "application-form": [resume, checklist, ledger],
      "publish-jobs": [notebook, bag, pin],
      "applicant-inbox": [mail, resume, people],
      "candidate-directory": [people, resume, board],
      "automation-rules": [clock, bell, mail],
      "application-pipeline": [people, board, bag],
      "screening-review": [resume, search, graph],
      "import-candidates": [sheet, database, resume],
      "browser-profiles": [search, resume, people],
      "interview-scorecards": [video, ledger, verified],
      "offer-approval": [sheet, contract, shield],
      "careers-site": [board, bag, people],
      "screening-quota": [resume, graph, coins],
    },
    niroo: {
      "project-review": [pin, board, graph],
      "new-hire": [people, bag, roadmap],
      "hires-list": [bag, search, roadmap],
      "work-plan": [bag, roadmap, checklist],
      "vacancy-budget": [bag, coins, ledger],
      "staffing": [pin, people, graph],
      "budget-approvals": [coins, contract, checklist],
      "ad-versions": [sheet, compare, board],
      "channel-setup": [branch, bridge, mail],
      "approval-controls": [people, lock, checklist],
      "shortlist": [people, checklist, resume],
      "interview-times": [calendar, clock, video],
      "candidate-decisions": [resume, shield, verified],
      "kadr-export": [board, bridge, bag],
      "team-permissions": [people, key, shield],
      "project-credits": [ledger, coins, graph],
    },
    fori: {
      "branch-review": [pin, graph, checklist],
      "branch-capacity": [pin, people, clock],
      "multi-branch-hiring": [pin, bag, people],
      "branch-ad-preview": [bag, phone, board],
      "posting-tasks": [bag, checklist, pin],
      "resume-application": [phone, notebook, verified],
      "staffing-gaps": [clock, graph, people],
      "saved-applicant-views": [resume, board, search],
      "shift-follow-up": [clock, bell, phone],
      "branch-calls": [pin, phone, talk],
      "reserve-interview": [phone, calendar, clock],
      "interview-attendance": [calendar, people, checklist],
      "applicant-decisions": [people, shield, checklist],
      "kadr-referral": [resume, bridge, bag],
      "offers-and-starts": [contract, calendar, people],
      "offer-review": [bag, contract, checklist],
      "action-review": [agent, shield, verified],
    },
    ahanroba: {
      "sourcing-review": [radar, agent, graph],
      "profile-capture": [search, resume, database],
      "resume-import": [sheet, database, people],
      "talent-bank": [database, resume, shield],
      "search-and-save": [resume, search, bag],
      "agent-mission": [roadmap, agent, radar],
      "talent-pools": [people, database, search],
      "campaign-draft": [people, notebook, mail],
      "campaign-approval": [mail, checklist, shield],
      "reply-triage": [mail, talk, board],
      "daily-follow-ups": [calendar, bell, mail],
      "kadr-handoff": [resume, bridge, board],
      "seat-allowance": [people, graph, ledger],
    },
    moaref: {
      "program-rules": [people, checklist, award],
      "program-terms": [sheet, contract, shield],
      "referable-jobs": [people, bag, search],
      "share-link": [phone, link, people],
      "direct-referral": [people, resume, mail],
      "referral-pipeline": [resume, board, graph],
      "review-queue": [people, checklist, clock],
      "reward-triage": [ledger, coins, people],
      "reward-approval": [coins, shield, verified],
      "payroll-batch": [people, ledger, coins],
      "appeals": [mail, search, shield],
    },
    pazira: {
      "hire-intake": [contract, resume, checklist],
      "manual-hire": [notebook, people, verified],
      "onboarding-calendar": [calendar, people, checklist],
      "change-first-day": [calendar, clock, contract],
      "first-week-assistant": [calendar, agent, roadmap],
      "week-one": [calendar, roadmap, people],
      "task-follow-up": [checklist, bell, people],
      "day-one-agenda": [clock, calendar, checklist],
      "document-review": [sheet, search, verified],
      "contract-review": [notebook, contract, verified],
      "equipment": [bag, packageBox, people],
      "check-ins": [calendar, talk, checklist],
      "probation": [people, graph, verified],
      "template-votes": [sheet, checklist, people],
    },
    tik: {
      "check-packages": [packageBox, shield, ledger],
      "employer-settings": [shield, clock, ledger],
      "create-request": [resume, notebook, mail],
      "track-request": [clock, board, bell],
      "read-report": [sheet, search, shield],
      "candidate-notice": [shield, mail, people],
      "dispute-finding": [resume, search, talk],
      "manage-consent": [phone, key, shield],
      "wallet-privacy": [database, lock, key],
      "selective-sharing": [shield, link, people],
      "verify-credential": [award, search, verified],
      "credential-file": [sheet, award, database],
    },
    sohbat: {
      "star-rehearsal": [notebook, talk, checklist],
      "practice-interview": [calendar, video, agent],
      "feedback-retry": [talk, ledger, roadmap],
      "practice-plan": [graph, roadmap, clock],
      "structured-kit": [bag, checklist, talk],
      "question-bank": [book, notebook, checklist],
      "interview-round": [people, calendar, video],
      "interview-invitations": [calendar, mail, people],
      "human-alternative": [agent, talk, people],
      "live-consent": [video, shield, key],
      "report-review": [video, search, verified],
      "fairness-review": [people, compare, graph],
    },
    shafaf: {
      "salary-distribution": [database, graph, coins],
      "salary-comparison": [bag, compare, coins],
      "offer-comparison": [contract, compare, coins],
      "pay-calculator": [coins, ledger, graph],
      "real-value": [clock, coins, graph],
      "account-preferences": [coins, bell, mail],
      "remote-pay": [pin, coins, bag],
      "share-pay": [coins, lock, graph],
      "anonymous-review": [shield, talk, lock],
      "interview-review": [talk, sheet, shield],
      "company-claim": [bag, shield, key],
      "company-reply": [board, talk, verified],
      "benchmark-coverage": [people, graph, radar],
    },
    tavan: {
      "compare-plans": [graph, compare, coins],
      "job-brief": [bag, notebook, checklist],
      "publish-assessment": [checklist, board, mail],
      "invite-candidates": [people, mail, checklist],
      "compare-results": [people, compare, graph],
      "review-queue": [sheet, checklist, people],
      "practice-progress": [notebook, roadmap, graph],
      "resume-attempt": [clock, notebook, checklist],
      "badge-privacy": [award, lock, shield],
      "workspace-roles": [people, shield, key],
      "badge-study-plan": [award, roadmap, calendar],
    },
    vaght: {
      "host-profile": [resume, video, people],
      "availability": [clock, calendar, pin],
      "event-types": [calendar, checklist, video],
      "calendar-conflicts": [calendar, compare, clock],
      "google-meet": [calendar, video, link],
      "managed-zoom": [people, video, clock],
      "jitsi-meet": [link, video, people],
      "existing-video-links": [video, link, checklist],
      "private-links": [key, link, lock],
      "host-bookings": [calendar, search, clock],
      "guest-changes": [calendar, people, bell],
    },
    vitrin: {
      "write-resume": [notebook, resume, verified],
      "import-file": [sheet, database, resume],
      "confirm-facts": [resume, checklist, shield],
      "improve-line": [sheet, notebook, agent],
      "check-resume": [sheet, search, resume],
      "match-job": [resume, compare, bag],
      "write-letter": [bag, notebook, mail],
      "make-file": [resume, sheet, packageBox],
      "share-link": [resume, link, lock],
      "send-by-email": [resume, mail, people],
      "publish-page": [resume, board, pin],
      "take-or-delete-data": [database, lock, key],
      "other-products": [resume, bridge, bag],
      "copilot-permissions": [agent, key, shield],
    },
    jooya: {
      "start": [resume, agent, bag],
      "hunt": [resume, radar, bag],
      "score-posting": [bag, graph, resume],
      "letter": [resume, notebook, mail],
      "approve": [mail, shield, verified],
      "cancel": [mail, lock, checklist],
      "send-yourself": [sheet, mail, people],
      "stop": [agent, lock, shield],
      "chat": [phone, talk, agent],
      "data": [database, lock, verified],
      "history": [ledger, clock, mail],
      "copilot-permissions": [agent, key, verified],
    },
    jaryan: {
      "search-jobs": [pin, search, bag],
      "check-posting": [bag, search, shield],
      "save-jobs": [search, bag, board],
      "create-alert": [search, bell, phone],
      "track-applications": [bag, board, checklist],
      "set-reminder": [bag, clock, bell],
      "other-sites": [pin, bridge, search],
      "bring-board": [clock, calendar, link],
      "calendar-feed": [board, bridge, people],
      "connect-products": [terminal, search, board],
      "browser-extension": [link, database, bag],
      "own-source": [link, branch, shield],
      "leave-jaryan": [people, lock, database],
      "your-data": [database, shield, key],
    },
    masir: {
      "choose-goal": [bag, roadmap, pin],
      "rate-skills": [checklist, graph, award],
      "read-gap": [resume, compare, graph],
      "make-roadmap": [pin, roadmap, calendar],
      "finish-milestone": [roadmap, award, checklist],
      "weekly-plan": [clock, calendar, notebook],
      "busy-week": [calendar, clock, checklist],
      "adapt-plan": [graph, branch, roadmap],
      "find-resources": [search, book, link],
      "compare-courses": [book, compare, award],
      "own-library": [sheet, book, database],
      "review-cards": [book, checklist, award],
      "join-cohort": [mail, people, calendar],
      "study-group": [book, talk, people],
      "run-cohort": [calendar, people, graph],
      "set-reminders": [clock, bell, notebook],
      "ask-assistant": [talk, agent, book],
      "your-data": [database, key, lock],
    },
    separ: {
      "review-contract": [sheet, contract, search],
      "negotiate": [contract, talk, checklist],
      "compare-offers": [contract, compare, bag],
      "ask-for-more": [coins, talk, contract],
      "compare-versions": [sheet, compare, verified],
      "letters": [notebook, mail, contract],
      "reminders": [clock, bell, ledger],
      "calculate-pay": [bag, coins, graph],
      "ask-question": [contract, talk, shield],
      "book-lawyer": [calendar, people, contract],
      "share-case": [contract, link, key],
      "lawyer-desk": [people, board, ledger],
      "approve-reference": [ledger, shield, verified],
      "your-data": [database, lock, verified],
    },
    tajrobe: {
      "find-mentor": [people, search, talk],
      "book-session": [clock, calendar, video],
      "prepare-session": [book, checklist, talk],
      "join-session": [calendar, video, people],
      "cancel-refund": [clock, coins, calendar],
      "ask-question": [notebook, talk, people],
      "group-session": [video, people, talk],
      "become-mentor": [resume, award, calendar],
      "mentor-hours-earnings": [clock, graph, coins],
      "privacy-safety": [lock, shield, people],
    },
  };
  const scenes={
    features:[[product,board,agent],["start","all","advanced"],[t("First task","اولین کار"),t("All guides","راهنماها"),t("AI workflow","گردش هوشمند")]],
    ai:[[talk,agent,product],["ask","run","review"],[t("Ask","درخواست"),t("Run","اجرا"),t("Check","بررسی")]],
    tools:[[branch,chip,checklist],["flows","classes","verify"],[t("Workflows","گردش کار"),t("Tools","ابزارها"),t("Verify","بررسی")]],
    access:[[key,shield,lock],["consent","scopes","decline"],[t("Consent","رضایت"),t("Permissions","دسترسی‌ها"),t("Decline","رد درخواست")]],
    connections:[[product,bridge,branch],["handoff","contract","events"],[t("Handoff","انتقال"),"API",t("Events","رویدادها")]],
    docker:[[terminal,docker,containers],["environment","start","verify"],[t("Checkout","مخزن"),"Docker",t("Services","سرویس‌ها")]],
    kubernetes:[[chart,kubernetes,cluster],["render","apply","resources"],[t("Helm chart","چارت هلم"),"Kubernetes",t(num(data.ops.components.length)+" workloads",num(data.ops.components.length)+" جزء")]],
    ansible:[[terminal,ansible,racks],["controller","check","publish"],[t("Controller","کنترل‌گر"),t("Playbook","پلی‌بوک"),t("Release","انتشار")]],
    infrastructure:[[tofu,chart,terraform],["preview","plan","preview"],["OpenTofu",t("Helm chart","چارت هلم"),"Terraform"]],
    vagrant:[[terminal,vagrant,containers],["host","guest","audit"],[t("Host","میزبان"),"Vagrant",t("Verify","بررسی")]],
    flux:[[branch,reconcile,checklist],["source","sync","inspect"],["Git",t("Reconcile","همگام‌سازی"),t("Inspect","بازبینی")]]
  };
  const [art,sections,names]=scenes[id]||[
    tasks[data.id]?.[id.slice(6)]||[product,board,verified],
    ["steps","example","verify"],[t("Steps","مراحل"),t("Example","مثال"),t("Result","نتیجه")]
  ];
  const stage=i=>rtl?2-i:i;
  const wire=d=>line(d,detail,1.3,"plate-wire")+line(d,signal,2.7,"plate-pulse");
  const route=wire("M112 173l120 -69.28 104 60.04 104 -60.04 120 69.28")+
    wire("M112 173l104 60.04 120 -69.28 120 69.28 104 -60.04");
  const hubs=[0,1,2].map(i=>{
    const x=112+stage(i)*224;
    const y=i===1?164:173;
    const scale=i===1?1.03:.93;
    const device=art[i]();
    return group(x,y,base(i===1?121:116)+animate("plate-lifted",device),scale,"plate-part");
  });
  return {
    viewBox:id==="kubernetes"?"0 -45 672 303":"0 -32 672 290",
    shapes:route+hubs.join(""),
    subjects:art.map(draw=>draw.name),
    names, sections
  };
}

function guideIllustration(input) {
  "use strict";
  const {data,id,t,jump}=input;
  const {viewBox,shapes,sections,names}=guideDrawing({...input,rtl:document.documentElement.lang==="fa"});
  const figure=document.createElement("figure");
  figure.className="chapter-art guide-plate";
  figure.dataset.scene=id;
  figure.setAttribute("aria-label",t("Explore this chapter","مرور این فصل"));
  const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
  // Leave room for both the lift on focus and the top of the wheel in motion.
  svg.setAttribute("viewBox",viewBox);
  svg.setAttribute("aria-hidden","true");
  svg.setAttribute("class","guide-art");
  svg.innerHTML=shapes;
  const caption=document.createElement("figcaption");
  const buttons=sections.map((section,i)=>{
    const button=document.createElement("button");
    button.type="button";
    button.textContent=names[i];
    button.onclick=()=>{
      if(id==="infrastructure" && i!==1){
        const key=i===0?"tofu":"terraform";
        document.querySelector('.engine-pick [data-engine="'+key+'"]')?.click();
      }
      jump(section);
    };
    caption.append(button);
    return button;
  });
  const parts=[...svg.querySelectorAll(".plate-part")];
  const active=(i,state)=> {
    parts[i].classList.toggle("chosen",state);
    buttons[i].classList.toggle("chosen",state);
  };
  parts.forEach((part,i)=>{
    // Keep a keyboard selection lit when a pointer crosses the same drawing.
    let hovered=false,focused=false;
    const paint=()=>active(i,hovered||focused);
    for(const item of [part,buttons[i]]){
      item.onpointerenter=()=>{hovered=true;paint();};
      item.onpointerleave=item.onpointercancel=()=>{hovered=false;paint();};
    }
    buttons[i].onfocus=()=>{focused=true;paint();};
    buttons[i].onblur=()=>{focused=false;paint();};
    // A dense cluster has several painted targets. Preserve the one under
    // the finger until the browser confirms a tap, even if hover changes.
    let pressed=null;
    part.addEventListener("pointerdown",event=>{
      pressed=null;
      if(!event.isPrimary || event.button!==0 || id!=="kubernetes" || i!==2)return;
      const hit=document.elementFromPoint(event.clientX,event.clientY)?.closest("[data-workload]");
      if(hit && part.contains(hit))pressed=hit;
    });
    part.addEventListener("pointercancel",()=>{pressed=null;});
    part.addEventListener("click",event=>{
      const box=(event.detail && pressed) || event.target.closest("[data-workload]");
      pressed=null;
      if(box) document.querySelectorAll("#section-resources .unit-pick button")[Number(box.dataset.workload)]?.click();
      buttons[i].click();
    });
  });
  if(id==="kubernetes"){
    for(const element of svg.querySelectorAll("[data-workload]")){
      const key=data.ops.components[Number(element.dataset.workload)];
      const tip=document.createElementNS("http://www.w3.org/2000/svg","title");
      tip.textContent=key;
      element.append(tip);
      element.onpointerenter=()=>{buttons[2].textContent=key;};
      element.onpointerleave=()=>{buttons[2].textContent=names[2];};
    }
  }
  figure.append(svg,caption);
  return figure;
}
