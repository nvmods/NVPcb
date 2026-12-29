package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import org.junit.Test;
import static org.junit.Assert.*;

public class PcbExportTest {
    @Test public void actualAndDryUseMeasuredGeometry(){
        var program=PcbIsolationProgram.parse(PcbPreviewTest.NC);
        var map=PcbPreviewTest.session(program.digest());
        var real=program.compile(map,.04,false);
        var dry=program.compile(map,.04,true);
        assertTrue(real.commands().contains("M3 S1000"));
        assertTrue(real.commands().contains("G4 P2.0000"));
        assertTrue(real.commands().contains("G1 Z-0.0900 F15.0000"));
        assertFalse(dry.commands().stream().anyMatch(c->c.startsWith("M3")||c.startsWith("G4")||c.contains("Z-")));
        assertTrue(dry.commands().stream().anyMatch(c->c.startsWith("G1 X")&&c.contains("Z2.0000")));
        assertEquals("M5",real.commands().getLast());
        assertEquals(real.preview(),dry.preview());
    }
}
