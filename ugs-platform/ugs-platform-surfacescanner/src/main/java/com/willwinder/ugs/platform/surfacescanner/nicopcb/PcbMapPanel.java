/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import javax.swing.*;
import java.awt.*;
import java.util.Locale;

/** A lightweight 2D view of the measured grid; no OpenGL or 3D preview required. */
final class PcbMapPanel extends JPanel {
    private PcbSession session;
    PcbMapPanel(){setPreferredSize(new Dimension(330,260));setMinimumSize(new Dimension(235,180));setBackground(Color.WHITE);}
    void setSession(PcbSession s){session=s;repaint();}
    @Override protected void paintComponent(Graphics graphics){
        super.paintComponent(graphics);Graphics2D g=(Graphics2D)graphics.create();
        try{
            g.setRenderingHint(RenderingHints.KEY_ANTIALIASING,RenderingHints.VALUE_ANTIALIAS_ON);
            g.setColor(new Color(28,48,74));g.drawString("Carte Z — mm / repère G54",10,18);
            if(session==null){g.drawString("Aucune mesure chargée",10,44);return;}
            PcbHeightMap m=session.map();double lo=m.minHeight(),hi=m.maxHeight();
            int left=45,top=40,w=Math.max(1,getWidth()-100),h=Math.max(1,getHeight()-96);
            int samplesX=Math.min(w,140),samplesY=Math.min(h,140);
            java.awt.image.BufferedImage image=new java.awt.image.BufferedImage(samplesX,samplesY,java.awt.image.BufferedImage.TYPE_INT_RGB);
            for(int j=0;j<samplesY;j++)for(int i=0;i<samplesX;i++){
                double x=m.minX()+(m.maxX()-m.minX())*i/Math.max(1,samplesX-1),y=m.maxY()-(m.maxY()-m.minY())*j/Math.max(1,samplesY-1);
                image.setRGB(i,j,color(m.height(x,y),lo,hi).getRGB());
            }
            g.setRenderingHint(RenderingHints.KEY_INTERPOLATION,RenderingHints.VALUE_INTERPOLATION_BILINEAR);
            g.drawImage(image,left,top,w,h,null);
            g.setColor(new Color(32,45,65));g.drawRect(left,top,w,h);
            for(double x:m.xCoordinates())for(double y:m.yCoordinates()){
                int px=left+(int)Math.round((x-m.minX())/(m.maxX()-m.minX())*(w-1));
                int py=top+(int)Math.round((m.maxY()-y)/(m.maxY()-m.minY())*(h-1));
                g.fillOval(px-2,py-2,4,4);
            }
            g.drawString(fmt(m.maxY()),4,top+4);g.drawString(fmt(m.minY()),4,top+h);g.drawString(fmt(m.minX()),left,top+h+16);g.drawString(fmt(m.maxX()),left+w-32,top+h+16);
            for(int j=0;j<h;j++){double v=hi-(hi-lo)*j/Math.max(1,h-1);g.setColor(color(v,lo,hi));g.fillRect(left+w+12,top+j,12,1);}
            g.setColor(new Color(32,45,65));g.drawString(fmt(hi),left+w+26,top+4);g.drawString(fmt(lo),left+w+26,top+h);
            g.drawString("Écart : "+fmt(hi-lo)+" mm",left,top+h+33);
        } finally {g.dispose();}
    }
    private static String fmt(double v){return String.format(Locale.FRANCE,"%.2f",v);}
    private static Color color(double z,double lo,double hi){
        float t=hi-lo<1e-10?.5f:(float)Math.max(0,Math.min(1,(z-lo)/(hi-lo)));
        return new Color((int)(42+198*t),(int)(93+99*t),(int)(155-64*t));
    }
}
