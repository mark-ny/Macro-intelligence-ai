import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync,existsSync} from "node:fs";
const groups=JSON.parse(readFileSync(new URL("../src/lib/workspaces.json",import.meta.url),"utf8"));
const original=["/","/broker-terminal","/nasdaq-terminal","/gold-lab","/overview","/top-down","/macro-analysis","/ipda","/treasury","/rates","/news","/dxy","/ict","/intelligence","/institutional","/ict-workspace","/research-desk","/strategy-lab","/academy","/continuous-learning","/intraday-research","/market-replay","/ai-decision","/history","/research-lab","/admin","/performance","/notifications","/assistant","/settings"];
test("six primary workspaces and two utility entries retain every prior route exactly once",()=>{
 assert.equal(groups.filter(g=>g.section==="workspace").length,6);
 assert.equal(groups.filter(g=>g.section==="utility").length,2);
 const tabs=groups.flatMap(g=>g.tabs);
 assert.deepEqual(tabs.map(t=>t.href).sort(),original.sort());
 for(const g of groups)assert.equal(g.tabs[0].href,g.href);
 assert.equal(tabs.filter(t=>t.aliases?.includes("/terminal")).length,1);
});
test("all tab destinations remain real pages and private pages stay marked restricted",()=>{
 for(const g of groups)for(const t of g.tabs){
   assert.ok(existsSync(new URL("../src/app"+(t.href==="/"?"":t.href)+"/page.tsx",import.meta.url)),t.href);
 }
 assert.deepEqual(groups.flatMap(g=>g.tabs).filter(t=>t.restricted).map(t=>t.href).sort(),["/admin","/broker-terminal","/gold-lab","/nasdaq-terminal"]);
});
