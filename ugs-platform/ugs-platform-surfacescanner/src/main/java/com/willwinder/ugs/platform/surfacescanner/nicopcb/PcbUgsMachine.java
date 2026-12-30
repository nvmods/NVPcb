/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import com.willwinder.universalgcodesender.*;
import com.willwinder.universalgcodesender.listeners.*;
import com.willwinder.universalgcodesender.model.*;
import com.willwinder.universalgcodesender.types.GcodeCommand;
import java.util.*;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.Consumer;

/** Listener correlates exact immediate command identity, real PRB:1 and fresh status. */
final class PcbUgsMachine implements PcbLiveMachine,ControllerListener {
    private final AbstractController controller;
    private final BackendAPI backend;
    private final AtomicBoolean cancelled;
    private final Consumer<String> log;
    private volatile ControllerStatus latest;
    private volatile long seq, lastStatus;
    private volatile GcodeCommand expected,completed;
    private volatile double[] hit;
    private volatile String fault="";
    private volatile boolean active,probing,drillingZ;
    private volatile boolean sent;
    boolean didSend(){return sent;}
    private long transientSince;
    PcbUgsMachine(BackendAPI backend,AtomicBoolean cancelled,Consumer<String> log)throws Exception{
        this.backend=backend;this.cancelled=cancelled;this.log=log;
        if(!(backend.getController() instanceof GrblController g))throw new IllegalStateException("GRBL requis");
        controller=g;controller.reserveWorkshop();
        try{if(!controller.getStatusUpdatesEnabled())throw new IllegalStateException("Activer les rapports de position UGS");
            controller.addListener(this);latest=controller.getControllerStatus();lastStatus=System.nanoTime();
        }catch(Exception e){controller.releaseWorkshop();throw e;}
    }
    @Override public Map<String,Double> settings(){
        Map<String,Double> result=new TreeMap<>();
        for(int k:new int[]{0,1,2,3,4,5,6,10,11,12,13,20,21,22,23,24,25,26,27,30,31,32,100,101,102,110,111,112,120,121,122,130,131,132}){
            var v=controller.getFirmwareSettings().getSetting("$"+k);if(v.isEmpty())throw new IllegalStateException("Réglage $"+k+" absent");
            result.put(""+k,Double.parseDouble(v.get().getValue()));
        }return result;
    }
    @Override public Status status()throws Exception{
        checkpoint();long start=seq,deadline=System.nanoTime()+5_000_000_000L;
        while(seq==start){checkpoint();if(System.nanoTime()>deadline)throw new IllegalStateException("GRBL : aucun nouveau rapport de position");Thread.sleep(15);}
        checkpoint();return snapshot(latest);
    }
    static double[] xyz(Position p){
        if(p==null)throw new IllegalStateException("Position GRBL absente");p=p.getPositionIn(UnitUtils.Units.MM);
        double[] r={p.get(Axis.X),p.get(Axis.Y),p.get(Axis.Z)};
        for(double x:r)if(!Double.isFinite(x))throw new IllegalStateException("Position GRBL non finie");return r;
    }
    static Status snapshot(ControllerStatus s){
        double[] m=xyz(s.getMachineCoord()),w=xyz(s.getWorkCoord()),off={m[0]-w[0],m[1]-w[1],m[2]-w[2]};
        var p=s.getEnabledPins();String pins="";
        if(p!=null){if(p.x()||p.x0()||p.x1())pins+="X";if(p.y()||p.y0()||p.y1())pins+="Y";if(p.z()||p.z0()||p.z1())pins+="Z";if(p.probe())pins+="P";if(p.door()||p.hold()||p.softReset()||p.eStop())pins+="!";}
        Double rpm=s.getSpindleSpeed();if(rpm==null||!Double.isFinite(rpm))throw new IllegalStateException("FS absent");
        return new Status(s.getState().name(),m,off,pins,rpm);
    }
    @Override public void checkpoint()throws Exception{
        if(cancelled.get())throw new InterruptedException("Arrêt demandé");
        if(!backend.isConnected()||backend.getController()!=controller||!controller.isCommOpen())throw new IllegalStateException("Connexion perdue");
        if(!fault.isEmpty())throw new IllegalStateException(fault);
        if(active&&System.nanoTime()-lastStatus>5_000_000_000L)throw new IllegalStateException("Rapports GRBL perdus");
    }
    @Override public Reply command(String text,double seconds,boolean probe,boolean drill)throws Exception{
        checkpoint();expected=controller.createCommand(text);completed=null;hit=null;probing=probe||text.startsWith("G0 Z")&&latest!=null&&latest.getEnabledPins()!=null&&latest.getEnabledPins().probe();drillingZ=drill;transientSince=0;active=true;
        log.accept("> "+text);
        try{
            if(!text.equals("G21 G90 G17 G94 G54")&&!text.equals("M5"))sent=true;controller.sendCommandImmediately(expected);
            long deadline=System.nanoTime()+(long)(seconds*1e9);
            while(completed==null){checkpoint();if(System.nanoTime()>deadline)throw new IllegalStateException("Délai acquittement : "+text);Thread.sleep(15);}
            checkpoint();if(!completed.isOk()||completed.isError())throw new IllegalStateException("GRBL : "+completed.getResponse());
            log.accept("< ok ["+text+"]");
            Status s=status();
            while(drill&&(!s.state().equals("IDLE")||!s.pins().isEmpty()&&s.pins().matches("[XY]+")&&settings().get("21")==0)){checkpoint();if(System.nanoTime()>deadline)throw new IllegalStateException("Perçage : Idle non confirmé");s=status();}
            if(probe&&hit==null)throw new IllegalStateException("PRB:1 absent");
            return new Reply(s,hit==null?null:hit.clone());
        }finally{active=false;probing=false;drillingZ=false;expected=null;}
    }
    @Override public void statusStringListener(ControllerStatus s){
        latest=s;lastStatus=System.nanoTime();seq++;
        if(!active)return;
        try{
            var st=snapshot(s);String p=st.pins();boolean homing=expected!=null&&expected.getCommandString().equals("$H");
            if(st.state().equals("ALARM")&&!homing||Set.of("DOOR","HOLD","CHECK","SLEEP","DISCONNECTED").contains(st.state()))fault="État GRBL : "+st.state();
            if(homing)return;
            if(p.contains("!")||p.contains("P")&&!probing)fault="Entrée active : "+p;
            if(p.matches(".*[XYZ].*")){
                if(drillingZ&&settings().get("21")==1){/* GRBL hard limits handle XYZ. */}
                else if(drillingZ&&p.matches("[XY]+")&&settings().get("21")==0){
                    if(transientSince==0)transientSince=System.nanoTime();else if(System.nanoTime()-transientSince>300_000_000L)fault="Fin de course persistante : "+p;
                }else fault="Fin de course : "+p;
            }else transientSince=0;
        }catch(Exception e){fault=e.getMessage();}
    }
    @Override public void commandComplete(GcodeCommand cmd){if(expected!=null&&expected.getId()==cmd.getId())completed=cmd;}
    @Override public void probeCoordinates(Position p){if(active&&probing){if(hit!=null)fault="Plusieurs PRB inattendus";else hit=xyz(p);}}
    @Override public void receivedAlarm(Alarm a){fault="Alarme GRBL : "+a;}
    @Override public void streamCanceled(){fault="Annulation externe";}
    @Override public void streamStarted(){fault="Flux UGS concurrent";}
    @Override public void commandSent(GcodeCommand c){if(active&&(expected==null||expected.getId()!=c.getId()))fault="Commande concurrente : "+c.getCommandString();}
    @Override public void commandSkipped(GcodeCommand c){if(expected!=null&&expected.getId()==c.getId())fault="Commande ignorée";}
    @Override public void streamPaused(){}
    @Override public void streamResumed(){}
    @Override public void streamComplete(){}
    @Override public void abort(){try{controller.issueSoftReset();}catch(Exception e){log.accept("Reset logiciel non confirmé : "+e.getMessage());}}
    @Override public void close(){controller.removeListener(this);controller.releaseWorkshop();}
}
