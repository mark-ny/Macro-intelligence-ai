import type {IctWorkspace} from "@/lib/apiClient";
export type Bar=IctWorkspace["bars"][number];
export type Value=number|null;
export const studyNames=["SMA","EMA","WMA","Bollinger","Donchian","RSI","ATR","MACD","Stochastic","ROC","CCI","ADX","Custom"] as const;
export type Study=typeof studyNames[number];
export type StudyConfig={id:Study;period:number;color:string;source?:"open"|"high"|"low"|"close"|"hl2"|"hlc3";deviation?:number;fast?:number;slow?:number;signal?:number;formula?:string;pane?:boolean};
export function validStudy(s:unknown):s is StudyConfig{if(!s||typeof s!=="object")return false;const v=s as StudyConfig;return studyNames.includes(v.id)&&Number.isInteger(v.period)&&v.period>=2&&v.period<=300&&typeof v.color==="string"&&/^#[0-9a-f]{6}$/i.test(v.color)&&(!v.source||["open","high","low","close","hl2","hlc3"].includes(v.source))&&[v.fast,v.slow,v.signal].every(n=>n===undefined||Number.isInteger(n)&&n>=2&&n<=300)&&(v.fast===undefined||v.slow===undefined||v.fast<v.slow)&&(v.deviation===undefined||Number.isFinite(v.deviation)&&v.deviation>=.1&&v.deviation<=10)&&(v.id!=="Custom"||typeof v.formula==="string"&&parseFormula(v.formula)!==null)}
// Small declarative language; no eval, JS, network, access to globals or unbounded loops.
export function parseFormula(formula:string):{op:"SMA"|"EMA"|"ROC";source:"open"|"high"|"low"|"close"|"hl2"|"hlc3";period:number;factor:number;offset:number}|null{if(formula.length>100)return null;const m=/^(SMA|EMA|ROC)\((open|high|low|close|hl2|hlc3),\s*(\d{1,3})\)(?:\s*\*\s*(-?\d{1,4}(?:\.\d{1,4})?))?(?:\s*([+-])\s*(\d{1,4}(?:\.\d{1,4})?))?$/i.exec(formula.trim());if(!m||Number(m[3])<2||Number(m[3])>300)return null;return {op:m[1].toUpperCase() as "SMA"|"EMA"|"ROC",source:m[2].toLowerCase() as NonNullable<StudyConfig["source"]>,period:Number(m[3]),factor:m[4]===undefined?1:Number(m[4]),offset:m[6]===undefined?0:Number(m[6])*(m[5]==="-"?-1:1)}}
const sourceValue=(b:Bar,source:StudyConfig["source"])=>source==="hl2"?(b.high+b.low)/2:source==="hlc3"?(b.high+b.low+b.close)/3:b[source??"close"];
export type Plot={name:string;values:Value[];color:string;pane:boolean;histogram?:boolean};
export const timeOf=(date:string)=>Math.floor(Date.parse(date)/1000);
export function normalizeBars(bars:Bar[]):Bar[]{
 const m=new Map<number,Bar>();
 for(const b of bars){const t=timeOf(b.datetime);if(Number.isFinite(t)&&[b.open,b.high,b.low,b.close].every(v=>Number.isFinite(v)&&v>0)&&b.low<=Math.min(b.open,b.close)&&b.high>=Math.max(b.open,b.close))m.set(t,b)}
 return [...m.entries()].sort((a,b)=>a[0]-b[0]).map(([,v])=>v);
}
export function heikin(bars:Bar[]):Bar[]{let o=0,c=0;return bars.map((b,i)=>{const close=(b.open+b.high+b.low+b.close)/4;const open=i?(o+c)/2:(b.open+b.close)/2;o=open;c=close;return {...b,open,close,high:Math.max(b.high,open,close),low:Math.min(b.low,open,close)}})}
export function average(values:Value[],n:number,kind:"simple"|"ema"|"wilder"|"weighted"="simple"):Value[]{
 let state:number|null=null,run: number[]=[];
 return values.map(v=>{if(v===null||!Number.isFinite(v)){state=null;run=[];return null}run.push(v);if(run.length>n)run.shift();if(run.length<n)return null;
 if(kind==="simple")return run.reduce((s,x)=>s+x,0)/n;
 if(kind==="weighted")return run.reduce((s,x,i)=>s+x*(i+1),0)/(n*(n+1)/2);
 const a=kind==="ema"?2/(n+1):1/n;state=state===null?run.reduce((s,x)=>s+x,0)/n:state+(v-state)*a;return state;});
}
export function computeStudy(bars:Bar[],config:StudyConfig):Plot[]{
 const {id,color}=config,n=Math.max(2,Math.min(300,Math.floor(config.period))),c=bars.map(b=>sourceValue(b,config.source)),mid=average(c,n);
 const plot=(name:string,values:Value[],pane=false,ink=color,histogram=false):Plot=>({name,values,pane,color:ink,histogram});
 const tr=bars.map((b,i)=>i?Math.max(b.high-b.low,Math.abs(b.high-bars[i-1].close),Math.abs(b.low-bars[i-1].close)):b.high-b.low);
 switch(id){
 case "Custom":{const f=parseFormula(config.formula??"");if(!f)return [plot("Invalid formula",bars.map(()=>null),true)];const v=bars.map(b=>sourceValue(b,f.source)),a=f.op==="ROC"?v.map((x,i)=>i<f.period?null:100*(x/v[i-f.period]-1)):average(v,f.period,f.op==="EMA"?"ema":"simple");return [plot("Custom "+f.op,a.map(x=>x===null?null:x*f.factor+f.offset),config.pane??true)]}
 case "SMA":return [plot("SMA "+n,mid)];
 case "EMA":return [plot("EMA "+n,average(c,n,"ema"))];
 case "WMA":return [plot("WMA "+n,average(c,n,"weighted"))];
 case "Bollinger":{const sd=c.map((_,i)=>mid[i]===null?null:Math.sqrt(c.slice(i-n+1,i+1).reduce((s,x)=>s+(x-mid[i]!)**2,0)/n));return [plot("BB middle",mid),plot("BB upper",mid.map((v,i)=>v===null?null:v+(config.deviation??2)*sd[i]!)),plot("BB lower",mid.map((v,i)=>v===null?null:v-(config.deviation??2)*sd[i]!))]}
 case "Donchian":return [plot("DC high",bars.map((_,i)=>i<n-1?null:Math.max(...bars.slice(i-n+1,i+1).map(b=>b.high)))),plot("DC low",bars.map((_,i)=>i<n-1?null:Math.min(...bars.slice(i-n+1,i+1).map(b=>b.low))))];
 case "ATR":return [plot("ATR "+n,average(tr,n,"wilder"),true)];
 case "RSI":{const up=average(c.map((x,i)=>i?Math.max(0,x-c[i-1]):null),n,"wilder"),dn=average(c.map((x,i)=>i?Math.max(0,c[i-1]-x):null),n,"wilder");return [plot("RSI "+n,up.map((v,i)=>v===null||dn[i]===null?null:dn[i]===0?(v===0?50:100):100-100/(1+v/dn[i]!)),true)]}
 case "MACD":{const fast=config.fast??12,slow=config.slow??26,signal=config.signal??9;const f=average(c,fast,"ema"),s=average(c,slow,"ema"),m=f.map((v,i)=>v===null||s[i]===null?null:v-s[i]!),sig=average(m,signal,"ema");return [plot("MACD "+fast+"/"+slow,m,true),plot("Signal "+signal,sig,true,"#f59e0b"),plot("Histogram",m.map((v,i)=>v===null||sig[i]===null?null:v-sig[i]!),true,"#26a69a",true)]}
 case "Stochastic":{const k=bars.map((b,i)=>{if(i<n-1)return null;const a=bars.slice(i-n+1,i+1),h=Math.max(...a.map(x=>x.high)),l=Math.min(...a.map(x=>x.low));return h===l?50:100*(b.close-l)/(h-l)});return [plot("%K "+n,k,true),plot("%D 3",average(k,3),true,"#f59e0b")]}
 case "ROC":return [plot("ROC "+n,c.map((v,i)=>i<n?null:100*(v/c[i-n]-1)),true)];
 case "CCI":{const tp=bars.map(b=>(b.high+b.low+b.close)/3),ma=average(tp,n);return [plot("CCI "+n,tp.map((v,i)=>{if(ma[i]===null)return null;const d=tp.slice(i-n+1,i+1).reduce((s,x)=>s+Math.abs(x-ma[i]!),0)/n;return d===0?0:(v-ma[i]!)/(.015*d)}),true)]}
 case "ADX":{const plus=bars.map((b,i)=>{if(!i)return 0;const u=b.high-bars[i-1].high,d=bars[i-1].low-b.low;return u>d&&u>0?u:0}),minus=bars.map((b,i)=>{if(!i)return 0;const u=b.high-bars[i-1].high,d=bars[i-1].low-b.low;return d>u&&d>0?d:0}),a=average(tr,n,"wilder"),p=average(plus,n,"wilder"),m=average(minus,n,"wilder");const di=(v:Value[])=>v.map((x,i)=>x===null||a[i]===null?null:a[i]===0?0:100*x/a[i]!);const pd=di(p),md=di(m),dx=pd.map((x,i)=>x===null||md[i]===null?null:x+md[i]! !==0?100*Math.abs(x-md[i]!)/(x+md[i]!):0);return [plot("ADX "+n,average(dx,n,"wilder"),true),plot("+DI",pd,true,"#26a69a"),plot("-DI",md,true,"#ef5350")]}
 }
}
