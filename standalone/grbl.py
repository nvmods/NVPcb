"""One-command-at-a-time GRBL 1.1 acquisition. No G-code streaming.
Transport is injectable for offline testing. Serial hardware requires pyserial.
"""
import math
import re
import threading
import time
from datetime import datetime
from collections import deque
from autolevel_core import (SafetyError, need, axis, fmt, check_machine,
                            work_to_machine, validate_grid, MAX_Z_VARIATION,
                            MAX_POINT_NEIGHBOR, scan_tolerance, scan_check, SCAN_TOL_DEFAULT)

def triplet(s):
    v=tuple(float(x) for x in s.split(","))
    need(len(v)==3 and all(math.isfinite(x) for x in v),"Coordonnées GRBL invalides.")
    return v

def status_parse(line):
    need(line.startswith("<") and line.endswith(">"),"Rapport GRBL invalide.")
    terms=line[1:-1].split("|")
    result={"state":terms[0],"pins":""}
    for t in terms[1:]:
        k,_,v=t.partition(":")
        if k in ("MPos","WPos","WCO"): result[k]=triplet(v)
        elif k=="Pn": result["pins"]=v
        elif k=="FS": result["fs"]=tuple(float(a) for a in v.split(","))
    return result

class SerialTransport:
    def __init__(self, port):
        try:
            import serial
        except ImportError:
            raise SafetyError("PySerial absent : exécuter INSTALLER_PYSERIAL.bat.")
        # Do not deliberately toggle reset. Some adapters still reset at open.
        self.s=serial.Serial(port=None, baudrate=115200, timeout=0.1,write_timeout=0.5,
                             xonxoff=False,rtscts=False,dsrdtr=False)
        self.s.dtr=False; self.s.rts=False
        self.s.port=port
        self.s.open()
        self.simulated=False
        time.sleep(2.0)
    def write(self,b): return self.s.write(b)
    def readline(self): return self.s.readline()
    def close(self): self.s.close()

