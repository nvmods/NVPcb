package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import org.junit.Test;
import java.util.List;
import static org.junit.Assert.*;

public class PcbFinishingTest {
    private static final String HEAD="G21 G90 G17 G94\nG54\nM5\nG0 Z2\nM3 S1000\nG4 P2\n";
    private static final String DRILL=HEAD+"G0 X2 Y2\nG1 Z-0.6 F40\nG0 Z2\nG1 Z-1.2 F40\nG0 Z2\nG1 Z-1.8 F40\nG0 Z2\nM5\n";
    private static String outline(double x,double y,double x2,double y2,double depth){
        return String.format(java.util.Locale.ROOT,"G0 X%.3f Y%.3f\nG1 Z%.3f F10\nG1 X%.3f Y%.3f F60\nG1 X%.3f Y%.3f F60\nG1 X%.3f Y%.3f F60\nG1 X%.3f Y%.3f F60\nG0 Z2\n",x,y,-depth,x2,y,x2,y2,x,y2,x,y);
    }
    @Test public void drillPecksAndDryRun(){
        var f=PcbFinishingProgram.parse(DRILL,PcbFinishingProgram.Mode.DRILL);
        var c=f.compile(PcbPreviewTest.session(null),false);
        assertEquals(1,c.operations());assertEquals(1.8,c.maximumDepth(),1e-8);
        assertEquals(3,(int)c.commands().stream().filter(l->l.startsWith("G1 Z")&&l.endsWith("F25.0000")).count());
        assertFalse(f.compile(PcbPreviewTest.session(null),true).commands().stream().anyMatch(l->l.startsWith("M3")||l.contains("Z-")));
        assertThrows(IllegalArgumentException.class,()->PcbFinishingProgram.parse(DRILL.replace("Z-0.6","Z-0.7"),PcbFinishingProgram.Mode.DRILL));
        assertThrows(IllegalArgumentException.class,()->PcbFinishingProgram.parse(DRILL.replace("Z-1.8","Z-2.0"),PcbFinishingProgram.Mode.DRILL));
    }
    @Test public void outlineRequiresGentleConsistentClosedPath(){
        var mode=PcbFinishingProgram.Mode.OUTLINE_SKIN;
        String valid=HEAD+outline(1,1,9,4,.15)+outline(1,1,9,4,.30)+"M5\n";
        var job=PcbFinishingProgram.parse(valid,mode).compile(PcbPreviewTest.session(null),false);
        assertEquals(2,job.operations());assertTrue(job.commands().stream().anyMatch(l->l.startsWith("G1 X")&&l.contains("Z-")));
        assertThrows(IllegalArgumentException.class,()->PcbFinishingProgram.parse(HEAD+outline(1,1,9,4,.3)+"M5\n",mode));
        assertThrows(IllegalArgumentException.class,()->PcbFinishingProgram.parse(HEAD+outline(1,1,9,4,.15)+outline(1,1,8,4,.30)+"M5\n",mode));
    }
    @Test public void outsideGridNeedsMeasuredContour(){
        var mode=PcbFinishingProgram.Mode.OUTLINE_SKIN;
        var job=PcbFinishingProgram.parse(HEAD+outline(-1,-1,11,6,.15)+"M5\n",mode);
        assertThrows(IllegalArgumentException.class,()->job.compile(PcbPreviewTest.session(null),false));
        var s=new PcbSession(PcbPreviewTest.grid(),new double[]{-100,-100,-15},new double[]{290,195,30},2,-1,true,null,new double[]{-.05,-.05,-.05},-.05,0,
                List.of(new PcbHeightMap.Point(-1,-1,-.05),new PcbHeightMap.Point(11,-1,-.07),new PcbHeightMap.Point(11,6,-.08),new PcbHeightMap.Point(-1,6,-.06)));
        assertEquals(1,job.compile(s,false).operations());
    }
}
