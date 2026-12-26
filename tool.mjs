// One tool for the model: Python in a macOS sandbox that can reach only its work folder.
import { spawn } from 'node:child_process';
import { constants } from 'node:fs';
import { appendFile, open, readdir, rm } from 'node:fs/promises';
import { join } from 'node:path';

const LIMIT=20000, VIEWS=6;

// Python itself is readable, nothing else of the user's. No network, no other processes.
const profile=(work,roots)=>`(version 1)
(deny default)
(allow process-exec process-fork sysctl-read file-read-metadata)
(allow file-read* (literal "/") (literal "/dev/null") (literal "/dev/urandom")
  (subpath "/System") (subpath "/usr/lib") (subpath "/usr/share") ${roots.map(r=>`(subpath ${JSON.stringify(r)})`).join(' ')})
(allow file-write-data (literal "/dev/null"))
(allow file-read* file-write* (subpath ${JSON.stringify(work)}))`;

// The model controls this folder, so never follow a link out of it.
export async function readOwn(path) {
  const file=await open(path,constants.O_RDONLY|constants.O_NOFOLLOW|constants.O_NONBLOCK).catch(()=>null);
  if(!file) return null;
  try {
    const info=await file.stat();
    return info.isFile() && info.nlink===1 && info.size<2e7 ? await file.readFile() : null;
  } finally { await file.close(); }
}

function run(work, python, code, timeout) {
  return new Promise((done,fail)=>{
    const child=spawn('/usr/bin/sandbox-exec',['-p',profile(work,python.roots),python.exe,'-I','-'],
      {cwd:work,detached:true,env:{PATH:'/usr/bin:/bin',HOME:work,TMPDIR:work,LC_ALL:'en_US.UTF-8'}});
    let out='';
    const add=chunk=>{ if(out.length<=LIMIT) out+=chunk; };
    child.stdout.setEncoding('utf8').on('data',add);
    child.stderr.setEncoding('utf8').on('data',add);
    const stop=()=>{ try { process.kill(-child.pid,'SIGKILL'); } catch {} };
    const timer=setTimeout(()=>{ add(`\nStopped after ${timeout/1000} seconds.`); stop(); },timeout);
    child.on('error',error=>{ clearTimeout(timer); fail(error); });
    child.on('exit',stop);  // nothing it started may outlive the call
    child.on('close',()=>{ clearTimeout(timer); done(out.length>LIMIT ? out.slice(0,LIMIT)+'\n[output cut]' : out); });
    child.stdin.on('error',()=>{});
    child.stdin.end(code);
  });
}

export function pythonTool(work, python, timeout=120000) {
  let queue=Promise.resolve();
  async function call({code}) {
    const text=await run(work,python,String(code),timeout);
    await appendFile(join(work,'..',`${work.split('/').pop()}.log`),`>>> code\n${code}\n>>> output\n${text}\n\n`);
    const content=[{type:'text',text:text || '(no output)'}];
    const views=(await readdir(work)).filter(n=>/^view.*\.png$/i.test(n)).sort();
    for(const name of views.slice(0,VIEWS)) {
      const data=await readOwn(join(work,name));
      if(data) content.push({type:'text',text:name},{type:'image',data:data.toString('base64'),mimeType:'image/png'});
    }
    if(views.length>VIEWS) content.push({type:'text',text:`Only the first ${VIEWS} of ${views.length} views are shown.`});
    for(const name of views) await rm(join(work,name),{recursive:true,force:true});
    return {content};
  }
  return {
    name:'python',
    description:`Run a Python 3 program in your work folder and get its output. Pillow and lxml are installed, and numpy usually is. Files stay between calls, variables do not. No network. ${timeout/1000} seconds per call. Images saved as view*.png are shown to you (at most ${VIEWS} per call) and then deleted.`,
    inputSchema:{properties:{code:{type:'string',description:'The complete program. Use print for output.'}},required:['code']},
    // One at a time, so parallel calls cannot mix up their views.
    handler:args=>{ const result=queue.then(()=>call(args)); queue=result.catch(()=>{}); return result; }
  };
}