class GRBL:
    def __init__(self, transport, log=lambda s:None, cancel=None):
        self.t=transport;self.log=log
        self.cancel=cancel or threading.Event()
        self.homed=False
        self.settings={}; self.offset=None;self.travel=None
        self.probe_verified=False
        self.moving=False
        self.version=""
        self._partial=b""
        self.on_status=None   # passive optional observer, never an additional serial query
        self._pending=None;self._last_ack=None;self._last_status=None;self._waiting_status=False
    def _write(self,b):
        if self.t.write(b)!=len(b): raise SafetyError("Écriture série incomplète.")
    def emergency(self):
        # Best effort only. Cannot replace hardware stop.
        self.homed=False;self.probe_verified=False
        self.cancel.set()
        try:
            self.t.write(b"!")
            self.t.write(b"\x18")
        except Exception: pass
        self.log("ARRÊT demandé : positions non fiables. Homing obligatoire. Couper la machine si elle ne s’arrête pas.")
    def _check(self):
        if self.cancel.is_set(): raise SafetyError("Opération annulée.")
    def _read(self):
        self._check()
        b=self.t.readline()
        if not b: return ""
        self._partial+=b
        need(len(self._partial)<8192,"Réponse série anormale.")
        if not self._partial.endswith(b"\n"): return ""
        raw=self._partial
        line=raw.decode("ascii",errors="replace").strip()
        self._partial=b""
        if line.startswith("Grbl"):
            self.homed=False;self.probe_verified=False
            raise SafetyError("GRBL a redémarré pendant l’opération. Reconnexion et homing requis.")
        if line.startswith(("ALARM:","error:")):
            self.log("< "+line)
            self.log("DIAG RX hex : "+raw.hex())
            phase=("attente OK de "+self._pending) if self._pending else ("attente état ?" if self._waiting_status else "hors attente")
            self.log("DIAG phase : "+phase+" ; dernier OK : "+str(self._last_ack))
            self.log("DIAG dernier état : "+str(self._last_status))
            raise SafetyError("GRBL : "+line+" ; "+phase)
        return line
    def _drain_initial(self):
        # Only on first connection. Read banner/alarms without treating boot as an unexpected reset.
        for _ in range(50):
            b=self.t.readline()
            if not b: break
            self.log("< "+b.decode("ascii",errors="replace").strip())
        self._partial=b""
    def cmd(self, line, timeout=10.):
        self._check()
        need("\n" not in line and "\r" not in line,"Commande non atomique.")
        self._pending=line
        self.log("> "+line); self._write((line+"\n").encode("ascii"))
        end=time.monotonic()+timeout
        responses=[]
        while time.monotonic()<end:
            r=self._read()
            if r=="ok":
                self._last_ack=line;self._pending=None
                self.log("< ok ["+line+"]")
                return responses
            if r:
                if not r.startswith("<"):
                    self.log("< "+r);responses.append(r)
        raise SafetyError("Pas d'acquittement pour "+line)
    def status(self, timeout=3.0):
        self._check()
        self._waiting_status=True
        try:
            self._write(b"?")
            end=time.monotonic()+timeout
            while time.monotonic()<end:
                r=self._read()
                if r.startswith("<"):
                    self._last_status=r
                    parsed=status_parse(r)
                    if self.on_status is not None:
                        try:self.on_status(dict(parsed))
                        except Exception:pass  # presentation cannot change serial/control outcome
                    return parsed
                if r=="ok":
                    self.log("DIAG : OK inattendu pendant attente état ; dernier OK "+str(self._last_ack))
                    raise SafetyError("Acquittement série inattendu : état de la liaison incertain.")
                if r:self.log("< "+r)
            raise SafetyError("Pas de rapport d'état GRBL.")
        finally:self._waiting_status=False
    def idle(self, timeout=90.):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            s=self.status()
            if s["state"]=="Idle":
                need("MPos" in s,"MPos absent : vérifier $10 (configuration connue = 3).")
                need("fs" in s and len(s["fs"])==2 and s["fs"][1]==0,
                     "Commande de broche non nulle ou FS absent.")
                return s
            need(s["state"].split(":")[0] in ("Run","Jog","Home"),"État GRBL : "+s["state"])
            time.sleep(.10)
        raise SafetyError("Le contrôleur ne revient pas à Idle.")
    def read_offsets(self):
        lines=self.cmd("$#")
        values={}
        for line in lines:
            m=re.fullmatch(r"\[(G54|G92|TLO):([^\]]+)\]",line)
            if m: values[m.group(1)]=m.group(2)
        need({"G54","G92","TLO"}.issubset(values),"Offsets GRBL incomplets.")
        need(all(abs(v)<0.0001 for v in triplet(values["G92"])) and abs(float(values["TLO"]))<0.0001,
             "Offset G92 ou longueur d'outil active. Rétablir G54 seul dans gSender avant de revenir (cas de configuration atypique).")
        return triplet(values["G54"])
    def read_settings(self):
        d={}
        for line in self.cmd("$$"):
            m=re.match(r"^\$(\d+)=([-+\d.]+)(?:$|\s)",line)
            if m:d[int(m.group(1))]=float(m.group(2))
        expected={3:5,4:0,5:0,6:0,13:0,20:1,22:1,23:3,30:1000,31:0,32:0,
                  100:800,101:800,102:800}
        for k,v in expected.items():
            need(d.get(k)==v,"$"+str(k)+" diffère de la configuration 3018 validée. Pas de mouvement autorisé.")
        need(int(d.get(10,0))&1,"MPos requis ($10, bit 0).")
        need(all(0<d.get(i,0)<=cap for i,cap in [(130,300),(131,200),(132,30)]),
             "Courses non compatibles avec la 3018 configurée.")
        need(all(0<d.get(i,0)<=cap for i,cap in [(110,1000),(111,1000),(112,300)]),
             "Vitesses rapides supérieures aux valeurs prudentes connues.")
        need(0<d.get(24,0)<=25 and 0<d.get(25,0)<=500 and 0<d.get(27,0)<=3,
             "Paramètres homing hors profil 3018.")
        self.settings=d;self.travel=tuple(d[i] for i in (130,131,132))
        return d
    def connect(self):
        self._drain_initial()
        lines=self.cmd("$I")
        self.version=next((x for x in lines if x.startswith("[VER:")),"")
        need(self.version.startswith("[VER:1.1"),"GRBL 1.1 requis.")
        self.read_settings()
        self.offset=self.read_offsets()
        s=self.status()
        need(s["state"].split(":")[0] in ("Idle","Alarm"),"Machine pas au repos.")
        need("MPos" in s,"Rapport MPos absent.")
        self.log("Connecté. G54 = {}. Homing explicite requis.".format(self.offset))
        return s
    def home(self):
        self.homed=False; self.probe_verified=False
        s=self.status()
        need(s["state"].split(":")[0] in ("Idle","Alarm"),"Machine pas au repos.")
        need(not any(p in s["pins"] for p in "XYZP"),"Un fin de course ou palpeur est actif. Inspecter hors mouvement.")
        need("fs" in s and s["fs"][1]==0,"Broche commandée en rotation.")
        self.moving=True
        try:
            self.cmd("$H",timeout=120)
            s=self.idle(30)
            self.read_settings()
            self.offset=self.read_offsets()
            # Standard negative-coordinate machine frame (reject custom positive origin).
            check_machine(s["MPos"],self.travel,"Après homing")
            pull=self.settings[27]
            expected=(-self.travel[0]+pull,-self.travel[1]+pull,-pull)
            need(all(abs(a-b)<=.2 for a,b in zip(s["MPos"],expected)),
                 "Origine machine atypique après homing : NicoPCB exige le repère GRBL négatif standard.")
            self.cmd("G21 G90 G17 G94 G54")
            self.cmd("M5")
            self.homed=True
            self.log("Homing OK ; G54 conservé. Position machine : "+str(s["MPos"]))
            return s
        except Exception:
            self.emergency(); raise
        finally:
            self.moving=False
    def verify_probe(self):
        """Require observed open -> closed -> open at standstill."""
        need(self.homed,"Homing requis.")
        self.probe_verified=False
        s=self.idle(3)
        need("P" not in s["pins"],"Palpeur déjà actif. Relâcher avant le test.")
        self.log("TEST : mettre les deux clips en contact brièvement, puis les séparer.")
        end=time.monotonic()+25
        saw=False
        while time.monotonic()<end:
            s=self.idle(3)
            if "P" in s["pins"]:
                if not saw:self.log("Contact électrique détecté ; séparer les clips.")
                saw=True
            elif saw:
                self.probe_verified=True;self.log("Palpeur : ouvert / fermé / ouvert OK.");return
            time.sleep(.15)
        raise SafetyError("Pas de transition complète du palpeur en 25 secondes.")
    def move(self, line, target, timeout=90):
        check_machine(target,self.travel,line)
        self.cmd(line,timeout)
        s=self.idle(timeout)
        need(all(abs(a-b)<=0.025 for a,b in zip(s["MPos"],target)),
             "Position finale inattendue. Arrêt.")
        need(not any(p in s["pins"] for p in "XYZ"),"Fin de course actif.")
        return s
    def scan(self, bounds, nx,ny,top,bottom,feed,on_point=lambda *a:None,tolerance=SCAN_TOL_DEFAULT):
        tolerance=scan_tolerance(tolerance)
        need(self.homed and self.probe_verified,"Homing et test de continuité requis.")
        need(1<=top<=5 and -2<=bottom<=-.1 and 5<=feed<=20,"Limites de palpage hors profil.")
        xs=axis(bounds[0],bounds[1],nx);ys=axis(bounds[2],bounds[3],ny)
        need(max(xs[i+1]-xs[i] for i in range(len(xs)-1))<=15 and
             max(ys[i+1]-ys[i] for i in range(len(ys)-1))<=15,"Pas du maillage > 15 mm.")
        off=self.read_offsets()
        need(all(abs(a-b)<0.001 for a,b in zip(off,self.offset)),"G54 modifié : refaire homing et test.")
        # Check all scan limits before first movement, including eventual compensation clearance.
        for x in (xs[0],xs[-1]):
            for y in (ys[0],ys[-1]):
                for z in (top,bottom):
                    check_machine(work_to_machine((x,y,z),off),self.travel,"Limite de balayage")
        cur=self.idle(5)
        need("P" not in cur["pins"],"Palpeur actif avant balayage.")
        wpos=tuple(a-b for a,b in zip(cur["MPos"],off))
        rows=[[None]*nx for _ in range(ny)]; done=0
        self.moving=True
        try:
            self.cmd("G21 G90 G17 G94 G54")
            self.cmd("M5")
            # Move to first XY at current Z if it is higher than scan top.
            # Do NOT lower Z at the homing X/Y position (may be outside stock).
            transit=max(wpos[2],top)
            check_machine(work_to_machine((wpos[0],wpos[1],transit),off),self.travel,"Transit initial")
            if transit>wpos[2]+.001:
                cur=self.move("G0 Z"+fmt(transit),work_to_machine((wpos[0],wpos[1],transit),off))
            def measure_point(x,y,plane):
                cur=self.move("G0 X{} Y{}".format(fmt(x),fmt(y)),work_to_machine((x,y,plane),off))
                need("P" not in cur["pins"],"Palpeur actif pendant transit XY.")
                cur=self.move("G0 Z"+fmt(top),work_to_machine((x,y,top),off))
                need("P" not in cur["pins"],"Contact pendant déplacement à Z haut.")
                r=self.cmd("G38.2 Z{} F{}".format(fmt(bottom),fmt(feed)),timeout=90)
                matches=[re.fullmatch(r"\[PRB:([^:]+):([01])\]",a) for a in r]
                matches=[m for m in matches if m]
                need(len(matches)==1 and matches[0].group(2)=="1","Palpage non confirmé par PRB.")
                probe=triplet(matches[0].group(1))
                check_machine(probe,self.travel,"Palpage")
                wp=tuple(a-b for a,b in zip(probe,off)); z=wp[2]
                need(abs(wp[0]-x)<=.02 and abs(wp[1]-y)<=.02,"PRB ne correspond pas au point cible.")
                need(bottom+.02<z<top-.5 and abs(z)<=1.0,
                     "Contact trop proche d'une limite ou G54 Z hors référence.")
                cur=self.idle(5)
                need(all(abs(a-b)<=.05 for a,b in zip(cur["MPos"],probe)),
                     "Arrêt après contact incohérent.")
                # Retract immediately only on a successful, plausible point.
                cur=self.move("G0 Z"+fmt(top),work_to_machine((x,y,top),off))
                need("P" not in cur["pins"],"Palpeur reste actif après dégagement.")
                return z
            first=[]
            for j,y in enumerate(ys):
                order=range(nx) if j%2==0 else range(nx-1,-1,-1)
                for i in order:
                    x=xs[i]
                    self._check()
                    plane=transit if done==0 else top
                    z=measure_point(x,y,plane)
                    if done==0:
                        first=[z,measure_point(x,y,top),measure_point(x,y,top)]
                        need(max(first)-min(first)<=.010+1e-8,"3 palpages de référence : écart > 0,010 mm.")
                        z=sorted(first)[1]
                        self.log("Répétabilité référence : écart {:.4f} mm".format(max(first)-min(first)))
                    rows[j][i]=z
                    allz=[a for row in rows for a in row if a is not None]
                    need(max(allz)-min(allz)<=MAX_Z_VARIATION,"Planéité > 1 mm : corriger mécaniquement.")
                    for jj,ii in ((j-1,i),(j+1,i),(j,i-1),(j,i+1)):
                        if 0<=jj<ny and 0<=ii<nx and rows[jj][ii] is not None:
                            need(abs(z-rows[jj][ii])<=MAX_POINT_NEIGHBOR,"Saut > 0,5 mm : palpage incohérent.")
                    done+=1
                    self.log("Point {}/{} : X{:.3f} Y{:.3f} Z{:+.4f}".format(done,nx*ny,x,y,z))
                    on_point(i,j,z,done,nx*ny)
            # Return to known point at high Z and check for slipped coupling / drift.
            last_samples=[measure_point(xs[0],ys[0],top) for _ in range(3)]
            last_ref=sorted(last_samples)[1]
            drift,repeat,accepted=scan_check(last_samples,rows[0][0],tolerance)
            self.log("Référence finale : 3 contacts {}, dérive {:+.4f} mm / limite {:.3f}, répétabilité {:.4f} mm.".format(
                ", ".join(fmt(v) for v in last_samples),drift,tolerance,repeat))
            final_off=self.read_offsets()
            need(all(abs(a-b)<.001 for a,b in zip(off,final_off)),"G54 a changé au cours du balayage.")
            m={"schema":1,"x":xs,"y":ys,"z":rows,"offset":list(off),"travel":list(self.travel),
               "top":top,"bottom":bottom,"feed":feed,"simulated":self.t.simulated,
               "version":self.version,"date":datetime.now().isoformat(timespec="seconds"),
               "reference_samples":first,"reference_final":last_ref,"reference_final_samples":last_samples,
               "scan_tolerance":tolerance,"scan_pending":not accepted,
               "scan_initial_closure":{"samples":last_samples[:],"drift":drift,"repeat":repeat,"tolerance":tolerance}}
            validate_grid(m)
            self.log("Carte complète. Broche arrêtée ; retour au point de référence à Z haut.")
            if not accepted:self.log("CARTE CONSERVÉE NON VALIDÉE : contrôle court requis ; pas de reset ni de nouveau zéro.")
            return m
        except Exception:
            self.emergency()
            raise
        finally:
            self.moving=False
    def close(self):
        self.t.close()

