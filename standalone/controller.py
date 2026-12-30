"""Integrated setup, probing and supervised engraving for the known GRBL 3018.
No free-form G-code, no firmware settings writes, no automatic resume.
Python 3.7+. The serial backend is inherited from R01.
"""
import math
import copy
import re
import time
from multipass import (TOL, MAX_INCREMENT, at_depth, last_depth, validate_reuse, reference_points, scan_recheck_points)
from finishing import (covers, edge_nodes, edge_values, compile_finish, validate_member,
                       project_key, finish_by_digest, recovery_outline)
from grbl import GRBL, FakeTransport, triplet
from autolevel_core import (SafetyError, need, fmt, check_machine,
                            work_to_machine, compile_program, validate_grid, MARGIN,
                            SCAN_TOL_DEFAULT, scan_tolerance, scan_check)


# Z drift allowed relative to the old map; repeatability stays strict.
# Finishing is through 1.6 mm stock with programmed 0.20 mm over-travel.
FINISH_TOL=.050
# Perimeter closure checks a finishing-only geographic scan, not fine engraving.
EDGE_DRIFT_TOL=FINISH_TOL
CHECK_FLOOR=.080
TOOL_MARGIN_DEFAULT=10.0
TOOL_SEARCH_FEED=70.0
TOOL_SEARCH_MAX=100.0
TOOL_SEARCH_MIN=20.0
# Trigger coordinates and stopped coordinates are two different readings.
# Coarse detection never contributes to the precision reference.
TOOL_COARSE_STOP_MAX=.25
TOOL_COARSE_WINDOW=.25


class MapCheckError(SafetyError):
    """Completed, safely retracted measurement rejected on accuracy alone."""

def tool_search_window(old_contact, requested_margin, travel_z):
    """Clamp only the requested search window, never extend the axis travel."""
    need(all(math.isfinite(v) for v in (old_contact,requested_margin,travel_z))
         and requested_margin>=.5 and travel_z>0,'Marge outil minimum 0,5 mm.')
    lowest=-travel_z+MARGIN+.05
    available=old_contact-lowest
    need(available>=.5-1e-8,
         'Course Z restante {:.2f} mm, moins de 0,5 mm. Vérifier la sortie de l’outil ; ne pas forcer.'.format(max(0,available)))
    bottom=max(lowest,old_contact-requested_margin)
    return bottom,old_contact-bottom


def same(a,b,tol=.001):
    return len(a)==len(b) and all(abs(x-y)<=tol for x,y in zip(a,b))


