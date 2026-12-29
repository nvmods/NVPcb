/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.designer.io;

import java.io.IOException;
import java.nio.file.*;
import java.util.Locale;
import java.util.regex.*;

/**
 * The existing ExcellonReader handles KiCad absolute decimal coordinates; do not silently
 * interpret implied-decimal or incremental drill files as millimetres. This check is applied
 * by the direct PCB import, without changing historical generic Designer behavior.
 */
public final class PcbImportPreflight {
    private static final Pattern XY=Pattern.compile("^(?:G0[01]|G[01])?X([+-]?[0-9]+(?:\\.[0-9]*)?)Y([+-]?[0-9]+(?:\\.[0-9]*)?)$");
    private static final Pattern TOOL=Pattern.compile("^T[0-9]+(?:C[0-9]+(?:\\.[0-9]*)?)?$");
    private PcbImportPreflight(){}
    public static void check(Path path) throws IOException{
        String name=path.getFileName().toString().toLowerCase(Locale.ROOT);
        if(name.endsWith(".drl")||name.endsWith(".xln")||name.endsWith(".exc"))checkExcellon(Files.readString(path));
    }
    public static void checkExcellon(String contents){
        boolean hasUnits=false,decimalFormat=false,toolSelected=false,hasCoordinates=false;
        for(String raw:contents.split("\\R")){
            String line=raw.strip().toUpperCase(Locale.ROOT);
            if(line.startsWith(";")||line.startsWith("#")){
                if(line.contains("FORMAT")&&line.contains("DECIMAL")&&line.contains("ABSOLUTE"))decimalFormat=true;
                continue;
            }
            if(line.isEmpty())continue;
            if(line.equals("METRIC")||line.equals("INCH")){hasUnits=true;continue;}
            if(line.startsWith("METRIC,")||line.startsWith("INCH,")||line.contains("G91")||line.startsWith("ICI"))
                throw new IllegalArgumentException("Excellon : exporter en coordonnées absolues décimales (sans suppression de zéros).");
            if(TOOL.matcher(line).matches()){if(!line.contains("C"))toolSelected=true;continue;}
            Matcher coords=XY.matcher(line);
            if(coords.matches()){
                if(!hasUnits||!toolSelected||!decimalFormat&&(!coords.group(1).contains(".")||!coords.group(2).contains(".")))
                    throw new IllegalArgumentException("Excellon : format/outil/unités ambigus. Exporter en décimal absolu.");
                hasCoordinates=true;continue;
            }
            if(line.equals("M48")||line.equals("M95")||line.equals("%")||line.equals("G90")||line.equals("G05")||line.equals("M15")||line.equals("M16")||line.equals("M30")||line.equals("FMAT,2"))continue;
            throw new IllegalArgumentException("Commande Excellon non prise en charge : "+line);
        }
        if(!hasCoordinates)throw new IllegalArgumentException("Excellon : aucun trou ou trajet reconnu.");
    }
}
