import test from "node:test";
import assert from "node:assert/strict";
import {normalizeBars,heikin,average,computeStudy,studyNames} from "../src/app/ict-workspace/chartStudies.ts";
import {pointsNeeded,nearestAnchor,advancePlacement,toolList,relocateAnchor} from "../src/app/ict-workspace/chartDrawings.ts";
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
 const points=[{date:bars[0].datetime,price:100},{date:bars[1].datetime,price:90},{date:bars[2].datetime,price:120}];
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
