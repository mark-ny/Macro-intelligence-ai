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
 publish({messages:next==="public"?readMessages():[],loading:false,error:null});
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

async function sendMessage(text: string,mode:"quick"|"research"="research") {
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
  if(state.loading)return;
  const privateMode=scope.startsWith("admin:")&&!!session;
  const id = ++requestId;
  const controller = new AbortController();
  activeRequest = controller;
  const userMessage: ChatMessage = { role: "user", content: trimmed };
  const next = [...state.messages, userMessage].slice(-MAX_STORED_MESSAGES);
  publish({ messages: next, loading: true, error: null }, true);
  try {
    const history = next.slice(-MAX_HISTORY_MESSAGES);
    while (history.length > 1 && history.reduce((sum, m) => sum + m.content.length, 0) > 24000) {
      history.shift();
    }
    const res = await fetch(`${BASE_URL}/api/chat/${privateMode?"admin/":""}message`, {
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
    const data: unknown = await res.json();
    if (id !== requestId) return;
    if (typeof data !== "object" || data === null || !("reply" in data) || typeof data.reply !== "string") {
      throw new Error("Invalid assistant response");
    }
    const assistantMessage: ChatMessage = { role: "assistant", content: data.reply };
    publish({ messages: [...state.messages, assistantMessage].slice(-MAX_STORED_MESSAGES) }, true);
  } catch {
    if (id === requestId) publish({ error: "Couldn't reach the assistant — check your connection." });
  } finally {
    if (id === requestId) {
      activeRequest = null;
      publish({ loading: false });
    }
  }
}

function clearConversation() {
  initialize();
  requestId++;
  activeRequest?.abort();
  activeRequest = null;
  publish({ messages: [], loading: false, error: null }, true);
}

function replaceConversation(messages:ChatMessage[]){
 initialize();requestId++;activeRequest?.abort();activeRequest=null;
 publish({messages:messages.filter(m=>(m.role==="user"||m.role==="assistant")&&typeof m.content==="string").slice(-MAX_STORED_MESSAGES),loading:false,error:null},scope==="public");
}

/** Shared browser conversation for the widget and full assistant, with a
 * stable server snapshot for hydration and no effect-driven state updates. */
export function useChat() {
  const snapshot = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
  return { ...snapshot, sendMessage, clearConversation, replaceConversation };
}
