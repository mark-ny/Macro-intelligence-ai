import {chromium} from "playwright";
import assert from "node:assert/strict";
const base=process.env.BASE_URL;
const backend=process.env.BACKEND_URL;
const browser=await chromium.launch({headless:true});
async function run(role,email,password){
 const context=await browser.newContext();
 const page=await context.newPage();
 try {
   await page.goto(base+"/login",{waitUntil:"domcontentloaded"});
   await page.getByLabel("Email",{exact:true}).fill(email);
   await page.getByLabel("Password",{exact:true}).fill(password);
   const loginResponse=page.waitForResponse(r=>r.url().includes("/auth/v1/token?grant_type=password")&&r.request().method()==="POST",{timeout:60000});
   await page.getByRole("button",{name:"Log in",exact:true}).click();
   const auth=await loginResponse;
   assert.equal(auth.status(),200);
   const {access_token}=await auth.json();
   assert.ok(typeof access_token==="string" && access_token.length>0);
   const protectedResponse=await fetch(backend+"/api/lab/admin/status",{headers:{Authorization:"Bearer "+access_token}});
   assert.equal(protectedResponse.status,role==="admin"?200:403);
   await page.waitForURL(u=>u.pathname==="/",{timeout:60000});
   await page.goto(base+"/settings",{waitUntil:"domcontentloaded"});
   await page.getByText("Risk tolerance",{exact:true}).waitFor({timeout:30000});
   await page.goto(base+"/notifications",{waitUntil:"domcontentloaded"});
   await page.getByRole("heading",{name:"Notifications",exact:true}).waitFor();
   const api=role==="admin"?page.waitForResponse(r=>r.url()===backend+"/api/lab/admin/status"&&r.request().method()==="GET",{timeout:30000}):null;
   await page.goto(base+"/admin",{waitUntil:"domcontentloaded"});
   if(role==="admin"){
     const response=await api;
     assert.equal(response.status(),200);
     await page.getByText("System monitoring",{exact:true}).waitFor();
     await page.getByText("Sourced economic expectations",{exact:true}).waitFor();
   }else{
     await page.getByText("Administrator access is required.",{exact:false}).waitFor();
   }
   await page.goto(base+"/login",{waitUntil:"domcontentloaded"});
   await page.getByRole("button",{name:"Log out",exact:true}).click();
   await page.getByRole("button",{name:"Log in",exact:true}).waitFor({timeout:30000});
   await page.goto(base+"/admin",{waitUntil:"domcontentloaded"});
   await page.getByText("Administrator access is required.",{exact:false}).waitFor();
   console.log(role+" authentication and page-access checks passed");
 }finally{await context.close()}
}
try{
 await run("ordinary",process.env.TEST_USER_EMAIL,process.env.TEST_USER_PASSWORD);
 await run("admin",process.env.TEST_ADMIN_EMAIL,process.env.TEST_ADMIN_PASSWORD);
 const r=await fetch(backend+"/api/lab/admin/status",{headers:{Authorization:"Bearer invalid-test-token"}});
 assert.equal(r.status,401);
 console.log("Invalid token rejected");
}catch{
 // Do not dump Playwright traces, browser cookies, inputs or auth responses.
 console.error("Authenticated browser smoke test failed; check dedicated account roles, sign-in and dashboard access.");
 process.exitCode=1;
}finally{await browser.close()}
