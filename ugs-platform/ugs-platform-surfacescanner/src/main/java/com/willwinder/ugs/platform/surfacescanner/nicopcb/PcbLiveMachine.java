/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import java.util.Map;

/** Narrow synchronous contract; implementation exclusively uses the UGS controller. */
interface PcbLiveMachine extends AutoCloseable {
    record Status(String state,double[] machine,double[] offset,String pins,double spindle){
        double[] work(){return new double[]{machine[0]-offset[0],machine[1]-offset[1],machine[2]-offset[2]};}
    }
    record Reply(Status status,double[] contact){}
    Map<String,Double> settings();
    Status status()throws Exception;
    // Commands are acknowledged, then return a fresh status (not necessarily Idle).
    Reply command(String text,double seconds,boolean probing,boolean drillingZ)throws Exception;
    void checkpoint()throws Exception;
    void abort();
    void close();
}
