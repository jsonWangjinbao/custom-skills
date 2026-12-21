"use strict";
const $ = id => document.getElementById(id);
const slots = [
  ["requirement","需求文档","业务流程与验收条件",".md,.txt,.docx,.pdf"],
  ["prototype","产品原型","页面结构与交互状态",".png,.jpg,.jpeg,.webp,.pdf,.html"],
  ["api","接口联调文档","请求参数与响应约定"],
];
const labels = {pending:"待执行",running:"执行中",pass:"✓ 通过",fail:"× 不通过",blocked:"Ⅱ 阻塞"};
const editors = {};
const itemId = new URLSearchParams(location.search).get("item");
const steps = ["需求输入","开发","接口联调","冒烟验收"];
const statuses = ["未开始","进行中","已完成","阻塞","失败","待重验","不适用"];
const metaFields = {name:"需求名称",iteration:"迭代",iteration_branch:"迭代分支",branch:"需求分支",link:"需求链接"};
const fieldExamples = {name:"例如：订单列表支持按单号查询",iteration:"选择或输入迭代",iteration_branch:"例如：release/2026-12",branch:"例如：feature/order-search",link:"https://…"};
let state, step = 0, filter = "", sending = false, editRevision = null;
function headers() {
  return {"X-Requirement":itemId || ""};
}
function node(tag, text, cls) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
function button(label, action) {
  const b = node("button", label);
  b.onclick = action;
  return b;
}
async function api(path, body) {
  const response = await fetch(path, {method: body ? "POST" : "GET", headers: {
    ...headers(), ...(body ? {"Content-Type":"application/json"} : {})
  }, body: body && JSON.stringify(body)});
  const value = await response.json();
  if (!response.ok) throw Error(value);
  return value;
}
function uploadData(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(",")[1]);
    reader.onerror = () => reject(Error("读取文件失败"));
    reader.readAsDataURL(file);
  });
}
function createEditor([id,title,desc,types]) {
  const box = node("article", undefined, "source");
  const tabs = node("div", undefined, "tabs");
  const file = node("input"), url = node("input"), drop = node("label", undefined, "drop");
  file.type = "file";
  file.accept = types || ".md,.txt,.docx,.pdf,.json,.yaml,.yml";
  file.setAttribute("aria-label", title + "文件");
  url.type = "url"; url.placeholder = "粘贴文档地址"; url.setAttribute("aria-label", title + "地址");
  const name = node("strong","选择文件或拖入此处");
  drop.append(name, node("small","单个文件最多 7 MiB"),file);
  const urlbox = node("div",undefined,"urlbox"); urlbox.append(url);
  const status = node("small",undefined,"muted");
  const clear = button("移除", () => {
    file.value = ""; url.value = ""; name.textContent = "选择文件或拖入此处";
    edit.removed = true; edit.dirty = true; controls();
  });
  clear.setAttribute("aria-label","移除"+title);
  const edit = {file,url,status,name,clear,type:"file",dirty:false,removed:false};
  editors[id] = edit;
  function switchTo(type, user) {
    if (user) edit.dirty = true;
    edit.type = type;
    drop.hidden = type !== "file"; urlbox.hidden = type !== "url";
    upload.classList.toggle("active", !drop.hidden); link.classList.toggle("active", !urlbox.hidden);
    upload.setAttribute("aria-pressed",String(!drop.hidden));
    link.setAttribute("aria-pressed",String(!urlbox.hidden));
    controls();
  }
  const upload = button("上传文件", () => switchTo("file",true));
  const link = button("文档地址", () => switchTo("url",true));
  edit.restore = item => {
    edit.removed = false;
    if (!item) {
      url.value = ""; name.textContent = "选择文件或拖入此处";
      return;
    }
    if (item.kind === "url") url.value = item.name;
    else name.textContent = item.name;
    switchTo(item.kind, false);
  };
  file.onchange = () => {edit.dirty=true; name.textContent=file.files[0]?.name || "选择文件或拖入此处"; controls();};
  url.oninput = () => { edit.dirty=true; controls(); };
  tabs.append(upload,link);
  const glyph = node("span",undefined,"glyph "+id);
  glyph.setAttribute("aria-hidden","true");
  box.append(glyph,node("h3",title),node("p",desc,"desc"),tabs,drop,urlbox,status,clear);
  $("sources").append(box); switchTo("file", false);
}
function ready(id) {
  const e = editors[id], saved = state?.materials[id];
  return e.type === "file" ? e.file.files.length || (!e.removed && saved?.kind === "file") :
    /^https?:\/\//i.test(e.url.value.trim());
}
function controls() {
  if (!state || !itemId || !state.steps) return;
  const busy = !!state.job || sending || state.stopped;
  const count = slots.filter(([id]) => ready(id)).length;
  const hasDescription = !!$("description").value.trim();
  const inputs = [];
  if (hasDescription) inputs.push("测试描述");
  if (count) inputs.push(count + " 项资料");
  $("count").textContent = inputs.length ? "已录入" + inputs.join("和") : "请填写描述或提供任一项资料";
  let invalidUrl = false;
  for (const [id] of slots) {
    const e = editors[id];
    const hasValue = e.type === "url" ? !!e.url.value.trim() : !!ready(id);
    e.clear.hidden = !hasValue;
    invalidUrl ||= hasValue && e.type === "url" && (!ready(id) || !e.url.validity.valid);
    const saved = state.materials[id];
    e.status.textContent = e.dirty ? (hasValue ? "待提交" : "未提供") :
      saved ? saved.status+" · "+saved.name : "选填";
  }
  const link = $("edit-link").value.trim();
  $("generate").disabled = busy || invalidUrl || (!hasDescription && !count && !link);
  const hasPlan = !!state.cases.length && !state.plan_stale;
  $("deliver").disabled = busy || !hasPlan || editRevision !== null;
  $("save").disabled = busy || (step === 0 && invalidUrl);
  $("execute").disabled = busy || !hasPlan || (step === 3 && !$("target").value.trim());
  $("fix").hidden = step !== 3 || !state.cases.some(c=>c.status==="fail");
  $("fix").disabled = busy || !hasPlan;
  $("stop").disabled = busy;
  $("detail").querySelectorAll("input,textarea,select,#sources button").forEach(el=>el.disabled=busy);
}
function cards() {
  const opened = new Set([...$("cases").querySelectorAll("details[open]")].map(el=>el.id));
  $("cases").replaceChildren(); $("summary").replaceChildren();
  for (const key of ["",...Object.keys(labels)]) {
    const count = state.cases.filter(c=>!key || c.status===key).length;
    const b = button((labels[key] || "全部")+" "+count,()=>{filter=key;cards();});
    b.setAttribute("aria-pressed",String(filter===key));
    if (filter===key) b.className="filtersel"; $("summary").append(b);
  }
  for (const c of state.cases.filter(c=>!filter || c.status===filter)) {
    const card = node("details",undefined,"case"); card.id=c.id; card.open=opened.has(c.id);
    const sum=node("summary");
    sum.append(node("span",labels[c.status],"badge "+c.status),node("b",c.title),node("span","　"+c.id+" · "+c.priority,"muted"),node("p","预期："+c.expected));
    const latest = [...c.history].reverse().find(r=>r.actual);
    if (latest && latest.status===c.status && ["fail","blocked"].includes(c.status)) {
      sum.append(node("p","实际："+latest.actual,"muted"));
      for (const issue of latest.issues || []) sum.append(node("p",issue.side+"："+issue.reason,"muted"));
    }
    for (const [key,title] of [["functional","功能"],["ui","UI"]]) {
      const status = c.checks?.[key]?.status || "pending";
      sum.append(node("span",title+" · "+labels[status],"badge "+status));
    }
    card.append(sum,node("p","前提："+c.precondition),node("p","UI 规则："+(c.ui || "待补充")));
    const steps=node("ol"); c.steps.forEach(t=>steps.append(node("li",t)));
    card.append(steps,node("p","出处："+c.sources,"muted"));
    for (const r of c.history.filter(r=>r.status!=="running")) {
      const record=node("div",undefined,"record");
      record.append(node("strong","任务 "+r.job+" · "+(labels[r.status] || "修复记录")),node("p",r.actual || r.note));
      if (r.checks) for (const [axis,item] of Object.entries(r.checks)) {
        record.append(node("p",(axis==="ui"?"UI":"功能")+" · "+labels[item.status]+"　"+item.evidence));
      }
      if (r.build) record.append(node("p","构建："+r.build,"muted"));
      if (r.evidence && !r.checks) record.append(node("p","证据："+r.evidence,"muted"));
      for (const issue of r.issues || []) record.append(node("p",issue.side+"："+issue.reason));
      for (const shot of r.screenshots || []) {
        const open = button(shot.label,async()=>{
          try {
            const res=await fetch("/evidence/"+shot.id,{headers:headers()});
            if(!res.ok)throw Error("截图读取失败");
            const img=node("img");img.alt=shot.label;img.className="capture";
            const url=URL.createObjectURL(await res.blob());
            img.onload=()=>URL.revokeObjectURL(url);img.src=url;
            $("captureTitle").textContent=shot.label;
            $("captureBody").replaceChildren(img);
            if (!$("captureDialog").open) $("captureDialog").showModal();
          }catch(err){$("error").textContent=err.message;}
        });
        record.append(open);
      }
      card.append(record);
    }
    $("cases").append(card);
  }
}
function makeFields(prefix,container) {
  for(const [key,title] of Object.entries(metaFields)){
    const label=node("label",title), field=node("input");
    field.id=prefix+"-"+key; field.required=["name","iteration"].includes(key);
    field.placeholder=fieldExamples[key];
    if (field.required) {
      const mark=node("span"," *","required-mark");
      mark.setAttribute("aria-hidden","true");
      label.append(mark);
    }
    if(key==="link")field.type="url";
    if(key==="iteration")field.setAttribute("list","iterations");
    label.append(field);container.append(label);
  }
}
function meta(prefix){
  return Object.fromEntries(Object.keys(metaFields).map(k=>[k,$(prefix+"-"+k).value.trim()]));
}
function openCreate(iteration=""){
  $("createForm").reset();$("create-iteration").value=iteration;
  $("createError").textContent="";$("createDialog").showModal();$("create-name").focus();
}
function home(){
  $("home").hidden=false;
  const groups=new Map();
  for(const item of [...state.items].sort((a,b)=>b.updated-a.updated)){
    if(!groups.has(item.meta.iteration))groups.set(item.meta.iteration,[]);
    groups.get(item.meta.iteration).push(item);
  }
  $("totals").textContent=groups.size+" 个迭代 · "+state.items.length+" 条需求";
  $("groups").replaceChildren(); $("iterations").replaceChildren();
  for(const [name,items] of groups){
    $("iterations").append(node("option",name));
    const group=node("section",undefined,"iteration"),head=node("div",undefined,"iterationHead");
    head.append(node("h2",name),button("＋ 新增需求",()=>openCreate(name)));
    const tiles=node("div",undefined,"tiles");
    for(const item of items){
      const tile=button("",()=>location.assign("/?item="+encodeURIComponent(item.id)));
      tile.className="tile";tile.append(node("strong",item.meta.name),node("span",item.meta.branch || "尚未设置需求分支","muted"));
      const rail=node("span",undefined,"rail");
      steps.forEach((title,i)=>{
        const cell=node("span",title),status=node("em",item.steps[i]);
        status.dataset.status=item.steps[i];cell.append(status);rail.append(cell);
      });
      tile.append(rail,node("small","更新于 "+new Date(item.updated*1000).toLocaleString(),"muted"));tiles.append(tile);
    }
    group.append(head,tiles);$("groups").append(group);
  }
  if(!groups.size){
    const empty=node("div",undefined,"empty");
    const graphic=node("div",undefined,"empty-art");
    graphic.setAttribute("aria-hidden","true");
    graphic.append(node("i"),node("i"),node("i"));
    empty.append(graphic,node("h2","还没有需求"),node("p","新增需求后，可在这里查看各迭代的交付进度。","muted"));
    $("groups").append(empty);
  }
}
function rules(){
  const expanded=new Set([...$("rules").querySelectorAll("details[open]")].map(el=>el.dataset.case));
  $("rules").replaceChildren();
  if(!state.cases.length)return;
  $("rules").append(node("h2","验收清单"));
  for(const c of state.cases){
    const box=node("details",undefined,"panel rule");
    box.dataset.case=c.id;box.open=expanded.has(c.id);
    box.append(node("summary",c.id+"　"+c.title),node("p",c.sources,"muted"));
    for(const [key,label] of [["expected","功能预期"],["ui","UI 规则"]]){
      const wrap=node("label",label), t=node("textarea");t.value=c[key] || "";
      t.dataset.case=c.id;t.dataset.key=key;wrap.append(t);box.append(wrap);
    }
    $("rules").append(box);
  }
}
function stageView(){
  $("detail").hidden=false;
  $("itemName").textContent=state.meta.name;
  $("context").textContent=[state.meta.iteration,state.meta.branch || "需求分支待设置"].join("　／　");
  $("steps").replaceChildren();
  steps.forEach((title,i)=>{
    const b=button("",()=>switchStage(i)),badge=node("small",state.steps[i].status);
    badge.dataset.status=state.steps[i].status;
    const text=node("span",title,"step-copy");
    text.append(badge);
    b.append(text);b.classList.toggle("active",step===i);
    if(step===i)b.setAttribute("aria-current","step");
    $("steps").append(b);
  });
  $("intake").hidden=step!==0;$("execution").hidden=![1,2].includes(step);
  $("suite").hidden=step!==3;$("environment").hidden=step===0;
  $("stageHeading").textContent=steps[step];
  $("stageHelp").textContent=step===1?"基于已解析的验收项在目标项目开发，预览地址和检查结果会记录在本步骤。":"在业务页核对操作、请求、响应与渲染结果，记录接口问题及其影响。";
  $("execute").textContent=["","执行开发","执行联调","启动冒烟"][step];
  $("status").replaceChildren();
  statuses.filter(v=>v!=="不适用" || step===2).forEach(v=>$("status").append(node("option",v)));
  $("status").value=state.steps[step].status;$("notes").value=state.steps[step].notes;
  for(const k of Object.keys(metaFields))$("edit-"+k).value=state.meta[k] || "";
  $("target").value=state.target;$("build").value=state.build;$("mode").value=state.mode;
  $("description").value=state.description;
  for(const [id] of slots){
    const e=editors[id];e.file.value="";e.dirty=false;e.restore(state.materials[id]);
  }
  $("history").replaceChildren();
  for(const entry of state.log.filter(r=>r.step===step).reverse()){
    $("history").append(node("p",new Date(entry.at*1000).toLocaleString()+" · "+entry.actor+" · "+entry.before+" → "+entry.status+"　"+entry.note,"muted"));
  }
  if(step===3)for(const archive of state.archives){
    const d=node("details");d.append(node("summary","历史用例 · 重新解析前（任务 "+archive.job+"）"));
    for(const c of archive.cases){
      d.append(node("p",c.id+" "+c.title+" · "+labels[c.status]));
      for(const r of c.history)d.append(node("p",r.actual || r.note || labels[r.status],"muted"));
    }
    $("history").append(d);
  }
  rules();cards();controls();
  if (step === 3) {
    const counts = state.cases.map(c=>c.status);
    const integration = state.integration_result;
    let verdict = "验收未完成";
    if (counts.includes("fail") || integration==="失败") verdict="不通过";
    else if (counts.length && counts.every(v=>v==="pass") && !state.plan_stale) {
      verdict = state.full_delivery && !["已完成","不适用"].includes(integration) ? "待验证接口" : "冒烟通过";
    }
    $("verdict").textContent=verdict;
    $("report").disabled=!state.cases.length;
  }
}
function switchStage(i){
  if(i===step)return;
  if(editRevision!==null && !confirm("放弃当前步骤尚未保存的修改？"))return;
  editRevision=null;step=i;stageView();
}
function render(next){
  if(state && next.revision<state.revision)return;
  const changed=!state || next.revision!==state.revision;
  state=next;
  $("project").textContent=next.project.split("/").pop();
  const online=Date.now()/1000-next.heartbeat<75;
  $("connection").textContent=next.stopped?"已结束":online?"AI 已连接":"等待 AI 连接";
  $("connection").dataset.online=String(online && !next.stopped);
  $("note").textContent=(next.plan_stale?"需求已变更，请重新解析。 ":"")+(next.notice || "")+(!online && next.job?" · 请在原聊天输入「继续本次交付」":"");
  if(!itemId){if(changed)home();return;}
  if(!state.steps){$("error").textContent="需求不存在，请返回首页";$("home").hidden=false;return;}
  if(changed && editRevision===null)stageView();
  if(editRevision!==null && editRevision!==state.revision)$("error").textContent="此需求在其他窗口已更新。请复制未保存内容，刷新后再编辑。";
  controls();
}
async function command(kind){
  if(!state || sending)return;
  const req={kind,id:itemId,revision:editRevision ?? state.revision,step};
  sending=true;controls();$("error").textContent="";
  try{
    if(kind!=="stop"){
      req.notes=$("notes").value;
      if(kind==="save" && $("status").value!==state.steps[step].status)req.status=$("status").value;
      if(step===0){
        req.meta=meta("edit");req.description=$("description").value.trim();req.materials={};
        for(const [id] of slots){
          const e=editors[id];
          if(!ready(id))req.materials[id]=null;
          else if(e.type==="url")req.materials[id]={kind:"url",name:e.url.value.trim()};
          else if(e.file.files[0]){
            const f=e.file.files[0];if(f.size>7*1024*1024)throw Error("单个文件上限为 7 MiB");
            req.materials[id]={kind:"file",name:f.name,data:await uploadData(f)};
          }
        }
        req.rules={};
        $("rules").querySelectorAll("textarea").forEach(t=>{
          const c=state.cases.find(c=>c.id===t.dataset.case);
          if(t.value!==c[t.dataset.key]){
            req.rules[c.id] ??= {expected:c.expected,ui:c.ui || ""};
            req.rules[c.id][t.dataset.key]=t.value;
          }
        });
      }else Object.assign(req,{target:$("target").value.trim(),build:$("build").value.trim(),mode:$("mode").value});
    }
    await api("/command",req);editRevision=null;
    if(kind==="stop"){state.stopped=true;$("note").textContent="工作台已结束";$("connection").textContent="已结束";$("connection").dataset.online="false";return;}
    if(kind==="deliver")step=1;
    state=null;render(await api("/state"));
  }catch(err){$("error").textContent=err.message;}
  finally{sending=false;controls();}
}
async function watch(){
  if(state?.stopped)return;
  try{
    const res=await fetch("/events",{headers:headers()});
    if(!res.ok) throw Error(await res.json());
    const reader=res.body.getReader(), decoder=new TextDecoder();
    let buffer="";
    while(true){
      const chunk=await reader.read();
      if(chunk.done) break;
      buffer+=decoder.decode(chunk.value,{stream:true});
      let split;
      while((split=buffer.indexOf("\n\n"))>=0){
        const message=buffer.slice(0,split);
        buffer=buffer.slice(split+2);
        if(message.startsWith("data: ")) render(JSON.parse(message.slice(6)));
      }
    }
  }catch(err){$("connection").textContent="连接中断";$("connection").dataset.online="false";$("error").textContent=err.message;}
  setTimeout(watch,1200);
}
function report(){
  const lines=["# "+state.meta.name+" · 验收报告","", "结论："+$("verdict").textContent,
    "目标："+state.target,"构建："+(state.build || "未记录"),"接口联调："+state.integration_result,""];
  for(const c of state.cases){
    lines.push("## "+c.id+" "+c.title,"","依据："+c.sources,"功能预期："+c.expected,"UI 规则："+(c.ui || ""));
    for(const [key,title] of [["functional","功能"],["ui","UI"]]){
      const result=c.checks?.[key];
      lines.push(title+"："+(result?labels[result.status]+"　"+result.evidence:"待验证"));
    }
    for(const r of c.history){
      if(r.issues)for(const i of r.issues)lines.push("任务 "+r.job+" · "+i.side+"："+i.reason);
      if(r.op==="repair")lines.push("修复记录："+r.note);
    }
    lines.push("");
  }
  const url=URL.createObjectURL(new Blob([lines.join("\n")],{type:"text/markdown;charset=utf-8"}));
  const a=node("a");a.href=url;a.download=state.meta.name+"-验收报告.md";a.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}
