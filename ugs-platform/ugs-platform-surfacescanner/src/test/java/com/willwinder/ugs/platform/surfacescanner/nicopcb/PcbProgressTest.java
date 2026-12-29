package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import org.junit.Test;
import static org.junit.Assert.assertEquals;

public class PcbProgressTest {
    @Test public void acknowledgementIsNotPhysicalCompletion(){
        assertEquals(0,PcbProgress.percent(0,0,false));
        assertEquals(42,PcbProgress.percent(42,100,false));
        assertEquals(99,PcbProgress.percent(100,100,false));
        assertEquals(100,PcbProgress.percent(100,100,true));
        assertEquals(99,PcbProgress.percent(200,100,false));
        assertEquals(0,PcbProgress.percent(-1,100,false));
    }
}
