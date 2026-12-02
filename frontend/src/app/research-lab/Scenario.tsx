"use client";
import {useState} from "react";

export function Scenario(){
 const [gold,setGold]=useState(-3);
 const [nasdaq,setNasdaq]=useState(-5);
 const [goldExposure,setGoldExposure]=useState(500);
 const [nasdaqExposure,setNasdaqExposure]=useState(500);
 const pnl=goldExposure*gold/100+nasdaqExposure*nasdaq/100;
 return <section className="rounded border border-border bg-panel p-4 space-y-3"><h2 className="font-display text-lg">Market scenario simulator</h2>
 <p className="text-xs text-muted">Hypothetical price shocks and signed USD exposure. Not forecasts or actual positions. No margin, fees or nonlinear derivatives.</p>
 <div className="grid gap-3 sm:grid-cols-2">{[
 {label:"Gold shock (%)",value:gold,min:-100,max:100,onChange:setGold},
 {label:"Nasdaq proxy shock (%)",value:nasdaq,min:-100,max:100,onChange:setNasdaq},
 {label:"Gold exposure (USD, negative = short)",value:goldExposure,min:-10000,max:10000,onChange:setGoldExposure},
 {label:"Nasdaq exposure (USD, negative = short)",value:nasdaqExposure,min:-10000,max:10000,onChange:setNasdaqExposure}
 ].map(f=><label key={f.label} className="text-sm text-muted">{f.label}<input type="number" min={f.min} max={f.max} value={f.value} onChange={e=>f.onChange(Math.min(f.max,Math.max(f.min,Number(e.target.value)||0)))} className="block w-full rounded border border-border bg-bg px-2 py-2 text-ink"/></label>)}</div>
 <p className={pnl>=0?"text-positive":"text-negative"}>Simulated change: {pnl.toLocaleString(undefined,{style:"currency",currency:"USD"})}</p></section>
}
