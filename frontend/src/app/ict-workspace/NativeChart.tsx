"use client";
import ChartResearchTools from "./ChartResearchTools";
import ChartTemplates from "./ChartTemplates";
import DrawingToolbar from "./DrawingToolbar";
import {useEffect,useId,useMemo,useRef,useState} from "react";
import {createChart,CandlestickSeries,BarSeries,LineSeries,AreaSeries,BaselineSeries,HistogramSeries,ColorType,CrosshairMode,PriceScaleMode,LineStyle} from "lightweight-charts";
import type {IChartApi,ISeriesApi,IPriceLine,MouseEventParams,Time,UTCTimestamp,IPanePrimitive,IPrimitivePaneRenderer,LogicalRange,Logical} from "lightweight-charts";
import type {IctWorkspace,TerminalSignal} from "@/lib/apiClient";
import {computeStudy,normalizeBars,heikin,timeOf,studyNames,validStudy} from "./chartStudies";
import type {Bar,Study,StudyConfig} from "./chartStudies";
import {drawOverlay,sharedDrawingKey,loadSharedDrawings,drawingSyncEvent,projectLogicalTime,sanitizeDrawings,toolList,pointsNeeded,nearestAnchor,advancePlacement,relocateAnchor,hitDrawing} from "./chartDrawings";
import type {Drawing,Point,Tool} from "./chartDrawings";
export type FormingBar=Bar&{provisional:true;samples:number;as_of:string};
export type Props={data:Pick<IctWorkspace,"asset"|"bars"|"zones"|"targets"|"structure">;signal?:TerminalSignal|null;frame?:string;liveQuote?:number|null;forming?:FormingBar|null;mt5?:boolean;quoteLabel?:string;syncGroup?:string};
type Style="candles"|"hollow"|"bars"|"line"|"area"|"baseline"|"heikin";
type Main=ISeriesApi<"Candlestick">|ISeriesApi<"Bar">|ISeriesApi<"Line">|ISeriesApi<"Area">|ISeriesApi<"Baseline">;
type PlotSeries=ISeriesApi<"Line">|ISeriesApi<"Histogram">;
type Engine={chart:IChartApi;main:Main;setBars:(bars:Bar[],incremental:boolean,previousLength:number)=>void;plots:{series:PlotSeries;config:StudyConfig;index:number}[];lines:IPriceLine[];redraw:()=>void};
const stamp=(d:string)=>timeOf(d) as UTCTimestamp;
const fmt=(n:number|undefined|null)=>n==null?"—":n.toLocaleString("en-US",{maximumFractionDigits:4});
const btn="min-h-8 rounded-md border border-border bg-panel px-2.5 py-1.5 text-[11px] font-medium hover:border-gold disabled:opacity-40";
const toggle=(on:boolean)=>btn+(on?" border-gold/50 bg-gold/10 text-gold":" text-muted");
const defaults:StudyConfig[]=[];
const colors=["#f59e0b","#a78bfa","#38bdf8","#26a69a","#ef5350","#e879f9"];
function saveFile(url:string,name:string){const a=document.createElement("a");a.href=url;a.download=name;a.click()}
function mainSeries(chart:IChartApi,style:Style):{main:Main;setBars:Engine["setBars"]}{
 const common={lastValueVisible:true,priceLineVisible:true};
 const ohlc=(bars:Bar[])=>bars.map(b=>({time:stamp(b.datetime),open:b.open,high:b.high,low:b.low,close:b.close}));
 const values=(bars:Bar[])=>bars.map(b=>({time:stamp(b.datetime),value:b.close}));
 if(style==="bars"){const s=chart.addSeries(BarSeries,{...common,upColor:"#26a69a",downColor:"#ef5350"});return {main:s,setBars:(b,inc,n)=>{const rows=ohlc(b);if(inc)rows.slice(Math.max(0,n-1)).forEach(x=>s.update(x));else s.setData(rows)}}}
 if(style==="line"){const s=chart.addSeries(LineSeries,{...common,color:"#38bdf8",lineWidth:2});return {main:s,setBars:(b,inc,n)=>{const rows=values(b);if(inc)rows.slice(Math.max(0,n-1)).forEach(x=>s.update(x));else s.setData(rows)}}}
 if(style==="area"){const s=chart.addSeries(AreaSeries,{...common,lineColor:"#38bdf8",topColor:"#38bdf855",bottomColor:"#38bdf800"});return {main:s,setBars:(b,inc,n)=>{const rows=values(b);if(inc)rows.slice(Math.max(0,n-1)).forEach(x=>s.update(x));else s.setData(rows)}}}
 if(style==="baseline"){const s=chart.addSeries(BaselineSeries,{...common,baseValue:{type:"price",price:0}});return {main:s,setBars:(b,inc,n)=>{if(b.length)s.applyOptions({baseValue:{type:"price",price:b[0].close}});const rows=values(b);if(inc)rows.slice(Math.max(0,n-1)).forEach(x=>s.update(x));else s.setData(rows)}}}
 const s=chart.addSeries(CandlestickSeries,{...common,upColor:style==="hollow"?"#00000000":"#26a69a",downColor:"#ef5350",borderVisible:style==="hollow",borderUpColor:"#26a69a",borderDownColor:"#ef5350",wickUpColor:"#26a69a",wickDownColor:"#ef5350"});
 return {main:s,setBars:(b,inc,n)=>{const rows=ohlc(style==="heikin"?heikin(b):b);if(inc)rows.slice(Math.max(0,n-1)).forEach(x=>s.update(x));else s.setData(rows)}};
}
function canIncrement(prev:Bar[],next:Bar[]){return prev.length>0&&next.length>=prev.length&&next.length-prev.length<=2&&prev.slice(0,-1).every((b,i)=>{const c=next[i];return c&&b.datetime===c.datetime&&b.open===c.open&&b.high===c.high&&b.low===c.low&&b.close===c.close})&&prev[prev.length-1].datetime===next[prev.length-1]?.datetime}
export default function NativeChart({data,signal=null,frame="daily",liveQuote=null,forming=null,quoteLabel="LIVE BID",syncGroup,mt5=false}:Props){
 const root=useRef<HTMLDivElement>(null),host=useRef<HTMLDivElement>(null),engine=useRef<Engine|null>(null),oldBars=useRef<Bar[]>([]),lastRange=useRef<LogicalRange|null>(null);
 const completed=useMemo(()=>normalizeBars(data.bars),[data.bars]);
 const partial=forming&&(!completed.length||timeOf(forming.datetime)>timeOf(completed[completed.length-1].datetime))&&normalizeBars([forming]).length?forming:null;
 const [style,setStyle]=useState<Style>("candles"),[studies,setStudies]=useState<StudyConfig[]>(defaults),[study,setStudy]=useState<Study>("EMA"),[period,setPeriod]=useState(20),[studyColor,setStudyColor]=useState(colors[0]),[indicatorMenu,setIndicatorMenu]=useState(false);
 const [studySource,setStudySource]=useState<NonNullable<StudyConfig["source"]>>("close"),[deviation,setDeviation]=useState(2),[fast,setFast]=useState(12),[slow,setSlow]=useState(26),[signalPeriod,setSignalPeriod]=useState(9),[formula,setFormula]=useState("EMA(close, 20)"),[studyPane,setStudyPane]=useState(true),[editingStudy,setEditingStudy]=useState<number|null>(null);
 const studyDraft:StudyConfig={id:study,period,color:studyColor,source:studySource,...(study==="MACD"?{fast,slow,signal:signalPeriod}:{}),...(study==="Bollinger"?{deviation}:{}),...(study==="Custom"?{formula,pane:studyPane}:{})};
 const [theme,setTheme]=useState<"dark"|"light">("dark"),[scale,setScale]=useState<"linear"|"log"|"percent"|"indexed">("linear"),[grid,setGrid]=useState(true),[magnet,setMagnet]=useState(false),[expanded,setExpanded]=useState(false);
 const [showZones,setZones]=useState(true),[showTargets,setTargets]=useState(true),[showStructure,setStructure]=useState(true),[showTrade,setTrade]=useState(true);
 const [tool,setTool]=useState<Tool>("cursor"),[drawings,setDrawings]=useState<Drawing[]>([]),[loaded,setLoaded]=useState(false),[selected,setSelected]=useState<number|null>(null),[pending,setPending]=useState<Point[]>([]),[editAnchor,setEditAnchor]=useState<number|null>(null),[hidden,setHidden]=useState(false);
 const [ink,setInk]=useState("#60a5fa"),[width,setWidth]=useState(2),[dashed,setDashed]=useState(false),[note,setNote]=useState(""),[undo,setUndo]=useState<Drawing[][]>([]),[redo,setRedo]=useState<Drawing[][]>([]);
 const [hover,setHover]=useState<Bar|null>(null),[replay,setReplay]=useState<number|null>(null),[playing,setPlaying]=useState(false),[speed,setSpeed]=useState(700),[date,setDate]=useState("");
 const [templatesOpen,setTemplatesOpen]=useState(false);
 const templatesId=useId();
 const sourceKey=(mt5?"native":"institutional")+":"+data.asset+":"+frame;
 const storageKey=sharedDrawingKey(data.asset,mt5);
 const lastShared=useRef<string|null>(null);
 const settingsKey="macro-chart-settings-v1:"+data.asset+":"+frame;
 const bars=useMemo(()=>replay===null?(partial?[...completed,partial]:completed):completed.slice(0,Math.max(1,Math.min(replay,completed.length))),[completed,partial,replay]);
 const [stayDrawing,setStayDrawing]=useState(false);
 const model=useRef({drawings,pending,selected,hidden,tool,magnet,ink,width,dashed,note,editAnchor,bars,stayDrawing,replay});
 const aiOverlay=useRef<Drawing[]>([]),hoverPoint=useRef<Point|null>(null);
 const lastPaint=useRef(0);
 const times=useMemo(()=>bars.map(b=>timeOf(b.datetime)),[bars]);
 const drawingTimes=useRef(times);
 useEffect(()=>{drawingTimes.current=times;engine.current?.redraw()},[times]);
 useEffect(()=>{const timer=window.setTimeout(()=>{const rows=loadSharedDrawings(localStorage,data.asset,mt5);lastShared.current=JSON.stringify(rows);setDrawings(rows);try{const p=JSON.parse(localStorage.getItem(settingsKey)??"{}");if(["candles","hollow","bars","line","area","baseline","heikin"].includes(p.style))setStyle(p.style);if(p.theme==="light"||p.theme==="dark")setTheme(p.theme);if(["linear","log","percent","indexed"].includes(p.scale))setScale(p.scale);if(typeof p.grid==="boolean")setGrid(p.grid);if(typeof p.magnet==="boolean")setMagnet(p.magnet);if(Array.isArray(p.studies))setStudies(p.studies.filter(validStudy).slice(0,8))}catch{/* use defaults */}setLoaded(true)},0);return()=>window.clearTimeout(timer)},[storageKey,settingsKey,data.asset,mt5]);
 useEffect(()=>{
  if(!loaded)return;
  const sync=()=>{const rows=loadSharedDrawings(localStorage,data.asset,mt5),raw=JSON.stringify(rows);if(raw===lastShared.current)return;lastShared.current=raw;model.current={...model.current,drawings:rows,selected:null,editAnchor:null,pending:[]};setDrawings(rows);setSelected(null);setEditAnchor(null);setPending([]);setUndo([]);setRedo([])};
  const onStorage=(e:StorageEvent)=>{if(e.key===storageKey)sync()};
  const onLocal=(e:Event)=>{if((e as CustomEvent).detail===storageKey)sync()};
  window.addEventListener("storage",onStorage);window.addEventListener(drawingSyncEvent,onLocal);
  return()=>{window.removeEventListener("storage",onStorage);window.removeEventListener(drawingSyncEvent,onLocal)};
 },[loaded,storageKey,data.asset,mt5]);
 useEffect(()=>{if(!loaded)return;const raw=JSON.stringify(sanitizeDrawings(drawings));if(raw===lastShared.current)return;lastShared.current=raw;try{localStorage.setItem(storageKey,raw);window.dispatchEvent(new CustomEvent(drawingSyncEvent,{detail:storageKey}))}catch{/* storage unavailable */}},[loaded,storageKey,drawings]);
 useEffect(()=>{if(loaded)try{localStorage.setItem(settingsKey,JSON.stringify({style,theme,studies,scale,grid,magnet}))}catch{/* storage unavailable */}},[loaded,settingsKey,style,theme,studies,scale,grid,magnet]);
 useEffect(()=>{model.current={drawings,pending,selected,hidden,tool,magnet,ink,width,dashed,note,editAnchor,bars,stayDrawing,replay};engine.current?.redraw()},[drawings,pending,selected,hidden,tool,magnet,ink,width,dashed,note,editAnchor,bars,stayDrawing,replay]);
 useEffect(()=>{
  const el=host.current;if(!el)return;
  const chart=createChart(el,{autoSize:true,layout:{background:{type:ColorType.Solid,color:"#000000"},textColor:"#b2b5be",fontSize:12,attributionLogo:true},grid:{vertLines:{color:"#202020"},horzLines:{color:"#202020"}},rightPriceScale:{borderColor:"#333333",scaleMargins:{top:.1,bottom:.1}},timeScale:{borderColor:"#333333",timeVisible:true,secondsVisible:false,rightOffset:8,barSpacing:8,minBarSpacing:1.5},crosshair:{mode:CrosshairMode.Normal},handleScroll:true,handleScale:true});
  const {main,setBars}=mainSeries(chart,style);
  const plots:Engine["plots"]=[];let pane=1;
  for(const config of studies){const definitions=computeStudy([],config);const paneIndex=definitions.some(p=>p.pane)?pane++:0;definitions.forEach((p,index)=>{const options={color:p.color,title:p.name,priceLineVisible:false,lastValueVisible:true};const series=p.histogram?chart.addSeries(HistogramSeries,options,paneIndex):chart.addSeries(LineSeries,{...options,lineWidth:1},paneIndex);plots.push({series,config,index})})}
  let requestUpdate=()=>{};
  const convert=(p:Point)=>{const scale=chart.timeScale(),t=stamp(p.date),y=main.priceToCoordinate(p.price);let x=scale.timeToCoordinate(t);
   if(x===null){const times=drawingTimes.current;if(model.current.replay!==null&&t>(times.at(-1)??-Infinity))return null;const logical=projectLogicalTime(times,t);if(logical!==null)x=scale.logicalToCoordinate(logical as Logical)}
   return x===null||y===null||!Number.isFinite(x)||!Number.isFinite(y)?null:{x,y}};
  const renderer:IPrimitivePaneRenderer={draw(target){const m=model.current;drawOverlay(target,{drawings:aiOverlay.current,selected:null,pending:[],hover:null,hidden:false,convert,priceY:p=>main.priceToCoordinate(p)});drawOverlay(target,{drawings:m.drawings,selected:m.selected,pending:m.pending,hover:hoverPoint.current,hidden:m.hidden,convert,priceY:p=>main.priceToCoordinate(p)})}};
  const primitive:IPanePrimitive<Time>={attached:({requestUpdate:update})=>{requestUpdate=update},paneViews:()=>[{zOrder:()=>"top",renderer:()=>renderer}]};
  chart.panes()[0].attachPrimitive(primitive);
  engine.current={chart,main,setBars,plots,lines:[],redraw:()=>requestUpdate()};oldBars.current=[];
  const getPoint=(e:MouseEventParams<Time>):Point|null=>{if((e.paneIndex!==undefined&&e.paneIndex!==0)||!e.point||typeof e.time!=="number")return null;const rawPrice=main.coordinateToPrice(e.point.y);if(rawPrice===null||!Number.isFinite(rawPrice)||rawPrice<=0)return null;let price:number=rawPrice;const row=model.current.bars.find(b=>stamp(b.datetime)===e.time);if(!row)return null;if(model.current.magnet)price=[row.open,row.high,row.low,row.close].reduce((a,b)=>Math.abs(a-price!)<Math.abs(b-price!)?a:b);return {date:row.datetime,price}};
  const onMove=(e:MouseEventParams<Time>)=>{const m=model.current;const p=getPoint(e);hoverPoint.current=p;requestUpdate();const t=performance.now();if(t-lastPaint.current>35){lastPaint.current=t;setHover(typeof e.time==="number"?m.bars.find(b=>stamp(b.datetime)===e.time)??null:null)}};
  const onClick=(e:MouseEventParams<Time>)=>{const m=model.current;if(!e.point||(e.paneIndex!==undefined&&e.paneIndex!==0))return;
   if(m.hidden)return;
   if(m.tool==="cursor"||m.tool==="select"){
    if(m.editAnchor!==null&&m.selected!==null){const p=getPoint(e),d=m.drawings[m.selected];if(!p||!d||d.locked)return;const next=relocateAnchor(d,m.editAnchor,p);if(!next)return;const rows=m.drawings.map((x,i)=>i===m.selected?next:x);model.current={...m,drawings:rows,editAnchor:null};setUndo(v=>[...v.slice(-29),m.drawings]);setRedo([]);setDrawings(rows);setEditAnchor(null);return}
    const found=hitDrawing(m.drawings,e.point,convert,p=>main.priceToCoordinate(p),chart.timeScale().width(),chart.panes()[0].getHeight());
    model.current={...m,selected:found,editAnchor:null};setSelected(found);setEditAnchor(null);requestUpdate();return;
   }
   const p=getPoint(e);if(!p)return;
   const placement=advancePlacement(m.tool,m.pending,p,m.stayDrawing);
   model.current={...m,tool:placement.tool,pending:placement.pending};
   setPending(placement.pending);setTool(placement.tool);
   if(!placement.completed)return;
   const a=placement.completed;
   const drawing:Drawing={kind:m.tool,a:a[0],...(a[1]?{b:a[1]}:{}),...(a[2]?{c:a[2]}:{}),...(a.length>3?{extra:a.slice(3)}:{}),color:m.ink,width:m.width,dashed:m.dashed,...(m.tool==="text"?{text:m.note.trim().slice(0,160)||"Note"}:{})};
   setUndo(v=>[...v.slice(-29),m.drawings]);setRedo([]);const nextDrawings=[...m.drawings.slice(-199),drawing];model.current={...model.current,drawings:nextDrawings,selected:null};setDrawings(nextDrawings);setSelected(null);
  };
  // Intercept a selected anchor before the chart's normal pan handler.
  // Commit once on release so undo restores the entire gesture.
  let drag:{pointer:number;index:number;anchor:number;original:Drawing[];next:Drawing[]}|null=null;
  const pixel=(e:PointerEvent)=>{const rect=el.getBoundingClientRect();return {x:e.clientX-rect.left,y:e.clientY-rect.top}};
  const dragPoint=(e:PointerEvent):Point|null=>{
   const p=pixel(e);if(p.x<0||p.y<0||p.y>chart.panes()[0].getHeight())return null;
   const t=chart.timeScale().coordinateToTime(p.x),raw=main.coordinateToPrice(p.y);
   if(typeof t!=="number"||raw===null||!Number.isFinite(raw)||raw<=0)return null;
   const row=model.current.bars.find(b=>stamp(b.datetime)===t);if(!row)return null;
   const price=model.current.magnet?[row.open,row.high,row.low,row.close].reduce((a,b)=>Math.abs(a-raw)<=Math.abs(b-raw)?a:b):raw;
   return {date:row.datetime,price};
  };
  const down=(e:PointerEvent)=>{
   const m=model.current;if(e.button!==0||m.hidden||(m.tool!=="select"&&m.tool!=="cursor")||m.selected===null||m.editAnchor!==null)return;
   const found=nearestAnchor(m.drawings,pixel(e),convert);
   if(!found||found.index!==m.selected||m.drawings[found.index].locked)return;
   e.preventDefault();e.stopImmediatePropagation();drag={pointer:e.pointerId,index:found.index,anchor:found.anchor,original:m.drawings,next:m.drawings};el.setPointerCapture(e.pointerId);
  };
  const move=(e:PointerEvent)=>{
   if(!drag||drag.pointer!==e.pointerId)return;e.preventDefault();e.stopImmediatePropagation();
   const point=dragPoint(e);if(!point)return;
   const replacement=relocateAnchor(drag.original[drag.index],drag.anchor,point);if(!replacement)return;
   drag.next=drag.original.map((d,i)=>i===drag!.index?replacement:d);model.current={...model.current,drawings:drag.next};requestUpdate();
  };
  const end=(e:PointerEvent)=>{
   if(!drag||drag.pointer!==e.pointerId)return;e.preventDefault();e.stopImmediatePropagation();
   const d=drag;drag=null;const commit=e.type==="pointerup"&&d.next!==d.original;
   const next=commit?d.next:d.original;model.current={...model.current,drawings:next};
   if(commit){setUndo(v=>[...v.slice(-29),d.original]);setRedo([]);setDrawings(next)}requestUpdate();
   if(el.hasPointerCapture(e.pointerId))el.releasePointerCapture(e.pointerId);
  };
  el.addEventListener("pointerdown",down,true);el.addEventListener("pointermove",move,true);el.addEventListener("pointerup",end,true);el.addEventListener("pointercancel",end,true);el.addEventListener("lostpointercapture",end,true);
  // Only a user gesture can originate a linked visible-time-range change.
  // Receiving a range cancels that permission to avoid clamping feedback.
  let activeUntil=0;
  const arm=()=>{activeUntil=performance.now()+800};
  const armMove=(event:PointerEvent)=>{if(event.buttons)arm()};
  const linkedRange=(range:{from:Time;to:Time}|null)=>{
   if(!syncGroup||model.current.replay!==null||performance.now()>activeUntil||!range||typeof range.from!=="number"||typeof range.to!=="number")return;
   window.dispatchEvent(new CustomEvent("macro-chart-linked-range",{detail:{group:syncGroup,source:el,from:range.from,to:range.to}}));
  };
  const receive=(event:Event)=>{
   const d=(event as CustomEvent).detail;
   if(!syncGroup||model.current.replay!==null||!d||d.group!==syncGroup||d.source===el||!Number.isFinite(d.from)||!Number.isFinite(d.to)||d.from>=d.to||!model.current.bars.length)return;
   activeUntil=0;try{chart.timeScale().setVisibleRange({from:d.from as UTCTimestamp,to:d.to as UTCTimestamp})}catch{/* no overlapping loaded dates */}
  };
  if(syncGroup){el.addEventListener("wheel",arm,{passive:true});el.addEventListener("pointerdown",arm);el.addEventListener("pointermove",armMove);window.addEventListener("macro-chart-linked-range",receive);chart.timeScale().subscribeVisibleTimeRangeChange(linkedRange)}
  chart.subscribeCrosshairMove(onMove);chart.subscribeClick(onClick);
  return()=>{if(syncGroup){el.removeEventListener("wheel",arm);el.removeEventListener("pointerdown",arm);el.removeEventListener("pointermove",armMove);window.removeEventListener("macro-chart-linked-range",receive);chart.timeScale().unsubscribeVisibleTimeRangeChange(linkedRange)}el.removeEventListener("pointerdown",down,true);el.removeEventListener("pointermove",move,true);el.removeEventListener("pointerup",end,true);el.removeEventListener("pointercancel",end,true);el.removeEventListener("lostpointercapture",end,true);lastRange.current=chart.timeScale().getVisibleLogicalRange();chart.unsubscribeClick(onClick);chart.unsubscribeCrosshairMove(onMove);chart.remove();engine.current=null};
 },[style,studies,syncGroup]);
 useEffect(()=>{const e=engine.current;if(!e)return;const dark=theme==="dark";e.chart.applyOptions({layout:{background:{type:ColorType.Solid,color:dark?"#000000":"#ffffff"},textColor:dark?"#b2b5be":"#343a46"},grid:{vertLines:{visible:grid,color:dark?"#202020":"#edf0f3"},horzLines:{visible:grid,color:dark?"#202020":"#edf0f3"}},crosshair:{mode:magnet?CrosshairMode.Magnet:CrosshairMode.Normal},rightPriceScale:{mode:scale==="log"?PriceScaleMode.Logarithmic:scale==="percent"?PriceScaleMode.Percentage:scale==="indexed"?PriceScaleMode.IndexedTo100:PriceScaleMode.Normal},handleScroll:tool==="cursor"||tool==="select"});e.redraw()},[theme,grid,magnet,scale,tool,style,studies,syncGroup]);
 useEffect(()=>{
  const e=engine.current;if(!e)return;const prev=oldBars.current,inc=canIncrement(prev,bars);const range=e.chart.timeScale().getVisibleRange();e.setBars(bars,inc,prev.length);
  for(const p of e.plots){const plot=computeStudy(bars,p.config)[p.index];const rows=bars.map((b,i)=>plot.values[i]===null?{time:stamp(b.datetime)}:{time:stamp(b.datetime),value:plot.values[i]!});p.series.setData(rows)}
  if(!prev.length&&bars.length){if(lastRange.current)e.chart.timeScale().setVisibleLogicalRange(lastRange.current);else e.chart.timeScale().setVisibleLogicalRange({from:Math.max(0,bars.length-100),to:bars.length+7} as LogicalRange)}
  else if(replay!==null&&bars.length){e.chart.timeScale().scrollToRealTime()}
  else if(!inc&&range&&bars.length&&replay===null){try{e.chart.timeScale().setVisibleRange(range)}catch{/* history window changed */}}
  oldBars.current=bars;e.redraw();
 },[bars,style,studies,replay,syncGroup]);
 useEffect(()=>{const e=engine.current;if(!e)return;for(const l of e.lines)e.main.removePriceLine(l);e.lines=[];const overlays:Drawing[]=[];
  const addLine=(price:number,title:string,color:string)=>{if(Number.isFinite(price)&&price>0)e.lines.push(e.main.createPriceLine({price,title,color,lineWidth:1,lineStyle:LineStyle.Dashed,axisLabelVisible:true}))};
  // A live candle already closes at the bid. A second, auto-shifted price
  // label at the same price suggests two different levels on the axis.
  const atBid=replay===null&&style!=="heikin"&&partial!=null&&partial.close===liveQuote;
  e.main.applyOptions({priceLineVisible:!atBid,lastValueVisible:!atBid});
  if(replay===null){
   const last=completed[completed.length-1]?.datetime;
   if(showZones&&last)for(const z of data.zones.filter(z=>z.status!=="invalidated"&&z.status!=="filled").slice(-16)){const anchor=completed.find(b=>timeOf(b.datetime)>=timeOf(z.date));if(anchor&&z.high>=z.low)overlays.push({kind:"box",a:{date:anchor.datetime,price:z.high},b:{date:last,price:z.low},color:z.side>0?"#26a69a":"#ef5350",width:1})}
   if(showTargets)for(const t of data.targets.slice(0,8))addLine(t.level,"LIQ","#eab308");
   if(showStructure)for(const s of data.structure.slice(-40)){const b=completed.find(b=>timeOf(b.datetime)>=timeOf(s.date));if(b)overlays.push({kind:"text",a:{date:b.datetime,price:s.level},text:s.kind,color:"#f59e0b"})}
   if(showTrade&&signal){addLine(signal.entry,"ENTRY","#38bdf8");addLine(signal.entry_limit,"LIMIT","#38bdf8");addLine(signal.stop,"SL","#ef5350");signal.targets.forEach((t,i)=>addLine(t.price,"TP"+(i+1),"#26a69a"))}
   if(liveQuote!==null)addLine(liveQuote,quoteLabel,"#26a69a");
  }
  aiOverlay.current=overlays;e.redraw();
 },[data.zones,data.targets,data.structure,completed,showZones,showTargets,showStructure,showTrade,signal,liveQuote,quoteLabel,partial,replay,style,studies,syncGroup]);
 useEffect(()=>{if(!playing||replay===null||replay>=completed.length)return;const timer=window.setInterval(()=>setReplay(v=>v===null?null:Math.min(completed.length,v+1)),speed);return()=>window.clearInterval(timer)},[playing,replay,completed.length,speed]);
 const picked=selected===null?null:drawings[selected];

 function replace(next:Drawing[]){const prior=model.current.drawings;model.current={...model.current,drawings:next,pending:[],editAnchor:null};setUndo(v=>[...v.slice(-29),prior]);setRedo([]);setDrawings(next);setPending([]);setEditAnchor(null)}
 function edit(values:Partial<Drawing>){const m=model.current,i=m.selected;if(i===null||!m.drawings[i]||(m.drawings[i].locked&&!(Object.keys(values).length===1&&values.locked===false)))return;replace(m.drawings.map((d,j)=>j===i?{...d,...values}:d))}
 function closeDrawing(){model.current={...model.current,selected:null,editAnchor:null};setSelected(null);setEditAnchor(null)}
 function duplicateDrawing(){if(!picked||picked.locked)return;const next=[...model.current.drawings.slice(-199),{...picked,locked:false}];replace(next);model.current={...model.current,selected:next.length-1};setSelected(next.length-1)}
 function undoAction(){if(!undo.length)return;setRedo(v=>[...v.slice(-29),drawings]);setDrawings(undo[undo.length-1]);setUndo(v=>v.slice(0,-1));setSelected(null);setPending([])}
 function redoAction(){if(!redo.length)return;setUndo(v=>[...v.slice(-29),drawings]);setDrawings(redo[redo.length-1]);setRedo(v=>v.slice(0,-1));setSelected(null);setPending([])}
 function deleteSelected(){if(selected!==null&&picked&&!picked.locked){replace(drawings.filter((_,i)=>i!==selected));closeDrawing()}}
 function select(t:Tool){model.current={...model.current,tool:t,pending:[],editAnchor:null,selected:null};setTool(t);setPending([]);setEditAnchor(null);setSelected(null)}
 function fit(){engine.current?.chart.timeScale().fitContent();engine.current?.chart.priceScale("right").applyOptions({autoScale:true})}
 function screenshot(){const canvas=engine.current?.chart.takeScreenshot(true);if(canvas)saveFile(canvas.toDataURL("image/png"),data.asset+"-"+frame+".png")}
 function exportCsv(){const csv=["datetime,open,high,low,close",...bars.filter(b=>b!==partial).map(b=>[b.datetime,b.open,b.high,b.low,b.close].join(","))].join("\n");const url=URL.createObjectURL(new Blob([csv],{type:"text/csv"}));saveFile(url,data.asset+"-"+frame+".csv");setTimeout(()=>URL.revokeObjectURL(url),1000)}
 const shown=(hover&&bars.find(b=>b.datetime===hover.datetime))??bars[bars.length-1];
 return <div ref={root} tabIndex={0} className={expanded?"fixed inset-0 z-[70] flex flex-col overflow-auto bg-bg p-3":"native-chart-workspace space-y-2"} onKeyDown={e=>{if(["INPUT","SELECT","TEXTAREA"].includes((e.target as HTMLElement).tagName))return;if(e.key==="Escape"){if(selected!==null)closeDrawing();else{setExpanded(false);select("cursor")}}if(e.key==="Delete")deleteSelected();if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="z"){e.preventDefault();if(e.shiftKey)redoAction();else undoAction()}}}>
 <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-border bg-bg/40 p-2"><strong className="text-xs">{data.asset} · {frame}</strong><select aria-label="Chart type" className={btn} value={style} onChange={e=>setStyle(e.target.value as Style)}><option value="candles">Candles</option><option value="hollow">Hollow candles</option><option value="bars">Bars</option><option value="line">Line</option><option value="area">Area</option><option value="baseline">Baseline</option><option value="heikin">Heikin Ashi</option></select><button className={toggle(indicatorMenu)} onClick={()=>setIndicatorMenu(!indicatorMenu)}>Indicators ({studies.length})</button><button className={toggle(replay!==null)} disabled={!completed.length} onClick={()=>{setPlaying(false);setReplay(replay===null?Math.max(1,completed.length-50):null);setHover(null)}}>Bar replay</button><button className={btn} onClick={()=>setExpanded(v=>!v)}>{expanded?"Exit full screen":"Full screen"}</button><button type="button" className={toggle(templatesOpen)} aria-expanded={templatesOpen} aria-controls={templatesOpen?templatesId:undefined} onClick={()=>setTemplatesOpen(v=>!v)}>Templates</button><button className={btn} onClick={screenshot}>Snapshot</button><button className={btn} onClick={()=>setTheme(theme==="dark"?"light":"dark")}>{theme==="dark"?"Light":"Dark"}</button></div>
 {templatesOpen&&<div id={templatesId} className="rounded-lg border border-border p-3" data-chart-template-panel>
 <div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold">Account chart templates</h3><button type="button" className={btn} onClick={()=>setTemplatesOpen(false)} aria-label="Close chart templates">Close</button></div>
 <ChartTemplates key={sourceKey} sourceKey={sourceKey} value={{version:1,style,theme,studies,drawings,scale,grid,magnet}} onRestore={p=>{replace(p.drawings);setSelected(null);setTool("cursor");setStyle(p.style as Style);setTheme(p.theme);setStudies(p.studies);setScale(p.scale);setGrid(p.grid);setMagnet(p.magnet)}}/>
 </div>}
 {indicatorMenu&&<div className="rounded border border-border p-2 space-y-2"><div className="flex flex-wrap gap-2 items-center"><select aria-label="Indicator" className={btn} value={study} onChange={e=>{setStudy(e.target.value as Study);setEditingStudy(null)}}>{studyNames.map(s=><option key={s}>{s}</option>)}</select>{study!=="MACD"&&study!=="Custom"&&<label className="text-xs">Period <input type="number" min={2} max={300} value={period} onChange={e=>setPeriod(Number(e.target.value))} className={btn+" w-20"}/></label>}{study!=="Custom"&&<select aria-label="Study source" className={btn} value={studySource} onChange={e=>setStudySource(e.target.value as typeof studySource)}>{["close","open","high","low","hl2","hlc3"].map(s=><option key={s}>{s}</option>)}</select>}<input type="color" aria-label="Indicator color" value={studyColor} onChange={e=>setStudyColor(e.target.value)}/>
 {study==="MACD"&&<>{([["Fast",fast,setFast],["Slow",slow,setSlow],["Signal",signalPeriod,setSignalPeriod]] as const).map(([name,v,set])=><label key={name} className="text-xs">{name} <input className={btn+" w-16"} type="number" min={2} max={300} value={v} onChange={e=>set(Number(e.target.value))}/></label>)}</>}{study==="Bollinger"&&<label className="text-xs">Deviation <input className={btn+" w-20"} type="number" min=".1" max="10" step=".1" value={deviation} onChange={e=>setDeviation(Number(e.target.value))}/></label>}
 {study==="Custom"&&<><input aria-label="Custom formula" maxLength={100} className={btn+" min-w-48"} value={formula} onChange={e=>setFormula(e.target.value)}/><label className="text-xs"><input type="checkbox" checked={studyPane} onChange={e=>setStudyPane(e.target.checked)}/> Separate pane</label><span className="text-xs text-muted">SMA, EMA or ROC(source, period) × factor ± offset; type * for multiplication.</span></>}
 <button className={btn} disabled={!validStudy(studyDraft)||(editingStudy===null&&studies.length>=8)} onClick={()=>{setStudies(v=>editingStudy===null?[...v,studyDraft]:v.map((s,i)=>i===editingStudy?studyDraft:s));setEditingStudy(null)}}>{editingStudy===null?"Add":"Apply"}</button>{editingStudy!==null&&<button className={btn} onClick={()=>setEditingStudy(null)}>Cancel edit</button>}</div>
 <div className="flex flex-wrap gap-2">{studies.map((s,i)=><div key={i} className="flex items-center gap-1"><button className={toggle(editingStudy===i)} style={{color:s.color}} onClick={()=>{setEditingStudy(i);setStudy(s.id);setPeriod(s.period);setStudyColor(s.color);setStudySource(s.source??"close");setDeviation(s.deviation??2);setFast(s.fast??12);setSlow(s.slow??26);setSignalPeriod(s.signal??9);setFormula(s.formula??"EMA(close, 20)");setStudyPane(s.pane??true)}}>{s.id} {s.id==="MACD"?(s.fast??12)+"/"+(s.slow??26)+"/"+(s.signal??9):s.id==="Custom"?"formula":s.period} · Edit</button><button aria-label={"Remove "+s.id} className={btn} onClick={()=>{setEditingStudy(null);setStudies(v=>v.filter((_,j)=>i!==j))}}>×</button></div>)}</div></div>}

 <div className="flex flex-wrap items-center gap-1.5 text-xs"><button className={toggle(showZones)} onClick={()=>setZones(v=>!v)}>ICT arrays</button><button className={toggle(showTargets)} onClick={()=>setTargets(v=>!v)}>Liquidity</button><button className={toggle(showStructure)} onClick={()=>setStructure(v=>!v)}>Structure</button><button className={toggle(showTrade)} onClick={()=>setTrade(v=>!v)}>Entry / SL / TP</button><button className={toggle(grid)} onClick={()=>setGrid(v=>!v)}>Grid</button><button className={toggle(magnet)} onClick={()=>setMagnet(v=>!v)}>Magnet</button><select className={btn} aria-label="Price scale" value={scale} onChange={e=>setScale(e.target.value as typeof scale)}><option value="linear">Linear</option><option value="log">Logarithmic</option><option value="percent">Percent</option><option value="indexed">Indexed to 100</option></select></div>
 <div className="flex flex-wrap items-center gap-2 text-xs font-mono text-muted">{shown&&<span>{shown.datetime.slice(0,16).replace("T"," ")} UTC · O {fmt(shown.open)} H {fmt(shown.high)} L {fmt(shown.low)} C {fmt(shown.close)}</span>}<span>{replay!==null?"HISTORICAL REPLAY":partial?(frame==="H1"&&quoteLabel==="LIVE BID"?"Live H1 · forming at bid":"Provisional sampled candle"):"Completed provider bars"} · {bars.length} bars</span></div>
 {replay!==null&&<div className="flex flex-wrap items-center gap-2 border border-border rounded p-2"><button className={btn} disabled={replay<=1} onClick={()=>setReplay(v=>Math.max(1,(v??1)-1))}>◀ Step</button><button className={btn} disabled={replay>=completed.length} onClick={()=>setPlaying(v=>!v)}>{playing&&replay<completed.length?"Pause":"Play"}</button><button className={btn} disabled={replay>=completed.length} onClick={()=>setReplay(v=>Math.min(completed.length,(v??1)+1))}>Step ▶</button><input aria-label="Replay position" type="range" min={1} max={completed.length} value={Math.min(replay,completed.length)} onChange={e=>{setPlaying(false);setReplay(Number(e.target.value));setHover(null)}} className="flex-1"/><select className={btn} aria-label="Replay speed" value={speed} onChange={e=>setSpeed(Number(e.target.value))}><option value={1400}>0.5×</option><option value={700}>1×</option><option value={350}>2×</option><option value={175}>4×</option></select><span className="text-xs text-muted">AI overlays and live quote withheld in replay</span></div>}
 <div className="flex flex-col sm:flex-row gap-1.5"><div className="chart-tools grid grid-cols-7 content-start gap-1 rounded-lg border border-border bg-bg/40 p-1 sm:w-[76px] sm:shrink-0 sm:grid-cols-2" aria-label="Drawing tools">{toolList.map(([id,icon,name])=><button key={id} title={name} aria-label={name} aria-pressed={tool===id} className={toggle(tool===id)+" chart-tool-button"} onClick={()=>select(id)}>{icon}</button>)}<button className={toggle(stayDrawing)} aria-pressed={stayDrawing} title="Keep the current drawing tool selected after placement" onClick={()=>setStayDrawing(v=>!v)}>Stay</button><button className={toggle(hidden)} onClick={()=>{closeDrawing();setHidden(v=>!v)}}>Hide</button><button className={btn} disabled={!undo.length} onClick={undoAction}>Undo</button><button className={btn} disabled={!redo.length} onClick={redoAction}>Redo</button></div><div className="min-w-0 flex-1 space-y-1"><div className="relative"><div ref={host} className="w-full rounded-lg border border-border overflow-hidden" style={{height:expanded?"max(440px, calc(100dvh - 235px))":"clamp(400px, 65vh, 800px)"}}/>{picked&&!hidden&&<DrawingToolbar key={selected} drawing={picked} onEdit={edit} onDelete={deleteSelected} onDuplicate={duplicateDrawing} onClose={closeDrawing} moving={editAnchor} onMove={i=>{model.current={...model.current,tool:"select",editAnchor:i};setTool("select");setEditAnchor(i)}}/>}</div>{!bars.length&&<p className="text-xs text-muted">No provider bars available. Enable or collect the corresponding native feed.</p>}<div className="flex flex-wrap items-center gap-2"><label className="text-xs">Ink <input aria-label="Drawing color" type="color" value={ink} onChange={e=>setInk(e.target.value)}/></label><select aria-label="Drawing width" className={btn} value={width} onChange={e=>setWidth(Number(e.target.value))}>{[1,2,3,4,5].map(x=><option key={x} value={x}>{x}px</option>)}</select><button className={toggle(dashed)} onClick={()=>setDashed(v=>!v)}>Dashed</button>{tool==="text"&&<input aria-label="Annotation text" maxLength={160} className={btn} placeholder="Annotation text" value={note} onChange={e=>setNote(e.target.value)}/>}<span className="text-xs text-muted">{tool==="cursor"?"Click a drawing to edit it; drag, pinch or scroll to navigate.":tool==="select"?(editAnchor!==null?"Click the new anchor location.":"Select an object, then drag an unlocked anchor."):pointsNeeded(tool)-pending.length+" anchor(s) remaining · "+(stayDrawing?"repeat mode":"single use")}</span></div>
 <details className="rounded border border-border p-2"><summary className="text-xs cursor-pointer">Object tree · {drawings.length} drawings</summary><div className="flex flex-wrap gap-1 mt-2">{drawings.map((d,i)=><button key={i} className={toggle(selected===i)} onClick={()=>{model.current={...model.current,selected:i,tool:"select",editAnchor:null,pending:[]};setSelected(i);setTool("select");setEditAnchor(null);setPending([])}}>{i+1} · {d.kind}{d.locked?" · locked":""}</button>)}</div><button className={btn+" mt-2"} disabled={!drawings.some(d=>!d.locked)} onClick={()=>{replace(drawings.filter(d=>d.locked));closeDrawing()}}>Clear unlocked drawings</button></details>
 </div></div>
 <div className="flex flex-wrap gap-1.5"><button className={btn} onClick={fit}>Fit history</button><button className={btn} onClick={()=>{setReplay(null);setPlaying(false);engine.current?.chart.timeScale().scrollToRealTime()}}>Go live</button><button className={btn} onClick={()=>engine.current?.chart.priceScale("right").applyOptions({autoScale:true})}>Auto price</button><input className={btn} aria-label="Go to date" type="date" value={date} onChange={e=>setDate(e.target.value)}/><button className={btn} disabled={!date} onClick={()=>{const i=bars.findIndex(b=>b.datetime.slice(0,10)>=date);if(i>=0)engine.current?.chart.timeScale().setVisibleLogicalRange({from:Math.max(0,i-35),to:i+35} as LogicalRange)}}>Go to</button><button className={btn} onClick={exportCsv}>CSV</button></div>
 <ChartResearchTools key={sourceKey} asset={data.asset} frame={frame} bars={replay===null?completed:bars} replay={replay!==null}/>
 <p className="text-[11px] text-muted">Native TradingView Lightweight Charts engine. Independent Macro tools; no broker orders. Drawings shared locally across all timeframes for this instrument and feed; settings remain timeframe-specific. Anchor positions outside loaded history are estimated until corresponding native candles are available. Indicators calculated from displayed history (raw OHLC, not Heikin Ashi), provisional candle excluded from CSV and training. Real volume, order flow and VWAP require verified volume data; no fabricated values.</p>
 </div>
}
