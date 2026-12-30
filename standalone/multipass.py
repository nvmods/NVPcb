"""Depth planning and persistent-map validation; no serial side effects."""
import math
from dataclasses import replace
from autolevel_core import need, finite, validate_grid, MAX_DEPTH, MIN_CUT, EPS, scan_check, scan_tolerance, require_scan_ready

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


def validate_reuse(p,m,allow_pending=False):
    validate_grid(m)
    if not allow_pending:require_scan_ready(m)
    expected=(m['x'][0],m['x'][-1],m['y'][0],m['y'][-1])
    from finishing import covers, project_key, finish_by_digest, edge_values
    if 'project_digest' in m:
        need(m['project_digest']==project_key(p),'Les opérations NC ne correspondent pas au projet de la carte.')
    # Legacy maps remain usable after the same project files are loaded.
    for digest in m.get('done_finish',[]):
        need(finish_by_digest(p,digest) is not None,'Opération historique absente du projet.')
    if m.get('recovery_drill'):
        f=finish_by_digest(p,m['recovery_drill'])
        need(f is not None and f.mode=='drill','Identité de reprise invalide.')
    if m.get('recovery_outline'):
        f=finish_by_digest(p,m['recovery_outline'])
        need(f is not None and f.gentle and f.skin and not m.get('recovery_drill'),
             'Identité de reprise contour invalide.')
        if not covers(m,f.bounds):edge_values(m,f.bounds)
    need(not m.get('outline_done') and not m.get('interrupted'), 'Carte terminée ou usinage interrompu : ne pas réutiliser.')
    need(covers(m,p.bounds) if 'program_digest' in m else all(abs(a-b)<=1e-6 for a,b in zip(expected,p.bounds)), 'La carte ne correspond pas à la zone du NC original.')
    if 'program_digest' in m:
        need(m['program_digest']==p.digest,'Le NC original est différent de celui de la carte.')
    v=m.get('reference_samples'); end=m.get('reference_final'); z=m['z'][0][0]
    need(isinstance(v,list) and len(v)==3 and all(finite(a) for a in v) and finite(end),'Carte sans contrôle de référence enregistré.')
    need(max(v)-min(v)<=TOL+EPS and abs(sorted(v)[1]-z)<=.001,
         'Référence initiale de carte non validée.')
    if 'reference_final_samples' in m:
        tolerance=scan_tolerance(m.get('scan_tolerance'))
        need(isinstance(m.get('scan_pending'),bool),'État de validation carte absent.')
        samples=m['reference_final_samples']
        drift,repeat,accepted=scan_check(samples,z,tolerance)
        need(abs(sorted(samples)[1]-end)<=EPS,'Référence finale incohérente.')
        if m['scan_pending']:
            need(allow_pending and last_depth(m)==0 and not m.get('done_finish'),
                 'Carte non validée : contrôle de cartographie requis.')
        else:
            need(accepted,'Carte issue d’un palpage non validé.')
    else:
        need(not m.get('scan_pending') and abs(end-z)<=TOL+EPS,'Carte issue d’un palpage non validé.')
    need(all(b-a<=15+EPS for ar in (m['x'],m['y']) for a,b in zip(ar,ar[1:])), 'Maillage trop lâche.')
    last_depth(m)
    return m


def rebind_project(old,new,m):
    """Reuse an existing measured surface when the user explicitly changes NC operations.
    No motion, no geometry change, no extrapolation, no loss of recorded work.
    Caller must invalidate the live reference and recheck before further machining.
    """
    import copy
    from finishing import covers,board_bounds,project_key
    validate_reuse(old,m)
    need(old.digest==new.digest and covers(m,board_bounds(new)),
         'Les nouvelles opérations dépassent le maillage existant.')
    need(not m.get('recovery_drill') and not m.get('recovery_outline'),
         'Finir la reprise avant de modifier le projet.')
    need(all(f in new.finishes for f in old.finishes if f.digest in m.get("done_finish",[])),
         "Une opération déjà usinée a été modifiée.")
    candidate=copy.deepcopy(m);candidate['project_digest']=project_key(new)
    # Any old supplementary edge map is revalidated against the actual outline
    # or discarded when the full rectangular surface already covers all jobs.
    candidate.pop('edge_map',None)
    validate_reuse(new,candidate)
    reference_points(new,candidate)
    return candidate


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
    from finishing import finish_by_digest
    holes=[(a,b,1.5) for a,b in m.get('drilled_points',[])]
    for f in p.finishes:
        if f.mode=='drill':holes.extend((a,b,max(1.5,f.diameter/2+.5)) for a,b in set(f.points))
    outline=finish_by_digest(p,m.get('recovery_outline'))
    candidates=[]
    for j,y in enumerate(m['y']):
        for i,x in enumerate(m['x']):
            if outline and not (outline.bounds[0]+2<=x<=outline.bounds[1]-2 and outline.bounds[2]+2<=y<=outline.bounds[3]-2):
                continue
            near=min(_segment_distance2(x,y,a,b) for a,b in segments)
            if outline and any(_segment_distance2(x,y,a,b)<(outline.diameter/2+1)**2 for a,b in outline.segments):continue
            if near>=CLEARANCE**2-EPS and all((x-a)**2+(y-b)**2>=r**2 for a,b,r in holes):candidates.append((x,y,m['z'][j][i],near))
    need(candidates,'Aucun point mesuré à 1 mm des sillons : conserver du cuivre libre et refaire une carte sur une plaque neuve.')
    # Farthest from cuts first, then spread over the field.
    chosen=[max(candidates,key=lambda q:q[3])];candidates.remove(chosen[0])
    while candidates and len(chosen)<3:
        q=max(candidates,key=lambda q:min((q[0]-r[0])**2+(q[1]-r[1])**2 for r in chosen))
        chosen.append(q);candidates.remove(q)
    need(not m.get('recovery_outline') or len(chosen)==3,'Trois points de cuivre intérieur intacts requis pour la reprise.')
    return [q[:3] for q in chosen]

def scan_recheck_points(m):
    """Four spread nodes from a complete, unmachined grid. No interpolation."""
    validate_grid(m)
    nx=len(m['x']);ny=len(m['y'])
    indices=[(0,0),(nx-1,ny-1),(nx-1,0),(nx//2,ny//2)]
    # For 2x2 the centre duplicates the far corner; add the remaining corner.
    indices.append((0,ny-1))
    unique=list(dict.fromkeys(indices))[:4]
    return [(m['x'][i],m['y'][j],m['z'][j][i]) for i,j in unique]
