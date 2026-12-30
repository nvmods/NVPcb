"""PCB-specific finishing profiles built from user-selected NCs, no fixed board."""
import hashlib
import math
import re
from pathlib import Path
from dataclasses import dataclass
from autolevel_core import SafetyError, need, fmt, height, validate_grid, check_machine, work_to_machine, finite, interpolate_segment

EPS=1e-6
MAX_FINISH_DEPTH=3.0
MAX_DRILL_STEP=.60
MAX_OUTLINE_STEP=.30
BASE=Path(__file__).resolve().parent/'exemples'

@dataclass(frozen=True)
class Finish:
    name:str
    mode:str
    diameter:float
    digest:str
    lines:tuple
    points:tuple
    bounds:tuple
    max_depth:float
    max_step:float
    segments:tuple
    max_xy_feed:float
    max_z_feed:float
    safe:float
    segment_depths:tuple
    rectangular:bool=False

    @property
    def skin(self):
        # Filename is only an indication of intent, not a measured stock thickness.
        return self.mode=='outline' and 'peau' in self.name.lower()

    @property
    def gentle(self):
        return self.mode=='outline' and self.max_step<=.150001 and self.max_xy_feed<=60 and self.max_z_feed<=10

    @property
    def count(self):
        return len(set(self.points)) if self.mode=='drill' else len(self.points)

def inferred_diameter(path):
    name=Path(path).stem.lower()
    hit=re.search(r'(\d+(?:[p.]\d+)?)mm',name)
    return float(hit[1].replace('p','.')) if hit else None

def load_finish(path,diameter=None):
    """Validate a bounded absolute-metric linear profile; never execute raw input."""
    p=Path(path)
    if not p.is_absolute() and p.parent==Path('.') and not p.is_file():p=BASE/p
    need(p.is_file() and p.stat().st_size<=4_000_000,'Fichier finition absent ou trop volumineux.')
    raw=p.read_bytes()
    return parse_finish(raw.decode('utf-8-sig'),p.name,diameter if diameter is not None else inferred_diameter(p),hashlib.sha256(raw).hexdigest())

