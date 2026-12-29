/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.nbp.designer.platform.actions;

import com.willwinder.ugs.designer.entities.Entity;
import com.willwinder.ugs.designer.entities.EntityGroup;
import com.willwinder.ugs.designer.entities.cuttable.Cuttable;
import com.willwinder.ugs.designer.entities.cuttable.CutType;
import com.willwinder.ugs.designer.entities.cuttable.Group;
import com.willwinder.ugs.designer.io.PcbImportPreflight;
import com.willwinder.ugs.designer.io.DesignFileImporter;
import com.willwinder.ugs.designer.io.ugsd.UgsDesignWriter;
import com.willwinder.ugs.designer.io.ugsd.UgsDesignReader;
import com.willwinder.ugs.nbp.designer.platform.UgsDataObject;
import com.willwinder.universalgcodesender.model.BackendAPI;
import com.willwinder.universalgcodesender.services.LookupService;
import org.openide.awt.ActionID;
import org.openide.awt.ActionRegistration;
import org.openide.awt.ActionReference;
import org.openide.cookies.OpenCookie;
import org.openide.filesystems.FileUtil;
import org.openide.loaders.DataObject;
import javax.swing.*;
import javax.swing.filechooser.FileNameExtensionFilter;
import java.awt.event.ActionEvent;
import java.io.File;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.List;

/** Import at original coordinates into native Designer; no toolpath/machine action is selected. */
@ActionID(category="File",id="NVPcbImportAction")
@ActionRegistration(displayName="NVPcb – Importer Gerber, Excellon ou SVG",lazy=false)
@ActionReference(path="Menu/File",position=28)
public final class NVPcbImportAction extends AbstractAction {
    public NVPcbImportAction(){super("Importer PCB / SVG…");}
    @Override public void actionPerformed(ActionEvent event){
        BackendAPI backend=LookupService.lookup(BackendAPI.class);
        if(backend.isSendingFile()||backend.isConnected()&&!backend.isIdle()){
            JOptionPane.showMessageDialog(null,"Terminer l'opération machine avant l'import.");return;
        }
        JFileChooser chooser=new JFileChooser();
        chooser.setMultiSelectionEnabled(true);
        chooser.setFileFilter(new FileNameExtensionFilter("PCB / dessin (Gerber, Excellon, SVG)",
                "gbr","ger","gtl","gbl","gts","gbs","gto","gbo","gko","gm1","gml","drl","xln","exc","svg"));
        chooser.setAcceptAllFileFilterUsed(false);
        if(chooser.showOpenDialog(null)!=JFileChooser.APPROVE_OPTION)return;
        File[] files=chooser.getSelectedFiles();
        if(files.length==0)return;
        try{
            List<Entity> layers=new ArrayList<>();
            StringBuilder summary=new StringBuilder("Coordonnées importées (mm), aucune transformation automatique :\n");
            for(File f:files){
                if(Files.size(f.toPath())>16_000_000)throw new IllegalArgumentException("Fichier trop volumineux : "+f.getName());
                PcbImportPreflight.check(f.toPath());
                var imported=DesignFileImporter.readDesign(f,backend.getSettings()).orElseThrow(()->new IllegalArgumentException("Import impossible : "+f.getName()));
                if(imported.getEntities().stream().mapToInt(NVPcbImportAction::leafCount).sum()==0)throw new IllegalArgumentException("Couche vide : "+f.getName());
                Group layer=new Group();layer.setName(f.getName());
                for(Entity e:imported.getEntities()){disableToolpaths(e);layer.addChild(e);}
                layers.add(layer);
                var b=layer.getBounds();
                summary.append(String.format(java.util.Locale.FRANCE,"%s : X %.3f à %.3f / Y %.3f à %.3f%n",f.getName(),b.getMinX(),b.getMaxX(),b.getMinY(),b.getMaxY()));
            }
            summary.append("\nVérifier superposition des couches et sens cuivre dessous. Aucun outil n'est activé.");
            JTextArea bounds=new JTextArea(summary.toString());bounds.setEditable(false);bounds.setRows(Math.min(12,files.length+4));bounds.setColumns(54);
            if(JOptionPane.showConfirmDialog(null,new JScrollPane(bounds),"Aperçu des dimensions PCB",JOptionPane.OK_CANCEL_OPTION)!=JOptionPane.OK_OPTION)return;
            // Native design format read by UgsOpenSupport. Preserve raw PCB coordinates, do not
            // independently center, mirror, scale, or invert layers. User inspects orientation.
            String serialized="{\"version\":\"1\",\"entities\":"+new UgsDesignWriter().serialize(layers)+"}";
            File design=Files.createTempDirectory("nvpcb-import-").resolve("PCB-import.ugsd").toFile();
            Files.writeString(design.toPath(),serialized);
            var roundtrip=new UgsDesignReader().read(design).orElseThrow();
            if(roundtrip.getEntities().size()!=layers.size()||roundtrip.getEntities().stream().mapToInt(NVPcbImportAction::leafCount).sum()!=layers.stream().mapToInt(NVPcbImportAction::leafCount).sum())throw new IllegalStateException("Import incomplet");
            if(backend.isSendingFile()||backend.isConnected()&&!backend.isIdle())throw new IllegalStateException("Machine occupée");
            var fo=FileUtil.toFileObject(design);
            if(fo==null)throw new IllegalStateException("Document Designer indisponible");
            fo.setAttribute(UgsDataObject.ATTRIBUTE_TEMPORARY,true);
            var open=DataObject.find(fo).getLookup().lookup(OpenCookie.class);
            if(open==null)throw new IllegalStateException("Module Designer indisponible");
            open.open();
        }catch(Exception e){JOptionPane.showMessageDialog(null,e.getMessage(),"Import PCB refusé",JOptionPane.ERROR_MESSAGE);}
    }
    private static int leafCount(Entity e){return e instanceof EntityGroup g?g.getChildren().stream().mapToInt(NVPcbImportAction::leafCount).sum():1;}
    private static void disableToolpaths(Entity e){
        if(e instanceof Cuttable c)c.setCutType(CutType.NONE);
        if(e instanceof EntityGroup g)for(Entity child:g.getChildren())disableToolpaths(child);
    }
}
