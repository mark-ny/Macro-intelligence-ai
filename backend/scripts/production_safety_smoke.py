import concurrent.futures,json,os,time,urllib.request,urllib.error
base=os.environ["BACKEND_URL"]
def fetch(path,body=None,headers=None):
    req=urllib.request.Request(base+path,data=body,headers=headers or {})
    try:
        with urllib.request.urlopen(req,timeout=20) as res:
            return res.status,dict(res.headers),res.read(65536)
    except urllib.error.HTTPError as exc:
        return exc.code,dict(exc.headers),exc.read(65536)
for _ in range(30):
    try:
        code,headers,body=fetch("/api/health")
        if code==200 and json.loads(body).get("commit")==os.environ["EXPECTED_COMMIT"]:
            break
    except Exception:pass
    time.sleep(10)
else:raise SystemExit("Expected backend commit not observed")
for path in ("/api/broker-data/admin/status","/api/lab/admin/status","/api/telegram/admin/nasdaq-validation","/api/broker-data/admin/connection-check","/api/broker-data/admin/provider-quality","/api/marginpad/admin/cme-positioning","/api/chat/admin/telegram-link","/api/chat/admin/quota","/api/chat/admin/research/XAUUSD"):
    code,headers,body=fetch(path)
    assert code==401,(path,code)
    assert "no-store" in {k.lower():v for k,v in headers.items()}.get("cache-control","")
for path in ("/api/telegram/nasdaq-validation/refresh","/api/broker-data/admin/reconnect","/api/broker-data/admin/validation/rotate","/api/marginpad/validation/refresh","/api/chat/admin/telegram-link"):
    code,headers,body=fetch(path,b"")
    assert code==401,(path,code)
    assert "no-store" in {k.lower():v for k,v in headers.items()}.get("cache-control","") if "/admin/" in path or "/marginpad/" in path else True
code,headers,body=fetch("/api/chat/admin/stream",b'{"messages":[{"role":"user","content":"fixture"}]}',{"Content-Type":"application/json"})
assert code==401
for path,body,mime in (("/api/chat/admin/voice/transcribe",b"OggS","audio/ogg"),("/api/chat/admin/voice/speak",b'{"text":"fixture"}',"application/json")):
    code,headers,_=fetch(path,body,{"Content-Type":mime})
    assert code==401,(path,code)
    assert "no-store" in {k.lower():v for k,v in headers.items()}.get("cache-control","")
code,headers,body=fetch("/api/chat/message",b"x"*262145,{"Content-Type":"application/json"})
assert code==413
code,headers,body=fetch("/api/chat/message",b'{"messages":[{"role":"redaction-fixture","content":"x"}]}',{"Content-Type":"application/json"})
assert code==422 and b"redaction-fixture" not in body
code,headers,body=fetch("/api/broker-data/admin/status",headers={"Authorization":"Bearer invalid-test-token"})
assert code==401 and b"invalid-test-token" not in body
for _ in range(3):
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        results=list(pool.map(lambda _:fetch("/api/health"),range(3)))
    assert all(code==200 and json.loads(body)["status"]=="ok" for code,headers,body in results)
    time.sleep(1)
print("Private route rejection, input limits, redaction and nine bounded concurrent health requests passed.")
