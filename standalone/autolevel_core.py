"""Strict, intentionally limited GRBL 1.1 isolation G-code compensator.
No hardware dependencies. Python 3.7+.
"""
import json
import math
import re
import hashlib
from pathlib import Path
from dataclasses import dataclass

class SafetyError(ValueError):
    pass

def need(condition, message):
    if not condition:
        raise SafetyError(message)

def finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)

def number(x):
    need(finite(x), "Valeur numérique invalide.")
    return float(x)

EPS = 1e-7
MAX_DEPTH = 0.1
MIN_CUT = 0.005
MAX_XY_FEED = 200
MAX_Z_FEED = 30
MAX_Z_VARIATION = 1.0
MAX_POINT_NEIGHBOR = 0.50
MARGIN = 0.2
SEGMENT_MM = 0.5
MAX_LINES = 300000
SCAN_REPEAT_TOL = .010
SCAN_TOL_DEFAULT = .020
SCAN_TOL_MIN = .010
SCAN_TOL_MAX = .030

def scan_tolerance(value):
    need(finite(value) and SCAN_TOL_MIN <= value <= SCAN_TOL_MAX,
         "Tolérance de dérive : 0,010 à 0,030 mm.")
    return float(value)

def scan_check(samples, reference, tolerance):
    tolerance=scan_tolerance(tolerance)
    need(isinstance(samples,list) and len(samples)==3 and all(finite(v) for v in samples),
         "Trois contacts finaux requis.")
    drift=sorted(samples)[1]-reference
    repeat=max(samples)-min(samples)
    return drift,repeat,abs(drift)<=tolerance+EPS and repeat<=SCAN_REPEAT_TOL+EPS

def require_scan_ready(m):
    need(not m.get("scan_pending"), "Cartographie conservée mais non validée : recontrôler avant usinage.")


def fmt(v):
    need(finite(v), "Coordonnée invalide.")
    s = "{:.4f}".format(v)
    return "0.0000" if s == "-0.0000" else s

@dataclass(frozen=True)
class PathLine:
    kind: str
    x: float = None
    y: float = None
    z: float = None
    f: float = None
    raw: str = ""

@dataclass
class Program:
    lines: list
    bounds: tuple
    depth: float
    safe: float
    digest: str
    filename: str
    contours: int
    finishes: tuple = ()

def parse_program(path, discover=True):
    path = Path(path)
    need(path.stat().st_size <= 4_000_000, "NC trop volumineux (4 Mo maximum).")
    program=parse_text(path.read_text(encoding="utf-8-sig"), path.name)
    if discover:
        from finishing import discover_finishes
        program.finishes=discover_finishes(path)
    return program

