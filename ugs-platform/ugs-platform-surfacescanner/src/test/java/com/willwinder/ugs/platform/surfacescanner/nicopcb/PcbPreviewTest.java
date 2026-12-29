/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import org.junit.Test;
import java.util.List;
import static org.junit.Assert.*;

public class PcbPreviewTest {
    static final String NC="""
            (Synthetic R10.4 dialect)
            G21 G90 G17 G94 G54
            M5
            G0 Z2
            M3 S1000
            G4 P2
            G0 X0 Y0
            G1 Z-0.03 F15
            G1 X10 Y5 F80
            G1 X0 Y5
            G0 Z2
            M5
            """;
    static PcbHeightMap grid(){return new PcbHeightMap(new double[]{0,5,10},new double[]{0,5},new double[][]{{-.05,-.10,-.15},{-.12,-.25,-.2}});}
    static PcbSession session(String digest){return new PcbSession(grid(),new double[]{-100,-100,-15},new double[]{290,195,30},2,-1,true,digest,new double[]{-.05,-.05,-.05},-.05,0);}
    @Test public void compensatedSegmentsAndBounds() {
        PcbHeightMap map=grid();assertEquals(-.13,map.height(2.5,2.5),1e-8);
        var points=map.compensatedSegment(0,0,10,5,.04);
        var prev=new PcbHeightMap.Point(0,0,-.09);boolean gridBoundary=false;
        for(var p:points){
            assertTrue(Math.hypot(p.x()-prev.x(),p.y()-prev.y())<=.5000001);
            assertEquals(map.height(p.x(),p.y())-.04,p.z(),1e-8);
            assertTrue(Math.abs(map.height((p.x()+prev.x())/2,(p.y()+prev.y())/2)-.04-(p.z()+prev.z())/2)<=.00080001);
            if(Math.abs(p.x()-5)<1e-8)gridBoundary=true;prev=p;
        }
        assertTrue(gridBoundary);assertEquals(10,prev.x(),1e-8);assertEquals(5,prev.y(),1e-8);assertEquals(-.24,prev.z(),1e-8);
        assertThrows(IllegalArgumentException.class,()->map.height(-1,0));
        assertThrows(IllegalArgumentException.class,()->map.compensatedSegment(0,0,10,5,.4));
    }
    @Test public void newPassesNeverModifyMap(){
        var p=PcbIsolationProgram.parse(NC);var session=session(p.digest());
        var a=p.preview(session,.03);var b=p.preview(session,.04);
        assertEquals(1,p.contours());assertEquals(.03,p.depth(),1e-8);
        assertEquals(a.compensatedPoints(),b.compensatedPoints());assertTrue(a.compensatedPoints()>30);
        assertEquals(a.minZ()-.01,b.minZ(),1e-8);assertEquals(a.maxZ()-.01,b.maxZ(),1e-8);
        assertEquals(2.,b.safeZ(),1e-8);assertTrue(b.maxSegment()<=.5000001);
        assertEquals(80,b.minCutFeed(),1e-8); // this synthetic map has shallow gradients
        assertEquals(0,session.lastDepth(),0);assertTrue(session.simulated());
        assertEquals(List.of(.03,.04),PcbHeightMap.depthPlan(0,.04,.03));
        assertEquals(List.of(.04,.05),PcbHeightMap.depthPlan(.03,.05,.01));
        assertThrows(IllegalArgumentException.class,()->PcbHeightMap.depthPlan(.05,.04,.01));
        assertThrows(IllegalArgumentException.class,()->PcbHeightMap.depthPlan(0,.04,.04));
    }
    @Test public void rejectWrongProgramAndUnsafeInput() {
        var p=PcbIsolationProgram.parse(NC);
        assertThrows(IllegalArgumentException.class,()->p.preview(session("0".repeat(64)),.03));
        assertThrows(IllegalArgumentException.class,()->PcbIsolationProgram.parse(NC.replace("G21 G90","G21 G91")));
        assertThrows(IllegalArgumentException.class,()->PcbIsolationProgram.parse(NC.replace("M3 S1000","M3 S1001")));
        assertThrows(IllegalArgumentException.class,()->PcbIsolationProgram.parse(NC.replace("G1 Z-0.03","G1 Z-0.4")));
        assertThrows(IllegalArgumentException.class,()->PcbIsolationProgram.parse(NC.replace("G1 X10 Y5 F80","G1 X10 Y5 Z-0.04 F80")));
        assertThrows(IllegalArgumentException.class,()->PcbIsolationProgram.parse(NC.replace("G1 X10 Y5 F80","G2 X10 Y5 F80")));
        assertThrows(IllegalArgumentException.class,()->PcbIsolationProgram.parse(NC.replace("G0 Z2\nM5","M5")));
        assertThrows(IllegalArgumentException.class,()->p.preview(new PcbSession(grid(),new double[]{-100,-100,-.6},new double[]{290,195,30},2,-1,true,p.digest(),new double[]{-.05,-.05,-.05},-.05,0),.03));
    }
    @Test public void defensiveCopiesAndBadGrid(){
        var session=session(null);double[] offset=session.offset();offset[0]=0;assertEquals(-100,session.offset()[0],0);
        assertThrows(IllegalArgumentException.class,()->new PcbHeightMap(new double[]{0,20},new double[]{0,5},new double[][]{{0,0},{0,0}}));
        assertThrows(IllegalArgumentException.class,()->new PcbHeightMap(new double[]{0,5},new double[]{0,5},new double[][]{{0,0},{0,Double.NaN}}));
        assertThrows(IllegalArgumentException.class,()->new PcbSession(grid(),new double[]{-100,-100,-15},new double[]{290,195,30},2,-1,true,null,new double[]{-.05,-.03,-.05},-.05,0));
    }
}
