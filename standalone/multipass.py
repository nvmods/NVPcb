"""Depth planning and persistent-map validation; no serial side effects."""
import math
from dataclasses import replace
from autolevel_core import need, finite, validate_grid, MAX_DEPTH, MIN_CUT, EPS

TOL=.010
MAX_INCREMENT=.030
CLEARANCE=1.0


def depth_plan(previous, final, step):
    need(all(finite(v) for v in (previous,final,step)), 'Profondeurs invalides.')
    need(0<=previous<=MAX_DEPTH and MIN_CUT<=final<=MAX_DEPTH and MIN_CUT<=step<=MAX_INCREMENT,
         'Profondeur finale 0,005 à 0,100 mm ; pas 0,005 à 0,030 mm.')
    need(final>previous+EPS,'La profondeur finale doit dépasser la dernière passe.')
    out=[]
    while previous<final-EPS:
        previous=round(min(final,previous+step),4)
        out.append(previous)
        need(len(out)<=25,'Plan de passes hors limite.')
    return out


def at_depth(program, depth):
    """Change only nominal Z in plunge/cut lines, keeping the original digest."""
    need(finite(depth) and MIN_CUT<=depth<=MAX_DEPTH,'Profondeur totale hors limite.')
    return replace(program,depth=-depth,lines=[replace(l,z=-depth) if l.kind in ('cut','plunge') else l for l in program.lines])


def last_depth(m):
    v=m.get('last_depth',0.)
    need(finite(v) and 0<=v<=MAX_DEPTH,'Historique de passes invalide.')
    return float(v)


def validate_reuse(p,m):
    validate_grid(m)
    expected=(m['x'][0],m['x'][-1],m['y'][0],m['y'][-1])
    from finishing import covers, KNOWN, is_carrefour, GENTLE_SKIN_NAME, OUTLINE, edge_values
    if m.get('recovery_drill'):
        need(is_carrefour(p) and m['recovery_drill'] in {v[0] for v in KNOWN.values() if v[2]>0}, 'Identité de reprise invalide.')
    if m.get('recovery_outline'):
        need(is_carrefour(p) and m['recovery_outline']==KNOWN[GENTLE_SKIN_NAME][0] and not m.get('recovery_drill'),
             'Identité de reprise contour invalide.')
        if not covers(m,OUTLINE):edge_values(m)
    need(not m.get('outline_done') and not m.get('interrupted'), 'Carte terminée ou usinage interrompu : ne pas réutiliser.')
    need(covers(m,p.bounds) if 'program_digest' in m else all(abs(a-b)<=1e-6 for a,b in zip(expected,p.bounds)), 'La carte ne correspond pas à la zone du NC original.')
    if 'program_digest' in m:
        need(m['program_digest']==p.digest,'Le NC original est différent de celui de la carte.')
    v=m.get('reference_samples'); end=m.get('reference_final'); z=m['z'][0][0]
    need(isinstance(v,list) and len(v)==3 and all(finite(a) for a in v) and finite(end),'Carte sans contrôle de référence enregistré.')
    need(max(v)-min(v)<=TOL+EPS and abs(sorted(v)[1]-z)<=.001 and abs(end-z)<=TOL+EPS,
         'Carte issue d’un palpage non validé.')
    need(all(b-a<=15+EPS for ar in (m['x'],m['y']) for a,b in zip(ar,ar[1:])), 'Maillage trop lâche.')
    last_depth(m)
    return m


def _segment_distance2(x,y,a,b):
    dx=b[0]-a[0];dy=b[1]-a[1]; norm=dx*dx+dy*dy
    t=max(0.,min(1.,((x-a[0])*dx+(y-a[1])*dy)/norm)) if norm>EPS else 0.
    return (x-a[0]-dx*t)**2+(y-a[1]-dy*t)**2


def reference_points(p,m):
    """Select up to three measured nodes away from EVERY cutting segment.
    Electrical connection and actual tool width still require operator inspection.
    """
    validate_reuse(p,m)
    segments=[];prev=None
    for l in p.lines:
        if l.kind=='plunge':prev=(l.x,l.y);segments.append((prev,prev))
        elif l.kind=='cut':
            end=(l.x,l.y);segments.append((prev,end));prev=end
        elif l.kind=='retract':prev=None
    need(segments,'Pas de trajectoire de gravure.')
    # Protect every planned drill site even if it was drilled outside NicoPCB.
    from finishing import is_carrefour, KNOWN, load_finish, OUTLINE
    holes=list(m.get('drilled_points',[]))
    if is_carrefour(p):
        for name in KNOWN:
            f=load_finish(name)
            if f.mode=='drill':holes.extend(f.points)
    candidates=[]
    for j,y in enumerate(m['y']):
        for i,x in enumerate(m['x']):
            if m.get('recovery_outline') and not (OUTLINE[0]+2<=x<=OUTLINE[1]-2 and OUTLINE[2]+2<=y<=OUTLINE[3]-2):
                continue
            near=min(_segment_distance2(x,y,a,b) for a,b in segments)
            if near>=CLEARANCE**2-EPS and all((x-a)**2+(y-b)**2>=1.5**2 for a,b in holes):candidates.append((x,y,m['z'][j][i],near))
    need(candidates,'Aucun point mesuré à 1 mm des sillons : conserver du cuivre libre et refaire une carte sur une plaque neuve.')
    # Farthest from cuts first, then spread over the field.
    chosen=[max(candidates,key=lambda q:q[3])];candidates.remove(chosen[0])
    while candidates and len(chosen)<3:
        q=max(candidates,key=lambda q:min((q[0]-r[0])**2+(q[1]-r[1])**2 for r in chosen))
        chosen.append(q);candidates.remove(q)
    need(not m.get('recovery_outline') or len(chosen)==3,'Trois points de cuivre intérieur intacts requis pour la reprise.')
    return [q[:3] for q in chosen]
