import test from "node:test";
import assert from "node:assert/strict";
import {normalizeBars,heikin,average,computeStudy,studyNames,validStudy,parseFormula} from "../src/app/ict-workspace/chartStudies.ts";
import {pointsNeeded,nearestAnchor,advancePlacement,toolList,relocateAnchor,sanitizeDrawings,validLevels,hitDrawing,drawingLineStyle,drawingLevels,sharedDrawingKey,loadSharedDrawings,projectLogicalTime} from "../src/app/ict-workspace/chartDrawings.ts";
const bars=Array.from({length:100},(_,i)=>({datetime:new Date(Date.UTC(2026,0,1,0,i*15)).toISOString(),open:100+i,high:102+i,low:99+i,close:101+i}));
test("native bars are sorted, unique, and valid; malformed bars excluded",()=>{
 const rows=normalizeBars([bars[1],bars[0],bars[1],{...bars[2],low:999}]);
 assert.deepEqual(rows,[bars[0],bars[1]]);
});
test("moving averages have warmup and do not depend on future bars",()=>{
 assert.deepEqual(average([1,2,3,4],3),[null,null,2,3]);
 assert.deepEqual(average([1,2,3,4],3,"ema"),[null,null,2,3]);
 for(const id of studyNames){
  const config={id,period:14,color:"#123456"};
  const full=computeStudy(bars,config),prefix=computeStudy(bars.slice(0,60),config);
  assert.equal(full.length,prefix.length);
  full.forEach((p,i)=>{
   assert.deepEqual(p.values.slice(0,60),prefix[i].values,id);
   assert.ok(p.values.every(v=>v===null||Number.isFinite(v)),id);
  });
 }
});
test("Heikin Ashi uses past state without mutating raw candles",()=>{
 const raw=structuredClone(bars);
 assert.deepEqual(heikin(bars).slice(0,20),heikin(bars.slice(0,20)));
 assert.deepEqual(bars,raw);
});
test("drawing anchors are individually addressable",()=>{
 const a={date:bars[0].datetime,price:100},b={date:bars[1].datetime,price:110};
 assert.equal(pointsNeeded("position"),3);
 assert.equal(pointsNeeded("level"),1);
 assert.equal(pointsNeeded("channel"),3);
 assert.deepEqual(nearestAnchor([{kind:"trend",a,b}],{x:20,y:110},p=>({x:p===a?0:20,y:p.price})),{index:0,anchor:1});
});


test("each drawing tool completes once then returns to crosshair",()=>{
 const points=[{date:bars[0].datetime,price:100},{date:bars[1].datetime,price:90},{date:bars[2].datetime,price:120},...bars.slice(3,6).map(b=>({date:b.datetime,price:b.close}))];
 for(const [id] of toolList){
  const n=pointsNeeded(id);if(!n)continue;
  let state={tool:id,pending:[],completed:null};
  for(let i=0;i<n;i++){
   state=advancePlacement(state.tool,state.pending,points[i],false);
   assert.equal(state.tool,i===n-1?"cursor":id,id);
   assert.equal(state.completed!==null,i===n-1,id);
  }
  assert.equal(state.completed.length,n,id);
  assert.deepEqual(state.pending,[],id);
  assert.equal(advancePlacement(state.tool,state.pending,points[0],false).completed,null,id);
 }
});
test("repeat drawing is explicit and invalid position does not disarm",()=>{
 const a={date:bars[0].datetime,price:100},b={date:bars[1].datetime,price:90},c={date:bars[2].datetime,price:80};
 assert.equal(advancePlacement("level",[],a,true).tool,"level");
 assert.deepEqual(advancePlacement("position",[a,b],c,false),{tool:"position",pending:[],completed:null});
});

test("anchor relocation rejects locked and invalid positions",()=>{
 const a={date:bars[0].datetime,price:100},b={date:bars[1].datetime,price:90},c={date:bars[2].datetime,price:120};
 const d={kind:"position",a,b,c};
 assert.equal(relocateAnchor(d,2,{...c,price:80}),null);
 assert.equal(relocateAnchor({...d,locked:true},1,b),null);
 assert.equal(relocateAnchor(d,1,{...b,price:95}).b.price,95);
 assert.equal(d.b.price,90);
});

import {syntheticMarks,advancePriceRule} from "../src/app/ict-workspace/chartExtras.ts";
test("custom formula grammar is bounded and causal",()=>{
 assert.equal(parseFormula("fetch('https://example.test')"),null);
 assert.equal(parseFormula("EMA(close, 999)"),null);
 assert.equal(parseFormula("EMA(close, 20); alert(1)"),null);
 const config={id:"Custom",period:20,color:"#abcdef",formula:"SMA(hl2, 5) * 2 - 1",pane:false};
 assert.ok(validStudy(config));
 const plot=computeStudy(bars,config)[0];
 assert.equal(plot.pane,false);
 assert.deepEqual(plot.values.slice(0,20),computeStudy(bars.slice(0,20),config)[0].values);
 assert.equal(validStudy({...config,formula:"eval(close)"}),false);
 assert.equal(validStudy({id:"MACD",period:20,color:"#abcdef",fast:30,slow:20}),false);
});
test("wave anchor serialization and custom ratio bounds",()=>{
 const points=bars.slice(0,6).map(b=>({date:b.datetime,price:b.close}));
 const wave={kind:"waveimpulse",a:points[0],b:points[1],c:points[2],extra:points.slice(3)};
 assert.equal(sanitizeDrawings([wave]).length,1);
 assert.equal(relocateAnchor(wave,5,{...points[5],price:123}).extra[2].price,123);
 assert.deepEqual(sanitizeDrawings([{...wave,extra:[]}]),[]);
 assert.deepEqual(validLevels([1,0,.5,1]),[0,.5,1]);
 assert.equal(validLevels([Infinity]),undefined);
});
test("synthetic close-only marks are causal and do not fabricate intra-bar paths",()=>{
 for(const kind of ["renko","range","kagi","pointfigure"]){
  const full=syntheticMarks(bars,kind,2),prefix=syntheticMarks(bars.slice(0,40),kind,2);
  assert.deepEqual(full.filter(m=>m.date<=bars[39].datetime),prefix);
  assert.ok(full.every(m=>m.units>0));
 }
 assert.deepEqual(syntheticMarks(bars,"renko",0),[]);
});
test("local crossing alerts are one shot and reject stale observations",()=>{
 const rule={id:"one",level:105,direction:"above",created:1,lastAt:1,lastPrice:100};
 assert.equal(advancePriceRule(rule,110,1),rule);
 const next=advancePriceRule(rule,106,2);
 assert.equal(next.triggeredAt,2);
 assert.equal(advancePriceRule(next,110,3),next);
});

