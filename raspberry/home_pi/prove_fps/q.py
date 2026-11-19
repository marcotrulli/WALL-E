import threading,time,argparse
import pi_camera_server as m
a=argparse.Namespace(width=640,height=480,fps=40,quality=70,rotate=0)
threading.Thread(target=m.camera_loop,args=(a,),daemon=True).start()
time.sleep(3);s0=m.FB.seq;time.sleep(6);print('buffer fps',(m.FB.seq-s0)/6)