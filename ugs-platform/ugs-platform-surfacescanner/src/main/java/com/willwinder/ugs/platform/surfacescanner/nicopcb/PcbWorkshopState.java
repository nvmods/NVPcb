/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import com.google.gson.*;
import java.nio.file.*;
import java.util.*;
import java.io.IOException;

/** Durable PCB state, never a proof of live registration. Written before cutting. */
final class PcbWorkshopState {
    PcbSession grid;
    String pendingMode="",pendingDigest="";
    boolean outlineDone;
    String savedTool="";
    final Set<String> completed=new HashSet<>();
    final List<PcbHeightMap.Point> holes=new ArrayList<>();
    final Map<String,Double> settings=new TreeMap<>();
    PcbWorkshopState(PcbSession grid){this.grid=Objects.requireNonNull(grid);}
    boolean pending(){return !pendingMode.isEmpty();}
    static PcbWorkshopState read(Path file)throws IOException{
        PcbSession.require(Files.size(file)<=1_000_000,"Carte trop grande");
        JsonObject data=JsonParser.parseString(Files.readString(file)).getAsJsonObject();
        JsonObject clean=data.deepCopy();
        for(String flag:List.of("outline_done","interrupted","recovery_drill","recovery_outline"))clean.remove(flag);
        PcbWorkshopState state=new PcbWorkshopState(PcbSessionReader.readJson(clean.toString()));
        state.outlineDone=data.has("outline_done")&&data.get("outline_done").getAsBoolean();
        if(data.has("interrupted")&&data.get("interrupted").getAsBoolean()){
            state.pendingMode="unknown";
            if(data.has("interrupted_job")&&data.get("interrupted_job").isJsonObject()){
                var tag=data.getAsJsonObject("interrupted_job");state.pendingMode=tag.get("mode").getAsString();state.pendingDigest=tag.get("digest").getAsString();
            }
        }
        for(String mode:List.of("drill","outline"))if(data.has("recovery_"+mode)&&!data.get("recovery_"+mode).isJsonNull()&&data.get("recovery_"+mode).isJsonPrimitive()&&data.get("recovery_"+mode).getAsJsonPrimitive().isString()&&!data.get("recovery_"+mode).getAsString().isBlank()){state.pendingMode=mode;state.pendingDigest=data.get("recovery_"+mode).getAsString();}
        if(data.has("saved_tool"))state.savedTool=data.get("saved_tool").getAsString();
        if(data.has("done_finish"))for(var e:data.getAsJsonArray("done_finish"))state.completed.add(e.getAsString());
        if(data.has("completed"))for(var e:data.getAsJsonArray("completed"))state.completed.add(e.getAsString());
        if(data.has("drilled_points"))for(var e:data.getAsJsonArray("drilled_points")){
            var p=e.getAsJsonArray();PcbSession.require(p.size()==2&&state.holes.size()<100000,"Historique trous invalide");
            double x=p.get(0).getAsDouble(),y=p.get(1).getAsDouble();PcbSession.require(Double.isFinite(x)&&Double.isFinite(y),"Trou invalide");state.holes.add(new PcbHeightMap.Point(x,y,0));
        }
        if(data.has("settings"))for(var e:data.getAsJsonObject("settings").entrySet())state.settings.put(e.getKey().replace("$",""),e.getValue().getAsDouble());
        return state;
    }
    void save(Path path)throws IOException{
        var g=grid;var m=g.map();var gson=new GsonBuilder().setPrettyPrinting().create();var j=new JsonObject();
        j.addProperty("schema",1);j.add("x",gson.toJsonTree(m.xCoordinates()));j.add("y",gson.toJsonTree(m.yCoordinates()));
        double[][] z=new double[m.rows()][m.columns()];double[] x=m.xCoordinates(),y=m.yCoordinates();
        for(int i=0;i<y.length;i++)for(int k=0;k<x.length;k++)z[i][k]=m.height(x[k],y[i]);
        j.add("z",gson.toJsonTree(z));j.add("offset",gson.toJsonTree(g.offset()));j.add("travel",gson.toJsonTree(g.travel()));
        j.addProperty("top",g.top());j.addProperty("bottom",g.bottom());j.addProperty("simulated",g.simulated());
        if(g.hasProgramDigest())j.addProperty("program_digest",g.programDigest());j.add("reference_samples",gson.toJsonTree(g.referenceSamples()));j.addProperty("reference_final",g.referenceFinal());j.addProperty("last_depth",g.lastDepth());
        j.add("edge_map",gson.toJsonTree(g.perimeter().stream().map(p->new double[]{p.x(),p.y(),p.z()}).toList()));
        j.add("drilled_points",gson.toJsonTree(holes.stream().map(p->new double[]{p.x(),p.y()}).toList()));j.add("completed",gson.toJsonTree(completed));j.add("settings",gson.toJsonTree(settings));
        j.addProperty("saved_tool",savedTool);j.add("done_finish",gson.toJsonTree(completed));j.addProperty("outline_done",outlineDone);j.addProperty("interrupted",pending());
        if(pending()){var tag=new JsonObject();tag.addProperty("mode",pendingMode);tag.addProperty("digest",pendingDigest);j.add("interrupted_job",tag);}
        Path dest=path.toAbsolutePath();Files.createDirectories(dest.getParent());Path tmp=Files.createTempFile(dest.getParent(),"nvpcb-", ".tmp");
        try{Files.writeString(tmp,gson.toJson(j));try(var channel=java.nio.channels.FileChannel.open(tmp,StandardOpenOption.WRITE)){channel.force(true);}Files.move(tmp,dest,StandardCopyOption.REPLACE_EXISTING,StandardCopyOption.ATOMIC_MOVE);}
        finally{Files.deleteIfExists(tmp);}
    }
    void checkUsable(PcbIsolationProgram p){
        PcbSession.require(!outlineDone&&!grid.simulated(),"Carte clôturée / simulée : usiner une nouvelle plaque");grid.validateProgram(p);
    }
    void checkJob(String mode,String digest,boolean recovery){
        if(pending())PcbSession.require(recovery&&pendingMode.equals(mode)&&pendingDigest.equals(digest)&&(mode.equals("drill")||mode.equals("outline")),"Interruption : seule la reprise identifiée est permise");
        else PcbSession.require(!recovery,"Aucune interruption identifiée");
    }
}