$("report").onclick=report;
$("closeCapture").onclick=()=>$("captureDialog").close();
makeFields("create",$("createFields"));makeFields("edit",$("editFields"));
slots.forEach(createEditor);
$("newItem").onclick=()=>openCreate();
$("cancel").onclick=()=>$("createDialog").close();
$("createForm").onsubmit=async e=>{
  e.preventDefault();const submit=e.submitter;
  if(submit){submit.disabled=true;submit.textContent="正在创建…";}
  try{
    const created=await api("/command",{kind:"create",meta:meta("create")});
    location.assign("/?item="+created.id);
  }catch(err){$("createError").textContent=err.message;}
  finally{if(submit){submit.disabled=false;submit.textContent="创建并进入";}}
};
$("back").onclick=()=>{if(editRevision===null || confirm("放弃尚未保存的修改并返回首页？")) location.assign("/");};
function dirty(){if(state && state.steps && !sending){editRevision ??= state.revision;controls();}}
$("detail").addEventListener("input",dirty);
$("sources").addEventListener("click",e=>{if(e.target.tagName==="BUTTON")dirty();});
for(const k of ["save","generate","deliver","fix","stop"])$(k).onclick=()=>command(k);
$("execute").onclick=()=>command(["","develop","integrate","run"][step]);
watch();
