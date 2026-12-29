/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import java.nio.file.*;
import java.io.IOException;
import java.util.*;
import java.util.regex.*;

/** Strict linear, absolute-mm drilling and gentle rectangular/perimeter routing dialect. */
public final class PcbFinishingProgram {
    private static final double EPS=1e-6;
    private static final Pattern WORD=Pattern.compile("([A-Z])([+-]?(?:\\d+(?:\\.\\d*)?|\\.\\d+))");
    private static final Set<String> HEADER=Set.of("21","90","17","94","54");
    public enum Mode { DRILL, OUTLINE_SKIN }
    private enum Kind { RETRACT, RAPID, PLUNGE, CUT, SPINDLE, STOP, DWELL }
    private record Route(double x,double y,double depth){}
    private record Line(Kind kind,double x,double y,double z,double feed){}
    public record Compiled(List<String> commands,int operations,double maximumDepth,double safeZ) {
        public Compiled {commands=List.copyOf(commands);}
    }
    private final List<Line> lines;
    private final Mode mode;
    private final int operations;
    private final double maxDepth;
    private PcbFinishingProgram(List<Line> lines,Mode mode,int operations,double maxDepth){
        this.lines=List.copyOf(lines);this.mode=mode;this.operations=operations;this.maxDepth=maxDepth;
    }
    public static PcbFinishingProgram read(Path path,Mode mode) throws IOException{
        need(Files.size(path)<=2_000_000,"NC too large");return parse(Files.readString(path),mode);
    }
    public static PcbFinishingProgram parse(String source,Mode mode){
        need(source.length()<=2_000_000,"NC too large");
        List<Line> lines=new ArrayList<>();Set<String> modes=new HashSet<>();
        boolean spindle=false,started=false,ended=false,header=true,clear=false,hasCut=false;
        double x=Double.NaN,y=Double.NaN,z=Double.NaN,feed=Double.NaN,priorHoleDepth=0,previousPass=0,passDepth=0,sx=0,sy=0,maxDepth=0;
        int n=0,row=0;boolean inContour=false;List<Route> priorRoute=List.of();List<Route> route=new ArrayList<>();
        for(String original:source.replace("\ufeff","").split("\\R")){
            row++;
            try {
                String s=original.replaceAll("\\([^()]*\\)","").split(";",2)[0].replaceAll("\\s+","").toUpperCase(Locale.ROOT);
                if(s.isEmpty())continue;
                Matcher m=WORD.matcher(s);List<String> letters=new ArrayList<>(),values=new ArrayList<>();int end=0;
                while(m.find()){need(m.start()==end,"Invalid syntax");letters.add(m.group(1));values.add(m.group(2));end=m.end();}
                need(end==s.length()&&!letters.isEmpty(),"Invalid syntax");
                boolean modal=true;for(int i=0;i<letters.size();i++)if(!letters.get(i).equals("G")||!HEADER.contains(values.get(i)))modal=false;
                if(modal){need(header&&!ended,"Modal change mid-program");modes.addAll(values);continue;}
                need(modes.containsAll(HEADER),"Explicit G21 G90 G17 G94 G54 required");header=false;
                String code=letters.get(0)+values.get(0);Map<String,Double> args=new HashMap<>();
                for(int i=1;i<letters.size();i++){double v=Double.parseDouble(values.get(i));need(Double.isFinite(v)&&args.put(letters.get(i),v)==null,"Invalid or duplicate word");}
                var keys=args.keySet();
                if(code.equals("M5")&&keys.isEmpty()){
                    need(!ended&&(!spindle||clear),"Spindle stop below surface");
                    if(spindle){ended=true;spindle=false;}
                    lines.add(new Line(Kind.STOP,x,y,z,0));continue;
                }
                need(!ended,"Commands after final M5");
                switch(code){
                    case "M3" -> {need(keys.equals(Set.of("S"))&&args.get("S")==1000&&!started&&clear,"M3 S1000 only");spindle=started=true;lines.add(new Line(Kind.SPINDLE,x,y,z,0));}
                    case "G4" -> {need(keys.equals(Set.of("P"))&&spindle&&clear&&args.get("P")>=0&&args.get("P")<=10,"Invalid dwell");lines.add(new Line(Kind.DWELL,x,y,z,args.get("P")));}
                    case "G0" -> {
                        if(keys.equals(Set.of("Z"))){
                            double r=args.get("Z");need(r>=.5&&r<=10,"Invalid clearance");
                            if(inContour&&mode==Mode.OUTLINE_SKIN){
                                need(hasCut&&Math.hypot(x-sx,y-sy)<EPS,"Outline must close each pass");
                                if(!priorRoute.isEmpty())need(route.size()==priorRoute.size(),"Outline route changed");
                                priorRoute=List.copyOf(route);previousPass=passDepth;inContour=false;
                            }
                            z=r;clear=true;lines.add(new Line(Kind.RETRACT,x,y,z,0));
                        }else{
                            need(keys.equals(Set.of("X","Y"))&&clear&&spindle,"Rapid XY below clearance");
                            if(mode==Mode.DRILL&&Double.isFinite(x))need(priorHoleDepth>0,"Empty hole");
                            x=args.get("X");y=args.get("Y");sx=x;sy=y;priorHoleDepth=0;hasCut=false;feed=Double.NaN;n++;
                            inContour=mode==Mode.OUTLINE_SKIN;
                            if(inContour){
                                route=new ArrayList<>();
                                if(!priorRoute.isEmpty())need(Math.hypot(x-priorRoute.get(0).x(),y-priorRoute.get(0).y())<EPS,"Outline start changed");
                                route.add(new Route(x,y,0));
                            }
                            lines.add(new Line(Kind.RAPID,x,y,z,0));
                        }
                    }
                    case "G1" -> {
                        need(spindle&&Double.isFinite(x)&&Double.isFinite(y),"Cut without positioned spindle");
                        if(keys.equals(Set.of("Z","F"))){
                            double d=-args.get("Z"),f=args.get("F");
                            need(d>0&&d<=(mode==Mode.DRILL?1.8:1.4)+EPS&&f>0&&f<=80,"Finishing depth or feed outside profile");
                            if(mode==Mode.DRILL){
                                need(clear&&d>priorHoleDepth+EPS&&d-priorHoleDepth<=.6+EPS,"Drill peck must increase by at most 0.6 mm and retract");
                                priorHoleDepth=d;
                            }else{
                                need(inContour,"No outline start");
                                if(clear){need(d>previousPass+EPS&&d-previousPass<=.15+EPS,"Use gentle contour passes <= 0.15 mm");passDepth=d;}
                                else need(d<=passDepth+EPS,"Tab may not deepen the current pass");
                            }
                            clear=false;z=-d;maxDepth=Math.max(maxDepth,d);lines.add(new Line(Kind.PLUNGE,x,y,z,Math.min(f,mode==Mode.DRILL?25:10)));
                        }else{
                            need(mode==Mode.OUTLINE_SKIN&&inContour&&!clear&&z<0&&(keys.equals(Set.of("X","Y"))||keys.equals(Set.of("X","Y","F"))),"XY cutting not allowed in drilling or at clearance");
                            if(keys.contains("F"))feed=args.get("F");need(feed>0&&feed<=200,"Invalid contour XY feed");
                            x=args.get("X");y=args.get("Y");hasCut=true;
                            if(!priorRoute.isEmpty()){
                                need(route.size()<priorRoute.size(),"Outline route changed");
                                Route prior=priorRoute.get(route.size());
                                need(Math.hypot(x-prior.x(),y-prior.y())<EPS&&-z-prior.depth()<=.15+EPS,"Outline segment changed or step > 0.15 mm");
                            }
                            route.add(new Route(x,y,-z));lines.add(new Line(Kind.CUT,x,y,z,Math.min(feed,60)));
                        }
                    }
                    default -> throw new IllegalArgumentException("Unsupported command "+code);
                }
                need(lines.size()<=100_000,"Too many commands");
            }catch(RuntimeException e){throw new IllegalArgumentException("NC line "+row+": "+e.getMessage(),e);}
        }
        need(started&&ended&&clear&&n>0&&maxDepth>0&&(!inContour)&&(mode!=Mode.DRILL||priorHoleDepth>0),"Incomplete finishing file");
        return new PcbFinishingProgram(lines,mode,n,maxDepth);
    }
    public Compiled compile(PcbSession session,boolean dry){
        PcbHeightMap map=session.map();PcbEdgeMap edge=session.edgeMap();
        boolean outside=lines.stream().filter(l->l.kind()==Kind.RAPID||l.kind()==Kind.CUT).anyMatch(l->l.x()<map.minX()-EPS||l.x()>map.maxX()+EPS||l.y()<map.minY()-EPS||l.y()>map.maxY()+EPS);
        need(!outside||mode==Mode.OUTLINE_SKIN&&edge!=null,"Finishing outside measured map; contour supplement required");
        Surface h=outside?edge::height:map::height;
        double safe=Math.ceil(Math.max(2,Math.max(map.maxHeight(),outside?edge.maxZ:map.maxHeight())+2)*10000)/10000;
        List<String> result=new ArrayList<>(List.of("G21 G90 G17 G94","G54","M5"));
        double x=Double.NaN,y=Double.NaN,z=safe;
        for(Line l:lines){
            switch(l.kind()){
                case STOP -> result.add("M5");
                case SPINDLE -> {if(!dry)result.add("M3 S1000");}
                case DWELL -> {if(!dry)result.add("G4 P"+fmt(l.feed()));}
                case RETRACT -> {if(Double.isFinite(x))session.checkWork(x,y,safe);z=safe;result.add("G0 Z"+fmt(safe));}
                case RAPID -> {x=l.x();y=l.y();h.at(x,y);session.checkWork(x,y,safe);result.add("G0 X"+fmt(x)+" Y"+fmt(y));}
                case PLUNGE -> {z=h.at(x,y)+l.z();session.checkWork(x,y,z);if(!dry)result.add("G1 Z"+fmt(z)+" F"+fmt(l.feed()));}
                case CUT -> {
                    double x0=x,y0=y,dx=l.x()-x0,dy=l.y()-y0;
                    if(outside)need(Math.abs(dx)<EPS||Math.abs(dy)<EPS,"Contour supplement only supports measured edge segments");
                    int n=Math.max(1,(int)Math.ceil(Math.hypot(dx,dy)/.5));need(n<=10000,"Too many segments");
                    TreeSet<Double> ts=new TreeSet<>();for(int i=1;i<=n;i++)ts.add((double)i/n);
                    boundaries(ts,map.xCoordinates(),x0,dx);boundaries(ts,map.yCoordinates(),y0,dy);
                    if(outside){boundaries(ts,edge.nodes().stream().mapToDouble(PcbHeightMap.Point::x).toArray(),x0,dx);boundaries(ts,edge.nodes().stream().mapToDouble(PcbHeightMap.Point::y).toArray(),y0,dy);}
                    double last=0;
                    for(double t:ts){List<PcbHeightMap.Point> seg=new ArrayList<>();split(seg,h,x0,y0,dx,dy,last,t,l.z(),0);
                        for(var p:seg){
                            session.checkWork(p.x(),p.y(),p.z());
                            double dz=Math.abs(p.z()-z),dxy=Math.hypot(p.x()-x,p.y()-y);
                            double f=dz>EPS?Math.min(l.feed(),10*Math.hypot(dxy,dz)/dz):l.feed();
                            need(f>=1,"Contour slope too steep");
                            result.add("G1 X"+fmt(p.x())+" Y"+fmt(p.y())+" Z"+fmt(dry?safe:p.z())+" F"+fmt(f));
                            x=p.x();y=p.y();z=p.z();need(result.size()<=300000,"Too many output commands");
                        }
                        last=t;
                    }
                }
            }
        }
        need(Math.abs(z-safe)<EPS,"Missing last retract");
        return new Compiled(result,operations,maxDepth,safe);
    }
    private interface Surface{double at(double x,double y);}
    private static void boundaries(TreeSet<Double> ts,double[] axis,double p,double d){if(Math.abs(d)>EPS)for(double v:axis){double t=(v-p)/d;if(t>EPS&&t<1-EPS)ts.add(t);}}
    private static PcbHeightMap.Point point(Surface h,double x,double y,double dx,double dy,double t,double depth){double a=x+dx*t,b=y+dy*t;return new PcbHeightMap.Point(a,b,h.at(a,b)+depth);}
    private static void split(List<PcbHeightMap.Point> out,Surface h,double x,double y,double dx,double dy,double a,double b,double depth,int recursion){
        var p=point(h,x,y,dx,dy,a,depth);var q=point(h,x,y,dx,dy,b,depth);double m=(a+b)/2;var mid=point(h,x,y,dx,dy,m,depth);
        if(Math.abs(mid.z()-(p.z()+q.z())/2)>.0008){need(recursion<16,"Excessive curvature");split(out,h,x,y,dx,dy,a,m,depth,recursion+1);split(out,h,x,y,dx,dy,m,b,depth,recursion+1);}
        else out.add(q);
    }
    private static void need(boolean ok,String message){if(!ok)throw new IllegalArgumentException(message);}
    private static String fmt(double v){return String.format(Locale.ROOT,"%.4f",v);}
}