def parse_text(text, filename="NC"):
    """Fail closed: recognize only the specific linear isolation dialect."""
    out = []
    pos = None
    z = None
    xy_feed = None
    mode = set()
    spindle = False
    ever_spindle = False
    stopped = False
    zcuts = []
    safes = []
    points = []
    plunges = 0
    header = True
    for i, original in enumerate(text.splitlines(), 1):
        try:
            s = re.sub(r"\([^()]*\)", "", original.split(";")[0]).strip().upper()
            need("(" not in s and ")" not in s, "Commentaire mal formé.")
            if not s:
                continue
            s = re.sub(r"\s+", "", s)
            words = re.findall(r"([A-Z])([+-]?(?:\d+(?:\.\d*)?|\.\d+))", s)
            need("".join(a+b for a,b in words) == s, "Syntaxe non prise en charge.")
            # Allow literal canonical modal initialization only, before movement.
            if all(a == "G" and b in ("21", "90", "17", "94", "54") for a,b in words):
                need(header, "Mode modifié en cours d'usinage.")
                mode.update(b for a,b in words)
                continue
            need({"21","90","17","94","54"}.issubset(mode), "Entête G21 G90 G17 G94 G54 explicite requise.")
            a,b = words[0]
            vals = {}
            for k,v in words[1:]:
                need(k not in vals, "Mot répété.")
                vals[k] = float(v)
                need(finite(vals[k]), "Valeur invalide.")
            if a == "M" and b == "5" and not vals:
                need(z is None or z > 0, "Arrêt broche sous la surface.")
                if spindle:
                    stopped = True
                spindle = False
                out.append(PathLine("off"))
                continue
            header = False
            need(not stopped, "Commande après arrêt final.")
            if a == "M" and b == "3" and set(vals) == {"S"}:
                need(not ever_spindle and z is not None and z > 0, "Démarrage broche inattendu.")
                need(vals["S"] == 1000, "NicoPCB attend M3 S1000 ($30=1000).")
                spindle = ever_spindle = True
                out.append(PathLine("on", raw="M3 S1000"))
            elif a == "G" and b == "4" and set(vals) == {"P"}:
                need(spindle and z is not None and z > 0 and 0 <= vals["P"] <= 10,
                     "Temporisation hors profil.")
                out.append(PathLine("dwell", raw="G4 P"+fmt(vals["P"])))
            elif a == "G" and b == "0" and set(vals) == {"Z"}:
                v = vals["Z"]
                need(0.5 <= v <= 10, "G0 Z doit être positif (0,5 à 10 mm).")
                z = v
                safes.append(z)
                out.append(PathLine("retract", z=z))
            elif a == "G" and b == "0" and set(vals) == {"X","Y"}:
                need(z is not None and z > 0, "Rapide XY sous surface.")
                need(spindle, "Positionnement d'usinage avant M3.")
                pos = (vals["X"], vals["Y"])
                points.append(pos)
                out.append(PathLine("rapid", *pos))
            elif a == "G" and b == "1" and set(vals) == {"Z","F"}:
                v = vals["Z"]
                need(pos is not None and spindle and z is not None and z > 0, "Plongée hors séquence.")
                need(-MAX_DEPTH <= v <= -MIN_CUT and 0 < vals["F"] <= MAX_Z_FEED,
                     "Profondeur/avance de plongée hors profil (gravure uniquement).")
                z = v
                xy_feed = None
                plunges += 1
                zcuts.append(z)
                out.append(PathLine("plunge", *pos, z=z, f=vals["F"]))
            elif a == "G" and b == "1" and set(vals) in ({"X","Y"}, {"X","Y","F"}):
                need(pos is not None and spindle and z is not None and z < 0, "G1 XY hors gravure.")
                if "F" in vals:
                    xy_feed = vals["F"]
                need(xy_feed is not None and 0 < xy_feed <= MAX_XY_FEED, "Avance XY explicite hors profil.")
                pos = (vals["X"], vals["Y"])
                points.append(pos)
                out.append(PathLine("cut", *pos, z=z, f=xy_feed))
            else:
                raise SafetyError("Commande non prise en charge : " + s[:90])
        except SafetyError as e:
            raise SafetyError("Ligne {} : {}".format(i, e)) from e
    need(ever_spindle and stopped and not spindle and z is not None and z > 0 and plunges > 0 and points,
         "Fichier incomplet : fin M5 et dégagement requis.")
    need(out[-1].kind == "off", "M5 final requis.")
    need(max(zcuts)-min(zcuts) < EPS, "Une seule profondeur par fichier, pas de passes mixtes.")
    need(max(safes)-min(safes) < EPS, "Un seul plan de dégagement nominal requis.")
    need(any(l.kind == "cut" for l in out), "Aucun trajet de coupe.")
    bounds = (min(p[0] for p in points), max(p[0] for p in points),
              min(p[1] for p in points), max(p[1] for p in points))
    need(bounds[1]-bounds[0] > EPS and bounds[3]-bounds[2] > EPS, "Zone XY dégénérée.")
    return Program(out, bounds, zcuts[0], max(safes),
                   hashlib.sha256(text.encode("utf-8")).hexdigest(), filename, plunges)

def axis(a,b,n):
    need(finite(a) and finite(b) and b > a, "Bornes de grille invalides.")
    need(isinstance(n,int) and not isinstance(n,bool) and 2 <= n <= 25, "2 à 25 points par axe.")
    return [a+(b-a)*i/(n-1) for i in range(n)]

def check_machine(machine, travel, context=""):
    need(len(machine)==len(travel)==3, "Coordonnées incomplètes.")
    for name,p,t in zip("XYZ",machine,travel):
        need(finite(p) and finite(t) and t > 0, "Course/coordonnée invalide.")
        need(-t + MARGIN - EPS <= p <= -MARGIN + EPS,
             "{} : {}={:.3f} hors course prudente [{:.3f}, {:.3f}]".format(context,name,p,-t+MARGIN,-MARGIN))

