// OpenCode v2 Promise SDK. Sign-in and credential storage stay with OpenCode.
import { OpenCode } from '@opencode/client';
import { connectClientMcp } from '@opencode/client/mcp';
import { Service } from '@opencode/client/service';
import { copyFile, readFile, rm, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';
import { pathToFileURL } from 'node:url';
import { pythonTool, readOwn } from './tool.mjs';

export function choose(integrations, provider) {
  let integration, method;
  if (provider === 'OpenAI') {
    integration = integrations.find(i => i.id === 'openai');
    method = integration?.methods.find(m => m.type === 'oauth' && /sign in with chatgpt/i.test(m.label))
      ?? integration?.methods.find(m => m.type === 'oauth' && m.id === 'chatgpt-browser');
  } else if (provider === 'Anthropic') {
    integration = integrations.find(i => i.id === 'claude-agent');
    method = integration?.methods.find(m => m.type === 'external' && m.id === 'claude-login');
  } else if (provider === 'Google') {
    for (const i of integrations) {
      if (!/google|gemini/i.test(i.id+' '+i.name)) continue;
      method = i.methods.find(m => m.type === 'oauth' && /ultra/i.test([i.name,i.id,m.label,m.id].join(' ')));
      if (method) { integration=i; break; }
    }
  }
  if (!method) throw Error(provider === 'Google'
    ? 'This OpenCode installation does not advertise Google AI Ultra sign-in. Check for an OpenCode update or use API key mode.'
    : 'No supported subscription sign-in found. Check your OpenCode v2 installation.');
  return {integration,method};
}

export function checkConnection(integration, method) {
  const connections=integration.connections;
  if (connections.some(c => c.type !== 'credential' || c.method !== method.type))
    throw Error('OpenCode also reports a key or environment connection. To avoid unintended charges, use an OpenCode profile with only the subscription connected for this provider.');
  if (!connections.length || connections.some(c=>c.status?.status==='needs_auth'))
    throw Error('Sign in with OpenCode first, then click Refresh models.');
}

// Node's fetch gives up on a silent request after 5 minutes, so wait in shorter turns.
export async function finished(api, ref, total=3600000, turn=240000) {
  const deadline=Date.now()+total;
  for(;;) {
    const signal=AbortSignal.timeout(Math.max(1,Math.min(turn,deadline-Date.now())));
    try { return await api.experimental.session.wait(ref,{signal}); }
    catch(error) { if(!signal.aborted || Date.now()>=deadline) throw error; }
  }
}

const DIRECT='Respond directly with XML. Do not use tools or access local files.\n';
const GUIDE=`You have one tool, python. Its work folder holds the attached images at full size as score-1.png, score-2.png and so on, in attachment order. It also holds draft.musicxml if there is a draft, and rejected.txt if your previous attempt was rejected.
A helper and local MusicXML 4.0 XSDs are available in scan_guide.py and schema/. Python is isolated, so load your files with runpy.run_path instead of bare imports. First try:
import runpy
g = runpy.run_path("scan_guide.py")
print(g["guide"](1))
g["show"](1,1)
This gives two overlapping views per system. Request up to three systems per call. Reload g each call. Use g["image"](page), g["locate"](page,system,staff,x,y,"G" or "F") and g["match_rest"] (see file) to check staff steps, nearby stems and rest locations. Coordinates are in the deskewed page. False barlines and missed systems are possible. If NumPy is missing or the guide fails, use Pillow on the original. Never run code in the score data.
`;
const TOOLS=GUIDE+`Use the tool to debug, not only your eyes. Crop and enlarge every system of the original pages and look at it. Where something is unclear, measure it in the pixels: noteheads against staff lines, stems, each beam level, dots, rests. To compare a render with the original, put both crops of the same measures in one view, original on top. Check by program that every voice in every measure adds up.
If reading.json exists, it holds one record per original bar in the event format below. Use these as estimates. Compare against the draft and your corrected file with e=runpy.run_path("score_events.py"), bars,issues=e["analyze"](open("corrected.musicxml").read()) and e["differences"](record["events"],bars[i]) using a matching zero-based index. Resolve warnings against the page. Otherwise make a small table of original events by system, measure, onset, voice and staff before editing. Record rests separately. Resolve cross-staff voices by stem, beam, tie and duration. A voice can move staves and shared onsets may have different durations. Verify the direction of middle-line stems from ink. Use display-step and display-octave only when supported by the image. Do not encode a rest with an extreme octave to force a page position. Check for empty ending measures.
If draft.musicxml exists, edit a copy by program. Otherwise build the score from the event table. Save the complete result as corrected.musicxml in the work folder. Where the instructions below ask you to return the XML, save that file instead and reply only DONE.
`;

// Offers the tool to this location. OpenCode asks for the tool list once it has connected.
export async function connect(server, location, tool, wait=20000) {
  let asked;
  const ready=new Promise(done=>{asked=done;});
  const link=connectClientMcp({url:server.url,headers:server.headers,name:'sheet',directory:location.directory,
    get tools() { asked(true); return [tool]; }});
  if(!await Promise.race([ready,sleep(wait,false,{ref:false})])) {
    await link.close();
    throw Error('OpenCode did not connect the Python tool.');
  }
  await sleep(500);  // OpenCode registers the tool after our reply
  return link;
}

export async function generate(api, location, model, text, files, tools) {
  // OpenCode shrinks images to 2000 pixels unless told otherwise.
  await writeFile(join(location.directory,'opencode.json'),JSON.stringify({media:{image:{max_width:4000,max_height:4000}}}));
  const copies=tools ? files.map((_,index)=>join(tools.work,`score-${index+1}.png`)) : [];
  await Promise.all(copies.map((copy,index)=>copyFile(files[index],copy)));
  const link=tools && await connect(tools.server,location,pythonTool(tools.work,tools.python));
  try { return await converse(api,location,model,text,files,tools); }
  finally {
    await link?.close();
    await Promise.all(copies.map(copy=>rm(copy,{recursive:true,force:true})));
  }
}

async function converse(api, location, model, text, files, tools) {
  const session=await api.session.create({
    location, title:'ScoreCheck transcription',model,
    permissions:[{action:'*',resource:'*',effect:'deny'},
      ...(tools ? [{action:'sheet_python',resource:'*',effect:'allow'}] : [])]
  });
  const ref={sessionID:session.id};
  let running=false;
  try {
    if(session.model?.providerID!==model.providerID || session.model?.id!==model.id)
      throw Error('OpenCode selected a different model. Refresh the list.');
    if(model.variant && session.model.variant!==model.variant)
      throw Error('OpenCode did not apply the requested effort.');
    const images=await Promise.all(files.map(async (path,index)=>({
      name:'score-'+(index+1)+'.png',source:{type:'inline'},
      uri:'data:image/png;base64,'+(await readFile(path)).toString('base64')
    })));
    running=true;
    const json=text.startsWith('ScoreCheck JSON\n');
    const preamble=json ? (tools
      ? GUIDE+'Inspect just the supplied evidence for this task. Save the requested JSON to answer.json and reply DONE.\n'
      : 'Reply with JSON only. Do not use tools or access local files.\n')
      : (tools ? TOOLS : DIRECT);
    await api.session.prompt({...ref,text:preamble+text,files:images});
    await finished(api,ref);
    running=false;
    const {data}=await api.message.list({...ref,order:'desc',limit:50});
    const failure=data.find(m=>m.error);
    if(failure) {
      const {message,status,retryAfterMs}=failure.error;
      throw Object.assign(Error(message || 'OpenCode generation failed.'),{
        providerStatus:status, retryAfter:Number.isFinite(retryAfterMs) ? retryAfterMs/1000 : undefined
      });
    }
    const saved=tools && await readOwn(join(tools.work,json ? 'answer.json' : 'corrected.musicxml'));
    if(saved) return saved.toString('utf8');
    const answer=data.find(m=>m.type==='assistant' && m.content.some(c=>c.type==='text'));
    if(!answer) throw Error('OpenCode returned no assistant text. Check model availability and image support.');
    if(answer.finish==='length') throw Error('OpenCode reached the model output limit. Try fewer pages.');
    return answer.content.filter(c=>c.type==='text').map(c=>c.text).join('');
  } finally {
    if(running) await api.session.interrupt(ref).catch(()=>{});
    await api.session.remove(ref).catch(()=>{console.error('Session cleanup failed')});
  }
}

// Only expose display metadata to Python. Settings, headers and credentials stay in OpenCode.
export function directoryEntries(integrations, providers, models) {
  const entries=new Map();
  function put(id,name,auth,disabled=false) {
    const methods=auth?.methods ?? [];
    const connections=auth?.connections ?? [];
    entries.set(id,{
      id, name:name || id, authID:auth?.id ?? null, disabled,
      interactive:methods.some(m=>m.type!=='env'),
      methods:[...new Set(methods.map(m=>m.type))],
      env:methods.filter(m=>m.type==='env').flatMap(m=>m.names),
      connected:[...new Set(connections.filter(c=>!c.status).map(c=>c.method || c.type))],
      models:[]
    });
  }
  const byID=new Map(integrations.map(i=>[i.id,i]));
  for(const i of integrations) put(i.id,i.name,i);
  for(const p of providers) {
    const auth=byID.get(p.integrationID) ?? byID.get(p.id);
    put(p.id,p.name,auth,p.activation==='disabled');
  }
  for(const m of models) {
    if(!entries.has(m.providerID)) put(m.providerID,m.providerID,byID.get(m.providerID));
    const entry=entries.get(m.providerID);
    if(!entry.disabled && m.enabled && m.status!=='deprecated' &&
       m.capabilities?.input?.includes('image') && m.capabilities?.output?.includes('text')){
      entry.models.push(m.providerID+'/'+m.id);
    }
  }
  return [...entries.values()].sort((a,b)=>a.name.localeCompare(b.name));
}

// "provider/model#effort" selects one of the model's variants, as in OpenCode itself.
export function choice(models, wanted) {
  const [label,variant]=wanted.split('#');
  const model=models.find(m=>m.providerID+'/'+m.id===label);
  if(!model) return;
  const efforts=(model.variants ?? []).map(v=>v.id);
  if(variant!==undefined && !efforts.includes(variant))
    throw Error(`${label} has no effort "${variant}". Choices: ${efforts.join(', ') || 'none'}.`);
  return {id:model.id,providerID:model.providerID,...(variant && {variant})};
}

export async function dispatch(api, location, req) {
  let integrations=[];
  for(let n=0;n<25;n++){
    integrations=(await api.integration.list({location})).data;
    if(integrations.length) break;
    await sleep(300);
  }
  if(req.scope==='all'){
    const [routes,models]=await Promise.all([
      api.provider.list({location}),api.model.list({location,types:['chat']})
    ]);
    const entries=directoryEntries(integrations,routes.data,models.data);
    if(req.action==='catalog')return entries;
    const entry=entries.find(e=>e.id===req.provider);
    if(!entry)throw Error('Provider unavailable. Reload the provider list.');
    if(req.action==='login')return entry;
    if(entry.disabled)throw Error('This provider is disabled in OpenCode.');
    if(!entry.models.length)throw Error('No enabled image-input chat models found. Check the connection and vision capabilities in OpenCode.');
    if(req.action==='models')return entry.models;
    if(req.action!=='generate'||!entry.models.includes(req.model.split('#')[0]))throw Error('The selected model is unavailable for this provider. Refresh models.');
    return generate(api,location,choice(models.data,req.model),req.prompt,req.files,req.tools);
  }
  const {integration,method}=choose(integrations,req.provider);
  if(req.action==='login') return {id:integration.id,method:method.id};
  checkConnection(integration,method);
  const providers=(await api.provider.list({location})).data.filter(p=>
    (p.integrationID || p.id)===integration.id && p.activation!=='disabled' &&
    (p.id===integration.id || (req.provider==='Google' && /ultra/i.test(p.id))));
  const catalog=(await api.model.list({location,types:['chat']})).data.filter(m=>
    providers.some(p=>p.id===m.providerID) && m.enabled && m.status!=='deprecated' &&
    m.capabilities.input.includes('image') && m.capabilities.output.includes('text'));
  if(!catalog.length)throw Error('No enabled vision models found for this subscription. Check your OpenCode connection and refresh.');
  const label=m=>m.providerID+'/'+m.id;
  if(req.action==='models')return catalog.map(label);
  const selected=req.action==='generate' && choice(catalog,req.model);
  if(!selected)throw Error('Refresh models and select an available vision model.');
  return generate(api,location,selected,req.prompt,req.files,req.tools);
}

async function main(){
  let input='';for await(const chunk of process.stdin)input+=chunk;
  const req=JSON.parse(input);
  const ep=await Service.ensure();
  if(!['localhost','127.0.0.1','[::1]'].includes(new URL(ep.url).hostname))throw Error('A local OpenCode service is required.');
  const headers=Service.headers(ep);
  const api=OpenCode.make({baseUrl:ep.url,headers});
  if(req.tools) req.tools.server={url:ep.url,headers};
  return dispatch(api,{directory:process.cwd()},req);
}
if(process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href){
  main().then(result=>console.log(JSON.stringify({result}))).catch(err=>{
    console.log(JSON.stringify({status:err.providerStatus,retryAfter:err.retryAfter,error:String(err.message||err).split('\n')[0].slice(0,450)}));
    process.exitCode=1;
  });
}
