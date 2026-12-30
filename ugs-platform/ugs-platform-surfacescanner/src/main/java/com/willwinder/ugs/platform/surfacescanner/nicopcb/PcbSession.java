/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import java.util.Arrays;
import java.util.Objects;
import java.util.List;

/** A saved grid, expressed in the work coordinate frame. Never means a live machine is referenced. */
public final class PcbSession {
    private static final double EPS = 1e-7;
    private final PcbHeightMap map;
    private final double[] offset, travel;
    private final boolean simulated;
    private final String programDigest;
    private final double lastDepth, top, bottom, referenceFinal;
    private final double[] referenceSamples;
    private final PcbEdgeMap edgeMap;

    public PcbSession(PcbHeightMap map, double[] offset, double[] travel,
                      double top, double bottom, boolean simulated, String programDigest,
                      double[] referenceSamples, double referenceFinal, double lastDepth) {
        this(map,offset,travel,top,bottom,simulated,programDigest,referenceSamples,referenceFinal,lastDepth,List.of());
    }
    public PcbSession(PcbHeightMap map,double[] offset,double[] travel,double top,double bottom,
                      boolean simulated,String programDigest,double[] referenceSamples,double referenceFinal,
                      double lastDepth,List<PcbHeightMap.Point> perimeter) {
        this.map = Objects.requireNonNull(map, "Map required");
        this.offset = vector(offset);
        this.travel = vector(travel);
        for (double t : this.travel) require(t > 0 && t <= 1000, "Invalid machine travel");
        require(Double.isFinite(top) && Double.isFinite(bottom)
                && top > map.maxHeight() + .5 && bottom < map.minHeight() - .02,
                "Probe range does not enclose the surface");
        double[] samples = vector(referenceSamples);
        Arrays.sort(samples);
        double first = map.height(map.minX(),map.minY());
        require(samples[2]-samples[0] <= .010+EPS && Math.abs(samples[1]-first) <= .001+EPS
                && Double.isFinite(referenceFinal) && Math.abs(referenceFinal-first) <= .010+EPS,
                "Reference measurements not validated");
        require(Double.isFinite(lastDepth) && lastDepth>=0 && lastDepth<=.1,"Invalid previous depth");
        require(programDigest == null || programDigest.matches("[a-f0-9]{64}"),"Invalid program digest");
        this.simulated = simulated;
        this.programDigest = programDigest;
        this.lastDepth = lastDepth;
        this.top=top;this.bottom=bottom;this.referenceSamples=referenceSamples.clone();this.referenceFinal=referenceFinal;
        for (double x : map.xCoordinates()) for (double y : map.yCoordinates())
            checkWork(x,y,map.height(x,y));
        this.edgeMap=perimeter.isEmpty()?null:new PcbEdgeMap(perimeter,this);
    }

    static void require(boolean valid,String message) {
        if(!valid) throw new IllegalArgumentException(message);
    }
    private static double[] vector(double[] a) {
        require(a!=null && a.length==3 && Arrays.stream(a).allMatch(Double::isFinite),"Invalid XYZ/reference values");
        return a.clone();
    }
    public void checkWork(double x,double y,double z) {
        double[] coord={x,y,z};
        for(int i=0;i<3;i++) {
            double p=coord[i]+offset[i];
            require(Double.isFinite(p) && p>=-travel[i]+.2-EPS && p<=-.2+EPS,
                    "Outside stored machine travel: "+"XYZ".charAt(i));
        }
    }
    public void validateProgram(PcbIsolationProgram program) {
        if(programDigest!=null) require(programDigest.equals(program.digest()),"Original NC digest differs from the saved map");
        else require(Math.abs(program.minX()-map.minX())<=1e-6 && Math.abs(program.maxX()-map.maxX())<=1e-6
                && Math.abs(program.minY()-map.minY())<=1e-6 && Math.abs(program.maxY()-map.maxY())<=1e-6,
                "NC bounds differ from the legacy map");
        map.height(program.minX(),program.minY()); map.height(program.maxX(),program.maxY());
    }
    public PcbHeightMap map() { return map; }
    public double[] offset() { return offset.clone(); }
    public double[] travel() { return travel.clone(); }
    public boolean simulated() { return simulated; }
    public double lastDepth() { return lastDepth; }
    PcbEdgeMap edgeMap(){return edgeMap;}
    double top(){return top;} double bottom(){return bottom;}
    double[] referenceSamples(){return referenceSamples.clone();} double referenceFinal(){return referenceFinal;}
    String programDigest(){return programDigest;}
    List<PcbHeightMap.Point> perimeter(){return edgeMap==null?List.of():edgeMap.nodes();}
    PcbSession with(double[] off,double depth,List<PcbHeightMap.Point> edge){
        return new PcbSession(map,off,travel,top,bottom,simulated,programDigest,referenceSamples,referenceFinal,depth,edge);
    }
    public boolean hasProgramDigest() { return programDigest!=null; }
}
