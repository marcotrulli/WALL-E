import urllib.request,time
r=urllib.request.urlopen('http://127.0.0.1:8080/stream',timeout=10)
buf=b'';n=0;t=time.time()
while time.time()-t<6:
    buf+=r.read(65536)
    while True:
        s=buf.find(bytes([255,216]));e=buf.find(bytes([255,217]),s+2) if s>=0 else -1
        if s<0 or e<0:break
        n+=1;buf=buf[e+2:]
print('local fps',n/6)