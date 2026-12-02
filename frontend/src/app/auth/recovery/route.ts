import {NextRequest,NextResponse} from "next/server";
import {createServerClient} from "@supabase/ssr";

export const dynamic="force-dynamic";

export async function GET(request:NextRequest){
  // Only the fixed same-origin destination is allowed; no user-supplied next URL.
  const response=NextResponse.redirect(new URL("/reset-password",request.url),{
    status:303,headers:{"Cache-Control":"no-store","Referrer-Policy":"no-referrer"}
  });
  response.cookies.delete("macro_recovery");
  const code=request.nextUrl.searchParams.get("code");
  if(!code||code.length>2048||request.nextUrl.searchParams.has("error"))return response;
  try{
    const client=createServerClient(process.env.NEXT_PUBLIC_SUPABASE_URL!,process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!,{
      cookies:{
        getAll:()=>request.cookies.getAll(),
        setAll:items=>{
          items.forEach(({name,value})=>request.cookies.set(name,value));
          items.forEach(({name,value,options})=>response.cookies.set(name,value,options));
        },
      },
    });
    const {data,error}=await client.auth.exchangeCodeForSession(code);
    if(!error&&data.session&&data.user){
      response.cookies.set("macro_recovery",data.user.id,{
        httpOnly:true,secure:request.nextUrl.protocol==="https:",sameSite:"lax",path:"/",maxAge:900
      });
    }
  }catch{
    // Never log authorization codes, session cookies or raw provider errors.
  }
  return response;
}