def work_to_machine(work, offset):
    return tuple(p+o for p,o in zip(work,offset))

def validate_grid(m):
    need(isinstance(m,dict) and m.get("schema")==1, "Format carte non reconnu.")
    xs,ys,zs=m["x"],m["y"],m["z"]
    need(isinstance(xs,list) and isinstance(ys,list) and 2<=len(xs)<=25 and 2<=len(ys)<=25,
         "Taille de grille invalide.")
    for a in (xs,ys):
        need(all(finite(p) for p in a) and all(b>a for a,b in zip(a,a[1:])), "Grille non croissante.")
    need(len(zs)==len(ys) and all(isinstance(row,list) and len(row)==len(xs) for row in zs),
         "Carte incomplète.")
    allz=[z for row in zs for z in row]
    need(all(finite(z) for z in allz), "Points manquants ou invalides.")
    need(all(abs(z)<=1.0 for z in allz),"G54 Z hors référence de la surface.")
    need(max(allz)-min(allz)<=MAX_Z_VARIATION+EPS, "Écart de planéité > 1 mm : corriger mécaniquement.")
    for i,row in enumerate(zs):
        for j,z in enumerate(row):
            if j: need(abs(z-row[j-1])<=MAX_POINT_NEIGHBOR,"Saut > 0,5 mm entre points voisins.")
            if i: need(abs(z-zs[i-1][j])<=MAX_POINT_NEIGHBOR,"Saut > 0,5 mm entre points voisins.")
    off=m["offset"]; tr=m["travel"]
    need(len(off)==len(tr)==3 and all(finite(v) for v in off+tr), "Référence machine absente.")
    need(all(0<t<=1000 for t in tr), "Courses invalides.")
    need(isinstance(m.get("simulated"),bool), "Origine de la mesure non renseignée.")
    top=number(m["top"]); low=number(m["bottom"])
    need(top > max(allz)+0.5 and low < min(allz)-0.02, "Carte trop proche des limites de palpage.")
    # All measured points' machine-frame coordinates must fit.
    for i,y in enumerate(ys):
        for j,x in enumerate(xs):
            check_machine(work_to_machine((x,y,zs[i][j]),off),tr,"Point mesuré")
    return min(allz),max(allz)

def load_map(path):
    p=Path(path)
    need(p.stat().st_size <= 1_000_000,"Carte trop volumineuse.")
    m=json.loads(p.read_text(encoding="utf-8"))
    validate_grid(m)
    return m

def bracket(a,x):
    need(a[0]-EPS<=x<=a[-1]+EPS,"Trajet hors carte : extrapolation interdite.")
    if x<=a[0]: return 0,0.
    if x>=a[-1]: return len(a)-2,1.
    import bisect
    i=bisect.bisect_right(a,x)-1
    return i,(x-a[i])/(a[i+1]-a[i])

def height(m,x,y):
    i,u=bracket(m["x"],x); j,v=bracket(m["y"],y)
    z=m["z"]
    return (1-v)*((1-u)*z[j][i]+u*z[j][i+1])+v*((1-u)*z[j+1][i]+u*z[j+1][i+1])

def interpolate_segment(m,a,b):
    # Split at every grid boundary as well as <=0.5mm sample intervals.
    # Within one bilinear cell, Z along a straight segment is quadratic:
    # additional subdivision limits chord error.
    dx=b[0]-a[0]; dy=b[1]-a[1]
    n=max(1,int(math.ceil(math.hypot(dx,dy)/SEGMENT_MM)))
    ts={i/n for i in range(1,n+1)}
    for coord,delta,grid in ((a[0],dx,m["x"]),(a[1],dy,m["y"])):
        if abs(delta)>EPS:
            ts.update(t for t in ((p-coord)/delta for p in grid) if EPS<t<1-EPS)
    def at(t): return (a[0]+dx*t,a[1]+dy*t)
    def sub(t0,t1,level=0):
        p0=at(t0); p1=at(t1); pm=at((t0+t1)/2)
        err=abs(height(m,*pm)-(height(m,*p0)+height(m,*p1))/2)
        if err>.0008:
            need(level<16,"Courbure locale trop forte.")
            mid=(t0+t1)/2
            yield from sub(t0,mid,level+1)
            yield from sub(mid,t1,level+1)
        else:
            yield p1
    prev=0.
    for t in sorted(ts):
        yield from sub(prev,t)
        prev=t

