/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import com.willwinder.universalgcodesender.gcode.DefaultCommandCreator;
import com.willwinder.universalgcodesender.model.*;
import com.willwinder.universalgcodesender.utils.GcodeStreamReader;
import com.willwinder.universalgcodesender.visualizer.GcodeViewParse;
import com.willwinder.universalgcodesender.visualizer.LineSegment;
import javax.swing.*;
import java.awt.*;
import java.awt.geom.*;
import java.awt.image.BufferedImage;
import java.io.File;
import java.util.*;
import java.util.List;

/** 2D preview of UGS's processed file. Not a toolpath generator or a limit checker. */
final class PcbToolpathPanel extends JPanel {
    record Segment(double x0,double y0,double x1,double y1,boolean rapid,int line){}
    record Geometry(List<Segment> segments,Set<Integer> uniqueLines,double minX,double minY,double maxX,double maxY){}
    private Geometry geometry;
    private String message="Ouvrir un NC pour afficher le parcours";
    private final Set<Integer> acknowledged=new HashSet<>();
    private boolean rapid;
    private Position tool;
    private BufferedImage cache;
    private int revision;
    private int painted=-1;
    private SwingWorker<Geometry,Void> loader;
    private long loadId;
    PcbToolpathPanel(){setBackground(PcbUi.FIELD);setMinimumSize(new Dimension(180,150));setFont(PcbUi.font(11,false));setToolTipText("Parcours programmé. Cyan : commande unique acquittée, pas nécessairement terminée physiquement.");}
    static Geometry read(File f)throws Exception{
        Set<Integer> unique=new HashSet<>(),duplicates=new HashSet<>();
        if(f.length()>30_000_000)throw new IllegalArgumentException("NC trop volumineux pour l’aperçu 2D ; utiliser le visualiseur UGS.");
        try(var r=new GcodeStreamReader(f,new DefaultCommandCreator())){
            if(r.getNumRows()>150000)throw new IllegalArgumentException("Plus de 150 000 lignes ; utiliser le visualiseur UGS.");
            while(r.getNumRowsRemaining()>0){int line=r.getNextCommand().getCommandNumber();if(!unique.add(line))duplicates.add(line);}
        }
        unique.removeAll(duplicates);
        List<Segment> result=new ArrayList<>();
        double minX=Double.POSITIVE_INFINITY,minY=minX,maxX=Double.NEGATIVE_INFINITY,maxY=maxX;
        try(var r=new GcodeStreamReader(f,new DefaultCommandCreator())){
            for(LineSegment segment:new GcodeViewParse().toObjFromReaderWithArcTolerance(r,.05,0)){
                if(segment.isRotation())continue;
                Position a=segment.getStart().getPositionIn(UnitUtils.Units.MM),b=segment.getEnd().getPositionIn(UnitUtils.Units.MM);
                double x=a.get(Axis.X),y=a.get(Axis.Y),xx=b.get(Axis.X),yy=b.get(Axis.Y);
                if(!Double.isFinite(x)||!Double.isFinite(y)||!Double.isFinite(xx)||!Double.isFinite(yy))continue;
                if(Math.abs(x)>1e6||Math.abs(y)>1e6||Math.abs(xx)>1e6||Math.abs(yy)>1e6)throw new IllegalArgumentException("Coordonnées hors plage de visualisation.");
                result.add(new Segment(x,y,xx,yy,segment.isFastTraverse(),segment.getLineNumber()));
                minX=Math.min(minX,Math.min(x,xx));minY=Math.min(minY,Math.min(y,yy));maxX=Math.max(maxX,Math.max(x,xx));maxY=Math.max(maxY,Math.max(y,yy));
                if(result.size()>300000)throw new IllegalArgumentException("Parcours trop complexe ; utiliser le visualiseur UGS.");
            }
        }
        if(result.isEmpty())throw new IllegalArgumentException("Aucun parcours XY visualisable.");
        return new Geometry(List.copyOf(result),Set.copyOf(unique),minX,minY,maxX,maxY);
    }
    void load(File f){long id=++loadId;if(loader!=null)loader.cancel(true);geometry=null;acknowledged.clear();message=f==null?"Ouvrir un NC pour afficher le parcours":"Lecture du fichier traité…";invalidateImage();
        if(f==null)return;
        loader=new SwingWorker<>(){
            protected Geometry doInBackground()throws Exception{return read(f);}
            protected void done(){if(id!=loadId||isCancelled())return;try{geometry=get();message="";}catch(Exception e){Throwable cause=e.getCause()==null?e:e.getCause();message="Aperçu indisponible : "+cause.getMessage();}invalidateImage();}
        };loader.execute();
    }
    /** Already compensated linear NC, without reapplying UGS's native autolevel. */
    void loadWorkshop(List<String> commands){
        ++loadId;if(loader!=null)loader.cancel(true);acknowledged.clear();
        List<Segment> segs=new ArrayList<>();Set<Integer> lines=new HashSet<>();
        double x=Double.NaN,y=Double.NaN,loX=Double.POSITIVE_INFINITY,loY=loX,hiX=Double.NEGATIVE_INFINITY,hiY=hiX;int n=0;
        var pattern=java.util.regex.Pattern.compile("([XY])(-?[0-9]+(?:\\.[0-9]+)?)");
        for(String c:commands){if(c.equals("G21 G90 G17 G94")||c.equals("G54"))continue;n++;
            if(!c.startsWith("G0 ")&&!c.startsWith("G1 "))continue;double xx=x,yy=y;var m=pattern.matcher(c);
            while(m.find()){if(m.group(1).equals("X"))xx=Double.parseDouble(m.group(2));else yy=Double.parseDouble(m.group(2));}
            if(!Double.isFinite(xx)||!Double.isFinite(yy))continue;
            if(!Double.isFinite(x)){x=xx;y=yy;}
            segs.add(new Segment(x,y,xx,yy,c.startsWith("G0 "),n));lines.add(n);
            loX=Math.min(loX,Math.min(x,xx));loY=Math.min(loY,Math.min(y,yy));hiX=Math.max(hiX,Math.max(x,xx));hiY=Math.max(hiY,Math.max(y,yy));x=xx;y=yy;
            if(segs.size()>300000){geometry=null;message="Parcours trop complexe";invalidateImage();return;}
        }
        geometry=segs.isEmpty()?null:new Geometry(List.copyOf(segs),Set.copyOf(lines),loX,loY,hiX,hiY);
        message="Parcours compensé prêt";invalidateImage();
    }
    void acknowledge(int line){if(acknowledged.size()<150000&&acknowledged.add(line))revision++;}
    void clearAcknowledged(){acknowledged.clear();invalidateImage();}
    void setRapid(boolean b){rapid=b;invalidateImage();}
    void setTool(Position p){tool=p;repaint();}
    void fit(){invalidateImage();}
    String dimensions(){Geometry m=geometry;return m==null?"—":String.format(Locale.FRANCE,"%.2f × %.2f mm",m.maxX-m.minX,m.maxY-m.minY);}
    private void invalidateImage(){revision++;repaint();}
    private record View(double scale,double cx,double cy,double mx,double my){
        double x(double v){return cx+(v-mx)*scale;}double y(double v){return cy-(v-my)*scale;}
    }
    private View view(Geometry m){double sx=Math.max(1,m.maxX-m.minX),sy=Math.max(1,m.maxY-m.minY);return new View(Math.max(.0001,Math.min(Math.max(1,getWidth()-62)/sx,Math.max(1,getHeight()-48)/sy)),getWidth()/2.0+8,getHeight()/2.0-2,(m.maxX+m.minX)/2,(m.maxY+m.minY)/2);}
    @Override protected void paintComponent(Graphics g0){
        super.paintComponent(g0);Graphics2D g=(Graphics2D)g0.create();try{
            g.setRenderingHint(RenderingHints.KEY_ANTIALIASING,RenderingHints.VALUE_ANTIALIAS_ON);
            Geometry m=geometry;
            if(m==null){g.setColor(PcbUi.MUTED);FontMetrics fm=g.getFontMetrics();String s=message==null?"Aperçu indisponible":message;
                while(s.length()>1&&fm.stringWidth(s)>getWidth()-15)s=s.substring(0,s.length()-1);g.drawString(s,Math.max(7,(getWidth()-fm.stringWidth(s))/2),getHeight()/2);return;}
            View v=view(m);
            if(cache==null||cache.getWidth()!=getWidth()||cache.getHeight()!=getHeight()||painted!=revision){
                if(getWidth()<1||getHeight()<1)return;
                cache=new BufferedImage(getWidth(),getHeight(),BufferedImage.TYPE_INT_RGB);
                Graphics2D b=cache.createGraphics();try{
                    b.setRenderingHint(RenderingHints.KEY_ANTIALIASING,RenderingHints.VALUE_ANTIALIAS_ON);b.setColor(PcbUi.FIELD);b.fillRect(0,0,getWidth(),getHeight());
                    b.setColor(new Color(32,55,74));b.fill(new Rectangle2D.Double(v.x(m.minX),v.y(m.maxY),Math.max(1,(m.maxX-m.minX)*v.scale),Math.max(1,(m.maxY-m.minY)*v.scale)));
                    b.setFont(PcbUi.font(9,false));double spacing=Math.pow(10,Math.floor(Math.log10(55/v.scale)));
                    if(spacing*v.scale<22)spacing*=5;
                    if(Double.isFinite(spacing)&&spacing>0){
                        for(double x=Math.ceil(m.minX/spacing)*spacing;x<=m.maxX+spacing*.01;x+=spacing){int px=(int)Math.round(v.x(x));b.setColor(PcbUi.BORDER);b.drawLine(px,(int)v.y(m.maxY),px,(int)v.y(m.minY));b.setColor(PcbUi.MUTED);b.drawString(fmt(x),px-5,Math.min(getHeight()-3,(int)v.y(m.minY)+13));}
                        for(double y=Math.ceil(m.minY/spacing)*spacing;y<=m.maxY+spacing*.01;y+=spacing){int py=(int)Math.round(v.y(y));b.setColor(PcbUi.BORDER);b.drawLine((int)v.x(m.minX),py,(int)v.x(m.maxX),py);b.setColor(PcbUi.MUTED);b.drawString(fmt(y),Math.max(2,(int)v.x(m.minX)-31),py+3);}
                    }
                    b.setStroke(new BasicStroke(1.2f,BasicStroke.CAP_ROUND,BasicStroke.JOIN_ROUND));
                    for(Segment p:m.segments){if(p.rapid&&!rapid)continue;
                        b.setColor(p.rapid?PcbUi.BORDER.brighter():m.uniqueLines.contains(p.line)&&acknowledged.contains(p.line)?PcbUi.CYAN:new Color(126,148,169));
                        double x=v.x(p.x0),y=v.y(p.y0),xx=v.x(p.x1),yy=v.y(p.y1);
                        if(Math.abs(x-xx)<.25&&Math.abs(y-yy)<.25)b.fill(new Ellipse2D.Double(x-1,y-1,2,2));else b.draw(new Line2D.Double(x,y,xx,yy));
                    }
                }finally{b.dispose();}painted=revision;
            }
            g.drawImage(cache,0,0,null);
            if(tool!=null){Position p=tool.getPositionIn(UnitUtils.Units.MM);double x=v.x(p.get(Axis.X)),y=v.y(p.get(Axis.Y));if(Double.isFinite(x)&&Double.isFinite(y)&&x>=0&&y>=0&&x<getWidth()&&y<getHeight()){
                g.setColor(PcbUi.GOLD);g.setStroke(new BasicStroke(1.3f));g.draw(new Ellipse2D.Double(x-5,y-5,10,10));g.draw(new Line2D.Double(x-9,y,x+9,y));g.draw(new Line2D.Double(x,y-9,x,y+9));
            }}
        }finally{g.dispose();}
    }
    private static String fmt(double v){return String.format(Locale.ROOT,"%.3g",v);}
}
