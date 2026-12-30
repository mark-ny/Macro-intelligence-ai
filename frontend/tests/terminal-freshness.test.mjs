import test from "node:test";
import assert from "node:assert/strict";
import {completed, latestClose, liveBid, radarReady, chartLabel} from "../src/app/terminal/freshness.ts";

const now = Date.parse("2026-12-30T18:30:00Z");
const bar = (minute, close=100) => ({datetime:"2026-12-30T18:"+minute+":00+00:00", close});

test("watchlist chooses newest completed close, not most recently started candle", () => {
  assert.equal(latestClose({"5m":[bar("20")],"15m":[bar("15")]},now).frame,"15m");
  assert.equal(latestClose({"5m":[bar("25")],"15m":[bar("00")]},now).frame,"5m");
  assert.equal(latestClose({"5m":[],"15m":[]},now),null);
  assert.equal(latestClose(undefined,now),null);
  for(const b of [bar("30"),bar("xx"),bar("15",0),bar("15",NaN)]) assert.equal(completed(b,"15m",now),null);
});

test("chart and radar age from candle end and expire without a reload", () => {
  const model={fresh:true, observed_at:new Date(now).toISOString()};
  assert.equal(completed(bar("15"),"15m",now).end,now);
  assert.equal(radarReady(model,now+1800000),true);
  assert.equal(radarReady(model,now+1800001),false);
  assert.equal(radarReady({...model,fresh:false},now),false);
  assert.equal(radarReady(model,now-1),false);
  assert.match(chartLabel(bar("15"),"15m",now+1800001),/Stale/);
  assert.match(chartLabel(undefined,"1h",now),/No verified/);
});

test("private quote requires fresh broker state, valid price and recent timestamp", () => {
  const bid={bid:2000,timestamp:new Date(now).toISOString(),fresh:true};
  assert.equal(liveBid(bid,now+30000).price,2000);
  assert.equal(liveBid(bid,now+30001),null);
  assert.equal(liveBid(bid,now-1),null);
  for (const q of [null,undefined,{...bid,bid:NaN},{...bid,fresh:false},{...bid,timestamp:"bad"}]) assert.equal(liveBid(q,now),null);
});
