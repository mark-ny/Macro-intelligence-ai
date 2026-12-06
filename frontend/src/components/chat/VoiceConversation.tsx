"use client";
import {useEffect,useRef,useState} from "react";
import {Mic,MicOff,Volume2,Square,Headphones,Radio} from "lucide-react";
import {createClient} from "@/lib/supabase/client";
const BASE=process.env.NEXT_PUBLIC_API_URL??"http://localhost:8000";
const MAX_BYTES=240000,MAX_MS=20000,MAX_TURNS=5;
type Phase="idle"|"permission"|"listening"|"transcribing"|"thinking"|"speaking";
type Props={loading:boolean;lastReply:string;getReply:(userId:string)=>Promise<string>;onActive:(active:boolean)=>void;ask:(text:string,signal:AbortSignal,userId:string)=>Promise<string|undefined>};
type Controls={finish:()=>void};
const statusText:Record<Phase,string>={idle:"Ready to talk",permission:"Waiting for microphone permission",listening:"Listening…",transcribing:"Converting speech to text…",thinking:"Researching your question…",speaking:"Speaking…"};
function plain(text:string){return text.replace(/\[([^\]]+)\]\(https?:\/\/[^)]+\)/g,"$1").replace(/https?:\/\/\S+/g,"").replace(/[*`#_|~]/g," ").replace(/\s+/g," ").trim()}
function stopTracks(stream:MediaStream){for(const track of stream.getTracks())track.stop()}
function record(signal:AbortSignal,controls:React.MutableRefObject<Controls|null>,setPhase:(phase:Phase)=>void):Promise<Blob>{
 return new Promise((resolve,reject)=>{
  let stream:MediaStream|null=null,recorder:MediaRecorder|null=null,ctx:AudioContext|null=null,interval:number|undefined,timer:number|undefined,done=false,total=0;
  const chunks:Blob[]=[];
  const clean=()=>{if(timer!==undefined)clearTimeout(timer);if(interval!==undefined)clearInterval(interval);signal.removeEventListener("abort",cancel);controls.current=null;if(stream)stopTracks(stream);if(ctx)void ctx.close().catch(()=>{});};
  const fail=(error:Error)=>{if(done)return;done=true;if(recorder&&recorder.state!=="inactive")try{recorder.stop()}catch{}clean();reject(error)};
  const cancel=()=>fail(new DOMException("Voice cancelled","AbortError"));
  const finish=()=>{if(done||!recorder||recorder.state==="inactive")return;try{recorder.stop()}catch{fail(Error("Microphone recording could not finish."))}};
  signal.addEventListener("abort",cancel,{once:true});
  void (async()=>{try{
   if(signal.aborted){cancel();return}
   if(!navigator.mediaDevices?.getUserMedia||typeof MediaRecorder==="undefined")throw Error("Microphone recording is unavailable in this browser. Use HTTPS and a supported browser.");
   const mime=["audio/ogg;codecs=opus","audio/webm;codecs=opus","audio/webm"].find(x=>MediaRecorder.isTypeSupported(x));
   if(!mime)throw Error("This browser cannot record supported Ogg or WebM audio.");
   setPhase("permission");stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true,channelCount:1}});
   if(done||signal.aborted){stopTracks(stream);return}
   recorder=new MediaRecorder(stream,{mimeType:mime,audioBitsPerSecond:48000});
   const started=performance.now();let voiced=false,lastSound=started,automatic=false,voiceFrames=0;
   recorder.ondataavailable=e=>{if(done||!e.data.size)return;total+=e.data.size;if(total>MAX_BYTES){fail(Error("Recording exceeds the size limit. Try a shorter question."));return}chunks.push(e.data)};
   recorder.onerror=()=>fail(Error("Microphone recording failed."));
   recorder.onstop=()=>{
    if(done)return;const elapsed=performance.now()-started;
    if(!chunks.length||elapsed<500||automatic&&!voiced){fail(Error("No clear speech detected. Try again or use the text box."));return}
    done=true;const blob=new Blob(chunks,{type:recorder?.mimeType||mime});clean();resolve(blob)
   };
   controls.current={finish};recorder.start(250);setPhase("listening");timer=window.setTimeout(finish,MAX_MS);
   // Silence detection is best-effort; the send button and hard timeout always work.
   try{
    ctx=new AudioContext();const source=ctx.createMediaStreamSource(stream),analyser=ctx.createAnalyser();analyser.fftSize=1024;source.connect(analyser);
    const buffer=new Float32Array(analyser.fftSize);
    void ctx.resume().catch(()=>{});
    interval=window.setInterval(()=>{
     if(!ctx||ctx.state!=="running"||done)return;
     automatic=true;analyser.getFloatTimeDomainData(buffer);let sum=0;for(const x of buffer)sum+=x*x;
     const now=performance.now(),rms=Math.sqrt(sum/buffer.length);
     if(rms>.018){voiceFrames++;if(voiceFrames>=3)voiced=true;if(voiced)lastSound=now}else voiceFrames=0;
     if(voiced&&now-lastSound>1500&&now-started>1700)finish();
     else if(!voiced&&now-started>10000)finish();
    },100);
   }catch{/* manual end remains available */}
  }catch(e){fail(e instanceof Error?e:Error("Microphone permission denied."))}})();
 });
}
function localSpeak(text:string,signal:AbortSignal,voice:SpeechSynthesisVoice):Promise<void>{
 return new Promise((resolve,reject)=>{
  if(signal.aborted){reject(new DOMException("Cancelled","AbortError"));return}
  const synth=window.speechSynthesis,u=new SpeechSynthesisUtterance(text);u.voice=voice;u.lang=voice.lang;u.rate=1;
  let settled=false;let timer:number;
  const complete=(error?:Error)=>{if(settled)return;settled=true;clearTimeout(timer);signal.removeEventListener("abort",cancel);u.onend=null;u.onerror=null;if(error)reject(error);else resolve()};
  const cancel=()=>{complete(new DOMException("Cancelled","AbortError"));synth.cancel()};
  signal.addEventListener("abort",cancel,{once:true});u.onend=()=>complete();u.onerror=()=>complete(Error("Device speech could not play."));
  timer=window.setTimeout(()=>{complete(Error("Speech playback timed out."));synth.cancel()},Math.min(180000,Math.max(30000,text.length*150)));
  synth.cancel();synth.speak(u);
 });
}
async function sessionToken(userId:string,signal:AbortSignal){
 const {data:{session}}=await createClient().auth.getSession();
 if(signal.aborted)throw new DOMException("Cancelled","AbortError");
 if(!session||session.user.id!==userId||session.user.app_metadata?.macro_admin!==true)throw Error("Sign in as an administrator to use voice.");
 return session.access_token;
}
async function speakReply(text:string,userId:string,signal:AbortSignal,mode:"auto"|"device"|"cloud",speedVoice:string){
 const cleaned=plain(text);if(!cleaned)throw Error("No text available to speak.");
 if(mode!=="cloud"&&"speechSynthesis" in window){
  const voices=window.speechSynthesis.getVoices().filter(v=>v.localService);
  const voice=voices.find(v=>v.voiceURI===speedVoice)??voices.find(v=>v.lang.toLowerCase().startsWith("en"))??voices[0];
  if(voice){
   try{await localSpeak(cleaned.slice(0,4000),signal,voice);return}catch(e){if(signal.aborted||mode==="device")throw e}
  }
 }
 if(mode==="device")throw Error("No working local device voice. Choose Auto or Fish Audio, or install a system speech voice.");
 const token=await sessionToken(userId,signal);
 const speech=cleaned.length>1000?cleaned.slice(0,970).replace(/\s+\S*$/,"")+". Full answer is on screen.":cleaned;
 const response=await fetch(BASE+"/api/chat/admin/voice/speak",{method:"POST",headers:{Authorization:"Bearer "+token,"Content-Type":"application/json"},body:JSON.stringify({text:speech}),signal,cache:"no-store"});
 if(!response.ok)throw Error(response.status===503?"Set TELEGRAM_TTS_VOICE in Render for Fish Audio, or use a local device voice.":response.status===429?"Shared AI quota reached. Your full answer is on screen.":"Cloud speech unavailable. Your full answer is on screen.");
 const blob=await response.blob();if(blob.size>1000000||!blob.size||!blob.type.startsWith("audio/mpeg"))throw Error("Invalid spoken response.");
 const url=URL.createObjectURL(blob),audio=new Audio(url);
 try{await new Promise<void>((resolve,reject)=>{
  let settled=false;let timer:number;
  const finish=(err?:Error)=>{if(settled)return;settled=true;clearTimeout(timer);signal.removeEventListener("abort",cancel);audio.onended=null;audio.onerror=null;audio.pause();if(err)reject(err);else resolve()};
  const cancel=()=>finish(new DOMException("Cancelled","AbortError"));
  signal.addEventListener("abort",cancel,{once:true});if(signal.aborted){cancel();return}
  audio.onended=()=>finish();audio.onerror=()=>finish(Error("Cloud audio playback failed."));timer=window.setTimeout(()=>finish(Error("Speech playback timed out.")),180000);
  audio.play().catch(()=>finish(Error("Playback blocked. Press Read last answer to retry.")));
 })}finally{audio.src="";URL.revokeObjectURL(url)}
}
export default function VoiceConversation({loading,lastReply,getReply,onActive,ask}:Props){
 const [phase,setPhase]=useState<Phase>("idle"),[message,setMessage]=useState(""),[transcript,setTranscript]=useState(""),[handsFree,setHandsFree]=useState(false),[output,setOutput]=useState<"auto"|"device"|"cloud">("auto"),[voiceName,setVoiceName]=useState(""),[voices,setVoices]=useState<SpeechSynthesisVoice[]>([]);
 const active=useRef<AbortController|null>(null),controls=useRef<Controls|null>(null),user=useRef<string|null>(null),onActiveRef=useRef(onActive);
 useEffect(()=>{onActiveRef.current=onActive},[onActive]);
 useEffect(()=>{
  const synth=window.speechSynthesis;const update=()=>{if(synth)setVoices(synth.getVoices().filter(v=>v.localService))};update();synth?.addEventListener("voiceschanged",update);
  const {data:{subscription}}=createClient().auth.onAuthStateChange((_event,session)=>{if(user.current&&(session?.user.id!==user.current||session.user.app_metadata?.macro_admin!==true)){active.current?.abort();user.current=null;setTranscript("");setMessage("")}});
  const hidden=()=>{if(document.hidden)active.current?.abort()};document.addEventListener("visibilitychange",hidden);
  return()=>{active.current?.abort();active.current=null;controls.current=null;user.current=null;onActiveRef.current(false);subscription.unsubscribe();document.removeEventListener("visibilitychange",hidden);synth?.removeEventListener("voiceschanged",update)};
 },[]);
 async function run(replay=false){
  if(active.current||loading)return;
  if(!replay&&!window.confirm("Use your microphone? Audio is sent to the configured free OpenRouter transcription model. In hands-free mode the microphone reopens after each spoken answer, up to five turns. You can stop at any time. Device voices stay local; Auto may send answer text to Fish Audio if local playback is unavailable. Avoid sensitive information."))return;
  if(replay&&output!=="device"&&!window.confirm("Read the last answer aloud? Auto or Fish Audio may send the answer text to the configured speech provider if local speech is unavailable."))return;
  const ctl=new AbortController();active.current=ctl;onActive(true);setPhase(replay?"speaking":"permission");setMessage("");setTranscript("");
  try{
   const {data:{session}}=await createClient().auth.getSession();
   if(ctl.signal.aborted)return;
   if(!session||session.user.app_metadata?.macro_admin!==true)throw Error("Sign in as an administrator to use voice.");
   const uid=session.user.id;user.current=uid;
   if(replay){const reply=await getReply(uid);if(ctl.signal.aborted)return;if(!reply)throw Error("No answer in your current conversation.");setPhase("speaking");await speakReply(reply,uid,ctl.signal,output,voiceName);return}
   for(let turn=0;turn<(handsFree?MAX_TURNS:1);turn++){
    if(ctl.signal.aborted||document.hidden)break;
    const audio=await record(ctl.signal,controls,setPhase);setPhase("transcribing");
    const token=await sessionToken(uid,ctl.signal);
    const response=await fetch(BASE+"/api/chat/admin/voice/transcribe",{method:"POST",headers:{Authorization:"Bearer "+token,"Content-Type":audio.type.split(";")[0]},body:audio,signal:ctl.signal,cache:"no-store"});
    if(!response.ok)throw Error(response.status===429?"Shared AI quota reached. Try again later.":response.status===400?"No clear transcript. Try a shorter question.":"Voice transcription unavailable. You can still ask by typing.");
    const data=await response.json();const text=typeof data.text==="string"?data.text.trim():"";
    if(!text||text.length>2000)throw Error("No usable transcript. Please try again.");
    if(ctl.signal.aborted)break;
    setTranscript(text);setPhase("thinking");
    const reply=await ask(text,ctl.signal,uid);
    if(ctl.signal.aborted)break;
    if(!reply)throw Error("No completed AI reply. Check the assistant status and try again.");
    setPhase("speaking");await speakReply(reply,uid,ctl.signal,output,voiceName);
    if(handsFree&&turn<MAX_TURNS-1)await new Promise(resolve=>setTimeout(resolve,750));
   }
   if(!ctl.signal.aborted)setMessage(handsFree?"Voice session complete. Start another when ready.":"Ready for your next question.");
  }catch(e){if(!ctl.signal.aborted)setMessage(e instanceof Error?e.message:"Voice session unavailable.")}
  finally{if(active.current===ctl){active.current=null;controls.current=null;setPhase("idle");onActive(false)}}
 }
 function stop(){active.current?.abort();setMessage("Voice session stopped.");}
 const busy=phase!=="idle";
 const button="inline-flex items-center justify-center gap-1.5 rounded-md border border-border px-2.5 py-2 text-xs hover:border-gold disabled:opacity-40";
 return <section id="voice-conversation" aria-label="Voice conversation" className="border-t border-border bg-bg/60 px-3 py-2">
  <div className="flex flex-wrap items-center gap-2">
   <span className="flex items-center gap-1.5 text-xs font-medium"><Headphones size={15}/> Voice conversation</span>
   <span role="status" className={"mr-auto text-xs "+(phase==="listening"?"text-positive":"text-muted")}>{phase==="listening"&&<Radio size={12} className="mr-1 inline animate-pulse"/>}{statusText[phase]}</span>
   {busy?<><button type="button" className={button} disabled={phase!=="listening"} onClick={()=>controls.current?.finish()}><MicOff size={14}/> Send voice</button><button type="button" className={button+" text-negative"} onClick={stop}><Square size={13}/> Stop</button></>:<><button type="button" className={button+" bg-gold text-bg"} disabled={loading} onClick={()=>void run()}><Mic size={15}/> Speak</button><button type="button" className={button} disabled={loading||!lastReply} onClick={()=>void run(true)}><Volume2 size={14}/> Read last answer</button></>}
  </div>
  <div className="mt-2 flex flex-wrap items-center gap-3 text-[11px] text-muted">
   <label className="flex items-center gap-1.5"><input type="checkbox" checked={handsFree} disabled={busy} onChange={e=>setHandsFree(e.target.checked)}/> Hands-free follow-ups (max 5 turns)</label>
   <label className="flex items-center gap-1">Voice <select className="rounded border border-border bg-panel px-1.5 py-1 text-ink" value={output} disabled={busy} onChange={e=>setOutput(e.target.value as typeof output)}><option value="auto">Auto (device / Fish Audio)</option><option value="device">Device only</option><option value="cloud">Fish Audio</option></select></label>
   {output!=="cloud"&&voices.length>0&&<select aria-label="Device voice" className="max-w-36 rounded border border-border bg-panel px-1.5 py-1 text-ink" disabled={busy} value={voiceName} onChange={e=>setVoiceName(e.target.value)}><option value="">Default</option>{voices.map(v=><option key={v.voiceURI} value={v.voiceURI}>{v.name}</option>)}</select>}
  </div>
  {transcript&&<p className="mt-1 break-words text-xs text-muted">Last transcript: {transcript}</p>}
  {message&&<p role="status" className="mt-1 text-xs text-muted">{message}</p>}
  <p className="mt-1 text-[10px] text-muted">Administrator only · up to 20 seconds per question · stops when the page is hidden · spoken answers may be shortened; full text stays in chat.</p>
 </section>
}
