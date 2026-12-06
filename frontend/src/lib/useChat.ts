"use client";

import { useSyncExternalStore } from "react";
import {createClient} from "@/lib/supabase/client";
import type {Session} from "@supabase/supabase-js";

const BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const STORAGE_KEY = "mia_chat_messages";
const MAX_HISTORY_MESSAGES = 12;
const MAX_STORED_MESSAGES = 40;

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

interface ChatState {
  messages: ChatMessage[];
  loading: boolean;
  error: string | null;
  draft?:string;
}

const initial: ChatState = { messages: [], loading: false, error: null };
let state = initial;
let initialized = false;
let requestId = 0;
let scope="public";
let authReady:Promise<void>|null=null;
function applySession(session:Session|null){
 const next=session?(session.user.app_metadata?.macro_admin===true?"admin:":"account:")+session.user.id:"public";
 if(next===scope)return;
 scope=next;requestId++;activeRequest?.abort();activeRequest=null;
 publish({messages:next==="public"?readMessages():[],loading:false,error:null,draft:""});
}

let activeRequest: AbortController | null = null;
const listeners = new Set<() => void>();

function readMessages(): ChatMessage[] {
  try {
    const stored: unknown = JSON.parse(window.localStorage.getItem(STORAGE_KEY) ?? "[]");
    if (!Array.isArray(stored)) return [];
    return stored.filter((m): m is ChatMessage =>
      m != null && (m.role === "user" || m.role === "assistant") &&
      typeof m.content === "string"
    ).slice(-MAX_STORED_MESSAGES);
  } catch {
    return [];
  }
}

function publish(patch: Partial<ChatState>, persist = false) {
  state = { ...state, ...patch };
  if (persist && scope==="public") {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(state.messages.slice(-MAX_STORED_MESSAGES)));
    } catch {
      // Storage unavailable: keep the conversation in memory.
    }
  }
  listeners.forEach((listener) => listener());
}

function initialize() {
  if (initialized || typeof window === "undefined") return;
  initialized = true;
  state = { ...initial, messages: readMessages() };
  const auth=createClient().auth;
  auth.onAuthStateChange((_event,session)=>applySession(session));
  authReady=auth.getSession().then(({data})=>applySession(data.session)).catch(()=>{});
}

