"""Compensation of the supplied Carrefour finishing jobs, not arbitrary G-code."""
import hashlib
import math
import re
from pathlib import Path
from dataclasses import dataclass
from autolevel_core import need, fmt, height, validate_grid, bracket, check_machine, work_to_machine
BASE=Path(__file__).resolve().parent/'exemples'
SKIN_NAME='07_Detourage_Peau0p2_Fraise2mm.nc'
GENTLE_SKIN_NAME='08_Detourage_Peau0p2_Doux_Fraise2mm.nc'
THROUGH_NAME='06_Detourage_Fraise2mm_PCB1p6_4Attaches.nc'
KNOWN={
'03_Percage_0p9mm_PCB1p6.nc':('5a989bbdde8b56c583504e34926b757e035357445fee6bde1695a5309625f5f9',.9,32),
'04_Percage_1p0mm_PCB1p6.nc':('7c46ff7151427846da286b7105eee6e342855bd87dc4463e558936385644a482',1.,30),
'05_Percage_1p1mm_PCB1p6.nc':('40035cc4cb9d30e7ba3b1240d427c9b6f4652eec2cef80fec5e1325801193d2a',1.1,4),
THROUGH_NAME:('714e2bba6a5cc6ba99e4d5560d5fbf1504869d593106307af9ef99280677e969',2.,0),
SKIN_NAME:('32ed4151ca6525a92f1848151d121c6a12202b9cac5d440abd86c2c5372c4cbf',2.,0),
GENTLE_SKIN_NAME:('972d11fed1197155718252f59a4b463a480ec1d1de04a59390c6b09d75474ca4',2.,0)
}
ISO_HASH='549684eb3cd4bf198111c4abc43675600ee967280fd9db5ce1da16b2c0e03fbb'
OUTLINE=(1.,79.,1.,69.)
EPS=1e-6

@dataclass
class Finish:
    name:str
    mode:str
    diameter:float
    digest:str
    lines:list
    points:list
    bounds:tuple

    @property
    def skin(self):
        return self.name in (SKIN_NAME,GENTLE_SKIN_NAME)

    @property
    def gentle(self):
        return self.name==GENTLE_SKIN_NAME

    @property
    def max_depth(self):
        return 1.4 if self.skin else 1.8

def is_carrefour(p):
    return p.digest==ISO_HASH

def load_finish(name):
    need(name in KNOWN,'Opération inconnue.')
    digest,diam,n=KNOWN[name];raw=(BASE/name).read_bytes()
    need(hashlib.sha256(raw).hexdigest()==digest,'Fichier de finition fourni modifié.')
    lines=[l.strip() for l in raw.decode('ascii').splitlines() if l.strip() and not l.startswith('(')]
    pts=[tuple(map(float,re.findall(r'[XY](-?\d+(?:\.\d+)?)',l))) for l in lines if l.startswith('G0 X')]
    need(len(pts)==(n or (10 if name==GENTLE_SKIN_NAME else 5 if name==SKIN_NAME else 6)),'Nombre de points incorrect.')
    return Finish(name,'drill' if n else 'outline',diam,digest,lines,pts,
                  (min(x for x,y in pts),max(x for x,y in pts),min(y for x,y in pts),max(y for x,y in pts)) if n else OUTLINE)

def covers(m,b):
    return m['x'][0]<=b[0]+EPS and m['x'][-1]>=b[1]-EPS and m['y'][0]<=b[2]+EPS and m['y'][-1]>=b[3]-EPS

def edge_nodes():
    # 22 unique points, in perimeter order; maximum interval 13 mm.
    x0,x1,y0,y1=OUTLINE;n=6;k=5
    return [(x0+(x1-x0)*i/n,y0) for i in range(n)]+[(x1,y0+(y1-y0)*i/k) for i in range(k)]+[(x1-(x1-x0)*i/n,y1) for i in range(n)]+[(x0,y1-(y1-y0)*i/k) for i in range(k)]

