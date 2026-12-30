/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import javax.swing.*;
import java.awt.*;
import java.awt.image.BufferedImage;
import java.util.Locale;

/** Lightweight 2D view of a saved grid. Small thumbnail and full-size view share data. */
final class PcbMapPanel extends JPanel {
    private PcbSession session;
    private String validationText="Carte sauvegardée — à revalider";
    void setValidationText(String text){validationText=text;repaint();}
    private BufferedImage heatmap;
    private final boolean mini;
    PcbMapPanel(){this(false);}
    PcbMapPanel(boolean mini){this.mini=mini;setPreferredSize(new Dimension(mini?80:330,mini?48:260));setMinimumSize(new Dimension(mini?40:140,mini?30:130));setBackground(PcbUi.FIELD);setFont(PcbUi.font(10,false));}
    void setSession(PcbSession s){session=s;heatmap=null;
        if(s!=null){PcbHeightMap m=s.map();int size=100;heatmap=new BufferedImage(size,size,BufferedImage.TYPE_INT_RGB);
            for(int j=0;j<size;j++)for(int i=0;i<size;i++){double x=m.minX()+(m.maxX()-m.minX())*i/(size-1),y=m.maxY()-(m.maxY()-m.minY())*j/(size-1);heatmap.setRGB(i,j,color(m.height(x,y),m.minHeight(),m.maxHeight()).getRGB());}}
        repaint();}
    @Override protected void paintComponent(Graphics graphics){
        super.paintComponent(graphics);Graphics2D g=(Graphics2D)graphics.create();
        try{
            g.setRenderingHint(RenderingHints.KEY_ANTIALIASING,RenderingHints.VALUE_ANTIALIAS_ON);
            g.setColor(PcbUi.MUTED);
            if(session==null){if(!mini)g.drawString("Aucune mesure chargée",12,24);return;}
            PcbHeightMap m=session.map();double lo=m.minHeight(),hi=m.maxHeight();
            int left=mini?2:43,top=mini?2:36,w=Math.max(1,getWidth()-(mini?4:97)),h=Math.max(1,getHeight()-(mini?4:83));
            if(!mini)g.drawString(session.simulated()?"SIMULATION — interdit machine":validationText,10,17);
            g.setRenderingHint(RenderingHints.KEY_INTERPOLATION,RenderingHints.VALUE_INTERPOLATION_BILINEAR);g.drawImage(heatmap,left,top,w,h,null);
            g.setColor(PcbUi.BORDER.brighter());g.drawRect(left,top,w,h);
            g.setColor(PcbUi.FIELD);
            for(double x:m.xCoordinates())for(double y:m.yCoordinates()){
                int px=left+(int)Math.round((x-m.minX())/(m.maxX()-m.minX())*(w-1));
                int py=top+(int)Math.round((m.maxY()-y)/(m.maxY()-m.minY())*(h-1));
                g.fillOval(px-(mini?1:2),py-(mini?1:2),mini?3:4,mini?3:4);
            }
            if(mini)return;
            g.setColor(PcbUi.MUTED);
            g.drawString(fmt(m.maxY()),4,top+4);g.drawString(fmt(m.minY()),4,top+h);g.drawString(fmt(m.minX()),left,top+h+15);g.drawString(fmt(m.maxX()),left+w-32,top+h+15);
            for(int j=0;j<h;j++){double v=hi-(hi-lo)*j/Math.max(1,h-1);g.setColor(color(v,lo,hi));g.fillRect(left+w+10,top+j,10,1);}
            g.setColor(PcbUi.MUTED);g.drawString(fmt(hi),left+w+23,top+4);g.drawString(fmt(lo),left+w+23,top+h);
            g.drawString("Écart : "+fmt(hi-lo)+" mm · G54",left,top+h+30);
        } finally {g.dispose();}
    }
    private static String fmt(double v){return String.format(Locale.FRANCE,"%.2f",v);}
    private static Color color(double z,double lo,double hi){float t=hi-lo<1e-10?.5f:(float)Math.max(0,Math.min(1,(z-lo)/(hi-lo)));return new Color((int)(42+198*t),(int)(93+99*t),(int)(155-64*t));}
}
