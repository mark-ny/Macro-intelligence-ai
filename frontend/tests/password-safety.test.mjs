import test from "node:test";
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {passwordPolicy,hasKnownExposure} from "../src/lib/password-safety.mjs";

test("length policy accepts passphrases and rejects excessive byte length",()=>{
 assert.ok(passwordPolicy("too short"));
 assert.equal(passwordPolicy("a long unique passphrase"),null);
 assert.ok(passwordPolicy("é".repeat(40)));
});

test("range request sends prefix only and respects padding counts",async()=>{
 const password="fixture unique passphrase";
 const hash=createHash("sha1").update(password).digest("hex").toUpperCase();
 const mock=(count)=>async(url,options)=>{
  assert.equal(url,"https://api.pwnedpasswords.com/range/"+hash.slice(0,5));
  assert.equal(options.headers["Add-Padding"],"true");
  assert.equal(options.referrerPolicy,"no-referrer");
  assert.equal(options.body,undefined);
  return new Response(hash.slice(5)+":"+count+"\r\n"+"F".repeat(35)+":0");
 };
 assert.equal(await hasKnownExposure(password,mock(3)),true);
 assert.equal(await hasKnownExposure(password,mock(0)),false);
});

test("malformed and unavailable responses fail closed",async()=>{
 await assert.rejects(hasKnownExposure("fixture unique passphrase",async()=>new Response("<html>error</html>")));
 await assert.rejects(hasKnownExposure("fixture unique passphrase",async()=>new Response("",{status:503})));
});
