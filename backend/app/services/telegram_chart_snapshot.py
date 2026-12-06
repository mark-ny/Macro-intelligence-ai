"""Small deterministic PNG chart; no model-generated price imagery."""
import struct,zlib
from datetime import datetime,timezone
import asyncio,httpx
from app.services import assistant_research as research

def png(rows):
    bars=rows[-60:]
    if len(bars)<2:raise ValueError("Insufficient completed candles")
    w,h=720,360;rgb=bytearray(bytes((12,15,20))*w*h)
    lo=min(b["low"] for b in bars);hi=max(b["high"] for b in bars);span=max(hi-lo,hi*1e-7)
    def rect(x0,y0,x1,y1,color):
        x0,x1=sorted((max(0,min(w-1,int(x0))),max(0,min(w-1,int(x1)))))
        y0,y1=sorted((max(0,min(h-1,int(y0))),max(0,min(h-1,int(y1)))))
        for y in range(y0,y1+1):
            start=(y*w+x0)*3;rgb[start:start+3*(x1-x0+1)]=bytes(color)*(x1-x0+1)
    def y(p):return 335-310*(p-lo)/span
    for i in range(6):rect(18,25+i*62,702,25+i*62,(37,44,55))
    step=680/len(bars)
    for i,b in enumerate(bars):
        x=20+(i+.5)*step;col=(38,166,154) if b["close"]>=b["open"] else (239,83,80)
        rect(x,y(b["high"]),x,y(b["low"]),col);rect(x-step*.28,y(b["open"]),x+step*.28,y(b["close"]),col)
    last=bars[-1]["close"];rect(18,y(last),702,y(last),(110,135,170))
    def chunk(k,v):return struct.pack(">I",len(v))+k+v+struct.pack(">I",zlib.crc32(k+v)&0xffffffff)
    raw=b"".join(b"\0"+rgb[i*w*3:(i+1)*w*3] for i in range(h))
    return b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,2,0,0,0))+chunk(b"IDAT",zlib.compress(raw,6))+chunk(b"IEND",b"")

async def send(token,chat,asset):
    now=datetime.now(timezone.utc)
    rows=research.completed(await asyncio.to_thread(research.native_rows,asset,"M15",60),now,15)
    if len(rows)<2:raise ValueError("No completed native candle history available.")
    last=rows[-1];caption=(research.LABELS[asset]+" · completed M15 snapshot\n"+rows[0]["datetime"]+" to "+last["datetime"]+" UTC opens\nLast close "+str(last["close"])+" · range "+str(min(b["low"] for b in rows))+" – "+str(max(b["high"] for b in rows))+"\nEqual-spaced observed candles, gaps not shown. Historical snapshot, not a live executable quote.")
    image=await asyncio.to_thread(png,rows)
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(12,connect=5),follow_redirects=False) as client:
            res=await client.post("https://api.telegram.org/bot"+token+"/sendPhoto",data={"chat_id":chat,"caption":caption},files={"photo":("macro-chart.png",image,"image/png")})
        if res.status_code>=500:return "unknown","ProviderServerError",None
        payload=res.json();mid=payload.get("result",{}).get("message_id")
        if res.status_code==200 and payload.get("ok") is True and type(mid) is int:return "sent",None,mid
        return "failed","HTTPStatus"+str(res.status_code),None
    except Exception:return "unknown","DeliveryUncertain",None
