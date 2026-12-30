/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.*;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Strict R10.4 linear isolation dialect; compensation planner; never sends generated motion. */
public final class PcbIsolationProgram {
    private static final Pattern WORD=Pattern.compile("([A-Z])([+-]?(?:\\d+(?:\\.\\d*)?|\\.\\d+))");
    private static final Set<String> HEADER=Set.of("21","90","17","94","54");
    private static final double EPS=1e-7;
    private static final int MAX_LINES=300_000;
    private enum Kind { OFF,ON,DWELL,RETRACT,RAPID,PLUNGE,CUT }
    private record Line(Kind kind,double x,double y,double z,double feed) {}
    public record Preview(double depth,double minZ,double maxZ,double safeZ,int compensatedPoints,double maxSegment,double minCutFeed) {}
    public record Compiled(List<String> commands, Preview preview) {
        public Compiled { commands=List.copyOf(commands); }
    }
    private final List<Line> lines;
    private final double minX,maxX,minY,maxY,depth,safe;
    private final int contours;
    private final String digest;
    private PcbIsolationProgram(List<Line> lines,double minX,double maxX,double minY,double maxY,double depth,double safe,int contours,String digest) {
        this.lines=List.copyOf(lines);this.minX=minX;this.maxX=maxX;this.minY=minY;this.maxY=maxY;
        this.depth=depth;this.safe=safe;this.contours=contours;this.digest=digest;
    }
    public static PcbIsolationProgram read(Path path) throws IOException {
        need(Files.size(path)<=4_000_000,"NC exceeds 4 MB");
        try(var in=Files.newInputStream(path)){
            byte[] data=in.readNBytes(4_000_001);need(data.length<=4_000_000,"NC exceeds 4 MB");
            String s=new String(data,StandardCharsets.UTF_8);
            // Python read_text(utf-8-sig) normalizes CRLF/CR before computing SHA-256.
            if(s.startsWith("\ufeff")) s=s.substring(1);
            return parse(s.replace("\r\n","\n").replace('\r','\n'));
        }
    }
    public static PcbIsolationProgram parse(String source) {
        need(source.length()<=4_000_000,"NC exceeds 4 MB");
        Set<String> mode=new HashSet<>();List<Line> out=new ArrayList<>();
        boolean spindle=false, everSpindle=false, stopped=false, header=true, hasCut=false;
        double x=Double.NaN,y=Double.NaN,z=Double.NaN,feed=Double.NaN;
        double loX=Double.POSITIVE_INFINITY,hiX=Double.NEGATIVE_INFINITY,loY=loX,hiY=hiX;
        double depth=Double.NaN,safe=Double.NaN;int plunges=0,index=0;
        for(String original:source.split("\\R",-1)) {
            index++;
            try {
                String s=original.replaceAll("\\([^()]*\\)","").split(";",2)[0].strip().toUpperCase(Locale.ROOT);
                need(!s.contains("(")&&!s.contains(")"),"Malformed comment");
                if(s.isEmpty()) continue;
                s=s.replaceAll("\\s+","");Matcher matcher=WORD.matcher(s);List<String> letters=new ArrayList<>(),words=new ArrayList<>();int end=0;
                while(matcher.find()) {need(matcher.start()==end,"Unsupported syntax");letters.add(matcher.group(1));words.add(matcher.group(2));end=matcher.end();}
                need(!letters.isEmpty()&&end==s.length(),"Unsupported syntax");
                boolean modal=true;
                for(int i=0;i<letters.size();i++) if(!letters.get(i).equals("G")||!HEADER.contains(words.get(i))) modal=false;
                if(modal){need(header&&!stopped,"Modal changes during machining");mode.addAll(words);continue;}
                need(mode.containsAll(HEADER),"Explicit G21 G90 G17 G94 G54 header required");
                String code=letters.get(0)+words.get(0);Map<String,Double> values=new HashMap<>();
                for(int i=1;i<letters.size();i++) {
                    double v=Double.parseDouble(words.get(i));need(Double.isFinite(v),"Invalid number");
                    need(values.put(letters.get(i),v)==null,"Duplicate word");
                }
                Set<String> keys=values.keySet();
                if(code.equals("M5")&&keys.isEmpty()){
                    need(Double.isNaN(z)||z>0,"Spindle stopped below copper");
                    if(spindle) stopped=true;spindle=false;out.add(new Line(Kind.OFF,x,y,z,Double.NaN));continue;
                }
                header=false;need(!stopped,"Command after final M5");
                switch(code) {
                    case "M3" -> {need(keys.equals(Set.of("S")) && values.get("S")==1000 && !everSpindle && z>0,"M3 S1000 only, above surface");spindle=everSpindle=true;out.add(new Line(Kind.ON,x,y,z,Double.NaN));}
                    case "G4" -> {need(keys.equals(Set.of("P")) && spindle && z>0 && values.get("P")>=0 && values.get("P")<=10,"Invalid dwell");out.add(new Line(Kind.DWELL,x,y,z,values.get("P")));}
                    case "G0" -> {
                        if(keys.equals(Set.of("Z"))) {
                            z=values.get("Z");need(z>=.5&&z<=10,"Retract Z outside profile");
                            if(Double.isNaN(safe))safe=z;need(Math.abs(z-safe)<EPS,"Only one nominal clearance plane");
                            out.add(new Line(Kind.RETRACT,x,y,z,Double.NaN));
                        }else{
                            need(keys.equals(Set.of("X","Y"))&&z>0&&spindle,"Rapid XY outside clearance");
                            x=values.get("X");y=values.get("Y");out.add(new Line(Kind.RAPID,x,y,z,Double.NaN));
                            loX=Math.min(loX,x);hiX=Math.max(hiX,x);loY=Math.min(loY,y);hiY=Math.max(hiY,y);
                        }
                    }
                    case "G1" -> {
                        if(keys.equals(Set.of("Z","F"))) {
                            double cut=values.get("Z"),plungeFeed=values.get("F");
                            need(Double.isFinite(x)&&Double.isFinite(y)&&spindle&&z>0&&cut>=-.1&&cut<=-.005&&plungeFeed>0&&plungeFeed<=30,"Plunge outside isolation profile");
                            if(Double.isNaN(depth)) depth=-cut;need(Math.abs(depth+cut)<EPS,"Only one nominal cut depth");
                            z=cut;feed=Double.NaN;plunges++;out.add(new Line(Kind.PLUNGE,x,y,z,plungeFeed));
                        }else{
                            need((keys.equals(Set.of("X","Y"))||keys.equals(Set.of("X","Y","F")))&&Double.isFinite(x)&&Double.isFinite(y)&&spindle&&z<0,"XY cut outside isolation profile");
                            if(values.containsKey("F"))feed=values.get("F");need(feed>0&&feed<=200,"XY feed outside profile");
                            x=values.get("X");y=values.get("Y");loX=Math.min(loX,x);hiX=Math.max(hiX,x);loY=Math.min(loY,y);hiY=Math.max(hiY,y);
                            hasCut=true;out.add(new Line(Kind.CUT,x,y,z,feed));
                        }
                    }
                    default -> throw new IllegalArgumentException("Unsupported command: "+code);
                }
                need(out.size()<=MAX_LINES,"Too many source commands");
            }catch(RuntimeException e){throw new IllegalArgumentException("NC line "+index+": "+e.getMessage(),e);}
        }
        need(everSpindle&&stopped&&!spindle&&z>0&&plunges>0&&hasCut&&!out.isEmpty()&&out.get(out.size()-1).kind()==Kind.OFF,"Incomplete isolation program");
        need(hiX-loX>EPS&&hiY-loY>EPS,"Degenerate XY bounds");
        return new PcbIsolationProgram(out,loX,hiX,loY,hiY,depth,safe,plunges,sha256(source));
    }
    public Preview preview(PcbSession session,double cutDepth) { return compile(session,cutDepth,false).preview(); }
    public Compiled compile(PcbSession session,double cutDepth,boolean dryRun) {
        need(Double.isFinite(cutDepth)&&cutDepth>=.005&&cutDepth<=.1,"Invalid isolation depth");session.validateProgram(this);
        PcbHeightMap map=session.map();double clearance=Math.ceil(Math.max(safe,map.maxHeight()+2)*10000)/10000;
        for(double x:new double[]{minX,maxX})for(double y:new double[]{minY,maxY}){
            session.checkWork(x,y,clearance);session.checkWork(x,y,map.minHeight()-cutDepth);
        }
        double x=Double.NaN,y=Double.NaN,z=Double.NaN,minZ=Double.POSITIVE_INFINITY,maxZ=Double.NEGATIVE_INFINITY,maxSeg=0,minFeed=Double.POSITIVE_INFINITY;
        int points=0;
        List<String> commands=new ArrayList<>();
        commands.add("G21 G90 G17 G94");commands.add("G54");
        commands.add("M5");
        for(Line l:lines){
            switch(l.kind()){
                case RETRACT -> {z=clearance;commands.add("G0 Z"+fmt(z));}
                case RAPID -> {need(z==clearance,"Unsafe rapid plane");x=l.x();y=l.y();session.checkWork(x,y,z);commands.add("G0 X"+fmt(x)+" Y"+fmt(y));}
                case PLUNGE -> {z=map.height(x,y)-cutDepth;session.checkWork(x,y,z);minZ=Math.min(minZ,z);maxZ=Math.max(maxZ,z);if(!dryRun)commands.add("G1 Z"+fmt(z)+" F"+fmt(l.feed()));}
                case CUT -> {
                    for(var p:map.compensatedSegment(x,y,l.x(),l.y(),cutDepth)){
                        session.checkWork(p.x(),p.y(),p.z());
                        double dx=Math.hypot(p.x()-x,p.y()-y),dz=Math.abs(p.z()-z);
                        double f=dz>EPS?Math.min(l.feed(),30*Math.hypot(dx,dz)/dz):l.feed();
                        need(f>=1,"Slope exceeds profile");minFeed=Math.min(minFeed,f);
                        maxSeg=Math.max(maxSeg,dx);minZ=Math.min(minZ,p.z());maxZ=Math.max(maxZ,p.z());
                        commands.add("G1 X"+fmt(p.x())+" Y"+fmt(p.y())+" Z"+fmt(dryRun?clearance:p.z())+" F"+fmt(f));
                        x=p.x();y=p.y();z=p.z();need(++points<=MAX_LINES,"Too many compensated points");
                    }
                }
                case ON -> {if(!dryRun)commands.add("M3 S1000");}
                case DWELL -> {if(!dryRun)commands.add("G4 P"+fmt(l.feed()));}
                case OFF -> commands.add("M5");
            }
        }
        need(z==clearance,"Program does not end at clearance");
        return new Compiled(commands,new Preview(cutDepth,minZ,maxZ,clearance,points,maxSeg,minFeed));
    }
    private static String fmt(double v){return String.format(Locale.ROOT,"%.4f",v);}
    private static String sha256(String s){try{return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(s.getBytes(StandardCharsets.UTF_8)));}catch(NoSuchAlgorithmException e){throw new IllegalStateException(e);}}
    private static void need(boolean valid,String message){if(!valid)throw new IllegalArgumentException(message);}
    public double minX(){return minX;}public double maxX(){return maxX;}public double minY(){return minY;}public double maxY(){return maxY;}
    /** Protect reference nodes from all source engraving segments. */
    double distanceSquared(double x,double y){
        double best=Double.POSITIVE_INFINITY,px=0,py=0;boolean cutting=false;
        for(Line l:lines){
            if(l.kind()==Kind.PLUNGE){px=l.x();py=l.y();cutting=true;best=Math.min(best,Math.pow(x-px,2)+Math.pow(y-py,2));}
            else if(l.kind()==Kind.CUT&&cutting){double dx=l.x()-px,dy=l.y()-py,n=dx*dx+dy*dy;
                double t=n==0?0:Math.max(0,Math.min(1,((x-px)*dx+(y-py)*dy)/n));best=Math.min(best,Math.pow(x-px-t*dx,2)+Math.pow(y-py-t*dy,2));px=l.x();py=l.y();}
            else if(l.kind()==Kind.RETRACT)cutting=false;
        }return best;
    }
    public double depth(){return depth;}public int contours(){return contours;}public String digest(){return digest;}
}
