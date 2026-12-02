import {api} from "@/lib/apiClient";
import ReplayClient from "./ReplayClient";
export default async function Page(){
 const [gold,nq]=await Promise.all([api.replayRange("XAUUSD"),api.replayRange("NQ")]);
 return <div className="space-y-5"><header><h1 className="font-display text-2xl">Historical market replay</h1><p className="mt-1 text-sm text-muted">Reveal one completed daily candle at a time. The replay policy observes only the current historical prefix, creates a thesis, and grades simulated outcomes only after the relevant candles are revealed.</p></header><ReplayClient ranges={{XAUUSD:gold,NQ:nq}}/></div>
}