def edge_values(m):
    pts=m.get('edge_map',[])
    nodes=edge_nodes()
    need(isinstance(pts,list) and len(pts)==len(nodes),'Contour hors carte : complément de palpage requis.')
    z=[]
    for a,(x,y) in zip(pts,nodes):
        need(len(a)==3 and abs(a[0]-x)<EPS and abs(a[1]-y)<EPS and math.isfinite(a[2]) and abs(a[2])<=1.,'Mesure de contour invalide.')
        check_machine(work_to_machine(a,m['offset']),m['travel'],'Point contour')
        z.append(a[2])
    allz=z+[v for row in m['z'] for v in row]
    need(max(allz)-min(allz)<=1. and max(abs(a-b) for a,b in zip(z,z[1:]+z[:1]))<=.5,'Contour trop irrégulier.')
    return dict(zip(nodes,z))

def surface(f,m):
    if covers(m,f.bounds):return lambda x,y:height(m,x,y)
    need(f.mode=='outline','Trou hors de la carte : aucune extrapolation.')
    vals=edge_values(m);nodes=list(vals)
    def get(x,y):
        for a,b in zip(nodes,nodes[1:]+nodes[:1]):
            if abs(a[0]-b[0])<EPS and abs(x-a[0])<EPS and min(a[1],b[1])-EPS<=y<=max(a[1],b[1])+EPS:
                t=(y-a[1])/(b[1]-a[1]);return vals[a]+t*(vals[b]-vals[a])
            if abs(a[1]-b[1])<EPS and abs(y-a[1])<EPS and min(a[0],b[0])-EPS<=x<=max(a[0],b[0])+EPS:
                t=(x-a[0])/(b[0]-a[0]);return vals[a]+t*(vals[b]-vals[a])
        need(False,'Trajet hors contour mesuré.')
    return get

def compile_finish(f,m):
    validate_grid(m);h=surface(f,m)
    zs=[z for row in m['z'] for z in row]
    if f.mode=='outline' and not covers(m,f.bounds):zs+=list(edge_values(m).values())
    safe=math.ceil(max(2,max(zs)+2)*10000)/10000
    out=[];pos=None;nominal=None
    def movez(z,x,y):
        check_machine(work_to_machine((x,y,z),m['offset']),m['travel'],'Finition')
    for l in f.lines:
        if l.startswith('G0 Z'):
            out.append('G0 Z'+fmt(safe));nominal=None
        elif l.startswith('G0 X'):
            pos=tuple(map(float,re.findall(r'[XY](-?\d+(?:\.\d+)?)',l)))
            movez(safe,*pos);out.append(l)
        elif l.startswith('G1 Z'):
            nominal=float(re.search(r'Z(-?\d+(?:\.\d+)?)',l).group(1))
            need(-f.max_depth-EPS<=nominal<0,'Profondeur de finition non autorisée.')
            z=h(*pos)+nominal;movez(z,*pos)
            out.append('G1 Z{} F{}'.format(fmt(z),fmt(25 if f.mode=='drill' else 10 if f.gentle else 15)))
        elif l.startswith('G1 X'):
            need(f.mode=='outline' and nominal is not None,'Trajet inconnu.')
            end=tuple(map(float,re.findall(r'[XY](-?\d+(?:\.\d+)?)',l)))
            dx=end[0]-pos[0];dy=end[1]-pos[1];n=max(1,int(math.ceil(math.hypot(dx,dy)/.5)))
            ts={i/n for i in range(1,n+1)}
            # Include exact grid and edge breakpoints.
            for coord,d,grid in ((pos[0],dx,list(m['x'])+[x for x,y in edge_nodes()]),(pos[1],dy,list(m['y'])+[y for x,y in edge_nodes()])):
                if abs(d)>EPS:ts.update(t for t in ((v-coord)/d for v in grid) if EPS<t<1-EPS)
            for t in sorted(ts):
                x,y=pos[0]+dx*t,pos[1]+dy*t;z=h(x,y)+nominal;movez(z,x,y)
                out.append('G1 X{} Y{} Z{} F{}'.format(fmt(x),fmt(y),fmt(z),60 if f.gentle else 80))
            pos=end
        else:
            need(l in ('G21 G90 G17 G94','G54','M5','M3 S1000','G4 P2'),'Commande de finition inconnue.')
            out.append(l)
    return '\n'.join(out)+'\n',{'safe':safe,'max_depth':f.max_depth}
