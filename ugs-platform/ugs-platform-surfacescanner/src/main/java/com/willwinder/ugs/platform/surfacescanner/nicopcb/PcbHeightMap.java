/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.TreeSet;

/** Offline geometry only. All positions are in mm in G54; no controller I/O. */
public final class PcbHeightMap {
    private static final double EPS = 1e-7;
    private final double[] xs, ys;
    private final double[][] zs;

    public record Point(double x, double y, double z) {}

    public PcbHeightMap(double[] xs, double[] ys, double[][] zs) {
        this.xs = axis(xs); this.ys = axis(ys);
        require(zs != null && zs.length == ys.length, "Incomplete map");
        this.zs = new double[ys.length][];
        double lo = Double.POSITIVE_INFINITY, hi = Double.NEGATIVE_INFINITY;
        for (int j = 0; j < ys.length; j++) {
            require(zs[j] != null && zs[j].length == xs.length, "Incomplete row");
            this.zs[j] = zs[j].clone();
            for (int i = 0; i < xs.length; i++) {
                double z = this.zs[j][i];
                require(Double.isFinite(z) && Math.abs(z) <= 1, "Invalid Z");
                if (i > 0) require(Math.abs(z-this.zs[j][i-1]) <= .5+EPS, "Adjacent Z jump");
                if (j > 0) require(Math.abs(z-this.zs[j-1][i]) <= .5+EPS, "Adjacent Z jump");
                lo = Math.min(lo,z); hi = Math.max(hi,z);
            }
        }
        require(hi-lo <= 1+EPS, "Excessive height variation");
    }

    private static double[] axis(double[] a) {
        require(a != null && a.length >= 2 && a.length <= 25, "Grid size");
        double[] r = a.clone();
        for(int i=0;i<r.length;i++) {
            require(Double.isFinite(r[i]), "Invalid axis coordinate");
            if(i>0) require(r[i]>r[i-1] && r[i]-r[i-1]<=15+EPS, "Grid order or spacing");
        }
        return r;
    }
    private static void require(boolean ok,String message) {
        if(!ok) throw new IllegalArgumentException(message);
    }
    private static int bracket(double[] a,double p) {
        require(Double.isFinite(p) && p>=a[0]-EPS && p<=a[a.length-1]+EPS,"Outside measured area");
        int i=Arrays.binarySearch(a,p);
        return i>=0 ? Math.min(i,a.length-2) : Math.max(0,Math.min(a.length-2,-i-2));
    }
    public double minX() { return xs[0]; }
    public double maxX() { return xs[xs.length - 1]; }
    public double minY() { return ys[0]; }
    public double maxY() { return ys[ys.length - 1]; }
    public int columns() { return xs.length; }
    public int rows() { return ys.length; }
    public double minHeight() { return Arrays.stream(zs).flatMapToDouble(Arrays::stream).min().orElseThrow(); }
    public double maxHeight() { return Arrays.stream(zs).flatMapToDouble(Arrays::stream).max().orElseThrow(); }
    public double[] xCoordinates() { return xs.clone(); }
    public double[] yCoordinates() { return ys.clone(); }
    public double height(double x,double y) {
        int i=bracket(xs,x),j=bracket(ys,y);
        double u=Math.max(0,Math.min(1,(x-xs[i])/(xs[i+1]-xs[i])));
        double v=Math.max(0,Math.min(1,(y-ys[j])/(ys[j+1]-ys[j])));
        return (1-v)*((1-u)*zs[j][i]+u*zs[j][i+1])+v*((1-u)*zs[j+1][i]+u*zs[j+1][i+1]);
    }
    /** Split at grid boundaries, <=0.5 mm XY, and <=0.8 micron chord error. */
    public List<Point> compensatedSegment(double x0,double y0,double x1,double y1,double depth) {
        require(Double.isFinite(depth)&&depth>=.005&&depth<=.1,"Isolation depth");
        height(x0,y0);height(x1,y1);
        double dx=x1-x0,dy=y1-y0;
        int n=Math.max(1,(int)Math.ceil(Math.hypot(dx,dy)/.5));
        TreeSet<Double> ts=new TreeSet<>();
        for(int i=1;i<=n;i++) ts.add((double)i/n);
        boundaries(ts,xs,x0,dx);boundaries(ts,ys,y0,dy);
        List<Point> points=new ArrayList<>();double last=0;
        for(double t:ts){ split(points,x0,y0,dx,dy,last,t,depth,0);last=t; }
        return List.copyOf(points);
    }
    private static void boundaries(TreeSet<Double> ts,double[] axis,double p,double d) {
        if(Math.abs(d)>EPS) for(double v:axis){double t=(v-p)/d;if(t>EPS&&t<1-EPS)ts.add(t);}
    }
    private Point at(double x0,double y0,double dx,double dy,double t,double depth) {
        double x=x0+dx*t,y=y0+dy*t; return new Point(x,y,height(x,y)-depth);
    }
    private void split(List<Point> out,double x,double y,double dx,double dy,double a,double b,double depth,int level) {
        Point p=at(x,y,dx,dy,a,depth),q=at(x,y,dx,dy,b,depth);
        double m=(a+b)/2;Point mid=at(x,y,dx,dy,m,depth);
        if(Math.abs(mid.z()-(p.z()+q.z())/2)>.0008){
            require(level<16,"Excessive curvature");
            split(out,x,y,dx,dy,a,m,depth,level+1);split(out,x,y,dx,dy,m,b,depth,level+1);
        }else out.add(q);
    }
    public static List<Double> depthPlan(double previous,double finalDepth,double increment) {
        require(Double.isFinite(previous)&&Double.isFinite(finalDepth)&&Double.isFinite(increment)
            && previous>=0 && finalDepth>=.005 && finalDepth<=.1 && finalDepth>previous+EPS
            && increment>=.005 && increment<=.03,"Invalid depth plan");
        List<Double> depths=new ArrayList<>();
        while(previous<finalDepth-EPS){
            double next=Math.min(finalDepth,Math.round((previous+increment)*10000.0)/10000.0);
            require(next>previous+EPS && depths.size()<25,"Invalid increment");
            depths.add(next);previous=next;
        }
        return List.copyOf(depths);
    }
}
