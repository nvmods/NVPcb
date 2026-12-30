/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import javax.swing.*;
import javax.swing.filechooser.FileNameExtensionFilter;
import java.awt.*;
import java.nio.file.*;
import java.util.*;
import java.util.List;
import java.util.function.BooleanSupplier;

/** One workstation, independent stage selection, no secondary serial connection. */
final class PcbWorkshopPanel extends JPanel {
    @FunctionalInterface interface Job {void execute(PcbLiveMachine m)throws Exception;}
    @FunctionalInterface interface Runner {void run(String name,boolean machining,Job job);}
    private final PcbLiveController live;
    private final Runner run;
    private final BooleanSupplier paused;
    private final Runnable showMap;
    private final Path autosave;
    private final PcbMapPanel map=new PcbMapPanel(),mini=new PcbMapPanel(true);
    private final JLabel source=PcbUi.muted("NC isolation original"),finSource=PcbUi.muted("NC finition original"),status=PcbUi.muted("Aucune carte");
    private final JLabel ref=PcbUi.muted("Homing — · Clips —");
    private final JPanel stages=PcbUi.panel(new CardLayout());
    private final JButton imp=PcbUi.button("Importer PCB",PcbUi.PRIMARY),open=PcbUi.button("Ouvrir NC");
    private final JButton mapStage=PcbUi.button("▦ Cartographie Z"),isoStage=PcbUi.button("≈ Isolation"),drillStage=PcbUi.button("⊙ Perçage"),outlineStage=PcbUi.button("□ Détourage");
    private final JButton orig=PcbUi.button("NC original…"),load=PcbUi.button("Lire carte"),last=PcbUi.button("Dernière carte"),save=PcbUi.button("Sauver carte");
    private final JButton scan=PcbUi.button("Cartographier",PcbUi.PRIMARY),test=PcbUi.button("Tester clips"),zero=PcbUi.button("Palper Z cuivre"),diagnostic=PcbUi.button("Diagnostic");
    private final JButton position=PcbUi.button("Position référence"),tool=PcbUi.button("Palper outil",PcbUi.PRIMARY),check=PcbUi.button("Contrôle court"),edge=PcbUi.button("Compléter contour");
    private final JButton chooseFinish=PcbUi.button("NC finition…"),recover=PcbUi.button("Reprendre interrompu"),runJob=PcbUi.button("Usiner",PcbUi.PRIMARY),dry=PcbUi.button("À vide");
    private final JButton export=PcbUi.button("Calcul / export"),simulation=PcbUi.button("Simulation");
    private final JSpinner nx=new JSpinner(new SpinnerNumberModel(9,2,25,1)),ny=new JSpinner(new SpinnerNumberModel(9,2,25,1));
    private final JSpinner top=new JSpinner(new SpinnerNumberModel(2.,1.,5.,.5)),bottom=new JSpinner(new SpinnerNumberModel(-1.,-2.,-.1,.1)),scanFeed=new JSpinner(new SpinnerNumberModel(15,5,20,1));
    private final JSpinner previous=new JSpinner(new SpinnerNumberModel(0.,0.,.1,.005)),target=new JSpinner(new SpinnerNumberModel(.03,.005,.1,.005)),increment=new JSpinner(new SpinnerNumberModel(.01,.005,.03,.005));
    private final JSpinner margin=new JSpinner(new SpinnerNumberModel(10.,.5,30.,.5)),search=new JSpinner(new SpinnerNumberModel(70,20,100,5)),zeroDistance=new JSpinner(new SpinnerNumberModel(2.,.1,3.,.1));
    private final JCheckBox multi=new JCheckBox("Passes successives",true);
    private final JComboBox<String> outlineProfile=new JComboBox<>(new String[]{"Doux, peau 0,2","Peau 0,2 (07)","Traversant (06)"});
    private final List<JComponent> edits=new ArrayList<>();
    private boolean free=true,connected,loading;private int stage=0;
    private PcbIsolationProgram program;
    private PcbFinishingProgram drill,outline;
    private Path programFile,drillFile,outlineFile;
    private PcbWorkshopState rendered;
    private PcbSession renderedGrid;
    PcbWorkshopPanel(PcbLiveController live,Runner run,BooleanSupplier paused,Runnable importAction,Runnable openAction,Runnable showMap,Path autosave){
        super(new BorderLayout());this.live=live;this.run=run;this.paused=paused;this.showMap=showMap;this.autosave=autosave;
        setBackground(PcbUi.PANEL);setBorder(BorderFactory.createCompoundBorder(BorderFactory.createLineBorder(PcbUi.BORDER),BorderFactory.createEmptyBorder(8,9,8,9)));
        JPanel p=PcbUi.scrollStack();addLine(p,PcbUi.title("Atelier PCB"),18);addLine(p,PcbUi.row(imp,open),28);imp.addActionListener(e->importAction.run());open.addActionListener(e->openAction.run());
        for(JButton b:List.of(mapStage,isoStage,drillStage,outlineStage)){b.setHorizontalAlignment(SwingConstants.LEFT);addLine(p,b,26);edits.add(b);}
        mapStage.addActionListener(e->select(0));isoStage.addActionListener(e->select(1));drillStage.addActionListener(e->select(2));outlineStage.addActionListener(e->select(3));
        PcbUi.separator(p);PcbUi.gap(p,5);
        addLine(p,PcbUi.row(orig,export),28);addLine(p,source,15);
        JPanel maps=PcbUi.stack();addLine(maps,PcbUi.title("Maillage sur zone NC"),18);pair(maps,"Points X","Points Y",nx,ny);pair(maps,"Z haut","Z bas",top,bottom);pair(maps,"F palpage","Course zéro",scanFeed,zeroDistance);
        addLine(maps,zero,28);addLine(maps,scan,30);addLine(maps,PcbUi.row(diagnostic,simulation),26);simulation.addActionListener(e->{try{live.simulate((int)n(nx),(int)n(ny));showMap.run();refresh();}catch(Exception ex){error(ex);}});edits.add(simulation);
        JPanel iso=PcbUi.stack();addLine(iso,PcbUi.title("Profondeur isolation"),18);pair(iso,"Précédente","Finale (mm)",previous,target);PcbUi.input(multi);addLine(iso,multi,22);addLine(iso,PcbUi.muted("Pas maximal (mm)"),14);addLine(iso,increment,26);
        JPanel fins=PcbUi.stack();addLine(fins,PcbUi.title("NC de finition"),18);addLine(fins,chooseFinish,28);addLine(fins,finSource,17);PcbUi.input(outlineProfile);addLine(fins,outlineProfile,28);addLine(fins,edge,28);addLine(fins,recover,28);
        stages.add(maps,"map");stages.add(iso,"iso");stages.add(fins,"finish");addLine(p,stages,223);
        PcbUi.separator(p);PcbUi.gap(p,5);addLine(p,PcbUi.title("Référence outil / carte"),18);addLine(p,ref,16);addLine(p,PcbUi.row(position,test),28);pair(p,"Marge (mm)","F recherche",margin,search);addLine(p,PcbUi.row(tool,check),29);addLine(p,PcbUi.row(runJob,dry),31);
        PcbUi.separator(p);PcbUi.gap(p,4);JPanel row=PcbUi.panel(new BorderLayout(6,0));mini.setPreferredSize(new Dimension(75,44));row.add(mini,BorderLayout.WEST);row.add(status,BorderLayout.CENTER);addLine(p,row,45);addLine(p,PcbUi.row(load,last),28);addLine(p,save,26);
        JScrollPane sc=PcbUi.scroll(p);sc.setHorizontalScrollBarPolicy(ScrollPaneConstants.HORIZONTAL_SCROLLBAR_NEVER);sc.getVerticalScrollBar().setUnitIncrement(16);add(sc);
        for(JComponent c:List.of(orig,export,load,last,save,nx,ny,top,bottom,scanFeed,zeroDistance,previous,target,increment,multi,margin,search,chooseFinish,outlineProfile))edits.add(c);
        for(JSpinner c:List.of(nx,ny,top,bottom,scanFeed,zeroDistance,previous,target,increment,margin,search))PcbUi.input(c);
        orig.addActionListener(e->chooseOriginal());chooseFinish.addActionListener(e->chooseFin());outlineProfile.addActionListener(e->{if(stage==3&&!loading){outline=null;outlineFile=null;setFin();}});
        load.addActionListener(e->{var path=choose("Carte JSON","json");if(path!=null)load(path);});last.addActionListener(e->load(autosave));
        save.addActionListener(e->{if(live.state()==null)return;JFileChooser c=new JFileChooser();c.setSelectedFile(new java.io.File("carte_pcb.json"));if(c.showSaveDialog(this)==JFileChooser.APPROVE_OPTION){try{Path dest=c.getSelectedFile().toPath();if(Files.exists(dest)&&!confirm("Remplacer cette carte ?"))return;live.state().save(dest);}catch(Exception ex){error(ex);}}});
        test.addActionListener(e->testClips());zero.addActionListener(e->zero());diagnostic.addActionListener(e->diagnostic());
        scan.addActionListener(e->{if(!confirm("PCB fixé, cuivre nu, clips raccordés, Z zéro sur cuivre. La zone du NC est entièrement sur le PCB ?"))return;try{int x=(int)n(nx),y=(int)n(ny);double t=n(top),b=n(bottom),f=n(scanFeed);run.run("Cartographie Z",false,m->{live.scan(m,x,y,t,b,f);});showMap.run();}catch(Exception ex){error(ex);}});
        position.addActionListener(e->position());tool.addActionListener(e->{if(!confirm("Outil monté, clips raccordés, position de référence atteinte. Vérifier la course libre et surveiller la recherche depuis Z haut."))return;try{double a=n(margin),f=n(search);run.run("Référence outil",false,m->live.referenceTool(m,a,f));}catch(Exception ex){error(ex);}});
        check.addActionListener(e->{boolean same=live.toolBound()||confirm("Même outil référencé, G54 Z inchangé, même fixation ? Vérifier les trois points de cuivre intact.");if(same&&confirm("Clips raccordés et cuivre de contrôle intact ?"))run.run("Contrôle court",false,m->live.recheck(m,same));});
        edge.addActionListener(e->{if(confirm("Contour encore intact, entièrement cuivré et clips raccordés ? Ne jamais palper un sillon."))run.run("Complément contour",false,m->live.edges(m));});
        recover.addActionListener(e->{if(confirm("PCB/fixation, foret/fraise, coupleur et martyr inspectés. Reprendre depuis le début du NC sélectionné ? Si historique R05 sans tag : uniquement incident documenté premier trou Ø0,9."))try{boolean first=stage==3&&confirm("Confirmer : arrêt pendant le PREMIER passage du contour. Aucun autre passage / détachement.");live.recover(first);refresh();}catch(Exception ex){error(ex);}});
        runJob.addActionListener(e->runJob(false));dry.addActionListener(e->runJob(true));export.addActionListener(e->offline());
        select(1);refresh();
    }
    private void addLine(JPanel p,JComponent c,int h){PcbUi.add(p,c,h);PcbUi.gap(p,4);}
    private void pair(JPanel p,String a,String b,JComponent x,JComponent y){JPanel two=PcbUi.panel(new GridLayout(2,2,5,2));two.add(PcbUi.muted(a));two.add(PcbUi.muted(b));two.add(x);two.add(y);addLine(p,two,42);}
    private static double n(JSpinner s)throws Exception{s.commitEdit();return ((Number)s.getValue()).doubleValue();}
    private boolean confirm(String s){return JOptionPane.showConfirmDialog(this,s,"NVPcb",JOptionPane.OK_CANCEL_OPTION)==JOptionPane.OK_OPTION;}
    private void error(Exception e){JOptionPane.showMessageDialog(this,e.getMessage(),"NVPcb",JOptionPane.ERROR_MESSAGE);}
    private Path choose(String description,String...ext){JFileChooser c=new JFileChooser();c.setFileFilter(new FileNameExtensionFilter(description,ext));return c.showOpenDialog(this)==JFileChooser.APPROVE_OPTION?c.getSelectedFile().toPath():null;}
    private void select(int value){if(!free||loading)return;stage=value;((CardLayout)stages.getLayout()).show(stages,value==0?"map":value==1?"iso":"finish");
        for(int i=0;i<4;i++){JButton b=List.of(mapStage,isoStage,drillStage,outlineStage).get(i);b.setBackground(i==stage?PcbUi.ACTIVE:PcbUi.BUTTON);b.repaint();}
        setFin();if(stage==0)showMap.run();refresh();}
    private void setFin(){live.finish(stage==2?drill:stage==3?outline:null);finSource.setText(stage==2?(drillFile==null?"Choisir perçage":drillFile.getFileName().toString()):(outlineFile==null?"Choisir détourage":outlineFile.getFileName().toString()));outlineProfile.setVisible(stage==3);edge.setVisible(stage==3);}
    private void chooseOriginal(){Path p=choose("NC isolation original","nc","gcode","tap");if(p==null)return;try{var input=PcbIsolationProgram.read(p);program=input;programFile=p;live.program(input);source.setText(p.getFileName().toString());source.setToolTipText(p.toString());target.setValue(input.depth());refresh();}catch(Exception e){error(e);}}
    private void chooseFin(){if(stage<2)return;Path p=choose("NC finition original","nc","gcode","tap");if(p==null)return;try{var mode=stage==2?PcbFinishingProgram.Mode.DRILL:switch(outlineProfile.getSelectedIndex()){case 1->PcbFinishingProgram.Mode.OUTLINE_NORMAL_SKIN;case 2->PcbFinishingProgram.Mode.OUTLINE_THROUGH;default->PcbFinishingProgram.Mode.OUTLINE_SKIN;};var f=PcbFinishingProgram.read(p,mode);if(stage==2){drill=f;drillFile=p;}else{outline=f;outlineFile=p;}setFin();refresh();}catch(Exception e){error(e);}}
    private void load(Path path){try{var s=PcbWorkshopState.read(path);live.load(s);previous.setValue(s.grid.lastDepth());showMap.run();refresh();}catch(Exception e){error(e);}}
    void testClips(){if(confirm("Broche arrêtée : après OK, mettre les clips en contact brièvement, puis les séparer."))run.run("Test clips",false,m->live.testClips(m));}
    void zero(){try{double d=n(zeroDistance);if(!live.clips()){testClips();return;}if(confirm("Pointe proche du cuivre à moins de "+d+" mm. Palper directement le cuivre (épaisseur 0) ?"))run.run("Zéro Z cuivre",false,m->live.zeroZ(m,d));}catch(Exception ex){error(ex);}}
    void position(){if(stage==0)select(1);if(confirm("Retirer les clips. Outil et brides dégagés ; monter à Z haut et rejoindre le cuivre de référence ?"))run.run("Position outil",false,m->live.positionTool(m));}
    private void diagnostic(){int choice=JOptionPane.showConfirmDialog(this,"Z haut, outil dégagé et clips RETIRÉS. Oui : 5 s à l'arrêt puis 5 s broche S1000. Non : arrêt uniquement.","Diagnostic",JOptionPane.YES_NO_CANCEL_OPTION);if(choice==JOptionPane.YES_OPTION||choice==JOptionPane.NO_OPTION)run.run("Diagnostic entrées",false,m->live.diagnostic(m,choice==JOptionPane.YES_OPTION));}
    private void runJob(boolean isDry){try{
        if(stage==0){error(new IllegalArgumentException("Choisir Isolation, Perçage ou Détourage"));return;}
        if(stage==2&&drill==null||stage==3&&outline==null){error(new IllegalArgumentException("Choisir le NC de finition"));return;}
        if(live.state()==null)throw new IllegalArgumentException("Carte requise");
        if(!isDry&&stage==3&&live.state().completed.size()<3&&!confirm("Détourage avant que tous les perçages soient enregistrés. Terminer la carte quand même ?"))return;
        if(!isDry&&stage==1&&!live.state().completed.isEmpty()&&!confirm("Revenir à la gravure après perçage : confirmer fraise V re-référencée."))return;
        boolean repeat=stage==1&&n(target)<=live.state().grid.lastDepth()||stage==2&&live.state().completed.contains(live.jobKey());
        if(repeat&&!isDry&&!confirm("Cette profondeur / ce perçage a déjà été effectué. Rejouer depuis le début ?"))return;
        List<Double> passes=stage==1?(multi.isSelected()&&!repeat?PcbHeightMap.depthPlan(live.state().grid.lastDepth(),n(target),n(increment)):List.of(n(target))):List.of();
        String warning=isDry?"Parcours à vide à Z positif, broche arrêtée. Retirer les clips.":"Retirer LES DEUX clips. Vérifier outil, PCB fixé, martyr, brides, aspiration et arrêt matériel."+ (stage==3?" Détourage en dernier : la carte sera clôturée.":"");
        if(!confirm(warning))return;run.run(isDry?"Parcours à vide":stage==1?"Isolation":stage==2?"Perçage":"Détourage",true,m->live.run(m,passes,isDry,repeat,paused));
    }catch(Exception e){error(e);}}
    private void offline(){// Keep R05 exports and calculations available without touching the live machine.
        if(live.state()!=null&&(live.state().pending()||live.state().outlineDone)){error(new IllegalArgumentException("Carte interrompue / clôturée : export bloqué"));return;}
        var p=new PcbPreparationPanel();p.setWorkshopSource(program,live.state()==null?null:live.state().grid);JDialog dialog=new JDialog(SwingUtilities.getWindowAncestor(this),"Calcul / export hors ligne",Dialog.ModalityType.APPLICATION_MODAL);dialog.add(p);dialog.setSize(360,680);dialog.setLocationRelativeTo(this);dialog.setVisible(true);
    }
    PcbMapPanel mapView(){return map;}
    void setInputEnabled(boolean fileActions,boolean machine){connected=machine;free=fileActions;refresh();}
    void setMachineBusy(boolean busy){if(busy)free=false;refresh();}
    void refresh(){
        var s=live.state();if(free&&(s!=rendered||s!=null&&s.grid!=renderedGrid)){rendered=s;renderedGrid=s==null?null:s.grid;map.setSession(renderedGrid);mini.setSession(renderedGrid);if(s!=null)previous.setValue(s.grid.lastDepth());}
        String label=s==null?"Aucune carte":s.outlineDone?"Contour terminé":s.pending()?"Interruption":s.grid.simulated()?"Simulation":live.validation().isEmpty()?"À revalider":"Carte validée";
        status.setText("<html>"+label+(s==null?"":"<br>"+s.grid.map().columns()+" × "+s.grid.map().rows()+" points")+"</html>");map.setValidationText(label);
        ref.setText("Homing "+(live.homed()?"OK":"—")+" · Clips "+(live.clips()?"OK":"—"));
        boolean manual=free&&connected&&live.homed(),selected=stage==0||stage==1||stage==2&&drill!=null||stage==3&&outline!=null;
        for(JComponent c:edits)c.setEnabled(free&&!loading);previous.setEnabled(false);imp.setEnabled(free);open.setEnabled(free);save.setEnabled(free&&s!=null);
        for(JButton b:List.of(test,zero,diagnostic))b.setEnabled(manual);
        scan.setEnabled(manual&&program!=null);boolean available=manual&&s!=null&&!s.outlineDone&&!s.grid.simulated()&&program!=null&&selected;
        for(JButton b:List.of(position,tool,check))b.setEnabled(available&&stage!=0);edge.setEnabled(available&&stage==3&&!s.pending());recover.setEnabled(free&&s!=null&&s.pending()&&stage>=2&&selected);
        runJob.setEnabled(available&&stage!=0);dry.setEnabled(runJob.isEnabled());
    }
}
