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
    private final JLabel mapLabel=new JLabel("Aucune carte");
    private final JTextArea report=new JTextArea(14,42);
    private final PcbMapPanel mapPanel=new PcbMapPanel();
    private final PcbMapPanel miniMap=new PcbMapPanel(true);
    private final JLabel mapSummary=PcbUi.muted("Aucune carte");
    private final JLabel mapStatus=PcbUi.muted("Charger une carte");
    private final JButton isolation=PcbUi.button("≈  Isolation",PcbUi.ACTIVE), drilling=PcbUi.button("⊙  Perçage"), outline=PcbUi.button("□  Détourage");
    private final JPanel operationCards=PcbUi.panel(new CardLayout());
    private final JLabel status=PcbUi.muted("Aucun NC original chargé");
    private final JButton viewReport=PcbUi.button("Détails"), imp=PcbUi.button("Importer PCB",PcbUi.PRIMARY), open=PcbUi.button("Ouvrir NC"),scan=PcbUi.button("Carte UGS");
    private Runnable showMap=()->{};
    private boolean machineBusy;
    private final JButton ncButton=PcbUi.button("NC original…");
    private final JButton mapButton=PcbUi.button("Carte R10.4…");
    private final JButton calculate=PcbUi.button("Calculer");
    private final JButton export=PcbUi.button("Exporter NC");
    private final JButton dry=PcbUi.button("Parcours à vide");
    private final JComboBox<String> finishMode=new JComboBox<>(new String[]{"Perçage 1,6 mm","Détourage doux / peau 0,2 mm"});
    private final JButton finishExport=PcbUi.button("Exporter NC");
    private final JButton finishDry=PcbUi.button("Parcours à vide");
    private final JCheckBox multi=new JCheckBox("Passes successives",true);
    private final JSpinner previous=new JSpinner(new SpinnerNumberModel(0.0,0.0,0.1,0.005));
    private final JSpinner target=new JSpinner(new SpinnerNumberModel(0.04,0.005,0.1,0.005));
    private final JSpinner step=new JSpinner(new SpinnerNumberModel(0.01,0.005,0.03,0.005));
    private PcbIsolationProgram program;
    private PcbSession session;
    private boolean busy;
    PcbPreparationPanel(){this(()->{},()->{},()->{},()->{});}
    PcbPreparationPanel(Runnable importAction,Runnable openAction,Runnable scanAction,Runnable showMap) {
        super(new BorderLayout());this.showMap=showMap;setBackground(PcbUi.PANEL);
        setBorder(BorderFactory.createCompoundBorder(BorderFactory.createLineBorder(PcbUi.BORDER,1,true),BorderFactory.createEmptyBorder(8,9,8,9)));
        JPanel fields=PcbUi.scrollStack();
        PcbUi.add(fields,PcbUi.title("Atelier PCB"),18);PcbUi.gap(fields,5);
        imp.addActionListener(e->importAction.run());open.addActionListener(e->openAction.run());
        PcbUi.add(fields,PcbUi.row(imp,open),28);PcbUi.gap(fields,6);
        JButton mapStage=PcbUi.button("▦  Cartographie Z");
        mapStage.addActionListener(e->{showMap.run();if(session==null&&!busy&&!machineBusy)chooseMap();});
        for(JButton b:new JButton[]{mapStage,isolation,drilling,outline})b.setHorizontalAlignment(SwingConstants.LEFT);
        PcbUi.add(fields,mapStage,27);PcbUi.gap(fields,3);
        PcbUi.add(fields,isolation,26);PcbUi.gap(fields,3);PcbUi.add(fields,drilling,26);PcbUi.gap(fields,3);PcbUi.add(fields,outline,26);
        PcbUi.gap(fields,7);PcbUi.separator(fields);PcbUi.gap(fields,6);
        JPanel iso=PcbUi.stack();PcbUi.add(iso,PcbUi.title("Réglages isolation"),18);PcbUi.gap(iso,4);
        PcbUi.add(iso,PcbUi.row(ncButton,viewReport),28);PcbUi.gap(iso,3);
        PcbUi.add(iso,programLabel,16);programLabel.setForeground(PcbUi.MUTED);programLabel.setFont(PcbUi.font(10,false));
        JPanel two=PcbUi.panel(new GridLayout(2,2,5,2));
        two.add(PcbUi.muted("Précédente (mm)"));two.add(PcbUi.muted("Finale (mm)"));two.add(previous);two.add(target);
        PcbUi.add(iso,two,42);PcbUi.gap(iso,3);PcbUi.input(multi);PcbUi.add(iso,multi,22);
        PcbUi.add(iso,PcbUi.muted("Pas maximal (mm)"),14);PcbUi.add(iso,step,25);PcbUi.gap(iso,4);
        PcbUi.add(iso,calculate,27);PcbUi.gap(iso,4);export.setBackground(PcbUi.PRIMARY);PcbUi.add(iso,PcbUi.row(export,dry),28);
        JPanel finish=PcbUi.stack();PcbUi.add(finish,PcbUi.title("Finition compensée"),18);PcbUi.gap(finish,5);
        PcbUi.add(finish,ncButtonPlaceholder(),28);PcbUi.gap(finish,4);
        PcbUi.input(finishMode);PcbUi.add(finish,finishMode,29);PcbUi.gap(finish,5);
        JLabel tip=PcbUi.muted("<html>Choisir le NC de finition original.<br>Revalider la carte et l’outil monté.</html>");PcbUi.add(finish,tip,39);
        PcbUi.add(finish,PcbUi.row(finishExport,finishDry),29);PcbUi.gap(finish,4);JButton details=PcbUi.button("Détails");details.addActionListener(e->showReport());PcbUi.add(finish,details,27);
        operationCards.add(iso,"isolation");operationCards.add(finish,"finish");
        PcbUi.add(fields,operationCards,239);
        PcbUi.gap(fields,5);PcbUi.separator(fields);PcbUi.gap(fields,5);
        PcbUi.add(fields,PcbUi.title("Carte de planéité"),18);PcbUi.gap(fields,4);
        JPanel mapRow=PcbUi.panel(new BorderLayout(7,0));
        miniMap.setPreferredSize(new Dimension(79,48));mapRow.add(miniMap,BorderLayout.WEST);
        JPanel meta=PcbUi.stack();PcbUi.add(meta,mapSummary,16);PcbUi.add(meta,mapStatus,16);mapLabel.setFont(PcbUi.font(10,false));mapLabel.setForeground(PcbUi.GOLD);PcbUi.add(meta,mapLabel,16);mapRow.add(meta,BorderLayout.CENTER);
        PcbUi.add(fields,mapRow,48);PcbUi.gap(fields,5);
        scan.addActionListener(e->scanAction.run());
        PcbUi.add(fields,PcbUi.row(mapButton,scan),28);PcbUi.gap(fields,3);
        PcbUi.add(fields,status,15);
        JScrollPane sc=PcbUi.scroll(fields);sc.setHorizontalScrollBarPolicy(ScrollPaneConstants.HORIZONTAL_SCROLLBAR_NEVER);sc.getVerticalScrollBar().setUnitIncrement(15);add(sc,BorderLayout.CENTER);
        report.setEditable(false);PcbUi.area(report);report.setLineWrap(true);report.setWrapStyleWord(true);
        report.setText("Charge le NC d’isolation original et sa carte R10.4. Une carte sauvegardée doit être revalidée avec le même PCB, G54 et outil. Aucun lancement automatique.");
        ncButton.addActionListener(e->chooseNc());mapButton.addActionListener(e->chooseMap());calculate.addActionListener(e->doCalculate());export.addActionListener(e->doExport(false));dry.addActionListener(e->doExport(true));finishExport.addActionListener(e->exportFinish(false));finishDry.addActionListener(e->exportFinish(true));viewReport.addActionListener(e->showReport());
        isolation.addActionListener(e->selectOperation(-1));drilling.addActionListener(e->selectOperation(0));outline.addActionListener(e->selectOperation(1));
        multi.addActionListener(e->{refresh();invalidatePreview();});
        for(JSpinner spinner:new JSpinner[]{previous,target,step}){spinner.setEditor(new JSpinner.NumberEditor(spinner,"0.000"));PcbUi.input(spinner);spinner.addChangeListener(e->invalidatePreview());}
        selectOperation(-1);refresh();
    }
    private JButton ncButtonPlaceholder(){JButton b=PcbUi.button("NC d’isolation de référence…");b.addActionListener(e->{if(!busy&&!machineBusy)chooseNc();});return b;}
    private void selectOperation(int mode){
        ((CardLayout)operationCards.getLayout()).show(operationCards,mode<0?"isolation":"finish");
        if(mode>=0)finishMode.setSelectedIndex(mode);
        isolation.setBackground(mode<0?PcbUi.ACTIVE:PcbUi.BUTTON);drilling.setBackground(mode==0?PcbUi.ACTIVE:PcbUi.BUTTON);outline.setBackground(mode==1?PcbUi.ACTIVE:PcbUi.BUTTON);
        isolation.repaint();drilling.repaint();outline.repaint();
    }
    void setWorkshopSource(PcbIsolationProgram p,PcbSession s){
        program=p;session=s;if(p!=null){programLabel.setText(p.contours()+" contours · NC original");target.setValue(p.depth());}
        if(s!=null){previous.setValue(s.lastDepth());mapLabel.setText(s.simulated()?"SIMULATION":"À revalider");updateMapViews();}
        refresh();
    }
    PcbMapPanel mapView(){return mapPanel;}
    void setInputEnabled(boolean fileActions,boolean scanAction){imp.setEnabled(fileActions);open.setEnabled(fileActions);scan.setEnabled(scanAction);}
    void setMachineBusy(boolean active){if(machineBusy!=active){machineBusy=active;refresh();}}
    private void updateMapViews(){
        mapPanel.setSession(session);miniMap.setSession(session);
        if(session==null){mapSummary.setText("Aucune carte");mapStatus.setText("Charger une carte");}
        else {var m=session.map();mapSummary.setText(m.columns()+" × "+m.rows()+" points");mapStatus.setText(String.format(Locale.FRANCE,"ΔZ %.3f mm",m.maxHeight()-m.minHeight()));}
    }
    private void showReport(){JTextArea copy=new JTextArea(report.getText(),17,55);copy.setEditable(false);copy.setLineWrap(true);copy.setWrapStyleWord(true);PcbUi.area(copy);JOptionPane.showMessageDialog(this,PcbUi.scroll(copy),"Détails de préparation",JOptionPane.INFORMATION_MESSAGE);}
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
            @Override protected void done(){try{program=get();programLabel.setText(program.contours()+" contours · NC original");programLabel.setToolTipText(path.getFileName().toString());target.setValue(program.depth());report.setText("NC original chargé. Profondeur nominale: "+number(program.depth())+" mm.");}catch(Exception ex){programLabel.setText("NC refusé");showError(ex);}finally{setBusy(false);}}
        }.execute();
    }
    private void chooseMap(){
        Path path=choose("Carte NicoPCB JSON", "json");if(path==null)return;
        session=null;updateMapViews();mapLabel.setText("Chargement…");invalidatePreview();setBusy(true);
        new SwingWorker<PcbSession,Void>(){
            @Override protected PcbSession doInBackground() throws Exception{return PcbSessionReader.read(path);}
            @Override protected void done(){try{session=get();mapLabel.setText(session.simulated()?"SIMULATION":"À revalider");mapLabel.setToolTipText(path.getFileName().toString());updateMapViews();showMap.run();previous.setValue(session.lastDepth());report.setText("Carte chargée : "+session.map().columns()+" × "+session.map().rows()+" points.\nLa validation sur machine n'est pas effectuée ici.");}catch(Exception ex){mapLabel.setText("Carte refusée");showError(ex);}finally{setBusy(false);}}
        }.execute();
    }
    private void doCalculate(){
        if(program==null||session==null||busy||machineBusy)return;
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
                @Override protected void done(){try{report.setText(get());report.setCaretPosition(0);status.setText("Calcul terminé · Détails");showReport();}catch(Exception ex){showError(ex);}finally{setBusy(false);}}
            }.execute();
        }catch(Exception e){showError(e);}
    }
    private void doExport(boolean dryRun){
        if(busy||machineBusy||program==null||session==null||session.simulated())return;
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
                    lines.add("(NVPcb R06 - saved map, machine revalidation required)");
                    lines.add("(G54 X Y Z must match measured tool; never apply autolevel twice)");
                    for(double depth:passes)lines.addAll(input.compile(grid,depth,dryRun).commands());
                    Files.write(path,lines,StandardOpenOption.CREATE_NEW,StandardOpenOption.WRITE);
                    return lines.size();
                }
                protected void done(){try{report.setText("Export : "+path+"\n"+get()+" lignes. Aucun lancement machine.");status.setText("NC exporté");showReport();}catch(Exception e){showError(e);}finally{setBusy(false);}}
            }.execute();
        }catch(Exception e){showError(e);}
    }
    private void exportFinish(boolean dryRun){
        if(busy||machineBusy||program==null||session==null||session.simulated())return;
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
                    List<String> lines=new ArrayList<>(List.of("(NVPcb R06 - same PCB and freshly referenced tool required)","(Verify G54 and disable other autolevel compensation)"));
                    lines.addAll(job.commands());Files.write(destination,lines,StandardOpenOption.CREATE_NEW,StandardOpenOption.WRITE);return job;
                }
                protected void done(){try{var job=get();report.setText(String.format(Locale.FRANCE,"Export : %s%n%d opérations, %d lignes%nProfondeur maximale %.3f mm%nAucun lancement machine.",destination,job.operations(),job.commands().size(),job.maximumDepth()));status.setText("NC exporté");showReport();}catch(Exception e){showError(e);}finally{setBusy(false);}}
            }.execute();
        }catch(Exception e){showError(e);}
    }
    private static String number(double value){return String.format(Locale.FRANCE,"%.3f",value);}
    private void setBusy(boolean b){busy=b;refresh();}
    private void refresh(){
        boolean ready=!busy&&!machineBusy&&program!=null&&session!=null;
        ncButton.setEnabled(!busy&&!machineBusy);mapButton.setEnabled(!busy&&!machineBusy);calculate.setEnabled(ready);
        export.setEnabled(ready&&!session.simulated());dry.setEnabled(export.isEnabled());finishMode.setEnabled(!busy&&!machineBusy);finishExport.setEnabled(export.isEnabled());finishDry.setEnabled(finishExport.isEnabled());
        multi.setEnabled(!busy&&!machineBusy);previous.setEnabled(!busy&&!machineBusy&&multi.isSelected());step.setEnabled(previous.isEnabled());target.setEnabled(!busy&&!machineBusy);
    }
    private void invalidatePreview(){if(!busy){report.setText("Paramètres modifiés : recalculer les passes.\nAucune commande machine n'est envoyée.");}}
    private void showError(Exception ex){Throwable cause=ex instanceof ExecutionException&&ex.getCause()!=null?ex.getCause():ex;report.setText("Calcul / lecture refusé :\n"+cause.getMessage()+"\n\nAucune commande machine envoyée.");status.setText("Calcul refusé · Détails");showReport();}
}
