"use client";
import {createContext,useContext,useEffect,useState,type ReactNode} from "react";
interface NavContextValue {
 open:boolean;setOpen:(open:boolean)=>void;toggle:()=>void;
 collapsed:boolean;toggleCollapsed:()=>void;
}
const NavContext=createContext<NavContextValue|null>(null);
export function NavProvider({children}:{children:ReactNode}){
 const [open,setOpen]=useState(false),[collapsed,setCollapsed]=useState(false),[loaded,setLoaded]=useState(false);
 useEffect(()=>{const id=window.setTimeout(()=>{try{setCollapsed(localStorage.getItem("macro-sidebar-collapsed")==="1")}catch{/* storage unavailable */}setLoaded(true)},0);return()=>window.clearTimeout(id)},[]);
 useEffect(()=>{const mq=window.matchMedia("(min-width: 1024px)");const close=()=>{if(mq.matches)setOpen(false)};mq.addEventListener("change",close);return()=>mq.removeEventListener("change",close)},[]);
 useEffect(()=>{if(!open)return;const old=document.body.style.overflow;document.body.style.overflow="hidden";return()=>{document.body.style.overflow=old}},[open]);
 function toggleCollapsed(){setCollapsed(v=>!v)}
 useEffect(()=>{if(!loaded)return;try{localStorage.setItem("macro-sidebar-collapsed",collapsed?"1":"0")}catch{/* storage unavailable */}},[collapsed,loaded]);
 return <NavContext.Provider value={{open,setOpen,toggle:()=>setOpen(v=>!v),collapsed,toggleCollapsed}}>{children}</NavContext.Provider>;
}
export function useNav(){const ctx=useContext(NavContext);if(!ctx)throw Error("useNav must be used within NavProvider");return ctx}