function subscribe(listener: () => void) {
  initialize();
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

function getSnapshot() {
  return state;
}

function getServerSnapshot() {
  return initial;
}

async function sendMessage(text: string,mode:"quick"|"research"="research",stream=false,voice?:{signal:AbortSignal;userId:string}):Promise<string|undefined> {
  initialize();
  await authReady;
  const trimmed = text.trim();
  if (!trimmed || state.loading) return;
  if (trimmed.length > 4000) {
    publish({ error: "Please keep your message under 4,000 characters." });
    return;
  }
  const {data:{session}}=await createClient().auth.getSession();
  applySession(session);
  if(state.loading||voice&&(voice.signal.aborted||session?.user.id!==voice.userId||session.user.app_metadata?.macro_admin!==true))return;
  const privateMode=scope.startsWith("admin:")&&!!session;
  const id = ++requestId;
  const controller = new AbortController();
  activeRequest = controller;
  const abortVoice=()=>controller.abort();
  voice?.signal.addEventListener("abort",abortVoice,{once:true});
  const userMessage: ChatMessage = { role: "user", content: trimmed };
  const next = [...state.messages, userMessage].slice(-MAX_STORED_MESSAGES);
  publish({ messages: next, loading: true, error: null,draft:"" }, true);
  try {
    const history = next.slice(-MAX_HISTORY_MESSAGES);
    while (history.length > 1 && history.reduce((sum, m) => sum + m.content.length, 0) > 24000) {
      history.shift();
    }
    const res = await fetch(`${BASE_URL}/api/chat/${privateMode?"admin/":""}${stream?"stream":"message"}`, {
      method: "POST",
      headers: { "Content-Type": "application/json",...(privateMode&&session?{Authorization:"Bearer "+session.access_token}:{}) },
      signal: controller.signal,
      body: JSON.stringify({ mode,messages: history.map(m => ({ ...m, content: m.content.slice(0, 4000) })) }),
    });
    if (id !== requestId) return;
    if (res.status === 429) {
      publish({ error: "Too many messages — try again in a bit." });
      return;
    }
    if (!res.ok) {
      publish({ error: "The assistant hit a problem. Try again in a moment." });
      return;
    }
    if(stream){
      if(!res.body)throw Error("Streaming response unavailable");
      const reader=res.body.getReader(),decoder=new TextDecoder();let buffer="",draft="",complete=false,truncated=false;
      try{
        while(!complete){
          const {value,done}=await reader.read();if(id!==requestId)return;
          if(done)break;
          buffer+=decoder.decode(value,{stream:true});if(buffer.length>100000)throw Error("Stream event too large");
          let cut=buffer.indexOf("\n");
          while(cut>=0){const line=buffer.slice(0,cut);buffer=buffer.slice(cut+1);cut=buffer.indexOf("\n");
            if(!line.trim())continue;const event=JSON.parse(line);
            if(event.type==="reset"){draft="";publish({draft:""})}
            else if(event.type==="delta"&&typeof event.text==="string"){draft+=event.text;if(draft.length>12000)throw Error("Response too large");publish({draft})}
            else if(event.type==="error"){publish({error:String(event.text??"Streaming unavailable"),draft:""});return}
            else if(event.type==="done"){complete=true;truncated=event.truncated===true;break}
          }
        }
        if(!complete||!draft.trim())throw Error("Incomplete streamed response");
        const reply=draft+(truncated?"\n\n[Response reached its output limit.]":"");
        if(id===requestId&&!controller.signal.aborted){publish({messages:[...state.messages,{role:"assistant" as const,content:reply}].slice(-MAX_STORED_MESSAGES),draft:""},true);return reply}
      }finally{await reader.cancel().catch(()=>{})}
      return;
    }
    const data: unknown = await res.json();
    if (id !== requestId) return;
    if (typeof data !== "object" || data === null || !("reply" in data) || typeof data.reply !== "string") {
      throw new Error("Invalid assistant response");
    }
    const assistantMessage: ChatMessage = { role: "assistant", content: data.reply };
    if(controller.signal.aborted)return;
    publish({ messages: [...state.messages, assistantMessage].slice(-MAX_STORED_MESSAGES) }, true);
    return assistantMessage.content;
  } catch {
    if (id === requestId&&!controller.signal.aborted) publish({ error: "Couldn't reach the assistant — check your connection." });
  } finally {
    voice?.signal.removeEventListener("abort",abortVoice);
    if (id === requestId) {
      activeRequest = null;
      publish({ loading: false,draft:"" });
    }
  }
}

function clearConversation() {
  initialize();
  requestId++;
  activeRequest?.abort();
  activeRequest = null;
  publish({ messages: [], loading: false, error: null,draft:"" }, true);
}

function replaceConversation(messages:ChatMessage[]){
 initialize();requestId++;activeRequest?.abort();activeRequest=null;
 publish({messages:messages.filter(m=>(m.role==="user"||m.role==="assistant")&&typeof m.content==="string").slice(-MAX_STORED_MESSAGES),loading:false,error:null,draft:""},scope==="public");
}

async function getVoiceReply(userId:string):Promise<string>{
 initialize();await authReady;
 const {data:{session}}=await createClient().auth.getSession();applySession(session);
 if(!session||session.user.id!==userId||scope!=="admin:"+userId)return "";
 return [...state.messages].reverse().find(m=>m.role==="assistant")?.content??"";
}

/** Shared browser conversation for the widget and full assistant, with a
 * stable server snapshot for hydration and no effect-driven state updates. */
export function useChat() {
  const snapshot = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
  return { ...snapshot, sendMessage, clearConversation, replaceConversation, getVoiceReply };
}
