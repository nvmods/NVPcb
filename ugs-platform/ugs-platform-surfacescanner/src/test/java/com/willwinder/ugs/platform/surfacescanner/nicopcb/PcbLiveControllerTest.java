package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import org.junit.Test;
import java.nio.file.*;
import java.util.*;
import java.util.regex.*;
import static org.junit.Assert.*;

public class PcbLiveControllerTest {
    private static final String HEAD="G21 G90 G17 G94\nG54\nM5\nG0 Z2\nM3 S1000\nG4 P2\n";
    private static final String ISO=HEAD+"G0 X0 Y0\nG1 Z-0.03 F15\nG1 X20 Y0 F80\nG1 X20 Y20 F80\nG1 X0 Y20 F80\nG1 X0 Y0 F80\nG0 Z2\nM5\n";
    private static final String DRILL=HEAD+"G0 X10 Y10\nG1 Z-0.6 F25\nG0 Z2\nG1 Z-1.2 F25\nG0 Z2\nG1 Z-1.8 F25\nG0 Z2\nM5\n";
    static class Machine implements PcbLiveMachine {
        final Map<String,Double> config=new TreeMap<>();
        double[] p={-224,-124,-15.5},off={-224,-124,-16};
        double toolShift,rpm;
        int clipsCountdown,probeCount;
        boolean contact,failCut;
        final List<String> commands=new ArrayList<>();
        Machine(){int[][] opts={{3,5},{4,0},{5,0},{6,0},{10,3},{13,0},{20,1},{21,0},{22,1},{23,3},{24,25},{25,500},{27,1},{30,1000},{31,0},{32,0},{100,800},{101,800},{102,800},{110,1000},{111,1000},{112,300},{130,290},{131,195},{132,30}};for(var a:opts)config.put(""+a[0],(double)a[1]);}
        public Map<String,Double> settings(){return config;}
        Status report(String pin){return new Status("IDLE",p.clone(),off.clone(),pin,rpm);}
        public Status status(){String pin=contact?"P":"";if(clipsCountdown>0){if(clipsCountdown==2)pin="P";clipsCountdown--;}return report(pin);}
        public Reply command(String c,double timeout,boolean probe,boolean drill){
            commands.add(c);double[] hit=null;
            if(c.equals("$H")){p=new double[]{-289,-194,-1};contact=false;rpm=0;}
            else if(c.equals("M5"))rpm=0;
            else if(c.equals("M3 S1000"))rpm=1000;
            else if(c.startsWith("G10 L2"))off[2]=Double.parseDouble(c.substring(c.indexOf(" Z")+2));
            else if(c.startsWith("G38.2 ")){
                double z=-16+toolShift+.001*(p[0]+224)+.001*(p[1]+124);
                double floor=off[2]+Double.parseDouble(c.substring(c.indexOf(" Z")+2,c.indexOf(" F")));
                if(z<=floor||z>=p[2])throw new IllegalStateException("ALARM:5");
                hit=new double[]{p[0],p[1],z};p[2]=z-(c.endsWith("F70.0000")?.188:.015);contact=true;probeCount++;
            }else if(c.startsWith("G0 ")||c.startsWith("G1 ")){
                if(failCut&&c.startsWith("G1 Z-"))throw new IllegalStateException("Simulated interruption");
                Matcher m=Pattern.compile("([XYZ])(-?[0-9]+(?:\\.[0-9]+)?)").matcher(c);
                while(m.find()){int a="XYZ".indexOf(m.group(1).charAt(0));p[a]=off[a]+Double.parseDouble(m.group(2));}
                contact=false;
            }
            return new Reply(report(contact?"P":""),hit);
        }
        public void checkpoint(){} public void abort(){rpm=0;}public void close(){}
    }
    @Test public void fullWorkshopWithToolChangeAndRestart()throws Exception{
        Path file=Files.createTempDirectory("nvpcb-live").resolve("carte.json");
        var c=new PcbLiveController(file,s->{},(i,n)->{});
        var m=new Machine();c.program(PcbIsolationProgram.parse(ISO));c.home(m);
        // ready() consumes initial open; the loop sees close / open.
        m.clipsCountdown=3;c.testClips(m);
        m.p=new double[]{-224,-124,-15.5};c.zeroZ(m,2);
        var s=c.scan(m,5,5,2,-1,15);assertEquals(31,m.probeCount);assertEquals(.04,s.grid.map().maxHeight(),.00001);
        c.run(m,List.of(.03),true,false,()->false);assertEquals(0,s.grid.lastDepth(),0);
        c.run(m,List.of(.03),false,false,()->false);c.run(m,List.of(.04),false,false,()->false);
        assertEquals(.04,PcbWorkshopState.read(file).grid.lastDepth(),.00001);
        var d=PcbFinishingProgram.parse(DRILL,PcbFinishingProgram.Mode.DRILL);c.finish(d);
        c.positionTool(m);m.toolShift=-6;c.referenceTool(m,10,70);
        assertEquals(-22,m.off[2],.001);assertEquals(-224,m.off[0],0);assertTrue(c.toolBound());
        m.failCut=true;
        try{c.run(m,List.of(),false,false,()->false);fail("Interruption attendue");}catch(IllegalStateException expected){assertTrue(PcbWorkshopState.read(file).pending());}
        m.abort();m.failCut=false;c.invalidate();c.home(m);m.clipsCountdown=3;c.testClips(m);
        c.load(PcbWorkshopState.read(file));c.recover(false);c.recheck(m,true);
        c.run(m,List.of(),false,false,()->false);
        var completed=PcbWorkshopState.read(file);assertFalse(completed.pending());assertTrue(completed.completed.contains(d.digest()));
        String outline=HEAD+"G0 X-2 Y-2\nG1 Z-0.15 F10\nG1 X22 Y-2 F60\nG1 X22 Y22 F60\nG1 X-2 Y22 F60\nG1 X-2 Y-2 F60\nG0 Z2\nM5\n";
        c.finish(PcbFinishingProgram.parse(outline,PcbFinishingProgram.Mode.OUTLINE_SKIN));
        c.positionTool(m);m.toolShift=-8;c.referenceTool(m,10,70);c.edges(m);
        assertNotNull(PcbWorkshopState.read(file).grid.edgeMap());
        c.run(m,List.of(),true,false,()->false);
        c.run(m,List.of(),false,false,()->false);
        assertTrue(PcbWorkshopState.read(file).outlineDone);
        assertThrows(IllegalArgumentException.class,()->c.run(m,List.of(),false,false,()->false));

    }
    @Test public void searchMarginClampedAndNoUnsafeDepth(){
        assertEquals(-29.8,PcbLiveController.searchFloor(-25,10,30),1e-8);
        assertThrows(IllegalArgumentException.class,()->PcbLiveController.searchFloor(-29.6,10,30));
    }
}
