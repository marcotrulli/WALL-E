import subprocess,time,sys
p=subprocess.Popen(['rpicam-vid','-t','0','-n','--codec','mjpeg','--inline','--width','640','--height','480','--framerate','40','--quality','70','-o','-'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
buf=b'';n=0;t=time.time()
while time.time()-t<6:
    buf+=p.stdout.read(65536)
    while True:
        a=buf.find(bytes([255,216]));e=buf.find(bytes([255,217]),a+2) if a>=0 else -1
        if a<0 or e<0:break
        n+=1;buf=buf[e+2:]
p.kill();print('pipe fps',n/6)