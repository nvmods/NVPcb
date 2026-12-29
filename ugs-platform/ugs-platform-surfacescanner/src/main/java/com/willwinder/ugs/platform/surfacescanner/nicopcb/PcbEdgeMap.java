/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import java.util.*;

/** Ordered rectangular perimeter from R10.4; no extrapolation into the interior. */
final class PcbEdgeMap {
    private static final double EPS=1e-6;
    private final List<PcbHeightMap.Point> nodes;
    final double minX,maxX,minY,maxY,minZ,maxZ;
    PcbEdgeMap(List<PcbHeightMap.Point> points,PcbSession session){
        nodes=List.copyOf(points);PcbSession.require(nodes.size()>=4&&nodes.size()<=100,"Invalid contour map size");
        minX=nodes.stream().mapToDouble(PcbHeightMap.Point::x).min().orElseThrow();
        maxX=nodes.stream().mapToDouble(PcbHeightMap.Point::x).max().orElseThrow();
        minY=nodes.stream().mapToDouble(PcbHeightMap.Point::y).min().orElseThrow();
        maxY=nodes.stream().mapToDouble(PcbHeightMap.Point::y).max().orElseThrow();
        minZ=nodes.stream().mapToDouble(PcbHeightMap.Point::z).min().orElseThrow();
        maxZ=nodes.stream().mapToDouble(PcbHeightMap.Point::z).max().orElseThrow();
        PcbSession.require(maxX-minX>EPS&&maxY-minY>EPS,"Invalid contour dimensions");
        PcbSession.require(Math.max(maxZ,session.map().maxHeight())-Math.min(minZ,session.map().minHeight())<=1+EPS,"Contour height variation");
        double last=-1,perimeter=2*(maxX-minX+maxY-minY);
        for(int i=0;i<nodes.size();i++){
            var a=nodes.get(i);var b=nodes.get((i+1)%nodes.size());
            double t=parameter(a.x(),a.y());
            PcbSession.require(i==0?Math.abs(t)<EPS:t>last+EPS,"Contour nodes must be in perimeter order from lower-left");
            last=t;
            session.checkWork(a.x(),a.y(),a.z());
            PcbSession.require(Math.abs(a.z())<=1&&Math.abs(a.z()-b.z())<=.5+EPS,"Contour Z invalid");
            PcbSession.require(Math.hypot(a.x()-b.x(),a.y()-b.y())<=15+EPS,"Contour spacing exceeds 15 mm");
            PcbSession.require(Math.abs(a.x()-b.x())<EPS||Math.abs(a.y()-b.y())<EPS,"Contour corner missing");
        }
        PcbSession.require(perimeter-last<=15+EPS,"Contour not closed");
    }
    private double parameter(double x,double y){
        PcbSession.require(Double.isFinite(x)&&Double.isFinite(y)&&x>=minX-EPS&&x<=maxX+EPS&&y>=minY-EPS&&y<=maxY+EPS,"Outside measured contour");
        double w=maxX-minX,h=maxY-minY;
        if(Math.abs(y-minY)<EPS)return x-minX;
        if(Math.abs(x-maxX)<EPS)return w+y-minY;
        if(Math.abs(y-maxY)<EPS)return w+h+maxX-x;
        if(Math.abs(x-minX)<EPS)return 2*w+h+maxY-y;
        throw new IllegalArgumentException("Outside measured contour");
    }
    double height(double x,double y){
        parameter(x,y);
        for(int i=0;i<nodes.size();i++){
            var a=nodes.get(i);var b=nodes.get((i+1)%nodes.size());
            double dx=b.x()-a.x(),dy=b.y()-a.y();
            double q=Math.abs(dx)>EPS?(x-a.x())/dx:(y-a.y())/dy;
            if(q>=-EPS&&q<=1+EPS&&Math.abs(a.x()+q*dx-x)<=EPS&&Math.abs(a.y()+q*dy-y)<=EPS)
                return a.z()+Math.max(0,Math.min(1,q))*(b.z()-a.z());
        }
        throw new IllegalArgumentException("Contour point not measured");
    }
    List<PcbHeightMap.Point> nodes(){return nodes;}
}