def compile_program(p,m):
    require_scan_ready(m)
    lo,hi=validate_grid(m)
    x0,x1,y0,y1=p.bounds
    bracket(m["x"],x0); bracket(m["x"],x1)
    bracket(m["y"],y0); bracket(m["y"],y1)
    safe=max(p.safe,hi+2.0)
    off=m["offset"]; tr=m["travel"]
    # Leave additional rounding margin for output coordinates.
    safe=math.ceil(safe*10000)/10000
    for x in (x0,x1):
        for y in (y0,y1):
            check_machine(work_to_machine((x,y,safe),off),tr,"Plan rapide")
            check_machine(work_to_machine((x,y,lo+p.depth),off),tr,"Plan de coupe")
    refz=m["z"][0][0]
    out=["(NVPCB R13 - GRAVURE UNIQUEMENT)",
         "(SIMULATION - INTERDIT MACHINE)" if m["simulated"] else "(CARTE MESUREE - verifier physiquement avant usage)",
         "(G54 X{} Y{} Z{})".format(*(fmt(a) for a in off)),
         "(REF X{} Y{} Z{} - NE PAS REZERO)".format(fmt(m["x"][0]),fmt(m["y"][0]),fmt(refz)),
         "(Profondeur relative cuivre {} mm)".format(fmt(p.depth)),
         "(Z rapide {} mm - verifier brides)".format(fmt(safe)),
         "G21 G90 G17 G94", "G54"]
    pos=None
    current_z=None
    minz=math.inf; maxz=-math.inf; maxseg=0.; cutpoints=0
    for l in p.lines:
        if l.kind=="off": out.append("M5")
        elif l.kind in ("on","dwell"): out.append(l.raw)
        elif l.kind=="retract": out.append("G0 Z"+fmt(safe)); current_z=safe
        elif l.kind=="rapid":
            need(current_z==safe,"Rapide XY non sûr.")
            pos=(l.x,l.y)
            out.append("G0 X"+fmt(l.x)+" Y"+fmt(l.y))
        elif l.kind=="plunge":
            z=height(m,l.x,l.y)+l.z
            x,y=l.x,l.y
            check_machine(work_to_machine((x,y,z),off),tr,"Plongée")
            out.append("G1 Z{} F{}".format(fmt(z),fmt(l.f)))
            current_z=z
            minz=min(minz,z);maxz=max(maxz,z)
        elif l.kind=="cut":
            prev=pos
            for x,y in interpolate_segment(m,pos,(l.x,l.y)):
                z=height(m,x,y)+l.z
                check_machine(work_to_machine((x,y,z),off),tr,"Gravure")
                # Limit vertical component <= plunge limit, if slope is steep.
                dx=math.hypot(x-prev[0],y-prev[1]); dz=abs(z-current_z)
                length=math.hypot(dx,dz)
                f=min(l.f,MAX_Z_FEED*length/dz) if dz>EPS else l.f
                need(f>=1,"Pente trop forte pour la vitesse minimale.")
                out.append("G1 X{} Y{} Z{} F{}".format(fmt(x),fmt(y),fmt(z),fmt(f)))
                maxseg=max(maxseg,dx)
                prev=(x,y); current_z=z
                minz=min(minz,z);maxz=max(maxz,z);cutpoints+=1
                need(len(out)<=MAX_LINES,"NC compensé trop volumineux.")
            pos=(l.x,l.y)
    need(out[-1]=="M5" and current_z==safe,"Fin de fichier invalide.")
    stats={"z_min":minz,"z_max":maxz,"safe":safe,"points":cutpoints,"max_segment":maxseg,
           "variation":hi-lo,"lines":len(out),"depth":p.depth}
    return "\n".join(out)+"\n",stats

def save_compensated(path,p,m):
    need(not m["simulated"],"Carte SIMULATION : export machine interdit.")
    out,stats=compile_program(p,m)
    path=Path(path)
    need(not path.exists(),"Ne pas écraser un fichier existant : donner un autre nom.")
    with path.open("x", encoding="ascii", newline="\n") as f:
        f.write(out)
    return stats
