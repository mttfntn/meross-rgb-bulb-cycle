import os,subprocess,sys,tempfile,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
import test_windows as t
PROGRAM='''
import sys,time,os,ctypes
sys.path.insert(0,{root!r})
import meross_rgb_cycle as m
LOG={log!r}
def note(*a):
    with open(LOG,"a") as f: f.write("%.2f pid %d %s\\n"%(time.time()%1000,os.getpid()," ".join(map(str,a))))
async def off(self): note("OFF",self.id)
m.DemoLight.turn_off=off
@ctypes.WINFUNCTYPE(ctypes.c_int,ctypes.c_uint)
def h(e): note("event",e); return 0
real=m.when_window_closes
def w(c):
    r=real(c); note("registered",ctypes.windll.kernel32.SetConsoleCtrlHandler(h,1)); return r
m.when_window_closes=w
rc=m.Cycle.close
async def cl(self): note("close begins"); await rc(self); note("close ends")
m.Cycle.close=cl
if __name__=="__main__": note("start"); m.start_program()
'''
bad=0
for n in range(24):
    kind="classic" if n%3 else "default"; launcher=["conhost.exe"] if n%3 else []
    f=tempfile.mkdtemp(); log=Path(f)/"l.txt"; prog=Path(f)/"program.py"; prog.write_text(PROGRAM.format(root=str(t.ROOT),log=str(log)))
    before=t.consoles(); busy={p for p in range(8765,8785) if t.ask(p)}
    P=subprocess.Popen([*launcher,sys.executable,str(prog),"--demo","2","--no-browser"],env={**os.environ,"USERPROFILE":f},creationflags=0 if launcher else subprocess.CREATE_NEW_CONSOLE)
    port=t.wait("panel",lambda:next((p for p in range(8765,8785) if p not in busy and t.ask(p)),None)); time.sleep(3)
    t.ask(port,"/start",b"{}"); new=t.consoles()-before; T=time.time()
    for x in new: t.close(x)
    end=time.time()+8
    while time.time()<end and log.read_text().count("OFF")<2: time.sleep(.1)
    ok=log.read_text().count("OFF")==2; print(n,kind,"ok" if ok else "FAILED",round(time.time()-T,2),"windows",len(new),flush=True)
    if not ok:
        bad+=1; print("posted %.2f"%(T%1000),"alive",bool(t.ask(port)),"window still there",new&t.consoles(),"P",P.poll()); print(log.read_text()); print(subprocess.run(["powershell","-NoProfile","-Command","Get-CimInstance Win32_Process | Where-Object {$_.Name -match 'python|conhost|Terminal|OpenConsole|WerFault'} | ForEach-Object { \"$($_.ProcessId) <- $($_.ParentProcessId) $($_.Name) $($_.CommandLine)\" }"],capture_output=True,text=True).stdout,flush=True)
    subprocess.run(["taskkill","/F","/T","/PID",str(P.pid)],capture_output=True); time.sleep(1.5)
print("failures",bad)