class Controller(GRBL):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.xy_ready=False; self.z_ready=False;self.tool_pending=None;self.tool_digest=None
        self.live_map=None; self.map_digest=None; self.map_settings=None; self.reference_ok=False;self.reference_profile=None

    def invalidate_map(self):
        self.live_map=None; self.map_digest=None; self.map_settings=None; self.reference_ok=False;self.reference_profile=None

    def emergency(self):
        self.xy_ready=False; self.z_ready=False; self.tool_pending=None;self.tool_digest=None; self.invalidate_map()
        super().emergency()

    def home(self):
        self.xy_ready=False; self.z_ready=False; self.tool_pending=None;self.tool_digest=None; self.invalidate_map()
        verified=self.probe_verified and self.homed
        result=super().home()
        if verified:self.probe_verified=True
        return result

    def snapshot(self):
        s=self.status()
        need('MPos' in s,'Position machine absente.')
        s['work']=tuple(x-o for x,o in zip(s['MPos'],self.offset))
        s['offset']=self.offset
        return s

    def _active_inputs(self,s,context):
        pins=s.get('pins','')
        active=[(k,label) for k,label in [('X','fin de course X'),('Y','fin de course Y'),('Z','fin de course Z'),('P','palpeur Z')] if k in pins]
        if active:
            if 'P' in pins:self.probe_verified=False
            msg="Entrée(s) active(s) Pn:{} : {} ({})".format(pins,', '.join(label for k,label in active),context)
            self.log("DIAG "+msg)
            self.log("DIAG dernier rapport GRBL : "+str(self._last_status))
            self.log("DIAG dernier OK : "+str(self._last_ack))
            raise SafetyError(msg)

    def test_inputs(self,spin=False,duration=5.0):
        """Stationary, supervised diagnostic. Never issues an axis motion."""
        need(isinstance(spin,bool) and 0<duration<=10,'Durée diagnostic invalide.')
        p=self.ready_position()
        need(not self.tool_pending,'Annuler la référence outil avant le diagnostic.')
        if spin:
            need(p[2]>=-self.settings[27]-.251,'Remonter Z haut avant le diagnostic de broche.')
        self.moving=True
        count=0
        def observe(seconds,speed):
            nonlocal count
            deadline=time.monotonic()+seconds
            while time.monotonic()<deadline:
                st=self.status()
                self._active_inputs(st,'diagnostic broche '+('EN ROTATION' if speed else 'ARRÊTÉE'))
                need(st['state']=='Idle' and 'MPos' in st and same(st['MPos'],p,.025),
                     'Mouvement ou position inattendus lors du diagnostic immobile.')
                need('fs' in st and len(st['fs'])==2 and abs(st['fs'][1]-speed)<=1,
                     'Consigne broche inattendue lors du diagnostic.')
                count+=1
                time.sleep(.05)
        try:
            self.log('DIAG entrées : axes IMMOBILES, vérification broche arrêtée.')
            observe(duration,0)
            if spin:
                self.log('DIAG entrées : rotation S1000 sans usinage.')
                self.cmd('M3 S1000')
                self._job_idle(1000)
                observe(duration,1000)
                self.cmd('M5')
                self._job_idle(0)
            self.log('DIAG terminé : {} rapports, aucune entrée XYZP active observée. Ne garantit pas l’absence de parasites sous charge.'.format(count))
            return self.snapshot()
        except Exception:
            self.emergency();raise
        finally:self.moving=False

    def ready_position(self):
        need(self.homed,'Faire le homing avant de bouger.')
        s=self.idle(5)
        self._active_inputs(s,'machine immobile avant mouvement')
        check_machine(s['MPos'],self.travel,'Position actuelle')
        try:
            need(same(self.read_offsets(),self.offset),'G54 a changé hors de NicoPCB : refaire le homing.')
        except Exception:
            self.emergency(); raise
        return s['MPos']

    def _jog(self,axis,delta,start,feed):
        dest=list(start); dest['XYZ'.index(axis)]+=delta
        check_machine(dest,self.travel,'Déplacement manuel')
        self.moving=True
        try:
            self.cmd('$J=G91 G21 {}{} F{}'.format(axis,fmt(delta),fmt(feed)))
            s=self.idle(max(10,abs(delta)/feed*60+10))
            need(same(s['MPos'],dest,.025),'Position de jog inattendue.')
            need(not any(p in s['pins'] for p in 'XYZP'),'Contact pendant le jog.')
            return self.snapshot()
        except Exception:
            self.emergency(); raise
        finally:self.moving=False

    def jog(self,axis,delta):
        need(axis in ('X','Y','Z') and math.isfinite(delta) and .001<=abs(delta)<= (5 if axis=='Z' else 50),
             'Pas hors limite : minimum 0,001 mm, XY max 50 mm, Z max 5 mm.')
        p=self.ready_position()
        need(not self.tool_pending or axis=='Z','Changement outil : garder le point XY de référence.')
        if axis=='Z' and delta<0 and self.z_ready:
            peak=max(max(row) for row in self.live_map['z']) if self.live_map else 0
            need(p[2]+delta >= self.offset[2]+max(0,peak)+.1,'Descente manuelle trop près du cuivre : refaire la référence si l’outil a changé.')
        if axis in 'XY':
            # No low XY jog over an unverified surface or clamps.
            required=-self.settings[27]-.25
            need(p[2]>=required-.001,'Remonter avec Z haut avant un déplacement XY.')
        self.invalidate_map()
        return self._jog(axis,delta,p,60 if axis=='Z' else 300)

    def hold_jog(self,axis,sign,active,on_position=lambda s:None):
        """Dead-man jog with one bounded increment in flight.
        No streaming/queued jogs. Release or UI-watchdog timeout stops before
        any additional increment. A final increment can finish after release.
        """
        need(axis in 'XYZ' and len(axis)==1 and sign in (-1,1),'Jog continu invalide.')
        p=self.ready_position()
        need(not self.tool_pending or axis=='Z','Changement outil : garder XY sur le point mesuré.')
        if axis in 'XY':
            need(p[2]>=-self.settings[27]-.251,'Remonter avec Z haut avant un déplacement XY.')
        peak=max((max(row) for row in self.live_map['z']),default=0.) if self.live_map else 0.
        floor=self.offset[2]+max(0.,peak)+.1 if self.z_ready else -self.travel[2]+MARGIN
        self.invalidate_map()
        i='XYZ'.index(axis)
        distance=.10 if axis=='Z' else .50
        feed=60 if axis=='Z' else 300
        # The loop keeps at most one segment in flight, with machine limit
        # checked before each segment; don't turn a normal limit into a reset.
        while active():
            self._check()
            if axis=='Z' and sign<0 and p[2]-distance<floor-1e-8:
                self.log('Jog arrêté : limite Z prudente.');break
            dest=list(p);dest[i]+=sign*distance
            if not all(-t+MARGIN<=a<=-MARGIN for a,t in zip(dest,self.travel)):
                self.log('Jog arrêté : limite de course.');break
            s=self._jog(axis,sign*distance,p,feed)
            on_position(s);p=s['MPos']
            # Serial latency normally supplies a delay; keep simulator and
            # any unusually fast transport from spinning or flooding Tk.
            time.sleep(.025)
        return self.snapshot()

    def raise_z(self):
        p=self.ready_position(); target=-self.settings[27]
        if p[2]>=target-.01:return self.snapshot()
        self.invalidate_map()
        return self._jog('Z',target-p[2],p,120)

    def use_saved_xy(self):
        """Explicit operator confirmation of the persistent G54 XY; no writes."""
        need(not self.tool_pending,"Changement outil en attente.")
        self.ready_position(); self.invalidate_map(); self.xy_ready=True
        self.log("G54 XY mémorisé confirmé : {}".format(self.offset[:2]))
        return self.snapshot()

    def zero_xy(self,preserve_z=False):
        need(not self.tool_pending,'Changement outil : ne pas modifier XY.')
        p=self.ready_position(); keep_z=bool(preserve_z and self.z_ready and self.tool_digest in (None,'isolation'))
        self.invalidate_map(); self.xy_ready=False
        if not keep_z:self.tool_digest=None
        try:
            self.cmd('G21 G90 G17 G94 G54')
            self.cmd('G10 L20 P1 X0 Y0')
            off=self.read_offsets()
            need(same(off,(p[0],p[1],self.offset[2]),.003),'Le zéro XY n’a pas été confirmé.')
            self.offset=off; self.xy_ready=True
            # Explicit confirmation: same PCB + tool, machine-frame Z unchanged.
            self.z_ready=keep_z
            self.log('Origine XY enregistrée dans G54 : {}'.format(off))
            return self.snapshot()
        except Exception:
            self.emergency(); raise

    def _probe_at(self, start, distance, feed, retract=None, coarse=False):
        """Downward contact, then lift to start or a bounded clearance above hit."""
        dest=(start[0],start[1],start[2]-distance)
        check_machine(dest,self.travel,'Fin de recherche Z')
        work_z=dest[2]-self.offset[2]
        r=self.cmd('G38.2 Z{} F{}'.format(fmt(work_z),fmt(feed)),timeout=max(10,distance/feed*60+10))
        found=[re.fullmatch(r'\[PRB:([^:]+):([01])\]',v) for v in r]
        found=[x for x in found if x]
        need(len(found)==1 and found[0].group(2)=='1','Aucun contact Z confirmé par PRB.')
        hit=triplet(found[0].group(1));check_machine(hit,self.travel,'Contact Z')
        need(same(hit[:2],start[:2],.02) and dest[2]+.02<hit[2]<start[2]-.02,'Contact hors fenêtre de recherche.')
        s=self.idle(5)
        stopped=s['MPos']
        dz=stopped[2]-hit[2]
        self.log('Contact {} : PRB Z{:.4f}, MPos arrêt X{:.4f} Y{:.4f} Z{:.4f}, delta Z{:+.4f}, Pn:{}'.format(
            'recherche' if coarse else 'précis',hit[2],*stopped,dz,s.get('pins','') or '-'))
        check_machine(stopped,self.travel,'Arrêt après contact')
        # An asserted real limit must remain fatal for both modes.
        self._active_inputs(dict(s,pins=''.join(k for k in s.get('pins','') if k in 'XYZ')),'arrêt après contact')
        if coarse:
            # PRB is the trigger location, MPos is where GRBL came to rest.
            # Coarse Z is not a precision measurement; tolerate a bounded
            # downward stop distance only, with unchanged XY and valid travel.
            need(same(stopped[:2],hit[:2],.05),'XY incohérent après contact de recherche.')
            need(dest[2]-.025<=stopped[2]<=start[2]+.025,
                 'Arrêt de recherche hors trajectoire verticale.')
            need(-TOOL_COARSE_STOP_MAX-1e-8<=dz<=.05+1e-8,
                 'Écart Z après recherche {:+.4f} mm (PRB {:.4f}, arrêt {:.4f}). Vérifier outil/GRBL.'.format(dz,hit[2],stopped[2]))
        else:
            need(same(stopped,hit,.05),'Position incohérente après contact précis (delta Z {:+.4f} mm).'.format(dz))
        lift=start if retract is None else (start[0],start[1],min(start[2],hit[2]+retract))
        need(lift[2]>max(hit[2],stopped[2])+.02,'Dégagement du contact insuffisant.')
        s=self.move('G0 Z'+fmt(lift[2]-self.offset[2]),lift)
        need('P' not in s['pins'],'Le palpeur reste actif après dégagement.')
        return hit[2]

    def _top_contacts(self,top,bottom,search_feed,feed):
        """One coarse G38.2 from homing height, then three fine contacts."""
        need(math.isfinite(search_feed) and TOOL_SEARCH_MIN<=search_feed<=TOOL_SEARCH_MAX
             and search_feed<=self.settings[112], 'Avance de recherche hors profil Z.')
        need(math.isfinite(feed) and 5<=feed<=15,'Avance précise 5 à 15 mm/min.')
        check_machine(top,self.travel,'Z haut outil')
        check_machine((top[0],top[1],bottom),self.travel,'Fin recherche outil')
        need(top[2]-bottom>=.10,'Fenêtre de recherche Z insuffisante.')
        r=self.move('G0 Z'+fmt(top[2]-self.offset[2]),top)
        need('P' not in r['pins'],'Palpeur actif à Z haut.')
        try:
            first=self._probe_at(top,top[2]-bottom,search_feed,retract=1.,coarse=True)
        except SafetyError as e:
            if 'ALARM:5' in str(e):
                self.log('Recherche sans contact dans la fenêtre ; aucun nouveau mouvement automatique.')
            raise
        near=(top[0],top[1],min(top[2],first+1.))
        short_floor=max(bottom,first-TOOL_COARSE_WINDOW)
        self.log('Contact initial Z machine {:.4f} ; trois contacts précis à F{:.1f}.'.format(first,feed))
        samples=[self._probe_at(near,near[2]-short_floor,feed) for _ in range(3)]
        need(all(abs(v-first)<=TOOL_COARSE_WINDOW+1e-8 for v in samples),
             'Contact de recherche non confirmé dans la fenêtre locale.')
        self.log('Mesures précises : '+', '.join(fmt(v) for v in samples))
        need(max(samples)-min(samples)<=TOL+1e-8,'Outil : contact non répétable.')
        return samples

    def zero_z_from_top(self,distance=30.,feed=10.,search_feed=TOOL_SEARCH_FEED):
        """Initial direct copper zero, at current XY, no saved map or previous Z needed."""
        need(not self.tool_pending,'Annuler la référence outil en attente avant un nouveau zéro.')
        need(self.probe_verified,'Tester la continuité d’abord.')
        need(math.isfinite(distance) and distance>=.5,'Course de recherche minimum 0,5 mm.')
        need(math.isfinite(search_feed) and TOOL_SEARCH_MIN<=search_feed<=TOOL_SEARCH_MAX
             and search_feed<=self.settings[112] and math.isfinite(feed) and 5<=feed<=15,
             'Avances de recherche ou précision invalides.')
        start=self.ready_position();high=-self.settings[27]
        bottom=max(-self.travel[2]+MARGIN+.05,high-distance)
        top=(start[0],start[1],high)
        check_machine(top,self.travel,'Z haut initial')
        check_machine((top[0],top[1],bottom),self.travel,'Fin recherche Z initiale')
        need(high-bottom>=.5,'Course Z insuffisante.')
        self.invalidate_map();self.z_ready=False;self.tool_digest=None;self.moving=True
        try:
            self.cmd('G21 G90 G17 G94 G54');self.cmd('M5')
            self.log('Z cuivre depuis Z haut machine {:.3f}, limite {:.3f}, F{:.1f}, course {:.3f} mm.'.format(high,bottom,search_feed,high-bottom))
            samples=self._top_contacts(top,bottom,search_feed,feed)
            ref=sorted(samples)[1]
            target=max(ref+2,min(high,samples[0]+1))
            need(target<=high+1e-7,'Dégagement 2 mm indisponible après contact.')
            check_machine((top[0],top[1],target),self.travel,'Dégagement après zéro Z')
            self.cmd('G10 L2 P1 Z'+fmt(ref))
            off=self.read_offsets()
            need(same(off,(self.offset[0],self.offset[1],ref),.001),'Zéro Z non confirmé.')
            self.offset=off
            self.move('G0 Z'+fmt(target-off[2]),(top[0],top[1],target))
            self.z_ready=True;self.tool_digest='isolation'
            self.log('Z cuivre = 0 (contact direct) depuis Z haut ; G54 XY conservé.')
            return self.snapshot()
        except Exception:
            self.emergency();raise
        finally:self.moving=False

    def zero_z(self,distance=2,feed=10):
        need(not self.tool_pending,'Utiliser Palper nouvel outil, pas le zéro Z classique.')
        need(self.xy_ready and self.probe_verified,'Définir XY et tester la continuité d’abord.')
        need(math.isfinite(distance) and .1<=distance<=3 and math.isfinite(feed) and 5<=feed<=15,'Recherche Z : 0,1 à 3 mm, avance 5 à 15 mm/min.')
        start=self.ready_position()
        check_machine((start[0],start[1],start[2]-distance),self.travel,'Recherche Z')
        self.invalidate_map(); self.z_ready=False; self.moving=True;self.tool_digest=None
        try:
            self.cmd('G21 G90 G17 G94 G54'); self.cmd('M5')
            samples=[self._probe_at(start,distance,feed) for _ in range(3)]
            need(max(samples)-min(samples)<=.010+1e-8,'Z non répétable : écart > 0,010 mm.')
            # G10 L2 sets the measured machine-frame Z offset directly; XY untouched.
            ref=sorted(samples)[1]
            self.cmd('G10 L2 P1 Z'+fmt(ref))
            off=self.read_offsets()
            need(same(off,(self.offset[0],self.offset[1],ref),.003),'Zéro Z non confirmé.')
            self.offset=off; self.z_ready=True
            # Leave at least two mm over copper, if the machine can get there.
            target=max(start[2],off[2]+2)
            check_machine((start[0],start[1],target),self.travel,'Dégagement après zéro Z')
            if target>start[2]+.001:self.move('G0 Z'+fmt(target-off[2]),(start[0],start[1],target))
            self.log('Z cuivre = 0 (contact direct, sans épaisseur) ; écart {:.4f} mm.'.format(max(samples)-min(samples)))
            return self.snapshot()
        except Exception:
            self.emergency(); raise
        finally:self.moving=False

    def scan_program(self,program,cfg,on_point=lambda *a:None,tolerance=SCAN_TOL_DEFAULT):
        need(self.xy_ready and self.z_ready,'Définir XY et palper Z dans cette session.')
        b=cfg[0];p=program.bounds
        need(b[0]<=p[0] and b[1]>=p[1] and b[2]<=p[2] and b[3]>=p[3],'Zone de scan insuffisante.')
        self.invalidate_map();self.tool_digest=None
        m=super().scan(*cfg,on_point=on_point,tolerance=tolerance)
        m['program_digest']=program.digest; m['project_digest']=project_key(program); m['settings']={str(k):v for k,v in self.settings.items()};m['last_depth']=0.0
        if not m['scan_pending']:
            self.live_map=m; self.map_digest=program.digest; self.map_settings=dict(self.settings);self.reference_ok=True;self.reference_profile='isolation'
        else:self.log('Mesures complètes sauvegardables ; aucune référence usinage active.')
        return m

    def revalidate_scan(self,program,m,tolerance=SCAN_TOL_DEFAULT):
        """Four measured nodes, three contacts each, same original feed and G54.
        Never modify a grid or a zero; an inaccurate result leaves it pending.
        """
        tolerance=scan_tolerance(tolerance)
        need(m.get('scan_pending') is True,'Aucune carte en attente de validation.')
        validate_reuse(program,m,allow_pending=True)
        need(self.homed and self.probe_verified and not self.tool_pending,
             'Homing et test de continuité requis.')
        need(m['simulated']==self.t.simulated and m.get('version')==self.version,'Carte / machine incompatibles.')
        p=self.ready_position();settings=self.read_settings();off=self.offset
        need(same(m['travel'],self.travel) and same(m['offset'],off,.0001),'Courses ou G54 différents : ne pas réutiliser cette carte.')
        need(m.get('settings')=={str(k):v for k,v in settings.items()},'Réglages GRBL différents.')
        feed=m['feed'];safe=m['top'];bottom=m['bottom']
        need(5<=feed<=20 and 1<=safe<=5 and -2<=bottom<=-.1,'Paramètres historiques de palpage invalides.')
        points=scan_recheck_points(m)
        current=tuple(a-b for a,b in zip(p,off));transit=max(current[2],safe)
        check_machine(work_to_machine((current[0],current[1],transit),off),self.travel,'Transit contrôle carte')
        for x,y,z in points:
            for level in (transit,safe,z+.5,max(bottom,z-.15)):
                check_machine(work_to_machine((x,y,level),off),self.travel,'Contrôle carte')
        self.invalidate_map();self.moving=True
        try:
            self.cmd('G21 G90 G17 G94 G54');self.cmd('M5')
            self.move('G0 Z'+fmt(transit),work_to_machine((current[0],current[1],transit),off))
            results=[];plane=transit;accepted=True
            for x,y,z in points:
                r=self.move('G0 X{} Y{}'.format(fmt(x),fmt(y)),work_to_machine((x,y,plane),off))
                need('P' not in r['pins'],'Palpeur actif pendant transit.')
                start=work_to_machine((x,y,z+.5),off)
                r=self.move('G0 Z'+fmt(z+.5),start);need('P' not in r['pins'],'Contact avant palpage court.')
                samples=[self._probe_at(start,z+.5-max(bottom,z-.15),feed)-off[2] for _ in range(3)]
                drift,repeat,ok=scan_check(samples,z,tolerance)
                results.append(dict(x=x,y=y,expected=z,samples=samples,drift=drift,repeat=repeat))
                self.log('Recontrôle X{:.3f} Y{:.3f} : dérive {:+.4f}, répétabilité {:.4f} mm (limite {:.3f})'.format(x,y,drift,repeat,tolerance))
                r=self.move('G0 Z'+fmt(safe),work_to_machine((x,y,safe),off));plane=safe
                need('P' not in r['pins'],'Palpeur encore actif après dégagement.')
                accepted=accepted and ok
            need(same(self.read_offsets(),off,.0001),'G54 modifié pendant le contrôle.')
            spread=max(v['drift'] for v in results)-min(v['drift'] for v in results)
            accepted=accepted and spread<=tolerance+1e-8
            m['scan_last_recheck']={'points':results,'spread':spread,'tolerance':tolerance,'accepted':accepted}
            if not accepted:
                self.log('Carte conservée en attente : aucune modification des mesures, aucun reset.')
                raise MapCheckError('Recontrôle refusé : écart maximal {:.3f} mm, dispersion {:.3f}, répétabilité maximale {:.3f}. Carte conservée ; vérifier fixation et mécanique.'.format(max(abs(v['drift']) for v in results),spread,max(v['repeat'] for v in results)))
            first=results[0]['samples']
            candidate=dict(m,scan_pending=False,scan_tolerance=tolerance,reference_final_samples=first,reference_final=sorted(first)[1])
            validate_reuse(program,candidate)
            compile_program(at_depth(program,abs(program.depth)),candidate)
            m.update(candidate)
            self.xy_ready=True;self.z_ready=True;self.tool_digest='isolation'
            self.live_map=m;self.map_digest=program.digest;self.map_settings=dict(settings);self.reference_ok=True;self.reference_profile='isolation'
            self.log('Carte revalidée : {} points / {} contacts ; aucun zéro modifié et toutes les mesures conservées.'.format(len(points),3*len(points)))
            return m
        except MapCheckError:
            self.invalidate_map();raise
        except Exception:
            self.emergency();raise
        finally:self.moving=False

    def recheck_map(self,program,m,profile=None):
        """Check saved geometry without changing offsets.
        Profile is bound to the selected, referenced tool; a finishing
        validation can never be used to authorize fine engraving.
        """
        profile=profile or ('finish' if finish_by_digest(program,self.tool_digest) is not None else 'isolation')
        need(profile in ('isolation','finish'),'Profil de contrôle inconnu.')
        need(not m.get('recovery_drill') or (profile=='finish' and self.tool_digest==m['recovery_drill']),'Reprise réservée au foret sélectionné.')
        need(not m.get('recovery_outline') or (profile=='finish' and self.tool_digest==m['recovery_outline']),'Reprise réservée au contour doux.')
        need(profile!='finish' or finish_by_digest(program,self.tool_digest) is not None,'Référencer un outil de finition avant le contrôle finition.')
        tolerance=FINISH_TOL if profile=='finish' else TOL
        need(self.homed and self.probe_verified and not self.tool_pending,'Homing, test de continuité et outil référencé requis.')
        validate_reuse(program,m)
        need(m['simulated']==self.t.simulated,'Mode réel/simulation incompatible.')
        need(m.get('version')==self.version,'Version GRBL différente de la carte.')
        p=self.ready_position(); settings=self.read_settings();off=self.offset
        need(same(m['travel'],self.travel) and same(m['offset'],off,.0001),'Courses ou G54 différents : ne pas réutiliser cette carte.')
        if 'settings' in m:
            need(m['settings']=={str(k):v for k,v in settings.items()},'Réglages GRBL différents de la carte.')
        else:self.log('Carte R02 : ancien format sans empreinte NC ni réglages. Confirmation opérateur requise.')
        points=reference_points(program,m)
        _,stats=compile_program(at_depth(program,max(.005,last_depth(m) or abs(program.depth))),m)
        safe=max(stats['safe'],m['top']); current=tuple(a-b for a,b in zip(p,off));transit=max(current[2],safe)
        check_machine(work_to_machine((current[0],current[1],transit),off),self.travel,'Transit contrôle')
        for x,y,z in points:
            for level in (transit,safe,z+.5,z-CHECK_FLOOR):
                check_machine(work_to_machine((x,y,level),off),self.travel,'Contrôle court')
        self.invalidate_map();self.moving=True
        try:
            self.log('Contrôle {} : tolérance géométrie {:.3f} mm, répétabilité {:.3f} mm.'.format('FINITIONS' if profile=='finish' else 'GRAVURE',tolerance,TOL))
            self.cmd('G21 G90 G17 G94 G54');self.cmd('M5')
            self.move('G0 Z'+fmt(transit),work_to_machine((current[0],current[1],transit),off))
            plane=transit;max_error=0.;worst_repeat=0.;deviations=[]
            for i,(x,y,z) in enumerate(points,1):
                r=self.move('G0 X{} Y{}'.format(fmt(x),fmt(y)),work_to_machine((x,y,plane),off))
                need('P' not in r['pins'],'Palpeur actif pendant transit.')
                start=work_to_machine((x,y,z+.5),off)
                r=self.move('G0 Z'+fmt(z+.5),start);need('P' not in r['pins'],'Contact avant palpage court.')
                samples=[self._probe_at(start,.5+CHECK_FLOOR,10)-off[2] for _ in range(2)]
                repeat=max(samples)-min(samples);worst_repeat=max(worst_repeat,repeat)
                deviations.extend(v-z for v in samples)
                err=max(abs(v-z) for v in samples);max_error=max(max_error,err)
                self.log('Contrôle {}/{} : X{:.3f} Y{:.3f} attendu {:+.4f}, mesures {:+.4f} / {:+.4f}, écart max {:.4f} mm'.format(i,len(points),x,y,z,*samples,err))
                r=self.move('G0 Z'+fmt(safe),work_to_machine((x,y,safe),off));plane=safe
                need('P' not in r['pins'],'Palpeur encore actif après dégagement.')
                # Unstable contacts are a reason to stop the measurement here,
                # not to continue sampling unrelated nodes.
                if repeat>TOL+1e-8:break
            need(same(self.read_offsets(),off,.0001),'G54 modifié pendant le contrôle.')
            spread=max(deviations)-min(deviations)
            if max_error>tolerance+1e-8 or worst_repeat>TOL+1e-8 or (profile=='finish' and spread>tolerance+1e-8):
                self.z_ready=False
                if worst_repeat>TOL+1e-8:self.probe_verified=False
                self.log('Carte non validée : Z dégagé, broche arrêtée, G54 contrôlé. Pas de reset.')
                raise MapCheckError('Carte refusée ({}): écart {:.3f} mm, dispersion {:.3f} mm, répétabilité {:.3f} mm. Limites {:.3f} / {:.3f} mm. Vérifier fixation, cuivre et mécanique.'.format(profile,max_error,spread,worst_repeat,tolerance,TOL))
            self.xy_ready=True; self.z_ready=True;self.live_map=m;self.map_digest=program.digest;self.map_settings=dict(settings);self.reference_ok=True;self.reference_profile=profile
            m['program_digest']=program.digest;m['project_digest']=project_key(program);m['settings']={str(k):v for k,v in settings.items()};m['last_depth']=last_depth(m)
            self.log('Carte revalidée {} : {} points / {} contacts, écart maximal {:.4f} mm (limite {:.3f}). Aucun zéro modifié.'.format(profile,len(points),2*len(points),max_error,tolerance))
            return m
        except MapCheckError:
            # Clean accuracy rejection only: positions were checked, Z lifted.
            self.invalidate_map();raise
        except Exception:
            self.emergency();raise
        finally:self.moving=False

    def _check_saved(self,program,m,allow_z=False):
        validate_reuse(program,m)
        need(self.homed and m['simulated']==self.t.simulated and m['version']==self.version,'Carte / machine incompatibles.')
        p=self.ready_position();settings=self.read_settings()
        need(same(m['travel'],self.travel) and same(m['offset'][:2],self.offset[:2],.0001),'G54 XY ou courses modifiés.')
        need(allow_z or same(m['offset'],self.offset,.0001),'G54 Z différent.')
        if 'settings' in m:need(m['settings']=={str(k):v for k,v in settings.items()},'Réglages GRBL différents.')
        return p

    def _recovery_tool(self,m,finish):
        need(not m.get('recovery_drill') or (finish is not None and finish.mode=='drill' and finish.digest==m['recovery_drill']),
             'Reprise de perçage en attente : terminer uniquement le diamètre sélectionné.')

        need(not m.get('recovery_outline') or (finish is not None and finish.gentle and finish.digest==m['recovery_outline']),
             'Reprise de contour en attente : utiliser uniquement le contour doux validé.')

    def recover_outline(self,program,m,confirmed=False,keep_tool=True):
        """Operator-confirmed first-pass recovery, retaining the measured surface.
        No motion, new Z zero or perimeter measurements are performed here.
        A short control at intact interior copper nodes is required before cutting.
        """
        need(confirmed and m.get('interrupted') is True
             and not m.get('outline_done') and not m.get('recovery_drill'),
             'Reprise contour : confirmer le premier passage interrompu et la fixation intacte.')
        need(m.get('program_digest')==program.digest and 'settings' in m,'Identité de la carte requise.')
        tag=m.get('interrupted_job')
        need(isinstance(tag,dict) and tag.get('mode')=='outline','Interruption contour non identifiée.')
        f=recovery_outline(program,tag.get('digest'))
        candidate=copy.deepcopy(m)
        candidate.pop('interrupted');candidate.pop('interrupted_job',None)
        candidate['recovery_outline']=f.digest
        self._check_saved(program,candidate,allow_z=not keep_tool)
        reference_points(program,candidate)
        compile_finish(f,candidate)
        self.invalidate_map();self.z_ready=False;self.tool_pending=None
        self.tool_digest=f.digest if keep_tool else None
        self.log('Reprise contour doux : carte et contour conservés. '+('Même outil et G54 confirmés ; contrôle court intérieur sans modifier Z.' if keep_tool else 'Référencer le nouvel outil sur cuivre intérieur.'))
        return candidate

    def recover_drill(self,program,m,finish,confirmed=False,legacy_first_hole=False):
        """Operator-approved recovery only; no movement or spindle command.
        Keep the source interrupted map intact; the returned copy is restricted
        to this drill until a new reference and a successful full operation.
        """
        need(confirmed and finish.mode=='drill',
             'Reprise : confirmation physique et perçage du projet requis.')
        validate_member(program,finish)
        need(m.get('interrupted') is True and not m.get('outline_done'),
             'Seule une carte interrompue avant détourage est récupérable.')
        need(m.get('program_digest')==program.digest and 'settings' in m,
             'Carte sans identité NC ou réglages : reprise refusée.')
        tag=m.get('interrupted_job')
        if tag is not None:
            need(tag=={'mode':'drill','digest':finish.digest},'L’interruption ne correspond pas à ce perçage.')
        else:
            need(legacy_first_hole and finish==next((f for f in program.finishes if f.mode=='drill'),None),
                 'Ancienne carte sans type d’interruption : seul le premier perçage du projet avec confirmation explicite est autorisé.')
        self._recovery_tool(m,finish)
        candidate=copy.deepcopy(m)
        candidate.pop('interrupted');candidate.pop('interrupted_job',None)
        candidate['recovery_drill']=finish.digest
        self._check_saved(program,candidate,allow_z=True)
        self.invalidate_map();self.z_ready=False;self.tool_pending=None;self.tool_digest=None
        self.log('Reprise contrôlée préparée. Re-référencer le foret et contrôler la carte avant de recommencer le perçage depuis le premier trou.')
        return candidate

    def prepare_tool(self,program,m,finish=None):
        self._recovery_tool(m,finish)
        validate_member(program,finish)
        p=self._check_saved(program,m,allow_z=True)
        x,y,z=reference_points(program,m)[0]
        off=self.offset;high=-self.settings[27]
        check_machine((x+off[0],y+off[1],high),self.travel,'Point changement outil')
        self.invalidate_map(); self.z_ready=False;self.tool_pending=None;self.tool_digest=None
        self.moving=True
        try:
            self.cmd('G21 G90 G17 G94 G54');self.cmd('M5')
            self.move('G0 Z'+fmt(high-off[2]),(p[0],p[1],high))
            self.move('G0 X{} Y{}'.format(fmt(x),fmt(y)),(x+off[0],y+off[1],high))
            self.tool_pending=(program.digest,m,(x,y,z),finish.digest if finish else 'isolation')
            self.log('Point outil : X{:.3f} Y{:.3f}, Z haut machine. Reconnecter les clips sur cuivre intact et outil ; ne pas descendre manuellement. Test si non validé.'.format(x,y))
        except Exception:self.emergency();raise
        finally:self.moving=False
        return self.snapshot()

    def arm_tool_here(self,program,m,finish=None):
        """No motion: bind a mounted tool at an already measured copper node.
        It is legal for G54 Z to be stale after a tool swap/manual Z zero.
        XY, travel, GRBL settings and the saved surface must still match.
        """
        self._recovery_tool(m,finish)
        validate_member(program,finish)
        start=self._check_saved(program,m,allow_z=True)
        points=reference_points(program,m)
        hit=next((q for q in points if same(start[:2],(q[0]+self.offset[0],q[1]+self.offset[1]),.02)),None)
        need(hit is not None,'Position XY hors des points de référence : utiliser Position référence.')
        self.invalidate_map();self.z_ready=False;self.tool_digest=None
        self.tool_pending=(program.digest,m,hit,finish.digest if finish else 'isolation')
        self.log('Outil déjà monté : référence ici X{:.3f} Y{:.3f}, aucun déplacement.'.format(*hit[:2]))
        return start

    def cancel_tool(self):
        self.tool_pending=None;self.tool_digest=None;self.z_ready=False
        self.invalidate_map()
        self.log('Référence outil abandonnée, aucun déplacement.')
        return self.snapshot()

    def zero_new_tool(self,program,m,distance=1.5,feed=10,finish=None,use_current=False,from_top=False,search_feed=TOOL_SEARCH_FEED):
        """Reference a mounted tool at an intact measured XY node.
        from_top: distance is extra search below the saved contact, not a
        distance from the current position. Never rapid down to the old Z.
        """
        need(self.probe_verified and math.isfinite(distance) and math.isfinite(feed)
             and 5<=feed<=15 and ((.5<=distance) if from_top else (.1<=distance<=3)),
             'Tester les clips ; marge outil >=0,5 mm dans la course Z (ou recherche courte 0,1–3 mm), avance fine 5–15.')
        need(not from_top or (math.isfinite(search_feed) and TOOL_SEARCH_MIN<=search_feed<=TOOL_SEARCH_MAX),
             'Avance première recherche : {:.0f}–{:.0f} mm/min.'.format(TOOL_SEARCH_MIN,TOOL_SEARCH_MAX))
        if finish is None and not use_current and self.tool_pending and self.tool_pending[3]!='isolation':
            finish=finish_by_digest(program,self.tool_pending[3])
        validate_member(program,finish)
        if finish is not None or use_current or from_top:
            # Re-arm from the real position even if a forgotten previous workflow
            # had a different pending diameter; exact XY will be checked.
            self.arm_tool_here(program,m,finish)
        need(self.tool_pending and self.tool_pending[0]==program.digest and self.tool_pending[1] is m,'Positionner le nouvel outil sur un point de référence.')
        start=self._check_saved(program,m,allow_z=True); x,y,z=self.tool_pending[2]
        need(same(start[:2],(x+self.offset[0],y+self.offset[1]),.02),'XY déplacé depuis la référence.')
        if from_top:
            # Z=-pull-off, not G54 Z0 or the physical end switch at machine Z0.
            high=-self.settings[27]
            old_contact=m['offset'][2]+z
            bottom,effective_margin=tool_search_window(old_contact,distance,self.travel[2])
            if effective_margin<distance-1e-8:
                self.log('Marge outil demandée {:.3f} mm, automatiquement limitée à {:.3f} mm (Z machine {:.3f}).'.format(distance,effective_margin,bottom))
            need(search_feed<=self.settings[112], 'Avance recherche supérieure à la limite Z GRBL.')
            top=(start[0],start[1],high)
            check_machine(top,self.travel,'Z haut outil')
            check_machine((start[0],start[1],bottom),self.travel,'Fin recherche outil')
            need(high-bottom>=.10 and bottom<old_contact-.02,
                 'Fenêtre de recherche outil insuffisante. Vérifier course Z et longueur du foret.')
        else:
            check_machine((start[0],start[1],start[2]-distance),self.travel,'Recherche nouvel outil')
        self.moving=True
        try:
            self.cmd('G21 G90 G17 G94 G54');self.cmd('M5')
            if from_top:
                self.log('Recherche outil depuis Z machine {:.3f}, limite {:.3f}, F{:.1f}, course {:.3f} mm. Ancien contact {:.3f}.'.format(high,bottom,search_feed,high-bottom,old_contact))
                samples=self._top_contacts(top,bottom,search_feed,feed)
            else:
                samples=[self._probe_at(start,distance,feed) for _ in range(3)]
            need(max(samples)-min(samples)<=TOL+1e-8,'Nouvel outil : contact non répétable.')
            newz=sorted(samples)[1]-z
            candidate=copy.deepcopy(m);candidate['offset'][2]=newz
            validate_grid(candidate)
            compile_program(at_depth(program,max(.005,last_depth(m) or abs(program.depth))),candidate)
            if finish is not None and covers(candidate,finish.bounds):compile_finish(finish,candidate)
            self.cmd('G10 L2 P1 Z'+fmt(newz));off=self.read_offsets()
            need(same(off,(self.offset[0],self.offset[1],newz),.001),'G54 Z non confirmé.')
            self.offset=off;m['offset']=list(off);self.tool_digest=self.tool_pending[3];self.tool_pending=None
            self.log('Longueur nouvel outil compensée. G54 XY inchangé. Contrôle de la carte.')
        except Exception:self.emergency();raise
        finally:self.moving=False
        return self.recheck_map(program,m)

    def measure_edges(self,program,m,on_progress=lambda *a:None,finish=None):
        need(not m.get('recovery_drill') and not m.get('recovery_outline'),'Ne pas repalper un contour déjà usiné.')
        need(self.reference_ok and self.live_map is m and self.probe_verified and not self.tool_pending,'Carte revalidée et clips requis.')
        finish=finish or finish_by_digest(program,self.tool_digest)
        need(finish is not None and finish.mode=='outline' and finish.rectangular,'Choisir un contour rectangulaire ; sinon maillage complet requis.')
        validate_member(program,finish)
        need(self.tool_digest==finish.digest,'Référencer cet outil de contour.')
        p=self._check_saved(program,m);off=self.offset
        nodes=edge_nodes(finish.bounds);top=max(m['top'],max(v for row in m['z'] for v in row)+2)
        bottom=m['bottom'];transit=max(p[2]-off[2],top)
        for x,y in nodes:
            for z in (transit,top,bottom):check_machine(work_to_machine((x,y,z),off),self.travel,'Palpage contour')
        self.moving=True;pts=[]
        # A previous perimeter must never be reused after a failed new scan.
        m.pop('edge_map',None)
        try:
            self.cmd('G21 G90 G17 G94 G54');self.cmd('M5')
            self.move('G0 Z'+fmt(transit),(p[0],p[1],transit+off[2]))
            plane=transit
            for i,(x,y) in enumerate(nodes+[nodes[0]]):
                self.move('G0 X{} Y{}'.format(fmt(x),fmt(y)),work_to_machine((x,y,plane),off))
                start=work_to_machine((x,y,top),off)
                r=self.move('G0 Z'+fmt(top),start);need('P' not in r['pins'],'Contact prématuré.')
                z=self._probe_at(start,top-bottom,15)-off[2];plane=top
                if i<len(nodes):
                    pts.append([x,y,z])
                    self.log('Contour {}/{} : X{:.3f} Y{:.3f} Z{:+.4f}'.format(i+1,len(nodes),x,y,z))
                    on_progress(i+1,len(nodes)+1)
                else:
                    drift=z-pts[0][2]
                    self.log('Fermeture contour : premier Z{:+.4f}, retour Z{:+.4f}, dérive {:+.4f} mm (limite {:.3f}).'.format(pts[0][2],z,drift,EDGE_DRIFT_TOL))
                    # The probe has retracted. Verify the stopped state and offsets
                    # before treating a measurement-only error as non-emergency.
                    end=self.idle(5)
                    self._active_inputs(end,'fin palpage contour')
                    need(same(end['MPos'],start,.025),'Position incohérente en fin de contour.')
                    need(same(self.read_offsets(),off,.0001),'G54 modifié pendant le contour.')
                    if abs(drift)>EDGE_DRIFT_TOL+1e-8:
                        self.z_ready=False
                        self.log('Contour refusé : Z dégagé, broche arrêtée, G54 contrôlé. Pas de reset.')
                        raise MapCheckError('Dérive du contour {:+.4f} mm (limite ±{:.3f}). Vérifier la fixation et le cuivre de contrôle ; recontrôler la carte puis relancer le contour.'.format(drift,EDGE_DRIFT_TOL))
            candidate=dict(m,edge_map=pts);edge_values(candidate,finish.bounds)
            m['edge_map']=pts
            on_progress(len(nodes)+1,len(nodes)+1)
            self.log('Complément contour enregistré : {} points.'.format(len(pts)))
            return m
        except MapCheckError:
            self.invalidate_map();raise
        except Exception:self.emergency();raise
        finally:self.moving=False

    def run_finish(self,program,f,m,dry=False,on_progress=lambda *a:None,allow_unrecorded=False,allow_repeat=False):
        validate_member(program,f)
        need(self.reference_ok and self.reference_profile in ('isolation','finish') and self.live_map is m and not self.tool_pending,'Carte du projet revalidée requise.')
        self._check_saved(program,m)
        need(last_depth(m)>0 or dry or allow_unrecorded,'Isolation non enregistrée : confirmer que ce perçage/détourage est voulu.')
        need(self.tool_digest==f.digest,'Référencer le nouvel outil pour cette opération.')
        need(f.digest not in m.get('done_finish',[]) or dry or allow_repeat,'Opération déjà terminée : confirmation explicite requise.')
        if f.mode=='outline':need(all(o.digest in m.get('done_finish',[]) for o in program.finishes if o.mode=='drill') or dry or allow_unrecorded,'Détourage avant perçages non enregistrés : confirmation explicite requise.')
        self._recovery_tool(m,f)
        text,stats=compile_finish(f,m)
        result=self._execute(text,stats,f.points[0],dry,on_progress,m,
                             job_tag={'mode':f.mode,'digest':f.digest})
        if not dry:
            if f.digest not in m.setdefault('done_finish',[]):m['done_finish'].append(f.digest)
            # Retain the identity of the last referenced tool. A later engraving
            # must establish an engraving-tool reference.
            if f.mode=='drill':
                m.pop('recovery_drill',None)
                pts=m.setdefault('drilled_points',[])
                for v in f.points:
                    if list(v) not in pts:pts.append(list(v))
            else:m.pop('recovery_outline',None);m['outline_done']=True;self.invalidate_map()
        return result

    def _job_idle(self,spindle,timeout=120,drill_xy=None,delegate_xyz=False):
        """GRBL remains authoritative for alarms. With $21=0, permit only
        brief X/Y impulses during a known vertical drill move, far from ends.
        Do not issue the next block until those inputs are clear.
        """
        need(not delegate_xyz or self.settings.get(21)==1,'Délégation des fins de course sans $21=1 interdite.')
        end=time.monotonic()+timeout
        since=None;delegated_pins=None
        while time.monotonic()<end:
            s=self.status()
            need(s['state'] in ('Idle','Run'),'État inattendu pendant le travail : '+s['state'])
            pins=s.get('pins','')
            if drill_xy is not None:
                need('MPos' in s and same(s['MPos'][:2],drill_xy,.035),'Position XY changée pendant déplacement Z de perçage.')
                check_machine(s['MPos'],self.travel,'Perçage / position réelle')
                need('fs' in s and len(s['fs'])==2 and abs(s['fs'][1]-spindle)<=1,'Commande de broche inattendue pendant perçage.')
            if delegate_xyz:
                # The caller enabled this only after a read-back of $21=1.
                # Physical limit alarms / error lines are still fatal in _read().
                if any(k in pins for k in 'XYZ') and pins!=delegated_pins:
                    self.log("DIAG fins de course gérées par GRBL ($21=1) : "+str(self._last_status))
                delegated_pins=pins
                self._active_inputs(dict(s,pins=''.join(k for k in pins if k not in 'XYZ')),'perçage / palpeur')
            elif drill_xy is not None and pins and set(pins).issubset(set('XY')):
                # No Z or P masking, even for one sample. X/Y must be fixed
                # at least 10 mm inside their configured machine travel.
                if since is None:
                    since=time.monotonic()
                    self.log("DIAG impulsion XY pendant perçage Z : "+str(self._last_status)+" ; attente disparition (max 0,30 s)")
                if time.monotonic()-since>=.30:
                    self._active_inputs(s,'perçage Z / signal XY persistant')
                # Never advance to the next motion while a limit input is active.
                time.sleep(.05)
                continue
            else:
                self._active_inputs(s,'usinage / attente Idle')
                if since is not None:
                    self.log("DIAG impulsion XY disparue ; poursuite après contrôle position.")
                    since=None
            if s['state']=='Idle':
                need('MPos' in s and 'fs' in s and len(s['fs'])==2,'Rapport de position/broche absent.')
                need(abs(s['fs'][1]-spindle)<=1,'Commande de broche différente de la valeur attendue.')
                return s
            time.sleep(.05)
        raise SafetyError('Attente Idle trop longue.')

    def run_job(self,program,m,dry=False,on_progress=lambda *a:None,depth=None,allow_after_drill=False,allow_repeat=False):
        validate_reuse(program,m)
        need(not m.get('recovery_drill') and not m.get('recovery_outline'),'Terminer la reprise avant la gravure.')
        need(self.xy_ready and self.z_ready and self.homed,'Préparation incomplète.')
        need(m is self.live_map and program.digest==self.map_digest,'Une carte de cette session et de ce NC est requise.')
        need(m['simulated']==self.t.simulated,'Mode réel/simulation incompatible.')
        need(self.reference_ok and self.reference_profile=='isolation' and not self.tool_pending and self.tool_digest in (None,'isolation') and not m.get('interrupted') and not m.get('outline_done'),'Contrôler la référence de la fraise de gravure avant usinage.')
        need(not m.get('done_finish') or (self.tool_digest=='isolation' and (dry or allow_after_drill)),'Gravure après perçage : référencer la fraise V puis confirmer.')
        depth=abs(program.depth) if depth is None else depth
        need(dry or (allow_repeat and last_depth(m)>0 and abs(depth-last_depth(m))<1e-7) or (depth>last_depth(m)+1e-7 and depth-last_depth(m)<=MAX_INCREMENT+1e-7),'Passe non progressive ou incrément > 0,030 mm.')
        program=at_depth(program,depth)
        p=self.ready_position()
        need(self.read_settings()==self.map_settings and same(self.offset,m['offset']),'Réglages ou G54 modifiés : rescanner.')
        # Compile from the validated original + live map, never from arbitrary NC text.
        text,stats=compile_program(program,m)
        first=next(l for l in program.lines if l.kind=='rapid')
        result=self._execute(text,stats,(first.x,first.y),dry,on_progress,m,job_tag={'mode':'isolation','digest':program.digest})
        if not dry:m['last_depth']=depth
        return result

    def _execute(self,text,stats,first,dry,on_progress,m,job_tag=None):
        p=self.ready_position()
        safe=stats['safe']; off=self.offset
        current=tuple(x-o for x,o in zip(p,off)); transit=max(current[2],safe)
        # Full preflight, including initial transit, before any movement or spindle command.
        check_machine(work_to_machine((current[0],current[1],transit),off),self.travel,'Transit initial')
        check_machine(work_to_machine((first[0],first[1],transit),off),self.travel,'Premier XY')
        commands=[]; pos=list(current); pos[2]=transit
        commands.append(('G0 Z'+fmt(transit),tuple(pos),True,0))
        pos[0]=first[0];pos[1]=first[1]
        commands.append(('G0 X{} Y{}'.format(fmt(first[0]),fmt(first[1])),tuple(pos),True,0))
        spindle=0
        for line in text.splitlines():
            if not line or line.startswith('(') or line in ('G21 G90 G17 G94','G54'):continue
            target=None; barrier=False; command=line
            if line=='M5':
                if dry:continue
                spindle=0;barrier=True
            elif line=='M3 S1000':
                if dry:continue
                spindle=1000;barrier=True
            elif line.startswith('G4 P'):
                if dry:continue
                barrier=True
            elif line.startswith(('G0 ','G1 ')):
                for a,v in re.findall(r'([XYZ])(-?\d+(?:\.\d+)?)',line):pos['XYZ'.index(a)]=float(v)
                if dry:
                    pos[2]=safe
                    if 'X' not in line and 'Y' not in line:
                        if line.startswith('G1 '):continue
                        command='G0 Z'+fmt(safe)
                    elif line.startswith('G1 '):
                        # Preserve XY trace, at constant positive clearance and modest feed.
                        command='G1 X{} Y{} F200'.format(fmt(pos[0]),fmt(pos[1]))
                target=tuple(pos);barrier=line.startswith('G0 ') or line.startswith('G1 Z')
                check_machine(work_to_machine(target,off),self.travel,'Trajet prévalidé')
            else:raise SafetyError('Commande interne inconnue : '+line)
            commands.append((command,target,barrier,spindle))
            if command=='M3 S1000':commands.append(('G4 P2',None,True,1000))
        need(commands and abs(pos[2]-safe)<.001 and spindle==0,'Fin de travail non sûre.')
        self.moving=True
        if not dry:
            self.reference_ok=False;m['interrupted']=True;m['interrupted_job']=job_tag # cleared only on success
        try:
            self.cmd('G21 G90 G17 G94 G54'); self.cmd('M5')
            last_target=tuple(current)
            actual_drill=not dry and (job_tag or {}).get('mode')=='drill'
            hard_limits=actual_drill and self.settings.get(21)==1
            if actual_drill:
                self.log("Perçage : "+("fins de course gérées par GRBL ($21=1)" if hard_limits else "limites GRBL logicielles ; filtrage impulsions XY en déplacement Z, 0,30 s maxi"))
            for i,(command,target,barrier,spindle) in enumerate(commands,1):
                self._check()
                previous_target=last_target
                if target is not None:last_target=target
                drill_motion=actual_drill and spindle==1000 and target is not None
                drill_xy=None
                if drill_motion and not hard_limits and re.fullmatch(r'G[01] Z-?\d+(?:\.\d+)?(?: F\d+(?:\.\d+)?)?',command) and same(previous_target[:2],target[:2],.001):
                    xy=work_to_machine(target,off)[:2]
                    if all(-t+10<=a<=-10 for a,t in zip(xy,self.travel[:2])):
                        drill_xy=xy
                self.cmd(command,timeout=30)
                # Wait at direction-changing/vertical operations, but allow the GRBL
                # planner to blend successive short engraving moves within a contour.
                if barrier or i==len(commands):
                    s=self._job_idle(spindle,drill_xy=drill_xy,delegate_xyz=drill_motion and hard_limits)
                    need(same(s['MPos'],work_to_machine(last_target,off),.035),'Position de fin de bloc inattendue.')
                elif i%8==0:
                    s=self.status()
                    self._active_inputs(s,'usinage / contrôle intermédiaire')
                    need(s['state'] in ('Run','Idle'),'État inattendu pendant le travail.')
                    need('fs' in s and len(s['fs'])==2 and abs(s['fs'][1]-spindle)<=1,'Commande de broche inattendue.')
                if i%5==0 or i==len(commands):on_progress(i,len(commands))
            s=self._job_idle(0)
            need(same(self.read_offsets(),off),'G54 changé pendant le travail.')
            if not dry:
                m.pop('interrupted',None);m.pop('interrupted_job',None)
            self.log('Parcours à vide terminé.' if dry else 'Usinage terminé. Carte conservée ; contrôle court avant suite.')
            return self.snapshot()
        except Exception:
            self.emergency(); raise
        finally:self.moving=False


