"use client";
import {useState} from "react";
import {Settings2,Lock,Unlock,Copy,Trash2,X} from "lucide-react";
import {drawingLevels,drawingLineStyle,toolList,validLevels,anchors} from "./chartDrawings";
import type {Drawing} from "./chartDrawings";
const control="h-8 rounded border border-border bg-bg px-2 text-xs text-ink disabled:opacity-40";
const icon="grid h-8 w-8 shrink-0 place-items-center rounded text-ink hover:bg-ink/10 disabled:opacity-40";
const ratioKinds=["fib","fibext","fibfan","fibchannel","gannfan"];
const fillKinds=["box","ellipse","triangle","channel","gannbox","measure","position"];
const labelKinds=["level","ray","fib","fibext","fibfan","fibchannel","fibtime","gannfan","waveabc","waveimpulse","measure","position"];
type Props={drawing:Drawing;onEdit:(changes:Partial<Drawing>)=>void;onDelete:()=>void;onDuplicate:()=>void;onClose:()=>void;onMove:(index:number)=>void;moving:number|null};
export default function DrawingToolbar({drawing:d,onEdit,onDelete,onDuplicate,onClose,onMove,moving}:Props){
 const [settings,setSettings]=useState(false),[ratios,setRatios]=useState(drawingLevels(d).join(", "));
 const parsed=validLevels(ratios.split(",").map(s=>s.trim()?Number(s):NaN));
 const name=toolList.find(t=>t[0]===d.kind)?.[2]??d.kind;
 return <div className="pointer-events-none absolute inset-x-2 top-2 z-20 flex flex-col items-start gap-1">
 <div role="toolbar" aria-label={name+" drawing toolbar"} className="pointer-events-auto flex max-w-full flex-wrap items-center gap-1 rounded-lg border border-border bg-panel p-1.5 shadow-xl">
 <span className="max-w-32 truncate px-1 text-[11px] font-semibold" title={name}>{name}</span>
 <label className="flex items-center gap-1 px-1 text-[10px] text-muted"><span className="sr-only">Drawing stroke color</span><input title="Drawing color" aria-label="Drawing stroke color" type="color" className="h-7 w-8 cursor-pointer rounded border border-border bg-bg" disabled={d.locked} value={d.color??"#60a5fa"} onChange={e=>onEdit({color:e.target.value})}/></label>
 <select title="Line thickness in pixels" aria-label="Drawing line thickness" className={control} disabled={d.locked} value={d.width??1.5} onChange={e=>onEdit({width:Number(e.target.value)})}>{[1,1.5,2,3,4,5,6,7,8].map(n=><option key={n} value={n}>{n} px</option>)}</select>
 <select title="Line style" aria-label="Drawing line style" className={control} disabled={d.locked} value={drawingLineStyle(d)} onChange={e=>onEdit({lineStyle:e.target.value as NonNullable<Drawing["lineStyle"]>,dashed:e.target.value==="dashed"})}><option value="solid">━ Solid</option><option value="dashed">┅ Dashed</option><option value="dotted">··· Dotted</option></select>
 <span className="mx-0.5 h-5 w-px bg-border"/>
 <button type="button" title="Drawing settings" aria-label="Drawing settings" aria-expanded={settings} className={icon+(settings?" bg-ink/10":"")} onClick={()=>setSettings(v=>!v)}><Settings2 size={16}/></button>
 <button type="button" title={d.locked?"Unlock drawing":"Lock drawing"} aria-label={d.locked?"Unlock drawing":"Lock drawing"} aria-pressed={d.locked===true} className={icon} onClick={()=>onEdit({locked:!d.locked})}>{d.locked?<Lock size={15}/>:<Unlock size={15}/>}</button>
 <button type="button" title="Duplicate drawing" aria-label="Duplicate drawing" className={icon} disabled={d.locked} onClick={onDuplicate}><Copy size={15}/></button>
 <button type="button" title="Delete drawing" aria-label="Delete drawing" className={icon+" hover:text-negative"} disabled={d.locked} onClick={onDelete}><Trash2 size={15}/></button>
 <button type="button" title="Close drawing toolbar" aria-label="Close drawing toolbar" className={icon} onClick={onClose}><X size={15}/></button>
 </div>
 {settings&&<section aria-label={name+" settings"} className="pointer-events-auto max-h-[min(52vh,340px)] w-[310px] max-w-full overflow-y-auto rounded-lg border border-border bg-panel p-3 shadow-xl">
 <div className="mb-3 flex items-center justify-between"><h3 className="text-sm font-semibold">Drawing settings</h3><button className={icon} type="button" aria-label="Close settings" onClick={()=>setSettings(false)}><X size={15}/></button></div>
 <div className="space-y-3 text-xs">
 {d.locked&&<p className="text-muted">Unlock this drawing to edit its appearance or anchors.</p>}
 {fillKinds.includes(d.kind)&&<label className="flex items-center gap-2">Fill opacity <input type="range" aria-label="Fill opacity" min={0} max={100} step={5} className="min-w-0 flex-1" disabled={d.locked} value={Math.round((d.fillOpacity??(d.kind==="position"?.19:.13))*100)} onChange={e=>onEdit({fillOpacity:Number(e.target.value)/100})}/><span>{Math.round((d.fillOpacity??(d.kind==="position"?.19:.13))*100)}%</span></label>}
 {(labelKinds.includes(d.kind)||d.kind==="text")&&<label className="flex items-center justify-between">Text size <select className={control} aria-label="Drawing font size" disabled={d.locked} value={d.fontSize??11} onChange={e=>onEdit({fontSize:Number(e.target.value)})}>{[8,10,11,12,14,16,18,20,24,28,32].map(n=><option key={n} value={n}>{n} px</option>)}</select></label>}
 {labelKinds.includes(d.kind)&&<label className="flex items-center gap-2"><input type="checkbox" disabled={d.locked} checked={d.showLabels!==false} onChange={e=>onEdit({showLabels:e.target.checked})}/> Show labels</label>}
 {d.kind==="text"&&<label className="block">Annotation text<input className={control+" mt-1 w-full"} maxLength={160} disabled={d.locked} value={d.text??"Note"} onChange={e=>onEdit({text:e.target.value})}/></label>}
 {ratioKinds.includes(d.kind)&&<div><label className="block">Ratios<input className={control+" mt-1 w-full"} maxLength={160} disabled={d.locked} value={ratios} onChange={e=>setRatios(e.target.value)}/></label><div className="mt-2 flex gap-2"><button className={control} disabled={d.locked||!parsed} onClick={()=>onEdit({levels:parsed})}>Apply ratios</button><button className={control} disabled={d.locked} onClick={()=>{const levels=drawingLevels({...d,levels:undefined});setRatios(levels.join(", "));onEdit({levels:undefined})}}>Reset</button></div></div>}
 <div className="border-t border-border pt-2"><p className="mb-2 font-medium">Coordinates</p><div className="flex flex-wrap gap-1">{anchors(d).map((p,i)=><button key={i} className={control+(moving===i?" border-gold text-gold":"")} disabled={d.locked} title={p.date+" · "+p.price} onClick={()=>{onMove(i);setSettings(false)}}>Move {i+1}</button>)}</div><p className="mt-2 text-[11px] text-muted">Drag a selected anchor, or choose a coordinate and click its new location.</p></div>
 </div></section>}
 </div>
}
