"use strict";
const el = id => document.getElementById(id);
let token, attempt, recording, busy = false, clips = {};
async function api(op, data={}) {
  const res = await fetch("/"+op, {method:"POST", headers:{"Content-Type":"application/json"},
    body:JSON.stringify({...data,token})});
  const result = await res.json();
  if (!res.ok) throw Error(result.error || "Request failed");
  return result;
}
function show(error) { el("msg").textContent = error.message || error; }
function clearSamples() {
  clips = {};
  el("first").textContent="Record sample 1";
  el("second").textContent="Record sample 2";
}
for (const id of ["name","pin","words"]) el(id).oninput=clearSamples;
async function refresh() {
  const data=await api("list");
  el("names").replaceChildren(...data.names.map(n=>new Option(n,n)));
  el("start").disabled=!data.names.length;
  el("phrase").hidden=!data.phrase;
  if (!data.names.length) document.querySelector("details").open=true;
}
async function poll() {
  const current=token;
  el("lock").disabled=!current;
  if (!current) {
    el("verify").disabled=true;
    el("state").textContent="";
    return;
  }
  const s=await api("status");
  if (current!==token) return;
  attempt=s.attempt;
  el("verify").disabled=!s.ready;
  el("state").textContent=s.unlocked?"Unlocked":s.ready?"Say your phrase.":"Enter your PIN on the board.";
}
async function capture(button) {
  const ctx=new AudioContext();
  let stream, timer;
  const label=button.textContent;
  try {
    await ctx.resume();
    stream=await navigator.mediaDevices.getUserMedia({audio:true});
    const rec=new MediaRecorder(stream), chunks=[];
    rec.ondataavailable=e=>chunks.push(e.data);
    await new Promise((resolve,reject)=>{
      rec.onstop=resolve;
      rec.onerror=()=>reject(Error("Recording failed"));
      rec.start();
      button.textContent="Stop recording";
      recording=()=>{if(rec.state==="recording") rec.stop();};
      timer=setTimeout(recording,5000);
    });
    const source=await ctx.decodeAudioData(await new Blob(chunks).arrayBuffer());
    const offline=new OfflineAudioContext(1,Math.min(80000,Math.round(source.duration*16000)),16000);
    const node=offline.createBufferSource();
    node.buffer=source;
    node.connect(offline.destination);
    node.start();
    const samples=(await offline.startRendering()).getChannelData(0);
    if(samples.length<8000) throw Error("Record at least half a second.");
    let bytes="";
    for(const x of samples) {
      const v=Math.round(Math.max(-1,Math.min(1,x))*32767);
      bytes+=String.fromCharCode(v&255,(v>>8)&255);
    }
    return btoa(bytes);
  } finally {
    clearTimeout(timer);
    recording=null;
    stream?.getTracks().forEach(t=>t.stop());
    button.textContent=label;
    await ctx.close();
  }
}
async function action(id) {
  if(id==="start") {
    token=(await api("select",{name:el("names").value})).token;
    document.querySelector("details").open=false;
  } else if(id==="lock") {
    await api("lock"); token=null; show("Locked.");
  } else if(id==="verify") {
    const tag=attempt;
    const first=await capture(el(id));
    show("Checking voice…");
    show((await api("voice",{first,attempt:tag})).message);
  } else if(id==="first" || id==="second") {
    clips[id]=await capture(el(id));
    el(id).textContent="Retake sample "+(id==="first"?1:2);
  } else {
    const name=el("name").value.trim();
    if(id!=="delete" && !(clips.first && clips.second)) throw Error("Record both samples.");
    if(id!=="create" && !confirm(id+" profile "+name+"?")) return;
    const result=await api(id,{name,password:el("password").value,pin:el("pin").value,
      words:el("words").value,...clips});
    token=null; clearSamples();
    for(const k of ["password","pin","words","name"]) el(k).value="";
    show(result.message); await refresh();
  }
}
for(const b of document.querySelectorAll("button")) b.onclick=async()=>{
  if(busy) return recording?.();
  busy=true; show("");
  const inputs=document.querySelectorAll("input,select");
  inputs.forEach(i=>i.disabled=true);
  try { await action(b.id); }
  catch(e) { show(e); }
  finally {
    inputs.forEach(i=>i.disabled=false);
    busy=false;
    poll().catch(expire);
  }
};
function expire(e) { token=null; poll(); show(e); }
setInterval(()=>{if(!busy && token) poll().catch(expire);},1500);
refresh().catch(show);
