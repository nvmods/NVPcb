/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import java.nio.file.*;
import java.util.*;
import java.util.function.*;
import java.util.regex.*;

/** Port of R10.4's workshop routines, independent of Swing/serial. Coordinates mm, G54 only. */
final class PcbLiveController {
    static final double TOL=.010,FINISH_TOL=.050;
    static final String ISO="isolation";
    private final Consumer<String> log;
    private final BiConsumer<Integer,Integer> progress;
    private final Path autosave;
    private Map<String,Double> config=Map.of();
    private double[] travel;
    private boolean homed,clips,zeroZ;
    private String tool="",validated="";
    private boolean recoveryConfirmed;
    private volatile PcbWorkshopState state;
    private Consumer<List<String>> preview=commands->{};
    void preview(Consumer<List<String>> p){preview=p;}
    private PcbIsolationProgram program;
    private PcbFinishingProgram finish;
    private final Set<PcbHeightMap.Point> plannedHoles=new HashSet<>();
    PcbLiveController(Path autosave,Consumer<String> log,BiConsumer<Integer,Integer> progress){this.autosave=autosave;this.log=log;this.progress=progress;}
    boolean homed(){return homed;} boolean clips(){return clips;}
    String validation(){return validated;}
    boolean toolBound(){return !tool.isEmpty()&&tool.equals(jobKey());}
    PcbWorkshopState state(){return state;}
    void invalidate(){homed=clips=zeroZ=false;tool=validated="";recoveryConfirmed=false;}
    void invalidateReference(){validated=tool="";zeroZ=false;}
    void program(PcbIsolationProgram p){program=p;if(state!=null)try{state.grid.validateProgram(p);}catch(Exception e){state=null;}invalidateReference();plannedHoles.clear();}
    void finish(PcbFinishingProgram f){if(finish!=f)validated="";finish=f;if(f!=null&&f.mode()==PcbFinishingProgram.Mode.DRILL)plannedHoles.addAll(f.sites());}
    void load(PcbWorkshopState state){if(program!=null)state.grid.validateProgram(program);this.state=state;invalidateReference();recoveryConfirmed=false;}
    void xyChanged(){state=null;invalidateReference();recoveryConfirmed=false;}
    String jobKey(){return finish==null?ISO:finish.digest();}
    String mode(){return finish==null?ISO:finish.mode()==PcbFinishingProgram.Mode.DRILL?"drill":"outline";}
    void requireProgram(){need(program!=null,"Charger le NC d'isolation original");}
    static void need(boolean b,String message){if(!b)throw new IllegalArgumentException(message);}
    static String f(double d){return String.format(Locale.ROOT,"%.4f",d);}
    static boolean same(double[] a,double[] b,double tol){if(a==null||b==null||a.length!=b.length)return false;for(int i=0;i<a.length;i++)if(!Double.isFinite(a[i])||!Double.isFinite(b[i])||Math.abs(a[i]-b[i])>tol+1e-8)return false;return true;}
    static double[] point(double x,double y,double z){return new double[]{x,y,z};}
    static double[] add(double[] a,double[] b){return point(a[0]+b[0],a[1]+b[1],a[2]+b[2]);}
    static double[] sub(double[] a,double[] b){return point(a[0]-b[0],a[1]-b[1],a[2]-b[2]);}
    static double[] travel(Map<String,Double> c){return point(value(c,130),value(c,131),value(c,132));}
    static double value(Map<String,Double> c,int n){Double v=c.get(""+n);need(v!=null&&Double.isFinite(v),"Réglage $"+n+" absent");return v;}
    static void profile(Map<String,Double> c){
        int[][] exact={{3,5},{4,0},{5,0},{6,0},{13,0},{20,1},{22,1},{23,3},{30,1000},{31,0},{32,0},{100,800},{101,800},{102,800}};
        for(int[] p:exact)need(value(c,p[0])==p[1],"Configuration 3018 : $"+p[0]+" attendu "+p[1]);
        need(((int)value(c,10)&1)==1,"MPos requis ($10)");
        for(int[] p:new int[][]{{130,300},{131,200},{132,30},{110,1000},{111,1000},{112,300},{24,25},{25,500},{27,3}})
            need(value(c,p[0])>0&&value(c,p[0])<=p[1],"Réglage $"+p[0]+" hors profil");
        need(value(c,21)==0||value(c,21)==1,"$21 invalide");
    }
    void check(double[] p){for(int i=0;i<3;i++)need(Double.isFinite(p[i])&&p[i]>=-travel[i]+.2-1e-8&&p[i]<=-.2+1e-8,"Hors course machine "+"XYZ".charAt(i));}
    static void pins(PcbLiveMachine.Status s,boolean allowP,boolean drill){
        String p=s.pins();if(allowP)p=p.replace("P","");
        if(drill)p=p.replace("X","").replace("Y","").replace("Z","");
        need(p.isEmpty(),"Entrée active : "+p);
    }
    PcbLiveMachine.Status idle(PcbLiveMachine m,PcbLiveMachine.Status s,double[] target,boolean allowP,boolean drill,double rpm)throws Exception{
        long limit=System.nanoTime()+120_000_000_000L;
        while(true){
            m.checkpoint();pins(s,allowP,drill);
            need(Set.of("IDLE","RUN","JOG","HOME").contains(s.state()),"État GRBL : "+s.state());
            if(s.state().equals("IDLE")&&(target==null||same(target,s.machine(),.035))){need(Math.abs(s.spindle()-rpm)<=1,"Broche inattendue : "+s.spindle());return s;}
            if(System.nanoTime()>limit)throw new IllegalStateException("Position/Idle non confirmé");
            s=m.status();
        }
    }
    PcbLiveMachine.Status ready(PcbLiveMachine m)throws Exception{
        need(homed,"Homing explicite requis");var c=m.settings();profile(c);need(c.equals(config),"Réglages GRBL modifiés : refaire homing");
        var s=m.status();need(s.state().equals("IDLE")&&Math.abs(s.spindle())<=1,"Machine non Idle / broche active");pins(s,false,false);check(s.machine());
        return idle(m,m.command("G21 G90 G17 G94 G54",10,false,false).status(),s.machine(),false,false,0);
    }
    void home(PcbLiveMachine m)throws Exception{
        invalidate();config=Map.copyOf(m.settings());profile(config);travel=travel(config);
        var s=m.status();need(Set.of("ALARM","IDLE").contains(s.state())&&s.spindle()==0,"Homing : machine non prête");pins(s,false,false);
        var r=m.command("$H",120,false,false);double pull=value(config,27);
        s=idle(m,r.status(),point(-travel[0]+pull,-travel[1]+pull,-pull),false,false,0);check(s.machine());
        // Explicit workshop frame. G54 storage is untouched; temporary G92/TLO are cleared.
        m.command("G21 G90 G17 G94 G54 G49 G92.1",10,false,false);
        idle(m,m.command("M5",10,false,false).status(),s.machine(),false,false,0);
        homed=true;log.accept("Homing OK ; G54 conservé, G92/TLO temporaires annulés");
    }
    void testClips(PcbLiveMachine m)throws Exception{
        clips=false;ready(m);log.accept("Mettre les clips en contact brièvement, puis les séparer (25 s)");
        boolean contact=false;long until=System.nanoTime()+25_000_000_000L;
        while(System.nanoTime()<until){var s=m.status();need(s.state().equals("IDLE")&&s.spindle()==0,"Machine non immobile");pins(s,true,false);if(s.pins().contains("P"))contact=true;else if(contact){clips=true;log.accept("Clips validés pour cette connexion");return;}}
        throw new IllegalArgumentException("Test de continuité non validé");
    }
    PcbLiveMachine.Status move(PcbLiveMachine m,double[] target,double[] off,String axes,boolean retract)throws Exception{
        check(target);
        String cmd="G0";for(int i=0;i<3;i++)if(axes.indexOf("XYZ".charAt(i))>=0)cmd+=" "+"XYZ".charAt(i)+f(target[i]-off[i]);
        var end=idle(m,m.command(cmd,30,false,false).status(),target,retract,false,0);
        pins(end,false,false);need(same(end.offset(),off,.003),"Repère modifié");return end;
    }
    double probe(PcbLiveMachine m,double[] start,double floor,double[] off,double feed,boolean coarse,double lift)throws Exception{
        check(start);check(point(start[0],start[1],floor));need(floor<start[2]-.04,"Fenêtre palpage insuffisante");
        var current=m.status();need(same(current.machine(),start,.035)&&same(current.offset(),off,.003),"Départ de palpage incohérent");pins(current,false,false);
        var r=m.command("G38.2 Z"+f(floor-off[2])+" F"+f(feed),Math.max(10,(start[2]-floor)/feed*60+10),true,false);
        var hit=r.contact();need(hit!=null&&hit.length==3,"PRB:1 absent");check(hit);
        need(Math.abs(hit[0]-start[0])<=.02&&Math.abs(hit[1]-start[1])<=.02&&hit[2]>floor+.02&&hit[2]<start[2]-.02,"PRB hors fenêtre");
        var end=idle(m,r.status(),null,true,false,0);double dz=end.machine()[2]-hit[2];check(end.machine());
        need(Math.abs(end.machine()[0]-hit[0])<=.05&&Math.abs(end.machine()[1]-hit[1])<=.05&&dz>=(coarse?-.25:-.05)-1e-8&&dz<=.05+1e-8&&end.machine()[2]>=floor-.025,"Arrêt après contact incohérent");
        log.accept(String.format(Locale.ROOT,"PRB Z%.4f · arrêt Z%.4f · ΔZ%+.4f · Pn:%s",hit[2],end.machine()[2],dz,end.pins()));
        double z=lift>0?Math.min(start[2],hit[2]+lift):start[2];need(z>end.machine()[2]+.02,"Dégagement insuffisant");
        move(m,point(start[0],start[1],z),off,"Z",true);return hit[2];
    }
    void setZ(PcbLiveMachine m,double z,double[] old)throws Exception{
        var r=m.command("G10 L2 P1 Z"+f(z),10,false,false);
        // GRBL WCO may be emitted on the next status; wait for its fresh value.
        var end=r.status();long until=System.nanoTime()+5_000_000_000L;
        double[] desired=point(old[0],old[1],z);
        while(!same(end.offset(),desired,.003)){need(System.nanoTime()<until,"G54 Z non confirmé");end=m.status();}
        pins(end,false,false);
    }
    static double median(double[] sample){double[] c=sample.clone();Arrays.sort(c);need(c[c.length-1]-c[0]<=TOL+1e-8,"Palpage non répétable > 0,010 mm");return c[c.length/2];}
    void zeroZ(PcbLiveMachine m,double distance)throws Exception{
        need(clips,"Tester les clips");need(distance>=.1&&distance<=3,"Recherche 0,1 à 3 mm");var s=ready(m);double[] off=s.offset(),p=s.machine(),samples=new double[3];
        state=null;invalidateReference();
        for(int i=0;i<3;i++)samples[i]=probe(m,p,p[2]-distance,off,10,false,0);
        double z=median(samples);setZ(m,z,off);double[] newOff=point(off[0],off[1],z);
        move(m,point(p[0],p[1],Math.max(p[2],z+2)),newOff,"Z",false);zeroZ=true;
    }
    static double[] axis(double a,double b,int n){need(n>=2&&n<=25&&b>a&&(b-a)/(n-1)<=15,"Maillage 2 à 25 points, pas ≤15 mm");double[] r=new double[n];for(int i=0;i<n;i++)r[i]=a+(b-a)*i/(n-1);return r;}
    double measure(PcbLiveMachine m,double x,double y,double top,double floor,double[] off,double feed)throws Exception{
        var s=m.status();double transit=Math.max(s.machine()[2],top+off[2]);
        move(m,point(s.machine()[0],s.machine()[1],transit),off,"Z",false);
        move(m,point(x+off[0],y+off[1],transit),off,"XY",false);
        double[] start=point(x+off[0],y+off[1],top+off[2]);
        move(m,start,off,"Z",false);return probe(m,start,floor+off[2],off,feed,false,0)-off[2];
    }
    void simulate(int nx,int ny){
        requireProgram();double[] xs=axis(program.minX(),program.maxX(),nx),ys=axis(program.minY(),program.maxY(),ny);
        double[][] z=new double[ny][nx];for(int j=0;j<ny;j++)for(int i=0;i<nx;i++)z[j][i]=-.05+.06*i/(nx-1)+.04*j/(ny-1);
        var g=new PcbSession(new PcbHeightMap(xs,ys,z),point(-285-xs[0],-190-ys[0],-16),point(290,195,30),2,-1,true,program.digest(),new double[]{-.05,-.05,-.05},-.05,0);
        state=new PcbWorkshopState(g);invalidateReference();log.accept("Simulation hors machine ; non utilisable pour usinage");
    }
    void raiseZ(PcbLiveMachine m)throws Exception{
        var s=ready(m);move(m,point(s.machine()[0],s.machine()[1],-value(config,27)),s.offset(),"Z",false);
    }
    void diagnostic(PcbLiveMachine m,boolean spin)throws Exception{
        var s=ready(m);need(Math.abs(s.machine()[2]+value(config,27))<=.035,"Dégager Z haut avant diagnostic");
        for(int phase=0;phase<(spin?2:1);phase++){
            if(phase==1)m.command("M3 S1000",10,false,false);
            long until=System.nanoTime()+5_000_000_000L;int count=0;Set<String> observed=new TreeSet<>();
            try{while(System.nanoTime()<until){var st=m.status();need(st.state().equals("IDLE"),"Diagnostic : machine non Idle");observed.add(st.pins().isEmpty()?"aucune":st.pins());count++;}}
            finally{if(phase==1)m.command("M5",10,false,false);}
            log.accept("Diagnostic "+(phase==0?"arrêt":"S1000")+" : "+count+" rapports, Pn "+observed);
        }
    }
    PcbWorkshopState scan(PcbLiveMachine m,int nx,int ny,double top,double bottom,double feed)throws Exception{
        requireProgram();need(zeroZ&&clips,"Palper Z cuivre et tester clips d'abord");need(top>=1&&top<=5&&bottom>=-2&&bottom<=-.1&&feed>=5&&feed<=20,"Plage maillage invalide");
        var s=ready(m);double[] off=s.offset(),xs=axis(program.minX(),program.maxX(),nx),ys=axis(program.minY(),program.maxY(),ny);
        for(double x:xs)for(double y:ys)for(double z:new double[]{top,bottom})check(add(point(x,y,z),off));
        validated="";state=null;double[][] z=new double[ny][nx];double[] first=new double[3];int count=0;double lo=1,hi=-1;
        for(int j=0;j<ny;j++)for(int k=0;k<nx;k++){int i=j%2==0?k:nx-1-k;double v=measure(m,xs[i],ys[j],top,bottom,off,feed);if(count==0){first[0]=v;first[1]=measure(m,xs[i],ys[j],top,bottom,off,feed);first[2]=measure(m,xs[i],ys[j],top,bottom,off,feed);v=median(first);}
            need(Math.abs(v)<=1&&v>bottom+.02&&v<top-.5,"Contact maillage hors plage");z[j][i]=v;lo=Math.min(lo,v);hi=Math.max(hi,v);need(hi-lo<=1,"Variation carte >1 mm");
            if(j>0)need(Math.abs(v-z[j-1][i])<=.5,"Saut de hauteur >0,5 mm");
            if(k>0)need(Math.abs(v-z[j][i+(j%2==0?-1:1)])<=.5,"Saut de hauteur >0,5 mm");
            log.accept("Point "+(++count)+"/"+(nx*ny)+" Z"+f(v));progress.accept(count,nx*ny+1);
        }
        double last=measure(m,xs[0],ys[0],top,bottom,off,feed);
        need(Math.abs(last-z[0][0])<=TOL+1e-8,"Dérive du maillage >0,010 mm");
        var grid=new PcbSession(new PcbHeightMap(xs,ys,z),off,travel,top,bottom,false,program.digest(),first,last,0);
        state=new PcbWorkshopState(grid);state.settings.putAll(config);state.savedTool=ISO;state.save(autosave);tool=ISO;validated=ISO;progress.accept(nx*ny+1,nx*ny+1);return state;
    }
    PcbSession saved(PcbLiveMachine m,boolean allowZ)throws Exception{
        requireProgram();need(state!=null,"Charger / mesurer la carte");state.checkUsable(program);
        var s=ready(m);var g=state.grid;need(same(g.travel(),travel,.001),"Courses différentes");
        for(var e:state.settings.entrySet())if(config.containsKey(e.getKey()))need(Math.abs(config.get(e.getKey())-e.getValue())<.000001,"Réglage enregistré différent : $"+e.getKey());
        double[] old=g.offset(),off=s.offset();need(Math.abs(old[0]-off[0])<=.003&&Math.abs(old[1]-off[1])<=.003&&(allowZ||Math.abs(old[2]-off[2])<=.003),"G54 différent de la carte");
        need(!state.pending()||recoveryConfirmed&&state.pendingDigest.equals(jobKey())&&state.pendingMode.equals(mode()),"Reprise ciblée requise");return g;
    }
    static List<PcbHeightMap.Point> references(PcbIsolationProgram p,PcbWorkshopState st,Collection<PcbHeightMap.Point> planned){
        List<PcbHeightMap.Point> candidates=new ArrayList<>();var g=st.grid.map();
        List<PcbHeightMap.Point> holes=new ArrayList<>(st.holes);holes.addAll(planned);
        for(double x:g.xCoordinates())for(double y:g.yCoordinates())if(p.distanceSquared(x,y)>=1-1e-8&&holes.stream().noneMatch(q->Math.hypot(q.x()-x,q.y()-y)<1.5-1e-8))candidates.add(new PcbHeightMap.Point(x,y,g.height(x,y)));
        need(candidates.size()>=3,"Trois points de cuivre intact à ≥1 mm des sillons / ≥1,5 mm des trous requis");
        List<PcbHeightMap.Point> chosen=new ArrayList<>();
        chosen.add(Collections.max(candidates,Comparator.comparingDouble(q->p.distanceSquared(q.x(),q.y()))));candidates.remove(chosen.get(0));
        while(chosen.size()<3){var q=Collections.max(candidates,Comparator.comparingDouble(a->chosen.stream().mapToDouble(b->Math.hypot(a.x()-b.x(),a.y()-b.y())).min().orElse(0)));chosen.add(q);candidates.remove(q);}
        return chosen;
    }
    List<PcbHeightMap.Point> references(){requireProgram();need(state!=null,"Carte requise");return references(program,state,plannedHoles);}
    void positionTool(PcbLiveMachine m)throws Exception{
        var g=saved(m,true);var q=references().get(0);var s=ready(m);double[] off=s.offset();
        double high=-value(config,27);tool=validated="";state.savedTool="changed";state.save(autosave);zeroZ=false;
        move(m,point(s.machine()[0],s.machine()[1],high),off,"Z",false);
        move(m,point(q.x()+off[0],q.y()+off[1],high),off,"XY",false);
        log.accept("Référence outil X"+f(q.x())+" Y"+f(q.y())+" Z machine "+f(high));
    }
    static double searchFloor(double old,double margin,double travel){need(margin>=.5&&margin<=30,"Marge outil 0,5–30 mm");double lower=Math.max(-travel+.2,old-margin);need(old-lower>=.5-1e-8,"Course disponible <0,5 mm");return lower;}
    void referenceTool(PcbLiveMachine m,double margin,double searchFeed)throws Exception{
        need(clips,"Tester les clips une fois");need(searchFeed>=20&&searchFeed<=100&&searchFeed<=value(config,112),"Avance recherche 20–100 mm/min");
        var g=saved(m,true);var q=references().get(0);var s=ready(m);double[] off=s.offset(),p=s.machine();double high=-value(config,27),old=g.offset()[2]+q.z(),floor=searchFloor(old,margin,travel[2]);
        need(Math.abs(p[0]-q.x()-off[0])<=.035&&Math.abs(p[1]-q.y()-off[1])<=.035,"Position référence d'abord");tool=validated="";
        move(m,point(p[0],p[1],high),off,"Z",false);
        log.accept("Recherche Z haut "+f(high)+" → "+f(floor)+" F"+f(searchFeed)+" (marge effective "+f(old-floor)+")");
        double hit=probe(m,point(p[0],p[1],high),floor,off,searchFeed,true,1);
        double[] near=point(p[0],p[1],Math.min(high,hit+1)),samples=new double[3];
        for(int i=0;i<3;i++){samples[i]=probe(m,near,Math.max(floor,hit-.25),off,10,false,0);need(Math.abs(samples[i]-hit)<=.25,"Contact rapide non confirmé");}
        double newz=median(samples)-q.z();double[] newOff=point(off[0],off[1],newz);
        PcbSession candidate=g.with(newOff,g.lastDepth(),g.perimeter());program.preview(candidate,Math.max(.005,g.lastDepth()==0?program.depth():g.lastDepth()));
        setZ(m,newz,off);state.grid=candidate;state.savedTool=jobKey();state.save(autosave);tool=jobKey();recheck(m,false);
    }
    void recheck(PcbLiveMachine m,boolean sameTool)throws Exception{
        need(clips,"Clips non vérifiés");var g=saved(m,false);need(toolBound()||sameTool&&tool.isEmpty()&&(state.savedTool.isEmpty()||state.savedTool.equals(jobKey())),"Référencer l'outil monté");validated="";
        double tolerance=finish==null?TOL:FINISH_TOL,lo=Double.MAX_VALUE,hi=-Double.MAX_VALUE;int n=0;double[] off=g.offset();
        var refs=references();
        for(var q:refs){for(double z:new double[]{q.z()+.5,q.z()-.08,g.top()})check(add(point(q.x(),q.y(),z),off));}
        var current=m.status();move(m,point(current.machine()[0],current.machine()[1],Math.max(current.machine()[2],off[2]+g.top())),off,"Z",false);
        for(var q:refs){double a=measure(m,q.x(),q.y(),q.z()+.5,q.z()-.08,off,10),b=measure(m,q.x(),q.y(),q.z()+.5,q.z()-.08,off,10);
            // Raise above the whole PCB before XY travel / precision rejection.
            move(m,add(point(q.x(),q.y(),g.top()),off),off,"Z",false);
            lo=Math.min(lo,Math.min(a,b)-q.z());hi=Math.max(hi,Math.max(a,b)-q.z());
            log.accept("Contrôle "+(++n)+"/3 attendu "+f(q.z())+", mesures "+f(a)+" / "+f(b));
            if(Math.abs(a-b)>TOL+1e-8)throw new AccuracyException("Répétabilité >0,010 mm");
        }
        if(Math.max(Math.abs(lo),Math.abs(hi))>tolerance+1e-8||finish!=null&&hi-lo>FINISH_TOL+1e-8)throw new AccuracyException("Carte refusée : écart "+f(Math.max(Math.abs(lo),Math.abs(hi)))+" mm");
        validated=tool=jobKey();state.savedTool=jobKey();state.save(autosave);log.accept("Carte revalidée : 3 points / 6 contacts");
    }
    static final class AccuracyException extends IllegalArgumentException{AccuracyException(String s){super(s);}}
    void edges(PcbLiveMachine m)throws Exception{
        need(finish!=null&&finish.mode()!=PcbFinishingProgram.Mode.DRILL,"Sélectionner le NC de détourage");need(!state.pending(),"Ne pas repalper un contour interrompu");
        need(clips&&validated.equals(jobKey()),"Référencer outil et contrôler carte");var g=saved(m,false);
        var nodes=finish.edgeSites();double[] off=g.offset();
        for(var q:nodes)for(double z:new double[]{g.top(),g.bottom()})check(add(point(q.x(),q.y(),z),off));
        state.grid=g.with(off,g.lastDepth(),List.of());state.save(autosave);
        List<PcbHeightMap.Point> pts=new ArrayList<>();
        for(var q:nodes){double z=measure(m,q.x(),q.y(),g.top(),g.bottom(),off,15);pts.add(new PcbHeightMap.Point(q.x(),q.y(),z));progress.accept(pts.size(),nodes.size()+1);}
        var q=pts.get(0);double last=measure(m,q.x(),q.y(),g.top(),g.bottom(),off,15);log.accept("Fermeture contour ΔZ "+f(last-q.z()));
        if(Math.abs(last-q.z())>FINISH_TOL+1e-8){validated="";throw new AccuracyException("Dérive contour >0,050 mm");}
        state.grid=g.with(off,g.lastDepth(),pts);state.save(autosave);progress.accept(nodes.size()+1,nodes.size()+1);
    }
    void recover(boolean firstPass){
        need(state!=null&&state.pending(),"Pas d'interruption identifiée");
        need(!state.pendingMode.equals(ISO),"Gravure interrompue : nouvelle carte requise");
        // R10.4 gentle outline can replace only the known normal 07 after first pass.
        if(firstPass&&mode().equals("outline")&&state.pendingMode.equals("outline")&&state.pendingDigest.equals("32ed4151ca6525a92f1848151d121c6a12202b9cac5d440abd86c2c5372c4cbf")&&jobKey().equals("972d11fed1197155718252f59a4b463a480ec1d1de04a59390c6b09d75474ca4")){if(state.savedTool.equals(state.pendingDigest))state.savedTool=jobKey();if(tool.equals(state.pendingDigest))tool=jobKey();state.pendingDigest=jobKey();}
        if(state.pendingMode.equals("unknown")&&mode().equals("drill")&&program.digest().equals("549684eb3cd4bf198111c4abc43675600ee967280fd9db5ce1da16b2c0e03fbb")&&jobKey().equals("5a989bbdde8b56c583504e34926b757e035357445fee6bde1695a5309625f5f9")){state.pendingMode="drill";state.pendingDigest=jobKey();}
        need(state.grid.hasProgramDigest()&&!state.settings.isEmpty(),"Identité NC et réglages nécessaires pour reprise");
        need(state.pendingMode.equals(mode())&&state.pendingDigest.equals(jobKey()),"NC d'origine de l'interruption requis");
        need(mode().equals("drill")||mode().equals("outline")&&firstPass&&finish.mode()==PcbFinishingProgram.Mode.OUTLINE_SKIN&&state.grid.edgeMap()!=null,"Reprise de contour seulement premier passage doux, contour mesuré conservé");
        recoveryConfirmed=true;validated="";
    }
    private record Block(String text,double[] work,boolean barrier,double rpm,boolean drillingZ){}
    static List<Block> blocks(List<String> commands,double[] initial,double safe,boolean drilling){
        List<Block> b=new ArrayList<>();double[] p=initial.clone();double rpm=0;
        Pattern words=Pattern.compile("([XYZ])(-?[0-9]+(?:\\.[0-9]+)?)");
        for(String c:commands){
            if(c.equals("G21 G90 G17 G94")||c.equals("G54"))continue;
            boolean motion=c.startsWith("G0 ")||c.startsWith("G1 ");
            if(c.equals("M5"))rpm=0;else if(c.equals("M3 S1000"))rpm=1000;else need(motion||c.startsWith("G4 P"),"Commande interne non autorisée");
            if(motion){var m=words.matcher(c);while(m.find())p["XYZ".indexOf(m.group(1).charAt(0))]=Double.parseDouble(m.group(2));}
            b.add(new Block(c,p.clone(),!motion||c.startsWith("G0 ")||c.startsWith("G1 Z"),rpm,drilling&&rpm==1000&&c.matches("G[01] Z.*")));
        }
        need(!b.isEmpty()&&Math.abs(p[2]-safe)<.001&&rpm==0,"Fin de NC non sûre");return b;
    }
    void run(PcbLiveMachine m,List<Double> passes,boolean dry,boolean repeat,BooleanSupplier pause)throws Exception{
        var g=saved(m,false);need(toolBound()&&validated.equals(jobKey()),"Carte et outil à revalider");
        state.checkJob(mode(),jobKey(),recoveryConfirmed);need(!state.outlineDone,"Contour terminé");
        if(finish!=null&&state.completed.contains(jobKey()))need(repeat,"Perçage déjà effectué : confirmer répétition");
        // Full geometry preflight, before marking interrupted or starting spindle.
        List<String> commands=new ArrayList<>();double safe=0,depth=0;
        if(finish==null){need(!passes.isEmpty(),"Aucune passe");double prev=g.lastDepth();
            for(double d:passes){need((repeat&&d<=prev)||d>prev&&d-prev<=.03+1e-8,"Incrément isolation >0,030 mm");var c=program.compile(g,d,dry);safe=c.preview().safeZ();commands.addAll(c.commands());prev=d;depth=d;}}
        else{var c=finish.compile(g,dry);safe=c.safeZ();commands.addAll(c.commands());}
        var s=ready(m);double[] off=g.offset();double[] initial=s.work();
        var list=blocks(commands,initial,safe,mode().equals("drill"));
        for(var b:list)check(add(b.work(),off));
        var first=list.stream().filter(b->b.text().startsWith("G0 X")).findFirst().orElseThrow();
        double transit=Math.max(initial[2],safe);check(add(point(initial[0],initial[1],transit),off));check(add(point(first.work()[0],first.work()[1],transit),off));
        preview.accept(List.copyOf(commands));
        if(!dry){state.pendingMode=mode();state.pendingDigest=jobKey();if(finish!=null&&finish.mode()==PcbFinishingProgram.Mode.DRILL)for(var hole:finish.sites())if(!state.holes.contains(hole))state.holes.add(hole);state.save(autosave);}
        validated="";move(m,add(point(initial[0],initial[1],transit),off),off,"Z",false);move(m,add(point(first.work()[0],first.work()[1],transit),off),off,"XY",false);
        list=blocks(commands,point(first.work()[0],first.work()[1],transit),safe,mode().equals("drill"));
        int n=0;for(var b:list){
            m.checkpoint();
            // Pause at the next fully completed motion, never between probe contact and retract.
            if(pause.getAsBoolean()){var hold=m.status();idle(m,hold,null,false,false,hold.spindle());while(pause.getAsBoolean()){m.checkpoint();Thread.sleep(60);}}
            boolean hard=mode().equals("drill")&&value(config,21)==1;
            double[] mp=add(b.work(),off);
            boolean zFilter=b.drillingZ()&&(hard||mp[0]>=-travel[0]+10&&mp[0]<=-10&&mp[1]>=-travel[1]+10&&mp[1]<=-10);
            var r=m.command(b.text(),120,false,zFilter);
            if(b.barrier()||n==list.size()-1){
                var end=idle(m,r.status(),mp,false,hard,b.rpm());need(same(end.offset(),off,.003),"G54 changé en cours d'usinage");
            }
            progress.accept(++n,list.size()+1);
        }
        if(!dry){state.pendingMode=state.pendingDigest="";recoveryConfirmed=false;
            if(finish==null)state.grid=g.with(off,depth,g.perimeter());else{state.completed.add(jobKey());if(mode().equals("outline"))state.outlineDone=true;}
            state.save(autosave);}
        if(!state.outlineDone)validated=jobKey();
        progress.accept(list.size()+1,list.size()+1);log.accept(dry?"Parcours à vide terminé":"Usinage terminé · carte sauvegardée");
    }
}