test("direct drawing clicks select geometry rather than only anchors",()=>{
 const a={date:bars[0].datetime,price:100},b={date:bars[1].datetime,price:140};
 const convert=p=>({x:p.date===a.date?20:180,y:p.price});
 const hit=(rows,x,y)=>hitDrawing(rows,{x,y},convert,p=>p,300,240);
 assert.equal(hit([{kind:"trend",a,b}],100,120),0);
 assert.equal(hit([{kind:"trend",a,b}],100,180),null);
 assert.equal(hit([{kind:"level",a}],250,103),0);
 assert.equal(hit([{kind:"box",a,b}],100,130),0);
 assert.equal(hit([{kind:"fib",a,b,levels:[.5]}],240,120),0);
 assert.equal(hit([{kind:"level",a},{kind:"level",a,locked:true}],250,100),1);
 assert.equal(hit([{kind:"level",a}],350,100),null);
 assert.equal(hitDrawing([{kind:"level",a}],{x:250,y:100},()=>null,p=>p,300,240),0);
});
test("toolbar style survives serialization and legacy dashed defaults",()=>{
 const a={date:bars[0].datetime,price:100};
 const raw={kind:"text",a,color:"#123456",width:8,lineStyle:"dotted",fontSize:24,text:"Supply",locked:true};
 const restored=sanitizeDrawings(JSON.parse(JSON.stringify([raw])))[0];
 assert.equal(restored.width,8);assert.equal(restored.fontSize,24);assert.equal(restored.color,"#123456");assert.equal(drawingLineStyle(restored),"dotted");assert.equal(restored.locked,true);
 assert.equal(drawingLineStyle({kind:"level",a,dashed:true}),"dashed");
 assert.equal(drawingLineStyle({kind:"level",a,dashed:true,lineStyle:"solid"}),"solid");
 assert.deepEqual(drawingLevels({kind:"fibfan",a}),[.236,.382,.5,.618,.786,1]);
});


test("drawings migrate from all old timeframes to one source-specific library",()=>{
 const a={date:"2026-01-01T00:00:00Z",price:100},b={date:"2026-01-02T00:00:00Z",price:120};
 const trend={kind:"trend",a,b},level={kind:"level",a};
 const map=new Map([["macro-chart-drawings-v2:XAUUSDm:D1",JSON.stringify([trend])],["macro-chart-drawings-v2:XAUUSDm:M15",JSON.stringify([trend,level])],["macro-chart-drawings-v2:NAS100:D1",JSON.stringify([level])]]);
 const storage={get length(){return map.size},key:i=>[...map.keys()][i]??null,getItem:k=>map.get(k)??null,setItem:(k,v)=>map.set(k,v)};
 const shared=loadSharedDrawings(storage,"XAUUSDm",true);
 assert.equal(shared.length,2);assert.deepEqual(shared.find(x=>x.kind==="trend").a,a);
 assert.deepEqual(loadSharedDrawings(storage,"XAUUSDm",true),shared);
 assert.notEqual(sharedDrawingKey("XAUUSDm",true),sharedDrawingKey("NAS100",true));
 assert.notEqual(sharedDrawingKey("XAUUSDm",true),sharedDrawingKey("XAUUSDm",false));
 storage.setItem(sharedDrawingKey("XAUUSDm",true),"[]");
 assert.deepEqual(loadSharedDrawings(storage,"XAUUSDm",true),[]);
 assert.ok(map.has("macro-chart-drawings-v2:XAUUSDm:D1"));
});
test("cross-timeframe anchors interpolate and project beyond loaded history without changing timestamps",()=>{
 const times=[100,200,400,500];
 assert.equal(projectLogicalTime(times,200),1);
 assert.equal(projectLogicalTime(times,300),1.5);
 assert.equal(projectLogicalTime(times,0),-.75);
 assert.equal(projectLogicalTime(times,600),3.75);
 assert.equal(projectLogicalTime([],100),null);
 assert.equal(projectLogicalTime([100],200),null);
 assert.equal(projectLogicalTime(times,NaN),null);
 const daily=[0,86400,172800],m15=Array.from({length:97},(_,i)=>86400+i*900);
 assert.equal(projectLogicalTime(daily,86400),1);
 assert.equal(projectLogicalTime(m15,86400),0);
 assert.equal(projectLogicalTime(m15,172800),96);
 assert.equal(projectLogicalTime(m15,0),-96);
});
