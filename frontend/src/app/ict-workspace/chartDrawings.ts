import type {IPrimitivePaneRenderer} from "lightweight-charts";
export type Point={date:string;price:number};
export const toolList=[["cursor","＋","Crosshair / pan"],["select","↖","Select drawing"],["trend","↗","Trend line"],["level","—","Horizontal line"],["ray","⇢","Horizontal ray"],["trendray","↗…","Trend ray"],["extended","↔","Extended line"],["vertical","│","Vertical line"],["cross","┼","Cross line"],["channel","∥","Parallel channel"],["fib","Fib","Fibonacci retracement"],["fibext","Fib+","Trend-based Fibonacci extension"],["fibtime","FT","Fibonacci time zones"],["fibfan","FF","Fibonacci fan"],["fibchannel","FC","Fibonacci channel"],["gannfan","GF","Gann fan (anchor-defined scale)"],["gannbox","GB","Gann box"],["waveabc","ABC","Elliott ABC (manual)"],["waveimpulse","123","Elliott impulse (manual)"],["box","▭","Rectangle"],["ellipse","◯","Ellipse"],["triangle","△","Triangle"],["arrow","➜","Arrow"],["pitchfork","Ψ","Pitchfork"],["text","T","Text annotation"],["measure","↔","Price and date range"],["position","R:R","Long / short position planner"]] as const;
export type Tool=typeof toolList[number][0];
export type Drawing={kind:Exclude<Tool,"cursor"|"select">;a:Point;b?:Point;c?:Point;extra?:Point[];levels?:number[];fillOpacity?:number;showLabels?:boolean;color?:string;width?:number;dashed?:boolean;lineStyle?:"solid"|"dashed"|"dotted";fontSize?:number;text?:string;locked?:boolean};
export type Pixel={x:number;y:number};
export const pointsNeeded=(tool:Tool)=>tool==="waveimpulse"?6:tool==="waveabc"?4:["cursor","select"].includes(tool)?0:["level","ray","vertical","cross","text"].includes(tool)?1:["channel","fibext","fibchannel","position","triangle","pitchfork"].includes(tool)?3:2;
export function validPoint(p:unknown):p is Point{if(!p||typeof p!=="object")return false;const x=p as Point;return typeof x.date==="string"&&Number.isFinite(Date.parse(x.date))&&typeof x.price==="number"&&Number.isFinite(x.price)&&x.price>0}
export function validLevels(value:unknown):number[]|undefined{
 if(!Array.isArray(value)||!value.length||value.length>20||!value.every(n=>typeof n==="number"&&Number.isFinite(n)&&Math.abs(n)<=20))return undefined;
 return [...new Set(value as number[])].sort((a,b)=>a-b);
}
export function sanitizeDrawings(rows:unknown):Drawing[]{
 if(!Array.isArray(rows))return [];
 const result:Drawing[]=[];
 for(const raw of rows.slice(-200)){
  if(!raw||typeof raw!=="object")continue;
  const d=raw as Drawing,n=pointsNeeded(d.kind);
  if(!toolList.some(t=>t[0]===d.kind)||n<1||!validPoint(d.a)||(n>=2&&!validPoint(d.b))||(n>=3&&!validPoint(d.c)))continue;
  const extra=n>3&&Array.isArray(d.extra)?d.extra.slice(0,n-3):[];
  if(extra.length!==Math.max(0,n-3)||!extra.every(validPoint))continue;
  if(d.kind==="position"&&d.b&&d.c&&(d.a.price===d.b.price||(d.b.price-d.a.price)*(d.c.price-d.a.price)>=0))continue;
  const copy=(p:Point)=>({date:p.date,price:p.price});
  result.push({kind:d.kind,a:copy(d.a),...(n>=2?{b:copy(d.b!)}:{}),...(n>=3?{c:copy(d.c!)}:{}),...(n>3?{extra:extra.map(copy)}:{}),color:typeof d.color==="string"&&/^#[0-9a-f]{6}$/i.test(d.color)?d.color:"#60a5fa",width:Math.min(8,Math.max(1,Number(d.width)||1.5)),text:typeof d.text==="string"?d.text.slice(0,160):undefined,locked:d.locked===true,dashed:d.dashed===true,lineStyle:d.lineStyle==="solid"||d.lineStyle==="dashed"||d.lineStyle==="dotted"?d.lineStyle:undefined,fontSize:typeof d.fontSize==="number"&&Number.isFinite(d.fontSize)?Math.min(32,Math.max(8,d.fontSize)):undefined,levels:validLevels(d.levels),fillOpacity:typeof d.fillOpacity==="number"&&Number.isFinite(d.fillOpacity)?Math.min(1,Math.max(0,d.fillOpacity)):undefined,showLabels:d.showLabels!==false});
 }
 return result;
}
export function readDrawings(key:string):Drawing[]{try{return sanitizeDrawings(JSON.parse(localStorage.getItem(key)??"[]"))}catch{return []}}
export const anchors=(d:Drawing)=>[d.a,...(d.b?[d.b]:[]),...(d.c?[d.c]:[]),...(d.extra??[])];
export const nearestAnchor=(drawings:Drawing[],p:Pixel,convert:(p:Point)=>Pixel|null):{index:number;anchor:number}|null=>{let result:{index:number;anchor:number}|null=null,dist=14;for(const [i,d] of drawings.entries())for(const [j,a] of anchors(d).entries()){const px=convert(a);if(!px)continue;const distance=Math.hypot(px.x-p.x,px.y-p.y);if(distance<=dist){dist=distance;result={index:i,anchor:j}}}return result};
export function drawingLevels(d:Drawing):number[]{
 return d.levels??(d.kind==="fib"?[0,.236,.382,.5,.618,.705,.786,1]:d.kind==="fibext"?[0,.618,1,1.272,1.618,2,2.618]:d.kind==="fibfan"?[.236,.382,.5,.618,.786,1]:d.kind==="gannfan"?[.125,.25,.333333,.5,1,2,3,4,8]:d.kind==="fibtime"?[0,1,2,3,5,8,13,21]:[0,.382,.5,.618,1,1.618,2.618]);
}
export const drawingLineStyle=(d:Drawing)=>d.lineStyle??(d.dashed?"dashed":"solid");
const fmt=(n:number)=>n.toLocaleString("en-US",{maximumFractionDigits:4});
type Overlay={drawings:Drawing[];selected:number|null;pending:Point[];hover:Point|null;hidden:boolean;convert:(p:Point)=>Pixel|null;priceY:(p:number)=>number|null};
export function drawOverlay(target:Parameters<IPrimitivePaneRenderer["draw"]>[0],o:Overlay){
 target.useMediaCoordinateSpace(({context:ctx,mediaSize})=>{
 const w=mediaSize.width,h=mediaSize.height;
 const line=(a:Pixel,b:Pixel)=>{ctx.beginPath();ctx.moveTo(a.x,a.y);ctx.lineTo(b.x,b.y);ctx.stroke()};
 const label=(s:string,x:number,y:number)=>{ctx.fillText(s,x+4,y-4)};
 const rect=(a:Pixel,b:Pixel,fill:string)=>{const x=Math.min(a.x,b.x),y=Math.min(a.y,b.y),dx=Math.abs(a.x-b.x),dy=Math.abs(a.y-b.y);ctx.fillStyle=fill;ctx.fillRect(x,y,dx,dy);ctx.strokeRect(x,y,dx,dy)};
 const extend=(a:Pixel,b:Pixel,both:boolean)=>{const dx=b.x-a.x,dy=b.y-a.y;if(Math.abs(dx)<.001){line(both?{x:a.x,y:0}:a,{x:a.x,y:dy>=0?h:0});return}const edge=dx>=0?w:0,left=dx>=0?0:w;line(both?{x:left,y:a.y+(left-a.x)*dy/dx}:a,{x:edge,y:a.y+(edge-a.x)*dy/dx})};
 ctx.save();ctx.font="11px system-ui";ctx.lineJoin="round";ctx.lineCap="round";
 if(!o.hidden)o.drawings.forEach((d,i)=>{
 const a=o.convert(d.a),b=d.b?o.convert(d.b):null,c=d.c?o.convert(d.c):null;
 const py=o.priceY(d.a.price);const horizontal=d.kind==="level";if(!a&&!(horizontal&&py!==null))return;
 const p=a??{x:0,y:py!},ink=d.color??"#60a5fa";const fill=ink+Math.round((d.fillOpacity??.13)*255).toString(16).padStart(2,"0");ctx.strokeStyle=ink;ctx.fillStyle=ink;ctx.lineWidth=d.width??1.5;ctx.font=(d.fontSize??11)+"px system-ui";const style=drawingLineStyle(d);ctx.setLineDash(style==="dashed"?[6,4]:style==="dotted"?[1,4]:[]);
 switch(d.kind){
 case "level":case "ray":line({x:d.kind==="level"?0:p.x,y:p.y},{x:w,y:p.y});if(d.showLabels!==false)label(fmt(d.a.price),Math.max(0,d.kind==="level"?0:p.x),p.y);break;
 case "vertical":line({x:p.x,y:0},{x:p.x,y:h});break;
 case "cross":line({x:0,y:p.y},{x:w,y:p.y});line({x:p.x,y:0},{x:p.x,y:h});break;
 case "text":label(d.text??"Note",p.x,p.y);break;
 case "trend":if(b)line(p,b);break;
 case "trendray":case "extended":if(b)extend(p,b,d.kind==="extended");break;
 case "arrow":if(b){line(p,b);const t=Math.atan2(b.y-p.y,b.x-p.x);for(const v of [-.5,.5])line(b,{x:b.x-12*Math.cos(t+v),y:b.y-12*Math.sin(t+v)})}break;
 case "box":if(b)rect(p,b,fill);break;
 case "ellipse":if(b){ctx.beginPath();ctx.ellipse((p.x+b.x)/2,(p.y+b.y)/2,Math.max(.5,Math.abs(p.x-b.x)/2),Math.max(.5,Math.abs(p.y-b.y)/2),0,0,Math.PI*2);ctx.fillStyle=fill;ctx.fill();ctx.stroke()}break;
 case "triangle":if(b&&c){ctx.beginPath();ctx.moveTo(p.x,p.y);ctx.lineTo(b.x,b.y);ctx.lineTo(c.x,c.y);ctx.closePath();ctx.fillStyle=fill;ctx.fill();ctx.stroke()}break;
 case "channel":if(b&&c){const dx=b.x-p.x,dy=b.y-p.y;if(Math.abs(dx)>.001){const shift=c.y-(p.y+(c.x-p.x)*dy/dx),a2={x:p.x,y:p.y+shift},b2={x:b.x,y:b.y+shift};ctx.beginPath();ctx.moveTo(p.x,p.y);ctx.lineTo(b.x,b.y);ctx.lineTo(b2.x,b2.y);ctx.lineTo(a2.x,a2.y);ctx.closePath();ctx.fillStyle=fill;ctx.fill();line(p,b);line(a2,b2)}}break;
 case "pitchfork":if(b&&c){const mid={x:(b.x+c.x)/2,y:(b.y+c.y)/2},dx=mid.x-p.x,dy=mid.y-p.y;line(p,mid);extend(p,mid,false);extend(b,{x:b.x+dx,y:b.y+dy},false);extend(c,{x:c.x+dx,y:c.y+dy},false)}break;
 case "fib":case "fibext":if(b&&d.b&&(d.kind==="fib"||d.c)){const levels=drawingLevels(d);const origin=d.kind==="fib"?d.a.price:d.c!.price;for(const f of levels){const price=origin+(d.b.price-d.a.price)*f,y=o.priceY(price);if(y!==null){line({x:Math.min(p.x,b.x),y},{x:w,y});if(d.showLabels!==false)label(f+" · "+fmt(price),Math.min(p.x,b.x),y)}}}break;
 case "fibfan":case "gannfan":if(b&&d.b){const ratios=drawingLevels(d);for(const ratio of ratios){const price=d.a.price+(d.b.price-d.a.price)*ratio,y=o.priceY(price);if(y!==null){extend(p,{x:b.x,y},false);if(d.showLabels!==false)label(ratio.toFixed(3),b.x,y)}}}break;
 case "fibchannel":if(b&&c&&d.b&&d.c&&Math.abs(b.x-p.x)>.001){const slope=(d.b.price-d.a.price)/(b.x-p.x),shift=d.c.price-d.a.price-(c.x-p.x)*slope;for(const ratio of drawingLevels(d)){const y1=o.priceY(d.a.price+shift*ratio),y2=o.priceY(d.b.price+shift*ratio);if(y1!==null&&y2!==null){line({x:p.x,y:y1},{x:b.x,y:y2});if(d.showLabels!==false)label(String(ratio),p.x,y1)}}}break;
 case "gannbox":if(b){rect(p,b,fill);ctx.strokeStyle=ink;ctx.fillStyle=ink;for(const ratio of [.25,.5,.75]){const x=p.x+(b.x-p.x)*ratio,y=p.y+(b.y-p.y)*ratio;line({x,y:p.y},{x,y:b.y});line({x:p.x,y},{x:b.x,y})}line(p,b);line({x:p.x,y:b.y},{x:b.x,y:p.y})}break;
 case "waveabc":case "waveimpulse":{const coords=anchors(d).map(o.convert);for(let j=1;j<coords.length;j++){const prev=coords[j-1],current=coords[j];if(prev&&current){line(prev,current);if(d.showLabels!==false)label(d.kind==="waveabc"?["A","B","C"][j-1]:String(j),current.x,current.y)}}break}
 case "fibtime":if(b){for(const f of [0,1,2,3,5,8,13,21]){const x=p.x+(b.x-p.x)*f;line({x,y:0},{x,y:h});if(d.showLabels!==false)label(String(f),x,16)}}break;
 case "measure":if(b&&d.b){rect(p,b,fill);ctx.fillStyle=ink;if(d.showLabels!==false)label(fmt(d.b.price-d.a.price)+" · "+((d.b.price/d.a.price-1)*100).toFixed(2)+"% · "+(Math.abs(Date.parse(d.b.date)-Date.parse(d.a.date))/3600000).toFixed(1)+"h",Math.min(p.x,b.x),Math.min(p.y,b.y))}break;
 case "position":if(b&&c&&d.b&&d.c){const right=Math.max(p.x+60,b.x,c.x),left=Math.min(p.x,b.x,c.x);ctx.strokeStyle="#ef5350";rect({x:left,y:p.y},{x:right,y:b.y},"#ef5350"+Math.round((d.fillOpacity??.19)*255).toString(16).padStart(2,"0"));ctx.strokeStyle="#26a69a";rect({x:left,y:p.y},{x:right,y:c.y},"#26a69a"+Math.round((d.fillOpacity??.19)*255).toString(16).padStart(2,"0"));ctx.fillStyle=ink;if(d.showLabels!==false)label("R:R "+(Math.abs(d.c.price-d.a.price)/Math.abs(d.b.price-d.a.price)).toFixed(2)+" · "+fmt(d.a.price),left,p.y);ctx.fillStyle="#ef5350";if(d.showLabels!==false)label("SL "+fmt(d.b.price),left,b.y);ctx.fillStyle="#26a69a";if(d.showLabels!==false)label("TP "+fmt(d.c.price),left,c.y)}break;
 }
 ctx.setLineDash([]);if(i===o.selected){ctx.fillStyle=ink;for(const z of anchors(d).map(o.convert))if(z){ctx.beginPath();ctx.arc(z.x,z.y,4,0,Math.PI*2);ctx.fill()}}
 });
 ctx.strokeStyle="#d1d5db";ctx.fillStyle="#d1d5db";ctx.setLineDash([4,4]);const preview=o.pending.map(o.convert).filter((x):x is Pixel=>x!==null);const hover=o.hover?o.convert(o.hover):null;for(let i=1;i<preview.length;i++)line(preview[i-1],preview[i]);if(preview.length&&hover)line(preview[preview.length-1],hover);for(const p of preview){ctx.beginPath();ctx.arc(p.x,p.y,4,0,Math.PI*2);ctx.fill()}
 ctx.restore();
 });
}


// A completed placement disarms the tool unless the user explicitly enables
// repeated drawing. Multi-anchor tools remain active until the last anchor.
export function advancePlacement(tool:Tool,pending:Point[],point:Point,stay:boolean):{tool:Tool;pending:Point[];completed:Point[]|null}{
 const count=pointsNeeded(tool);
 if(count===0)return {tool,pending:[],completed:null};
 const anchors=[...pending,point];
 if(anchors.length<count)return {tool,pending:anchors,completed:null};
 if(tool==="position"&&(anchors[0].price===anchors[1].price||(anchors[1].price-anchors[0].price)*(anchors[2].price-anchors[0].price)>=0))return {tool,pending:[],completed:null};
 return {tool:stay?tool:"cursor",pending:[],completed:anchors};
}

export function relocateAnchor(d:Drawing,index:number,point:Point):Drawing|null{
 if(d.locked||!validPoint(point)||index<0||index>=pointsNeeded(d.kind)||!Number.isInteger(index))return null;
 const next:Drawing=index<3?{...d,[["a","b","c"][index]]:point}:{...d,extra:(d.extra??[]).map((p,i)=>i===index-3?point:p)};
 if(next.kind==="position"&&next.b&&next.c&&(next.a.price===next.b.price||(next.b.price-next.a.price)*(next.c.price-next.a.price)>=0))return null;
 return next;
}
