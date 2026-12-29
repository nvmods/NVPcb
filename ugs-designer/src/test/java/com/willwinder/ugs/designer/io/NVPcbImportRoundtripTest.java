package com.willwinder.ugs.designer.io;
import com.willwinder.ugs.designer.entities.Entity;
import com.willwinder.ugs.designer.entities.EntityGroup;
import com.willwinder.ugs.designer.entities.cuttable.Group;
import com.willwinder.ugs.designer.io.ugsd.UgsDesignReader;
import com.willwinder.ugs.designer.io.ugsd.UgsDesignWriter;
import com.willwinder.universalgcodesender.utils.Settings;
import java.nio.file.Files;
import java.util.List;
import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import org.junit.Test;
import static org.junit.Assert.*;
public class NVPcbImportRoundtripTest {
    private static int leaves(Entity e){return e instanceof EntityGroup g?g.getChildren().stream().mapToInt(NVPcbImportRoundtripTest::leaves).sum():1;}
    @Test public void gerberAndExcellonAliasesRemainAlignedAndNested() throws Exception {
        var copper=Files.createTempFile("nvpcb",".gbl");
        var drill=Files.createTempFile("nvpcb",".xln");
        try {
            Files.writeString(copper,"%FSLAX46Y46*%\n%MOMM*%\n%LPD*%\n%ADD10C,1.00000*%\nD10*\nX5000000Y3000000D03*\nM02*\n");
            Files.writeString(drill,"M48\nMETRIC\nT1C0.9\n%\nG90\nT1\nX5.0Y3.0\nM30\n");
            PcbImportPreflight.check(drill);
            var a=DesignFileImporter.readDesign(copper.toFile(),new Settings()).orElseThrow();
            var b=DesignFileImporter.readDesign(drill.toFile(),new Settings()).orElseThrow();
            Group copperLayer=new Group();copperLayer.setName("Cu");copperLayer.addAll(a.getEntities());
            Group drillLayer=new Group();drillLayer.setName("Drill");drillLayer.addAll(b.getEntities());
            String json="{\"version\":\"1\",\"entities\":"+new UgsDesignWriter().serialize(List.of(copperLayer,drillLayer))+"}";
            var restored=new UgsDesignReader().read(new ByteArrayInputStream(json.getBytes(StandardCharsets.UTF_8))).orElseThrow();
            assertEquals(2,restored.getEntities().size());
            for(int i=0;i<2;i++){
                var original=i==0?copperLayer:drillLayer;var loaded=restored.getEntities().get(i);
                assertEquals(leaves(original),leaves(loaded));
                assertEquals(original.getBounds().getCenterX(),loaded.getBounds().getCenterX(),.00001);
                assertEquals(original.getBounds().getCenterY(),loaded.getBounds().getCenterY(),.00001);
                assertEquals(5,loaded.getBounds().getCenterX(),.00001);
                assertEquals(3,loaded.getBounds().getCenterY(),.00001);
            }
        }finally{Files.deleteIfExists(copper);Files.deleteIfExists(drill);}
    }
}