class WorkshopFake(FakeTransport):
    """Simulator with a fixed physical board, G10, jog and spindle states."""
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs); self.speed=0
        self.board_offset=tuple(self.offset)
    def write(self,b):
        if b==b'?':
            self.writes.append(b)
            pins='|Pn:P' if self.pin or self.manual else ''
            self.line('<{}|MPos:{}|FS:0,{}{}|WCO:{}>'.format(self.state,','.join(fmt(x) for x in self.p),self.speed,pins,','.join(fmt(x) for x in self.offset)))
            return len(b)
        if b in (b'!',b'\x18'):
            self.speed=0;return super().write(b)
        s=b.decode().strip()
        if s.startswith('$J=G91 G21 '):
            for a,x in re.findall(r'([XYZ])(-?\d+(?:\.\d+)?)',s):self.p['XYZ'.index(a)]+=float(x)
            self.pin=False
        elif s=='G10 L20 P1 X0 Y0':self.offset=(self.p[0],self.p[1],self.offset[2])
        elif s.startswith('G10 L2 P1 Z'):self.offset=(*self.offset[:2],float(s.split(' Z')[1]))
        elif s.startswith('G38.2 '):
            self.probes+=1
            if self.probes==self.reset_at:
                self.line("Grbl 1.1f ['$' for help]");return len(b)
            if self.probes==self.fail_at:
                self.state='Alarm';self.line('ALARM:5');return len(b)
            x,y=[self.p[i]-self.board_offset[i] for i in (0,1)]
            z=.10*math.sin(x/17)+.08*math.cos(y/19)+.0015*x+self.board_offset[2]
            bottom=float(re.search(r'Z(-?\d+(?:\.\d+)?)',s).group(1))+self.offset[2]
            if not bottom<=z<=self.p[2]:
                self.p[2]=bottom; self.state='Alarm';self.line('ALARM:5');return len(b)
            self.p[2]=z;self.pin=True
            self.line('[PRB:{}:1]'.format(','.join(fmt(x) for x in self.p)))
        elif s=='M3 S1000':self.speed=1000
        elif s=='M5':self.speed=0
        elif s.startswith('G4 P'):pass
        elif s.startswith('G1 '):
            for a,x in re.findall(r'([XYZ])(-?\d+(?:\.\d+)?)',s):
                i='XYZ'.index(a);self.p[i]=float(x)+self.offset[i]
        else:return super().write(b)
        self.writes.append(b);self.line('ok');return len(b)
