/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

/** Read the NicoPCB R10.4 schema 1 format. No session is promoted to a live machine state. */
public final class PcbSessionReader {
    private PcbSessionReader() {}
    public static PcbSession read(Path path) throws IOException {
        PcbSession.require(Files.size(path)<=1_000_000,"Map exceeds 1 MB");
        try (var in=Files.newInputStream(path)) {
            byte[] data=in.readNBytes(1_000_001);
            PcbSession.require(data.length<=1_000_000,"Map exceeds 1 MB");
            return readJson(new String(data, StandardCharsets.UTF_8));
        }
    }
    public static PcbSession readJson(String text) {
        JsonObject obj = JsonParser.parseString(text).getAsJsonObject();
        PcbSession.require(num(obj.get("schema"))==1,"Unsupported map schema");
        double[] x=values(array(obj.get("x"))),y=values(array(obj.get("y")));
        JsonArray rows=array(obj.get("z"));
        PcbSession.require(rows.size()==y.length,"Incomplete Z matrix");
        double[][] z=new double[rows.size()][];
        for(int j=0;j<rows.size();j++) z[j]=values(array(rows.get(j)));
        // Interrupted/recovery sessions are retained in R10.4; R01 has no live recovery yet.
        for(String flag:new String[]{"outline_done","interrupted"})
            if(obj.has(flag)) PcbSession.require(!bool(obj.get(flag)),"Session closed or interrupted: "+flag);
        for(String key:new String[]{"recovery_drill","recovery_outline"}) {
            JsonElement value=obj.get(key);
            if(value!=null && !value.isJsonNull())
                PcbSession.require(value.isJsonPrimitive() && ((value.getAsJsonPrimitive().isString() && value.getAsString().isEmpty())
                        || (value.getAsJsonPrimitive().isBoolean() && !value.getAsBoolean())),"Recovery session not supported yet: "+key);
        }
        String digest=null;
        if(obj.has("program_digest")) {
            JsonElement d=obj.get("program_digest");
            PcbSession.require(d.isJsonPrimitive() && d.getAsJsonPrimitive().isString(),"Invalid digest");
            digest=d.getAsString();
        }
        List<PcbHeightMap.Point> perimeter=new ArrayList<>();
        if(obj.has("edge_map")&&!obj.get("edge_map").isJsonNull()){
            JsonArray edge=array(obj.get("edge_map"));
            PcbSession.require(edge.size()<=100,"Too many edge nodes");
            for(JsonElement point:edge){
                double[] p=values(array(point));
                PcbSession.require(p.length==3,"Invalid edge point");
                perimeter.add(new PcbHeightMap.Point(p[0],p[1],p[2]));
            }
        }
        return new PcbSession(new PcbHeightMap(x,y,z),values(array(obj.get("offset"))),values(array(obj.get("travel"))),
                num(obj.get("top")),num(obj.get("bottom")),bool(obj.get("simulated")),digest,
                values(array(obj.get("reference_samples"))),num(obj.get("reference_final")),
                obj.has("last_depth")?num(obj.get("last_depth")):0,perimeter);
    }
    private static JsonArray array(JsonElement e) {
        PcbSession.require(e!=null && e.isJsonArray(),"Missing or invalid array");return e.getAsJsonArray();
    }
    private static double[] values(JsonArray a) {
        PcbSession.require(a.size()<=25,"Too many values");double[] out=new double[a.size()];
        for(int i=0;i<out.length;i++) out[i]=num(a.get(i));return out;
    }
    private static double num(JsonElement e) {
        PcbSession.require(e!=null && e.isJsonPrimitive() && e.getAsJsonPrimitive().isNumber(),"Missing or invalid number");
        double v=e.getAsDouble();PcbSession.require(Double.isFinite(v),"Non-finite number");return v;
    }
    private static boolean bool(JsonElement e) {
        PcbSession.require(e!=null && e.isJsonPrimitive() && e.getAsJsonPrimitive().isBoolean(),"Missing or invalid boolean");
        return e.getAsBoolean();
    }
}
