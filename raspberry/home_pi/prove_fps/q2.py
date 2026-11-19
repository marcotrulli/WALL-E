import threading,time,argparse
import pi_camera_server as m
a=argparse.Namespace(width=640,height=480,fps=40,quality=70,rotate=0)
threading.Thread(target=m.camera_loop,args=(a,),daemon=True).start()
time.sleep(3)
n=0;seq=-1;t=time.time()
while time.time()-t<6:
    f,seq=m.FB.wait_next(seq);n+=1
print('consumer fps',n/6)