/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import org.junit.Test;
import static org.junit.Assert.*;

public class PcbSessionReaderTest {
    private static final String MAP="""
            {"schema":1,"x":[0,5,10],"y":[0,5],
             "z":[[-0.05,-0.10,-0.15],[-0.12,-0.25,-0.2]],
             "offset":[-100,-100,-15],"travel":[290,195,30],"top":2,"bottom":-1,
             "simulated":true,"reference_samples":[-0.05,-0.05,-0.05],"reference_final":-0.05,
             "last_depth":0.03,"interrupted":false,"outline_done":false}
            """;
    @Test public void importExistingSchemaAndPreview(){
        var map=PcbSessionReader.readJson(MAP);assertTrue(map.simulated());assertEquals(.03,map.lastDepth(),0);
        assertEquals(3,map.map().columns());assertEquals(2,map.map().rows());
        var p=PcbIsolationProgram.parse(PcbPreviewTest.NC);assertTrue(p.preview(map,.04).compensatedPoints()>30);
        var measured=PcbSessionReader.readJson(MAP.replace("\"simulated\":true","\"simulated\":false"));
        assertFalse(measured.simulated()); // does not imply live revalidation or machine authority
    }
    @Test public void rejectStaleAndCorruptedMaps(){
        assertThrows(IllegalArgumentException.class,()->PcbSessionReader.readJson(MAP.replace("\"interrupted\":false","\"interrupted\":true")));
        assertThrows(IllegalArgumentException.class,()->PcbSessionReader.readJson(MAP.replace("\"outline_done\":false","\"outline_done\":true")));
        assertThrows(IllegalArgumentException.class,()->PcbSessionReader.readJson(MAP.replace("\"simulated\":true","\"simulated\":\"true\"")));
        assertThrows(IllegalArgumentException.class,()->PcbSessionReader.readJson(MAP.replace("\"reference_final\":-0.05","\"reference_final\":-0.15")));
        assertThrows(IllegalArgumentException.class,()->PcbSessionReader.readJson(MAP.replace("[-0.12,-0.25,-0.2]","[-0.12,-0.25]")));
        assertThrows(IllegalArgumentException.class,()->PcbSessionReader.readJson(MAP.replace("\"outline_done\":false","\"outline_done\":false,\"recovery_drill\":\"abc\"")));
    }
}