class FakeTransport:
    """GRBL simulator, deterministic warped board. No physical transport."""
    simulated=True
    def __init__(self, fail_at=None, reset_at=None):
        self.q=deque([b"Grbl 1.1f ['$' for help]\r\n"])
        self.settings={0:10,1:25,3:5,4:0,5:0,6:0,10:3,13:0,20:1,21:0,22:1,23:3,
                       24:25,25:500,27:1,30:1000,31:0,32:0,100:800,101:800,102:800,
                       110:1000,111:1000,112:300,130:290,131:195,132:30}
        self.offset=(-150.,-100.,-20.)
        self.p=[-289.,-194.,-1.]
        self.state="Alarm";self.pin=False;self.manual=False;self.closed=False
        self.probes=0;self.fail_at=fail_at;self.reset_at=reset_at
        self.writes=[]
    def line(self,s): self.q.append((s+"\r\n").encode("ascii"))
    def write(self,b):
        self.writes.append(b)
        if b==b"?":
            pins="|Pn:P" if self.pin or self.manual else ""
            self.line("<{}|MPos:{}|FS:0,0{}|WCO:{}>".format(self.state,",".join(fmt(x) for x in self.p),pins,",".join(fmt(x) for x in self.offset)))
            return len(b)
        if b in (b"!",b"\x18"):
            self.state="Alarm";self.line("Grbl 1.1f ['$' for help]");return len(b)
        s=b.decode().strip()
        if s=="$I": self.line("[VER:1.1f.20170801:SIMULATED]"); self.line("[OPT:V,15,128]")
        elif s=="$$":
            for k,v in self.settings.items(): self.line("${}={}".format(k,v))
        elif s=="$#":
            self.line("[G54:{}]".format(",".join(fmt(x) for x in self.offset)))
            self.line("[G92:0.000,0.000,0.000]"); self.line("[TLO:0.000]")
        elif s=="$H": self.p=[-289.,-194.,-1.];self.state="Idle";self.pin=False
        elif s.startswith("G0 "):
            for a,x in re.findall(r"([XYZ])(-?\d+(?:\.\d+)?)",s):
                i="XYZ".index(a);self.p[i]=float(x)+self.offset[i]
            self.pin=False
        elif s.startswith("G38.2 "):
            self.probes+=1
            if self.probes==self.reset_at:
                self.line("Grbl 1.1f ['$' for help]");return len(b)
            if self.probes==self.fail_at:
                self.state="Alarm";self.line("ALARM:5");return len(b)
            x,y=[self.p[i]-self.offset[i] for i in (0,1)]
            z=.10*math.sin(x/17)+.08*math.cos(y/19)+.0015*x
            self.p[2]=z+self.offset[2];self.pin=True
            self.line("[PRB:{}:1]".format(",".join(fmt(x) for x in self.p)))
        elif s in ("G21 G90 G17 G94 G54","M5"):pass
        else:self.line("error:20");return len(b)
        self.line("ok");return len(b)
    def readline(self):
        if self.q:return self.q.popleft()
        time.sleep(.002);return b""
    def close(self):self.closed=True
