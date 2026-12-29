package com.willwinder.ugs.designer.io;
import org.junit.Test;
import static org.junit.Assert.*;
public class PcbImportPreflightTest {
    private static final String HEAD="M48\nMETRIC\nT1C0.9\n%\nG90\nT1\n";
    @Test public void acceptsExplicitDecimalAndRejectsAmbiguousFormatting(){
        PcbImportPreflight.checkExcellon(HEAD+"X12.0Y4.50\nM30\n");
        PcbImportPreflight.checkExcellon("; FORMAT={-:-/ absolute / metric / decimal}\n"+HEAD+"X12Y4\nM30\n");
        assertThrows(IllegalArgumentException.class,()->PcbImportPreflight.checkExcellon(HEAD+"X012000Y045000\nM30"));
        assertThrows(IllegalArgumentException.class,()->PcbImportPreflight.checkExcellon(HEAD.replace("METRIC","METRIC,LZ")+"X12.0Y4.50"));
        assertThrows(IllegalArgumentException.class,()->PcbImportPreflight.checkExcellon(HEAD+"G91\nX12.0Y4.50"));
        assertThrows(IllegalArgumentException.class,()->PcbImportPreflight.checkExcellon(HEAD+"X12.0Y4.50G85X13.0Y4.50"));
    }
}
