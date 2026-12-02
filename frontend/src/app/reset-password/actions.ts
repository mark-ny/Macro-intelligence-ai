"use server";
import {cookies} from "next/headers";
import {createClient} from "@/lib/supabase/server";
import {passwordPolicy,hasKnownExposure} from "@/lib/password-safety.mjs";

export async function resetPassword(password:string,confirmation:string):Promise<{ok:boolean;message:string}>{
  const fail=(message:string)=>({ok:false,message});
  if(typeof password!=="string"||typeof confirmation!=="string")return fail("Invalid password.");
  if(password!==confirmation)return fail("Passwords do not match.");
  const policy=passwordPolicy(password);
  if(policy)return fail(policy);
  const store=await cookies();
  const marker=store.get("macro_recovery")?.value;
  if(!marker)return fail("Recovery session expired. Request a new link.");
  try{
    const client=await createClient();
    const {data,error}=await client.auth.getUser();
    if(error||!data.user||data.user.id!==marker)return fail("Recovery session expired. Request a new link.");
    try{
      if(await hasKnownExposure(password))return fail("This password appears in known breach data. Choose another password.");
    }catch{return fail("Password safety check temporarily unavailable. Please try again.");}
    const {error:updateError}=await client.auth.updateUser({password});
    if(updateError)return fail("Password could not be updated. Request a fresh link if the session expired.");
    store.delete("macro_recovery");
    // Revoke refresh tokens for other sessions and clear this browser session.
    // Already-issued access tokens can remain valid until their expiry.
    try{
      const {error:logoutError}=await client.auth.signOut({scope:"global"});
      if(logoutError)await client.auth.signOut({scope:"local"});
    }catch{
      try{await client.auth.signOut({scope:"local"});}catch{}
    }
    return {ok:true,message:"Password updated. Log in using your new password."};
  }catch{return fail("Password recovery is temporarily unavailable. Please try again.");}
}
