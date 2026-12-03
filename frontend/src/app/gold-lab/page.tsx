import {createClient} from "@/lib/supabase/server";
import Link from "next/link";
import GoldLab from "./GoldLab";
export const dynamic="force-dynamic";
export default async function Page(){
 const {data:{user}}=await (await createClient()).auth.getUser();
 if(!user||user.app_metadata?.macro_admin!==true)return <section className="rounded-xl border border-border bg-panel p-5"><h1 className="font-display text-xl">Private Gold research lab</h1><p className="mt-2 text-sm text-muted">Administrator access required. <Link href="/login" className="text-gold">Sign in</Link>.</p></section>;
 return <GoldLab/>;
}
