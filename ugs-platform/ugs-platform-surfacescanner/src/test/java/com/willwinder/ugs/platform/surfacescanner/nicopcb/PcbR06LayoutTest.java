/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import org.junit.Test;
import javax.swing.*;
import java.awt.*;
import java.awt.image.BufferedImage;
import static org.junit.Assert.*;

public class PcbR06LayoutTest {
    @Test public void disconnectedDashboardRendersAtWorkshopResolution() throws Exception {
        SwingUtilities.invokeAndWait(() -> {
            var dashboard=new PcbDashboard();
            dashboard.setSize(1024,728);
            layout(dashboard);
            var view=find(dashboard,PcbToolpathPanel.class);
            assertNotNull(view);
            assertTrue(view.getWidth()>300);
            assertTrue(view.getHeight()>200);
            assertNotNull(button(dashboard,"Homing"));
            assertFalse(button(dashboard,"Homing").isEnabled());
            assertFalse(button(dashboard,"▶ Lancer").isEnabled());
            BufferedImage image=new BufferedImage(1024,728,BufferedImage.TYPE_INT_RGB);
            var g=image.createGraphics();
            try {dashboard.printAll(g);} finally {g.dispose();}
            button(dashboard,"Laser GRBL").doClick();
            layout(dashboard);
            assertFalse(button(dashboard,"Palper Z").isEnabled());
            assertFalse(button(dashboard,"Carte Z").isEnabled());
            button(dashboard,"CNC 3018").doClick();
            assertTrue(button(dashboard,"Carte Z").isEnabled());
        });
    }
    private static void layout(Container c){
        c.doLayout();
        for(Component child:c.getComponents()) if(child instanceof Container p)layout(p);
    }
    private static <T extends Component> T find(Container owner,Class<T> type){
        for(Component c:owner.getComponents()){
            if(type.isInstance(c))return type.cast(c);
            if(c instanceof Container p){T result=find(p,type);if(result!=null)return result;}
        }
        return null;
    }
    private static JButton button(Container owner,String text){
        for(Component c:owner.getComponents()){
            if(c instanceof JButton b&&text.equals(b.getText()))return b;
            if(c instanceof Container p){var result=button(p,text);if(result!=null)return result;}
        }
        return null;
    }
}
