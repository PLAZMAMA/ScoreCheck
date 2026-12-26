import assert from 'node:assert/strict';
import {choose, checkConnection, dispatch, finished, choice} from './opencode.mjs';
import { pythonTool, readOwn } from './tool.mjs';
import { execFileSync } from 'node:child_process';
import { mkdir, mkdtemp, readFile, realpath, writeFile, rm } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';

const fixture={id:'openai',methods:[{type:'oauth',id:'chatgpt-token-sharing',label:'Sign in with ChatGPT'}],
  connections:[{type:'credential',method:'oauth'}]};
const method=choose([fixture],'OpenAI').method;
assert.throws(()=>choose([{id:'google',name:'Google',methods:[{type:'key'}]}],'Google'));
assert.equal(choose([{id:'google-ultra',name:'Google AI Ultra',methods:[{id:'google-oauth',type:'oauth'}]}],'Google').method.id,'google-oauth');
assert.equal(choose([{id:'claude-agent',methods:[{id:'claude-login',type:'external'}]}],'Anthropic').method.id,'claude-login');
for(const invalid of [[],[{type:'env'}],[{type:'credential',method:'key'}],[...fixture.connections,{type:'env'}],[{type:'credential',method:'oauth',status:{status:'needs_auth'}}]]){
  assert.throws(()=>checkConnection({connections:invalid},method));
}
const dir=await mkdtemp(join(tmpdir(),'scorecheck-test-'));
try {
  const f=join(dir,'page.png');
  await writeFile(f,'test');
  const loc={directory:dir};
  let removed=0, prompts=0, lastPrompt;
  const vision={providerID:'openai',id:'vision',enabled:true,capabilities:{input:['image'],output:['text']}};
  const list=data=>({list:async()=>({data})});
  const api={integration:list([fixture]),provider:list([{id:'openai'}]),model:list([vision,{...vision,id:'other',enabled:false}]),
    session:{create:async({model,permissions})=>{assert.equal(permissions[0].effect,'deny');return {model,id:'local'}},
      prompt:async({files,text})=>{lastPrompt=text;prompts++;assert.equal(files[0].uri,'data:image/png;base64,dGVzdA==')},
      remove:async()=>removed++},
    experimental:{session:{wait:async()=>{}}},
    message:list([{type:'assistant',content:[{type:'reasoning',text:'ignored'},{type:'text',text:'<score/>'}]}])};
  const req={action:'generate',provider:'OpenAI',model:'openai/vision',files:[f],prompt:'test'};
  assert.deepEqual(await dispatch(api,loc,{...req,action:'models'}),['openai/vision']);
  assert.equal(await dispatch(api,loc,req),'<score/>');
  assert.match(lastPrompt,/Respond directly with XML/);
  await dispatch(api,loc,{...req,prompt:'ScoreCheck JSON\nRead one page.'});
  assert.match(lastPrompt,/Reply with JSON only/);
  assert.doesNotMatch(lastPrompt,/XML/);
  api.message=list([{type:'idle',error:{message:'mock error',status:503,retryAfterMs:1250}}]);
  await assert.rejects(dispatch(api,loc,req),{message:'mock error',providerStatus:503,retryAfter:1.25});
  assert.equal(removed,3);
  fixture.connections=[{type:'env'}];
  await assert.rejects(dispatch(api,loc,req),/environment/);
  assert.equal(prompts,3);
  console.log('Subscription routing, image handling, errors and cleanup passed.');
} finally {await rm(dir,{recursive:true,force:true})}

// All-provider discovery must expose auth choices without leaking provider settings.
const asList=data=>({list:async()=>({data})});
const integration={id:'hub',name:'Hub',methods:[{type:'key'},{type:'env',names:['HUB_KEY']}],connections:[{type:'credential',method:'key'}]};
const routes=[{id:'gateway',name:'Gateway',integrationID:'hub',settings:{secret:'never-export'}},{id:'disabled',activation:'disabled'}];
const model={id:'vendor/vision',providerID:'gateway',enabled:true,capabilities:{input:['image'],output:['text']}};
const sdk={integration:asList([integration]),provider:asList(routes),model:asList([
  model,{...model,id:'only-text',capabilities:{input:['text'],output:['text']}},
  {...model,providerID:'local'},{...model,providerID:'disabled'}
])};
const call=(action,provider='gateway',other={})=>dispatch(sdk,{}, {scope:'all',action,provider,...other});
const catalog=await call('catalog');
assert.equal(catalog.length,4);
assert.ok(!JSON.stringify(catalog).includes('never-export'));
assert.equal((await call('login')).authID,'hub');
assert.deepEqual(await call('models'),['gateway/vendor/vision']);
assert.deepEqual(await call('models','local'),['local/vendor/vision']);
await assert.rejects(call('models','disabled'),/disabled/);
await assert.rejects(call('generate','gateway',{model:'local/vendor/vision'}),/unavailable/);
await assert.rejects(call('generate','gateway',{model:'gateway/only-text'}),/unavailable/);
console.log('All-provider discovery, aliases, key access and model isolation passed.');