def parse_finish(text,name,diameter,digest=None):
    """Explicit XYZ/F, no canned cycles, arcs, macros, offsets or incremental modes.
    Repeated closed contour passes must use identical vertex sequences (tabs allowed).
    Depth increments are checked for every segment/vertex, not just the first plunge.
    """
    need(finite(diameter) and .1<=diameter<=6,'Diamètre outil explicite entre 0,1 et 6 mm requis.')
    lines=[]; modes=set(); spindle=False; started=False; stopped=False
    pos=None; z=None; points=[]; allxy=[]; depths=[]; xy_feeds=[]; z_feeds=[]
    groups=[]; group=None; hole_depth={}; step_max=0.; safes=[]
    num=r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)'
    def close_group():
        nonlocal group
        if group is not None:groups.append(group);group=None
    for i,original in enumerate(text.splitlines(),1):
        try:
            s=re.sub(r'\([^()]*\)','',original).split(';')[0].strip().upper()
            if not s:continue
            s=re.sub(r'\s+','',s)
            words=re.findall(r'([A-Z])('+num+')',s)
            need(''.join(a+b for a,b in words)==s,'Syntaxe NC non prise en charge.')
            if all(a=='G' and b in ('21','90','17','94','54') for a,b in words):
                need(not started and z is None,'Changement de mode interdit.')
                modes.update(b for a,b in words)
                # Emit one known modal header when compiling.
                continue
            need({'21','90','17','94','54'}<=modes,'Entête G21 G90 G17 G94 G54 requise.')
            cmd=''.join(words[0]);vals={}
            for a,b in words[1:]:
                need(a not in vals,'Mot répété.')
                vals[a]=float(b);need(finite(vals[a]),'Nombre invalide.')
            k=set(vals)
            need(not stopped,'Commande après M5 final.')
            if cmd=='M5' and not k:
                need(z is None or z>0,'M5 sous la surface.')
                if spindle:stopped=True
                spindle=False;lines.append('M5')
            elif cmd=='M3' and k=={'S'}:
                need(not started and z is not None and z>0 and vals['S']==1000,'Démarrage broche M3 S1000 hors séquence.')
                spindle=started=True;lines.append('M3 S1000')
            elif cmd=='G4' and k=={'P'}:
                need(spindle and z>0 and 0<=vals['P']<=10,'Temporisation hors profil.')
                lines.append('G4 P'+fmt(vals['P']))
            elif cmd=='G0' and k=={'Z'}:
                need(.5<=vals['Z']<=10,'Rapide Z positif 0,5–10 mm requis.')
                close_group();z=vals['Z'];safes.append(z);lines.append('G0 Z'+fmt(z))
            elif cmd=='G0' and k=={'X','Y'}:
                need(spindle and z is not None and z>0,'Rapide XY sous cuivre ou broche arrêtée.')
                pos=(vals['X'],vals['Y']);points.append(pos);allxy.append(pos)
                lines.append('G0 X{} Y{}'.format(*map(fmt,pos)))
            elif cmd=='G1' and k=={'Z','F'}:
                need(spindle and pos is not None and z is not None,'Plongée hors séquence.')
                d=vals['Z'];feed=vals['F']
                need(-MAX_FINISH_DEPTH<=d<0 and 0<feed<=60,'Profondeur de finition ou avance Z hors profil.')
                if z>0:
                    close_group();group={'vertices':[pos],'cuts':[],'plunges':[]}
                need(group is not None,'Plongée sans groupe.')
                group['plunges'].append((len(group['vertices'])-1,-d))
                z=d;depths.append(-d);z_feeds.append(feed)
                lines.append('G1 Z{} F{}'.format(fmt(z),str(int(feed)) if feed.is_integer() else fmt(feed)))
            elif cmd=='G1' and k=={'X','Y','F'}:
                need(spindle and z is not None and z<0 and group is not None,'Coupe XY hors séquence.')
                feed=vals['F'];q=(vals['X'],vals['Y'])
                need(0<feed<=200 and q!=pos,'Avance XY hors profil ou segment nul.')
                group['cuts'].append((pos,q,-z));group['vertices'].append(q)
                allxy.append(q);xy_feeds.append(feed);pos=q
                lines.append('G1 X{} Y{} F{}'.format(fmt(q[0]),fmt(q[1]),str(int(feed)) if feed.is_integer() else fmt(feed)))
            else:raise ValueError('Commande non prise en charge : '+s[:70])
        except ValueError as e:raise SafetyError('Finition ligne {} : {}'.format(i,e)) from e
    need(started and stopped and not spindle and z is not None and z>0 and groups and points and lines[-1]=='M5','Fichier incomplet : dégagement et M5 final requis.')
    mode='outline' if xy_feeds else 'drill'
    histories={};segments=[];depth_by_vertex={}
    for g in groups:
        vs=tuple(g['vertices'])
        if mode=='drill':
            need(not g['cuts'] and len(g['plunges'])==1,'Perçage : une plongée par cycle, relever Z entre plongées.')
            d=g['plunges'][0][1];old=hole_depth.get(vs[0],0.);diff=d-old
            need(diff<=MAX_DRILL_STEP+EPS,'Perçage : incrément max 0,60 mm.')
            step_max=max(step_max,diff);hole_depth[vs[0]]=max(old,d)
        else:
            need(len(vs)>=4 and vs[0]==vs[-1] and g['cuts'],'Détourage : chaque passe doit former un contour XY fermé.')
            old=histories.get(vs,{})
            previous_vertices=depth_by_vertex.get(vs,{})
            for idx,d in g['plunges']:
                # Vertical motion may deepen only a point previously reached
                # by this exact contour, not an unrelated intersecting path.
                diff=d-previous_vertices.get(vs[idx],0.)
                need(diff<=MAX_OUTLINE_STEP+EPS,'Détourage : incrément Z max 0,30 mm à chaque point.')
                step_max=max(step_max,diff)
            next_depths=dict(old);next_vertices=dict(previous_vertices)
            for a,b,d in g['cuts']:
                diff=d-old.get((a,b),0.)
                need(diff<=MAX_OUTLINE_STEP+EPS,'Détourage : incrément max 0,30 mm par segment (même tracé à chaque passe).')
                step_max=max(step_max,diff);next_depths[a,b]=max(old.get((a,b),0.),d)
                for q in (a,b):next_vertices[q]=max(next_vertices.get(q,0.),d)
                segments.append((a,b))
            histories[vs]=next_depths;depth_by_vertex[vs]=next_vertices
    need(allxy and depths,'Aucun trajet de finition.')
    bounds=(min(x for x,y in allxy),max(x for x,y in allxy),min(y for x,y in allxy),max(y for x,y in allxy))
    x0,x1,y0,y1=bounds
    rect=mode=='outline' and x1>x0 and y1>y0 and all(
        ((a[0]==b[0] and a[0] in (x0,x1)) or (a[1]==b[1] and a[1] in (y0,y1))) for a,b in segments)
    # No unused rapid XY allowed: prevents a dry target not in the cutting profile.
    need(set(points)<=set(v for g in groups for v in g['vertices']),'Positionnement hors trajectoire de coupe.')
    return Finish(name,mode,float(diameter),digest or hashlib.sha256(text.encode()).hexdigest(),
                  tuple(lines),tuple(points),bounds,max(depths),step_max,tuple(dict.fromkeys(segments)),
                  max(xy_feeds,default=0.),max(z_feeds),max(safes),
                  tuple(sorted((a,b,d) for hist in histories.values() for (a,b),d in hist.items())),rect)

