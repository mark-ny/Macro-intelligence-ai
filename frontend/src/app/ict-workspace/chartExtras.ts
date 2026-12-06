import type {Bar} from "./chartStudies";
export type SyntheticKind="renko"|"range"|"kagi"|"pointfigure";
export type SyntheticMark={date:string;open:number;close:number;direction:1|-1;units:number};
// These are close-only constructions, not reconstructed tick sequences.
export function syntheticMarks(bars:Bar[],kind:SyntheticKind,box:number):SyntheticMark[]{
 if(!Number.isFinite(box)||box<=0||!bars.length)return [];
 let level=bars[0].close,direction:1|-1|0=0;
 const out:SyntheticMark[]=[];
 for(const bar of bars.slice(1)){
  const price=bar.close;if(!Number.isFinite(price)||price<=0)continue;
  const move=price-level,sign:1|-1=move>=0?1:-1;
  const reversal=direction!==0&&direction!==sign;
  const threshold=kind==="pointfigure"&&reversal?3:kind==="renko"&&reversal?2:1;
  const units=Math.floor(Math.abs(move)/box+1e-9);
  if(units<threshold)continue;
  const next=kind==="kagi"||kind==="range"?price:level+sign*units*box;
  if(!Number.isFinite(next)||next<=0)continue;
  out.push({date:bar.datetime,open:level,close:next,direction:sign,units:Math.min(units,1e6)});
  level=next;direction=sign;
 }
 return out;
}
export type PriceRule={id:string;level:number;direction:"above"|"below";created:number;lastAt:number;lastPrice:number;triggeredAt?:number};
export function advancePriceRule(rule:PriceRule,price:number,at:number):PriceRule{
 if(rule.triggeredAt!==undefined||!Number.isFinite(price)||price<=0||!Number.isFinite(at)||at<=rule.lastAt||at<=rule.created)return rule;
 const hit=rule.direction==="above"?rule.lastPrice<rule.level&&price>=rule.level:rule.lastPrice>rule.level&&price<=rule.level;
 return {...rule,lastPrice:price,lastAt:at,...(hit?{triggeredAt:at}:{})};
}
export function readRules(raw:string|null):PriceRule[]{
 try{const x=JSON.parse(raw??"[]");if(!Array.isArray(x))return [];return x.filter((r:PriceRule)=>r&&typeof r.id==="string"&&r.id.length<=80&&["above","below"].includes(r.direction)&&[r.level,r.created,r.lastAt,r.lastPrice].every(v=>typeof v==="number"&&Number.isFinite(v)&&v>0)&&(r.triggeredAt===undefined||Number.isFinite(r.triggeredAt))).slice(0,20)}catch{return []}
}
