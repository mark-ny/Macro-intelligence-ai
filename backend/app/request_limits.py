"""ASGI mutation payload limit, including chunked bodies.

Only small JSON mutations are accepted by this API; no uploads. Reject
oversize before Pydantic parsing, with bounded memory per accepted request.
"""
import asyncio
from starlette.responses import JSONResponse

MAX_BODY=262144

class BoundedRequestBody:
    def __init__(self,app):self.app=app
    async def __call__(self,scope,receive,send):
        if scope["type"]!="http" or scope.get("method") not in ("POST","PUT","PATCH"):
            await self.app(scope,receive,send);return
        cap=32768 if scope.get("path")=="/api/telegram/webhook" else MAX_BODY
        async def reject(status,detail):
            response=JSONResponse({"detail":detail},status_code=status,headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY","Referrer-Policy":"no-referrer"})
            await response(scope,receive,send)
        lengths=[v for k,v in scope.get("headers",[]) if k.lower()==b"content-length"]
        if lengths:
            try:
                if len(lengths)!=1 or not lengths[0].isdigit():raise ValueError()
                declared=int(lengths[0])
            except ValueError:
                await reject(400,"Invalid content length");return
            if declared>cap:
                await reject(413,"Payload too large");return
        body=bytearray()
        try:
            async with asyncio.timeout(15):
                while True:
                    message=await receive()
                    if message["type"]=="http.disconnect":return
                    chunk=message.get("body",b"")
                    if len(body)+len(chunk)>cap:
                        await reject(413,"Payload too large");return
                    body.extend(chunk)
                    if not message.get("more_body",False):break
        except TimeoutError:
            await reject(408,"Request body timeout");return
        first=True
        async def bounded_receive():
            nonlocal first
            if first:
                first=False
                return {"type":"http.request","body":bytes(body),"more_body":False}
            return await receive()
        await self.app(scope,bounded_receive,send)