def discover_finishes(path):
    """One local job folder; auto-associate standard sibling filenames only."""
    p=Path(path)
    if not p.stem.lower().startswith('01_isolation'):return ()
    found=[]
    for f in sorted(p.parent.iterdir()):
        if f.is_file() and f.suffix.lower() in ('.nc','.gcode','.tap') and re.match(r'^\d+_(?:percage|detourage)',f.stem,re.I):
            found.append(load_finish(f))
    need(len({f.name for f in found})==len(found),'Noms de finition dupliqués.')
    return tuple(found)

def project_key(p):
    # Hash actual selected operations and their tool diameter, not the PCB name.
    return hashlib.sha256(repr(sorted((f.digest,f.mode,f.diameter) for f in p.finishes)).encode()).hexdigest()

def validate_member(p,f):
    need(f is None or any(f==item for item in p.finishes),'Opération absente du projet NC chargé.')

def finish_by_digest(p,digest):
    return next((f for f in p.finishes if f.digest==digest),None)

def board_bounds(p):
    bounds=[p.bounds]+[f.bounds for f in p.finishes]
    return (min(b[0] for b in bounds),max(b[1] for b in bounds),min(b[2] for b in bounds),max(b[3] for b in bounds))

def recovery_outline(p,digest):
    old=finish_by_digest(p,digest)
    need(old and old.mode=='outline' and old.skin,'Reprise réservée au détourage avec peau.')
    # Same exact segments, diameter and final depth; never restart an unrelated route.
    candidates=[f for f in p.finishes if f.skin and f.gentle and f.diameter==old.diameter and f.max_depth==old.max_depth and f.segments==old.segments and f.segment_depths==old.segment_depths]
    need(candidates,'Aucun contour doux compatible dans le projet.')
    return min(candidates,key=lambda f:f.max_step)

def covers(m,b):
    return m['x'][0]<=b[0]+EPS and m['x'][-1]>=b[1]-EPS and m['y'][0]<=b[2]+EPS and m['y'][-1]>=b[3]-EPS

