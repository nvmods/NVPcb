/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import javax.swing.*;
import javax.swing.filechooser.FileNameExtensionFilter;
import java.awt.*;
import java.nio.file.Path;
import java.nio.file.Files;
import java.nio.file.StandardOpenOption;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutionException;

/** File preparation alongside the existing UGS DRO/jog panels, with no machine side effects. */
final class PcbPreparationPanel extends JPanel {
    private final JLabel programLabel=new JLabel("Aucun NC chargé");
    private final JLabel mapLabel=new JLabel("Aucune carte chargée");
    private final JTextArea report=new JTextArea(14,42);
    private final PcbMapPanel mapPanel=new PcbMapPanel();
    private final JButton ncButton=new JButton("Ouvrir NC d’isolation…");
    private final JButton mapButton=new JButton("Ouvrir carte R10.4…");
    private final JButton calculate=new JButton("Calculer les passes");
    private final JButton export=new JButton("Exporter NC compensé…");
    private final JButton dry=new JButton("Exporter parcours à vide…");
    private final JComboBox<String> finishMode=new JComboBox<>(new String[]{"Perçage 1,6 mm","Détourage doux / peau 0,2 mm"});
    private final JButton finishExport=new JButton("NC de finition compensé…");
    private final JButton finishDry=new JButton("Finition à vide…");
    private final JCheckBox multi=new JCheckBox("Passes successives",true);
    private final JSpinner previous=new JSpinner(new SpinnerNumberModel(0.0,0.0,0.1,0.005));
    private final JSpinner target=new JSpinner(new SpinnerNumberModel(0.04,0.005,0.1,0.005));
    private final JSpinner step=new JSpinner(new SpinnerNumberModel(0.01,0.005,0.03,0.005));
    private PcbIsolationProgram program;
    private PcbSession session;
    private boolean busy;
    PcbPreparationPanel() {
        super(new BorderLayout(8,8));setBorder(BorderFactory.createEmptyBorder(8,8,8,8));
        JPanel fields=new JPanel(new GridBagLayout());
        GridBagConstraints c=new GridBagConstraints();c.gridx=0;c.gridy=0;c.anchor=GridBagConstraints.LINE_START;c.insets=new Insets(3,3,3,3);
        c.gridwidth=2;fields.add(new JLabel("Isolation PCB — préparation et compensation"),c);
        c.gridy++;c.gridwidth=1;fields.add(ncButton,c);c.gridx=1;fields.add(programLabel,c);
        c.gridy++;c.gridx=0;fields.add(mapButton,c);c.gridx=1;fields.add(mapLabel,c);
        c.gridy++;c.gridx=0;c.gridwidth=2;fields.add(multi,c);c.gridwidth=1;
        addField(fields,c,"Dernière profondeur (mm)",previous);
        addField(fields,c,"Profondeur finale (mm)",target);
        addField(fields,c,"Pas maximal (mm)",step);
        c.gridy++;c.gridx=0;c.gridwidth=2;JPanel actions=new JPanel(new FlowLayout(FlowLayout.LEADING,4,0));
        actions.add(calculate);actions.add(export);actions.add(dry);fields.add(actions,c);
        c.gridy++;JPanel finishing=new JPanel(new FlowLayout(FlowLayout.LEADING,4,0));
        finishing.add(finishMode);finishing.add(finishExport);finishing.add(finishDry);fields.add(finishing,c);
        add(fields,BorderLayout.NORTH);
        report.setEditable(false);report.setFont(new Font(Font.MONOSPACED,Font.PLAIN,12));report.setLineWrap(false);
        report.setText("Charge le fichier NC original (pas un fichier déjà compensé),\npuis sa carte R10.4.\n\nLa carte chargée n'est pas revalidée sur la machine.\nCe panneau ne pilote ni la broche, ni le palpeur.\nLe DRO, les mouvements, le homing et le palpage UGS restent disponibles.");
        JSplitPane split=new JSplitPane(JSplitPane.HORIZONTAL_SPLIT,new JScrollPane(report),mapPanel);split.setResizeWeight(.54);split.setContinuousLayout(true);add(split,BorderLayout.CENTER);
        ncButton.addActionListener(e->chooseNc());mapButton.addActionListener(e->chooseMap());calculate.addActionListener(e->doCalculate());export.addActionListener(e->doExport(false));dry.addActionListener(e->doExport(true));finishExport.addActionListener(e->exportFinish(false));finishDry.addActionListener(e->exportFinish(true));
        multi.addActionListener(e->{refresh();invalidatePreview();});
        for(JSpinner spinner:new JSpinner[]{previous,target,step}){spinner.setEditor(new JSpinner.NumberEditor(spinner,"0.000"));spinner.addChangeListener(e->invalidatePreview());}
        refresh();
    }
    private static void addField(JPanel fields,GridBagConstraints c,String label,JComponent component) {
        c.gridy++;c.gridx=0;fields.add(new JLabel(label),c);c.gridx=1;fields.add(component,c);
    }
    private Path choose(String description,String...extensions){
        JFileChooser chooser=new JFileChooser();chooser.setFileFilter(new FileNameExtensionFilter(description,extensions));
        return chooser.showOpenDialog(this)==JFileChooser.APPROVE_OPTION?chooser.getSelectedFile().toPath():null;
    }
    private void chooseNc(){
        Path path=choose("G-code d'isolation", "nc","gcode","tap");if(path==null)return;
        // Clear stale results even if the new file is invalid.
        program=null;programLabel.setText("Chargement…");invalidatePreview();setBusy(true);
        new SwingWorker<PcbIsolationProgram,Void>(){
            @Override protected PcbIsolationProgram doInBackground() throws Exception{return PcbIsolationProgram.read(path);}
            @Override protected void done(){try{program=get();programLabel.setText(path.getFileName()+" — "+program.contours()+" contours");target.setValue(program.depth());report.setText("NC original chargé. Profondeur nominale: "+number(program.depth())+" mm.");}catch(Exception ex){programLabel.setText("NC refusé");showError(ex);}finally{setBusy(false);}}
        }.execute();
    }
    private void chooseMap(){
        Path path=choose("Carte NicoPCB JSON", "json");if(path==null)return;
        session=null;mapPanel.setSession(null);mapLabel.setText("Chargement…");invalidatePreview();setBusy(true);
        new SwingWorker<PcbSession,Void>(){
            @Override protected PcbSession doInBackground() throws Exception{return PcbSessionReader.read(path);}
            @Override protected void done(){try{session=get();mapLabel.setText(path.getFileName()+(session.simulated()?" — simulation":" — à revalider"));mapPanel.setSession(session);previous.setValue(session.lastDepth());report.setText("Carte chargée : "+session.map().columns()+" × "+session.map().rows()+" points.\nLa validation sur machine n'est pas effectuée ici.");}catch(Exception ex){mapLabel.setText("Carte refusée");showError(ex);}finally{setBusy(false);}}
        }.execute();
    }
    private void doCalculate(){
        if(program==null||session==null||busy)return;
        try{
            previous.commitEdit();target.commitEdit();step.commitEdit();
            double previousDepth=((Number)previous.getValue()).doubleValue();double finalDepth=((Number)target.getValue()).doubleValue();double increment=((Number)step.getValue()).doubleValue();
            List<Double> plan=multi.isSelected()?PcbHeightMap.depthPlan(previousDepth,finalDepth,increment):List.of(finalDepth);
            PcbIsolationProgram input=program;PcbSession measured=session;
            setBusy(true);report.setText("Calcul de la compensation…");
            new SwingWorker<String,Void>(){
                @Override protected String doInBackground(){
                    StringBuilder b=new StringBuilder();
                    b.append(measured.simulated()?"SIMULATION — INTERDIT MACHINE\n":"CARTE SAUVEGARDÉE — NON REVALIDÉE\n");
                    PcbHeightMap grid=measured.map();double[] offset=measured.offset();
                    b.append(String.format(Locale.FRANCE,"Grille %d × %d | variation %.4f mm%nG54 mémorisé : X %.3f  Y %.3f  Z %.3f%n",grid.columns(),grid.rows(),grid.maxHeight()-grid.minHeight(),offset[0],offset[1],offset[2]));
                    b.append(measured.hasProgramDigest()?"Association NC/carte : SHA-256\n":"Association NC/carte : bornes XY (format ancien)\n");
                    b.append(String.format(Locale.FRANCE,"Zone X %.3f à %.3f / Y %.3f à %.3f%nContours %d%n%n",input.minX(),input.maxX(),input.minY(),input.maxY(),input.contours()));
                    for(int i=0;i<plan.size();i++){
                        PcbIsolationProgram.Preview p=input.preview(measured,plan.get(i));
                        b.append(String.format(Locale.FRANCE,"Passe %d — %.3f mm sous cuivre%n  Z corrigé : %.4f à %.4f mm%n  Dégagement : +%.4f mm%n  Points : %d | segment max : %.4f mm%n  Avance XY corrigée min. : %.1f mm/min%n%n",i+1,p.depth(),p.minZ(),p.maxZ(),p.safeZ(),p.compensatedPoints(),p.maxSegment(),p.minCutFeed()));
                    }
                    return b.append("Calcul hors ligne uniquement.\nAucun zéro modifié. Export disponible après vérification.").toString();
                }
                @Override protected void done(){try{report.setText(get());report.setCaretPosition(0);}catch(Exception ex){showError(ex);}finally{setBusy(false);}}
            }.execute();
        }catch(Exception e){showError(e);}
    }
    private void doExport(boolean dryRun){
        if(busy||program==null||session==null||session.simulated())return;
        try{
            previous.commitEdit();target.commitEdit();step.commitEdit();
            double a=((Number)previous.getValue()).doubleValue(),b=((Number)target.getValue()).doubleValue(),p=((Number)step.getValue()).doubleValue();
            List<Double> passes=multi.isSelected()?PcbHeightMap.depthPlan(a,b,p):List.of(b);
            String warning="Cette carte doit rester associée au même PCB et être revalidée avec le même G54 et outil. "
                    +"La compensation UGS native doit être désactivée pour éviter une double correction. Aucun NC n'est lancé ici.";
            if(JOptionPane.showConfirmDialog(this,warning,"Exporter, sans lancer",JOptionPane.OK_CANCEL_OPTION)!=JOptionPane.OK_OPTION)return;
            JFileChooser chooser=new JFileChooser();chooser.setSelectedFile(new java.io.File(dryRun?"NVPCB_parcours_a_vide.nc":"NVPCB_isolation_compensee.nc"));
            if(chooser.showSaveDialog(this)!=JFileChooser.APPROVE_OPTION)return;
            Path path=chooser.getSelectedFile().toPath();
            PcbIsolationProgram input=program;PcbSession grid=session;setBusy(true);
            new SwingWorker<Integer,Void>(){
                protected Integer doInBackground() throws Exception{
                    List<String> lines=new ArrayList<>();
                    lines.add("(NVPcb R05 - saved map, machine revalidation required)");
                    lines.add("(G54 X Y Z must match measured tool; never apply autolevel twice)");
                    for(double depth:passes)lines.addAll(input.compile(grid,depth,dryRun).commands());
                    Files.write(path,lines,StandardOpenOption.CREATE_NEW,StandardOpenOption.WRITE);
                    return lines.size();
                }
                protected void done(){try{report.setText("Export : "+path+"\n"+get()+" lignes. Aucun lancement machine.");}catch(Exception e){showError(e);}finally{setBusy(false);}}
            }.execute();
        }catch(Exception e){showError(e);}
    }
    private void exportFinish(boolean dryRun){
        if(busy||program==null||session==null||session.simulated())return;
        try{
            session.validateProgram(program);
            boolean drill=finishMode.getSelectedIndex()==0;
            Path origin=choose("NC original de finition","nc","gcode","tap");if(origin==null)return;
            String msg=(drill?"Perçage : vérifier PCB 1,6 mm, profondeur 1,8 mm et martyr.":"Détourage : parcours doux <= 0,15 mm, profondeur <= 1,4 mm ; peau nominale 0,2 mm.")
                +" Le NC doit appartenir au même PCB. Revalider la carte et référencer l'outil monté avec G54 Z avant usage. Pas de lancement automatique.";
            if(JOptionPane.showConfirmDialog(this,msg,"Finition",JOptionPane.OK_CANCEL_OPTION)!=JOptionPane.OK_OPTION)return;
            JFileChooser chooser=new JFileChooser();chooser.setSelectedFile(new java.io.File("NVPCB_"+(drill?"percage":"detourage")+(dryRun?"_a_vide":"_compense")+".nc"));
            if(chooser.showSaveDialog(this)!=JFileChooser.APPROVE_OPTION)return;
            Path destination=chooser.getSelectedFile().toPath();
            PcbSession grid=session;setBusy(true);
            new SwingWorker<PcbFinishingProgram.Compiled,Void>(){
                protected PcbFinishingProgram.Compiled doInBackground() throws Exception{
                    var job=PcbFinishingProgram.read(origin,drill?PcbFinishingProgram.Mode.DRILL:PcbFinishingProgram.Mode.OUTLINE_SKIN).compile(grid,dryRun);
                    List<String> lines=new ArrayList<>(List.of("(NVPcb R05 - same PCB and freshly referenced tool required)","(Verify G54 and disable other autolevel compensation)"));
                    lines.addAll(job.commands());Files.write(destination,lines,StandardOpenOption.CREATE_NEW,StandardOpenOption.WRITE);return job;
                }
                protected void done(){try{var job=get();report.setText(String.format(Locale.FRANCE,"Export : %s%n%d opérations, %d lignes%nProfondeur maximale %.3f mm%nAucun lancement machine.",destination,job.operations(),job.commands().size(),job.maximumDepth()));}catch(Exception e){showError(e);}finally{setBusy(false);}}
            }.execute();
        }catch(Exception e){showError(e);}
    }
    private static String number(double value){return String.format(Locale.FRANCE,"%.3f",value);}
    private void setBusy(boolean b){busy=b;refresh();}
    private void refresh(){ncButton.setEnabled(!busy);mapButton.setEnabled(!busy);calculate.setEnabled(!busy&&program!=null&&session!=null);export.setEnabled(!busy&&program!=null&&session!=null&&!session.simulated());dry.setEnabled(!busy&&program!=null&&session!=null&&!session.simulated());finishMode.setEnabled(!busy);finishExport.setEnabled(!busy&&program!=null&&session!=null&&!session.simulated());finishDry.setEnabled(finishExport.isEnabled());multi.setEnabled(!busy);previous.setEnabled(!busy&&multi.isSelected());step.setEnabled(!busy&&multi.isSelected());target.setEnabled(!busy);}
    private void invalidatePreview(){if(!busy){report.setText("Paramètres modifiés : recalculer les passes.\nAucune commande machine n'est envoyée.");}}
    private void showError(Exception ex){Throwable cause=ex instanceof ExecutionException&&ex.getCause()!=null?ex.getCause():ex;report.setText("Calcul / lecture refusé :\n"+cause.getMessage()+"\n\nAucune commande machine envoyée.");}
}