// A slow model outlasts one request: keep waiting, but not for ever, and report real errors at once.
let turns=0;
const slow=answerOn=>({experimental:{session:{wait:(_,{signal})=>new Promise((done,fail)=>{
  if(++turns===answerOn) return done('ready');
  const alive=setInterval(()=>{if(signal.aborted){clearInterval(alive);fail(Error('fetch failed'));}},1);
})}}});
assert.equal(await finished(slow(3),{},2000,20),'ready');
assert.equal(turns,3);
await assert.rejects(finished(slow(0),{},60,20),/fetch failed/);
turns=0;
await assert.rejects(finished({experimental:{session:{wait:async()=>{turns++;throw Error('gone');}}}},{},2000,20),/gone/);
assert.equal(turns,1);
console.log('Waiting for slow models passed.');

const efforts=[{providerID:'openai',id:'vision',variants:[{id:'high'},{id:'xhigh'}]}];
assert.deepEqual(choice(efforts,'openai/vision'),{id:'vision',providerID:'openai'});
assert.deepEqual(choice(efforts,'openai/vision#xhigh'),{id:'vision',providerID:'openai',variant:'xhigh'});
assert.equal(choice(efforts,'openai/other#xhigh'),undefined);
assert.throws(()=>choice(efforts,'openai/vision#extreme'),/Choices: high, xhigh/);
console.log('Effort selection passed.');

// The model's Python: useful inside its folder, blind outside it, and unable to pass a link off as its result.
if(process.platform==='darwin') {
  const root=await realpath(await mkdtemp(join(tmpdir(),'scorecheck-tool-')));
  try {
    const work=join(root,'work'), secret=join(root,'answer.musicxml');
    await mkdir(work);
    await writeFile(secret,'the answer');
    const [exe,...roots]=execFileSync('python3',['-c','import os,sys;print(sys.executable,*{os.path.realpath(p) for p in (sys.prefix,sys.base_prefix)},sep="\\n")'],{encoding:'utf8'}).trim().split('\n');
    if(roots.some(r=>r.startsWith('/opt/homebrew/'))) roots.push('/opt/homebrew/Cellar','/opt/homebrew/opt','/opt/homebrew/lib');
    const tool=pythonTool(work,{exe,roots},4000);
    const say=async code=>(await tool.handler({code})).content;
    assert.equal((await say('open("a.txt","w").write("kept"); print(6*7)'))[0].text.trim(),'42');
    assert.equal((await say('print(open("a.txt").read())'))[0].text.trim(),'kept');
    const blocked=[`open(${JSON.stringify(secret)}).read()`,`import os; os.listdir(${JSON.stringify(root)})`,
      `open(${JSON.stringify(join(root,'new'))},"w")`,`import os; os.link(${JSON.stringify(secret)},"hard")`,
      `import subprocess; subprocess.run(["/bin/cat",${JSON.stringify(secret)}],check=True)`,
      `import os; os.kill(${process.pid},0)`,'import socket; socket.create_connection(("127.0.0.1",9),2)'];
    for(const code of blocked) {
      const [{text}]=await say(code+'\nprint("ESCAPED")');
      assert.ok(!text.includes('ESCAPED') && !text.includes('the answer'),code);
      assert.match(text,/not permitted|non-zero exit/i,code);
    }
    await say(`import os; os.symlink(${JSON.stringify(secret)},"corrected.musicxml"); os.symlink(${JSON.stringify(secret)},"view.png")`)
      .then(content=>assert.equal(content.length,1));
    assert.equal(await readOwn(join(work,'corrected.musicxml')),null);
    const seen=await Promise.all([1,2].map(n=>say(`open("view.png","w").write("image ${n}")`)));
    assert.deepEqual(seen.map(c=>Buffer.from(c[2].data,'base64').toString()),['image 1','image 2']);
    assert.match((await say('import time; print("start",flush=True); time.sleep(60)'))[0].text,/start[^]*Stopped after 4 seconds/);
    assert.ok((await say('print("x"*50000)'))[0].text.length<20100);
    assert.match(await readFile(join(root,'work.log'),'utf8'),/print\(6\*7\)/);
    console.log('Python tool and sandbox passed.');
  } finally {await rm(root,{recursive:true,force:true})}
}
