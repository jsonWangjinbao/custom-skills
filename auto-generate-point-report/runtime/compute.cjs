/* Local execution boundary. Statistical functions are the pinned upstream bundle. */
const fs=require('node:fs'), path=require('node:path'), {createHash,randomUUID}=require('node:crypto');
const {DatabaseSync}=require('node:sqlite'), {createInterface}=require('node:readline');
const core=require('./analyzer.cjs');
const sha=x=>createHash('sha256').update(x).digest('hex');
function fileSha(file){const hash=createHash('sha256'),buffer=Buffer.alloc(1048576),fd=fs.openSync(file,'r');try{let n;while((n=fs.readSync(fd,buffer,0,buffer.length,null))>0)hash.update(buffer.subarray(0,n));}finally{fs.closeSync(fd);}return hash.digest('hex');}
const write=(p,v)=>{fs.writeFileSync(p+'.tmp',v,{mode:0o600});fs.renameSync(p+'.tmp',p);};
if(process.argv[2]==='capabilities') {
 const e={type:'click',name:'Synthetic',properties:{event_id:'fixture',event_code:'save',action_result:'success'},app:{env:'prod',name:'Synthetic',platform:'web'}};
 const other={...e,app:{...e.app,edition:'admin-web'}};
 if(!core.canonicalEqual(e,other)||core.canonicalEqual(e,{...other,properties:{...e.properties,action_result:'fail'}})||core.canonicalEqual(e,{...other,app:{...other.app,platform:'android'}}))throw Error('RUNTIME_DEDUPE_INVALID');
 console.log(JSON.stringify({sourcePolicies:['node-key-v2'],eventDedupePolicy:'semantic-app-v1',applicationBindingRequired:false,strictOrderType:true,topicIsBusinessBoundary:false,standalone:true,singleScan:true}));
} else main().catch(e=>{console.error(JSON.stringify({ok:false,error:e.code||(/^[A-Z_]+$/.test(e.message)?e.message:'LOCAL_COMPUTE_FAILED')}));process.exitCode=1;});
async function main(){
 const input=createInterface({input:process.stdin,crlfDelay:Infinity});
 let header,db,config,fixed,folder,dataset,part,skip=false,count=0,rowsRead=0,summaryExcluded=0,partSummary=0;
 const started=Date.now();
 for await(const line of input){
  if(header && Date.now()-started>header.seconds*1000)throw Error('LOCAL_TIME_BUDGET');
  const msg=JSON.parse(line);
  if(!header){
   header=msg;folder=header.out;fixed=header.fixed;dataset=header.dataset;
   config=core.restoreConfig(core.reportConfigToTracking(header.dictionary).config);
   core.assertConfiguredReportScope(header.dictionary,fixed);
   const file=path.join(folder,'canonical.sqlite');
   db=new DatabaseSync(file);fs.chmodSync(file,0o600);
   db.exec('PRAGMA journal_mode=DELETE; CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT);');
   const existing=db.prepare('SELECT value FROM meta WHERE key=?').get('dataset');
   if(existing && existing.value!==dataset)throw Error('CANONICAL_DATASET_MISMATCH');
   db.prepare('INSERT OR IGNORE INTO meta VALUES (?,?)').run('dataset',dataset);
   db.exec('CREATE TABLE IF NOT EXISTS events(key TEXT PRIMARY KEY,event TEXT,ts INTEGER,source TEXT); CREATE TABLE IF NOT EXISTS parts(name TEXT PRIMARY KEY,sha TEXT); CREATE TABLE IF NOT EXISTS evidence_rows(part TEXT,idx INTEGER,row TEXT,PRIMARY KEY(part,idx));');
   continue;
  }
  if(msg.part){
   part=msg.part;count=0;const old=db.prepare('SELECT sha FROM parts WHERE name=?').get(part.file);
   if(old && old.sha!==part.sha256)throw Error('CANONICAL_PART_MISMATCH');
   skip=!!old;if(!skip)db.exec('BEGIN IMMEDIATE');
   // 续跑跳过已入库分片时，汇总事件排除数从同一事务写入的 meta 取回，保证首跑与续跑统计一致。
   else summaryExcluded+=Number(db.prepare('SELECT value FROM meta WHERE key=?').get('summaryExcluded:'+part.file)?.value||0);
   partSummary=0;continue;
  }
  if(msg.endPart){if(!skip){db.prepare('INSERT INTO parts VALUES (?,?)').run(part.file,part.sha256);db.prepare('INSERT OR REPLACE INTO meta VALUES (?,?)').run('summaryExcluded:'+part.file,String(partSummary));db.exec('COMMIT');}continue;}
  rowsRead++;const index=count++;if(skip)continue;
  const raw=msg.row;
  const user={};
  for(const name of ['user_id','name','store_id','store_name','company_name']){
   const value=raw['canonical_user_'+name];if(value!==undefined&&value!==null&&value!=='null')user[name]=JSON.parse(value);
  }
  const mapped=core.mapRowToEvent({...raw,time:raw.timestamp,app:raw.canonical_app,user:JSON.stringify(user)},header.scope.fields);
  if(!mapped)throw Error('SOURCE_EVENT_CODE_MISSING');
  if(!Number.isSafeInteger(mapped.timestamp))throw Error('INVALID_SOURCE_TIME');
  mapped.sourceRef={kind:'sls',key:JSON.stringify([part.file,index])};
  // chain_summary 是任务链汇总事件，看板取数（queryExecution/collectEvents）按 matchesAnalysisTarget 过滤掉；
  // 这里同口径跳过并计数，仅在其 order_type 仍属本节点时放行，其余不符范围的事件照旧报错。
  if(mapped.properties?.event_code==='chain_summary'&&fixed.orderTypes?.includes(mapped.properties.order_type)){summaryExcluded++;partSummary++;continue;}
  if(!core.matchesAnalysisTarget(mapped,fixed))throw Error('REPORT_SOURCE_SCOPE_MISMATCH');
  const event=core.projectEvent(mapped,'metrics'),key=core.identityOf(event,header.fingerprint);
  const old=db.prepare('SELECT event FROM events WHERE key=?').get(key);
  if(old){if(!core.canonicalEqual(JSON.parse(old.event),event))throw Object.assign(Error('EVENT_ID_CONFLICT'),{code:'EVENT_ID_CONFLICT'});}
  else db.prepare('INSERT INTO events VALUES (?,?,?,?)').run(key,JSON.stringify(event),event.timestamp,event.sourceRef.key);
  const row=Object.fromEntries(Object.entries(raw).filter(([k])=>!k.startsWith('b_')&&!k.startsWith('canonical_')));
  for(const [k,v] of Object.entries(mapped.properties||{})) row['b_'+k]=typeof v==='object'&&v!==null?JSON.stringify(v):v;
  db.prepare('INSERT INTO evidence_rows VALUES (?,?,?)').run(part.file,index,JSON.stringify(row));
 }
 if(!header)throw Error('LOCAL_INPUT_REQUIRED');
 const events=[];
 for(const row of db.prepare('SELECT event FROM events ORDER BY ts,source').iterate()){
  if(process.memoryUsage().rss>header.memoryMb*1048576)throw Error('LOCAL_MEMORY_PRESSURE');
  events.push(JSON.parse(row.event));
 }
 const {summary,bytes,traceOutcomes}=core.analyzeEvents(events,config,fixed);
 db.close();
 const warnings=['本机使用随 skill 分发的共享分析核心；未验证采集端完整性或迟到事件。','任务链是当前节点的事件片段，不能直接推断单据最终结局或真实积压。'];
 if(header.scope.step)warnings.push('核心指标为整节点口径，专项证据按所选环节筛选，两者分母不可混用。');
 if(summaryExcluded)warnings.push('已按看板口径排除 '+summaryExcluded+' 条任务链汇总事件（chain_summary），不计入事件与证据。');
 const kpi={complete:true,fingerprint:header.fingerprint,computeRunId:randomUUID(),source:'local-compute',analyzerVersion:core.ANALYZER_VERSION,
  analyzerDigest:sha(fs.readFileSync(path.join(__dirname,'analyzer.cjs'))),configFingerprint:header.scope.configFingerprint,
  configRetrievedAt:header.dictionary.retrievedAt||null,generatedAt:new Date().toISOString(),scope:fixed,
  quality:{complete:true,source:'sls',coverage:[{from:fixed.from,to:fixed.to,complete:true}],warnings,componentStatus:{business:'ready',compare:'unsupported',pageStats:'unsupported',jsErrors:'unsupported'}},
  summary,traceOutcomes,stats:{eventsRead:rowsRead,eventsUnique:events.length,duplicatesAbsorbed:rowsRead-summaryExcluded-events.length,summaryEventsExcluded:summaryExcluded,runs:1,checkpoints:header.parts,parts:header.parts,peakRssMb:Math.round(process.resourceUsage().maxRSS/1024),summaryBytes:bytes,seconds:(Date.now()-started)/1000},
  runtimeMode:'standalone-v1',collectionTimePolicy:header.collectionTimePolicy,timeCoverage:header.timeCoverage,
  runtimeEvidenceDigest:fileSha(path.join(folder,'canonical.sqlite')),datasetDigest:dataset,warnings};
 const payload=JSON.stringify(kpi);write(path.join(folder,'kpi.json'),payload);write(path.join(folder,'kpi.sha256'),sha(payload));
 console.log(JSON.stringify({ok:true,data:{events:events.length,duplicates:rowsRead-summaryExcluded-events.length,summaryEventsExcluded:summaryExcluded,source:'local-compute'}}));
}