def edge_nodes(bounds):
    # Rectangle only. Every side is sampled at intervals <= 13.6 mm.
    x0,x1,y0,y1=bounds;n=max(1,int(math.ceil((x1-x0)/13.6)));k=max(1,int(math.ceil((y1-y0)/13.6)))
    return [(x0+(x1-x0)*i/n,y0) for i in range(n)]+[(x1,y0+(y1-y0)*i/k) for i in range(k)]+[(x1-(x1-x0)*i/n,y1) for i in range(n)]+[(x0,y1-(y1-y0)*i/k) for i in range(k)]

def edge_values(m,bounds):
    pts=m.get('edge_map',[]);nodes=edge_nodes(bounds)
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
    need(f.mode=='outline' and f.rectangular,'Trajet hors carte : maillage complet requis, aucune extrapolation.')
    vals=edge_values(m,f.bounds);nodes=list(vals)
    def get(x,y):
        for a,b in zip(nodes,nodes[1:]+nodes[:1]):
            if abs(a[0]-b[0])<EPS and abs(x-a[0])<EPS and min(a[1],b[1])-EPS<=y<=max(a[1],b[1])+EPS:
                t=(y-a[1])/(b[1]-a[1]);return vals[a]+t*(vals[b]-vals[a])
            if abs(a[1]-b[1])<EPS and abs(y-a[1])<EPS and min(a[0],b[0])-EPS<=x<=max(a[0],b[0])+EPS:
                t=(x-a[0])/(b[0]-a[0]);return vals[a]+t*(vals[b]-vals[a])
        need(False,'Trajet hors contour mesuré.')
    return get

def compile_finish(f,m):
    from autolevel_core import require_scan_ready
    require_scan_ready(m)
    validate_grid(m);h=surface(f,m);full=covers(m,f.bounds)
    zs=[z for row in m['z'] for z in row]
    if f.mode=='outline' and not full:zs+=list(edge_values(m,f.bounds).values())
    safe=math.ceil(max(2,f.safe,max(zs)+2)*10000)/10000
    out=['G21 G90 G17 G94','G54'];pos=None;nominal=None
    def movez(z,x,y):check_machine(work_to_machine((x,y,z),m['offset']),m['travel'],'Finition')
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
            feed=min(float(l.split(' F')[-1]),25 if f.mode=='drill' else 10 if f.gentle else 15)
            out.append('G1 Z{} F{}'.format(fmt(z),fmt(feed)))
        elif l.startswith('G1 X'):
            need(f.mode=='outline' and nominal is not None,'Trajet inconnu.')
            end=tuple(map(float,re.findall(r'[XY](-?\d+(?:\.\d+)?)',l)))
            dx=end[0]-pos[0];dy=end[1]-pos[1];n=max(1,int(math.ceil(math.hypot(dx,dy)/.5)))
            need(n<=10000,'Segment excessif.')
            if full:coords=interpolate_segment(m,pos,end)
            else:
                ts={i/n for i in range(1,n+1)}
                nodes=edge_nodes(f.bounds)
                for coord,d,grid in ((pos[0],dx,[x for x,y in nodes]),(pos[1],dy,[y for x,y in nodes])):
                    if abs(d)>EPS:ts.update(t for t in ((v-coord)/d for v in grid) if EPS<t<1-EPS)
                coords=((pos[0]+dx*t,pos[1]+dy*t) for t in sorted(ts))
            feed=min(float(l.split(' F')[-1]),60 if f.gentle else 80)
            for x,y in coords:
                z=h(x,y)+nominal;movez(z,x,y)
                out.append('G1 X{} Y{} Z{} F{}'.format(fmt(x),fmt(y),fmt(z),fmt(feed)))
                need(len(out)<=300000,'Finition compensée trop volumineuse.')
            pos=end
        else:
            need(l in ('M5','M3 S1000') or l.startswith('G4 P'),'Commande de finition inconnue.')
            out.append(l)
    return '\n'.join(out)+'\n',{'safe':safe,'max_depth':f.max_depth}
