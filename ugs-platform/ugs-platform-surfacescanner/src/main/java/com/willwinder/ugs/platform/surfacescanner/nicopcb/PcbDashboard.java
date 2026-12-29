/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import com.willwinder.universalgcodesender.listeners.UGSEventListener;
import com.willwinder.universalgcodesender.model.*;
import com.willwinder.universalgcodesender.model.UnitUtils.Units;
import com.willwinder.universalgcodesender.model.events.StreamEvent;
import com.willwinder.universalgcodesender.model.events.FileStateEvent;
import com.willwinder.universalgcodesender.model.events.FileState;
import com.willwinder.universalgcodesender.services.LookupService;
import com.willwinder.universalgcodesender.services.SendProgressService;
import org.openide.awt.Actions;
import javax.swing.*;
import javax.swing.border.EmptyBorder;
import java.awt.*;
import java.util.Locale;
import java.util.concurrent.ExecutionException;

/** Operator monitor using the same controller and progress service as UGS. */
final class PcbDashboard extends JPanel implements UGSEventListener {
    static final Color NAVY=new Color(19,38,61), BLUE=new Color(32,112,189), PALE=new Color(226,237,249);
    private final JLabel state=new JLabel("Déconnecté"), file=new JLabel("Aucun programme NC");
    private final JLabel[] work=new JLabel[3], machine=new JLabel[3];
    private final JLabel percent=new JLabel("—"), detail=new JLabel("En attente d’un programme");
    private final JLabel elapsed=new JLabel("Écoulé : —"), remaining=new JLabel("Restant : —");
    private final JProgressBar progress=new JProgressBar(0,100);
    private final JButton pause=new JButton("Pause / reprendre"), cancel=new JButton("Arrêter"), home=new JButton("Homing");
    private final JComboBox<String> profile=new JComboBox<>(new String[]{"CNC 3018","Laser GRBL"});
    private final JLabel profileState=new JLabel("Mode GRBL non lu");
    private final JButton start=new JButton("Lancer NC"), design=new JButton("Importer PCB / SVG…");
    private final JButton jog=new JButton("Déplacements"), probe=new JButton("Palpeur Z"), scan=new JButton("Carte UGS");
    private BackendAPI backend;
    private SendProgressService counter;
    private final Timer ticker=new Timer(200,e->refresh());
    private boolean busy;
    private volatile String outcome="";
    PcbDashboard(){
        super(new BorderLayout(8,8));setBorder(new EmptyBorder(10,10,10,10));
        JPanel header=new JPanel(new BorderLayout());header.setBackground(NAVY);header.setBorder(new EmptyBorder(10,14,10,14));
        JLabel brand=new JLabel("NVPcb  /  R05");brand.setForeground(Color.WHITE);brand.setFont(brand.getFont().deriveFont(Font.BOLD,22f));header.add(brand,BorderLayout.WEST);
        state.setForeground(Color.WHITE);state.setFont(state.getFont().deriveFont(Font.BOLD));header.add(state,BorderLayout.EAST);add(header,BorderLayout.NORTH);
        JPanel center=new JPanel(new BorderLayout(8,8));
        JPanel axes=new JPanel(new GridLayout(1,3,7,0));
        for(int i=0;i<3;i++){
            JPanel a=new JPanel();a.setLayout(new BoxLayout(a,BoxLayout.Y_AXIS));a.setBackground(NAVY);a.setBorder(new EmptyBorder(8,12,8,12));
            JLabel label=new JLabel("XYZ".charAt(i)+"  •  mm");label.setForeground(new Color(164,195,225));label.setFont(label.getFont().deriveFont(Font.BOLD));a.add(label);
            work[i]=new JLabel("—");work[i].setForeground(Color.WHITE);work[i].setFont(new Font(Font.MONOSPACED,Font.BOLD,27));a.add(work[i]);
            machine[i]=new JLabel("Machine : —");machine[i].setForeground(new Color(190,211,235));a.add(machine[i]);axes.add(a);
        }
        center.add(axes,BorderLayout.NORTH);
        JPanel job=new JPanel(new BorderLayout(5,5));job.setBorder(new EmptyBorder(7,4,0,4));
        JPanel row=new JPanel(new BorderLayout());file.setFont(file.getFont().deriveFont(Font.BOLD,15f));row.add(file,BorderLayout.CENTER);percent.setFont(percent.getFont().deriveFont(Font.BOLD,24f));percent.setForeground(BLUE);row.add(percent,BorderLayout.EAST);job.add(row,BorderLayout.NORTH);
        progress.setForeground(BLUE);progress.setPreferredSize(new Dimension(120,12));job.add(progress,BorderLayout.CENTER);
        JPanel stats=new JPanel(new GridLayout(2,1,2,2));stats.add(detail);JPanel times=new JPanel(new GridLayout(1,2));times.add(elapsed);times.add(remaining);stats.add(times);job.add(stats,BorderLayout.SOUTH);center.add(job,BorderLayout.CENTER);
        JPanel buttons=new JPanel(new GridLayout(2,5,5,5));buttons.add(home);buttons.add(pause);buttons.add(cancel);JButton open=new JButton("Ouvrir NC dans UGS…");buttons.add(open);buttons.add(start);buttons.add(design);buttons.add(jog);buttons.add(probe);buttons.add(scan);
        JPanel controls=new JPanel(new BorderLayout(2,2));
        JPanel profiles=new JPanel(new FlowLayout(FlowLayout.LEADING,6,0));
        profiles.add(new JLabel("Profil :"));profiles.add(profile);profiles.add(profileState);
        controls.add(profiles,BorderLayout.NORTH);controls.add(buttons,BorderLayout.SOUTH);
        center.add(controls,BorderLayout.SOUTH);add(center,BorderLayout.CENTER);
        profile.addActionListener(e->refresh());
        jog.addActionListener(e->openNativeWindow("com.willwinder.ugs.nbp.jog.JogTopComponent"));
        probe.addActionListener(e->openNativeWindow("com.willwinder.ugs.platform.probe.ProbeTopComponent.renamed"));
        scan.addActionListener(e->openNativeWindow("com.willwinder.ugs.platform.surfacescanner.AutoLevelerTopComponent"));
        design.addActionListener(e->{
            if(backend!=null && (backend.isSendingFile()||backend.isConnected()&&!backend.isIdle()))return;
            Action action=Actions.forID("File","NVPcbImportAction");
            if(action==null)JOptionPane.showMessageDialog(this,"Module Designer indisponible.");
            else action.actionPerformed(new java.awt.event.ActionEvent(this,0,"import"));
        });
        start.addActionListener(e->{
            if(!canLaunch())return;
            boolean laser=profile.getSelectedIndex()==1;
            String message=laser?"Vérifier le foyer, la ventilation, le capot et la puissance S du NC. Laser GRBL en mode $32=1.":"Vérifier origine G54, outil, brides et NC. La carte PCB doit être revalidée : ce bouton lance le fichier UGS, pas la compensation.";
            if(JOptionPane.showConfirmDialog(this,message,"Lancer le programme",JOptionPane.OK_CANCEL_OPTION)!=JOptionPane.OK_OPTION)return;
            perform(()->{if(!backend.isConnected()||!backend.isIdle()||!backend.canSend()||!laserMode().equals(laser?"1":"0"))throw new IllegalStateException("Profil machine ou état modifié.");backend.send();});
        });
        home.addActionListener(e->{if(backend!=null&&backend.isConnected()&&backend.isIdle())perform(()->backend.performHomingCycle());});
        pause.addActionListener(e->{if(backend!=null&&backend.canPause())perform(()->backend.pauseResume());});
        cancel.addActionListener(e->{if(backend!=null&&backend.canCancel())perform(()->backend.cancel());});
        open.addActionListener(e->{if(backend==null||backend.isSendingFile())return;JFileChooser c=new JFileChooser();if(c.showOpenDialog(this)==JFileChooser.APPROVE_OPTION){var f=c.getSelectedFile();perform(()->{if(backend.isSendingFile()||backend.isConnected()&&!backend.isIdle())throw new IllegalStateException("Machine occupée");backend.setGcodeFile(f);});}});
        home.setEnabled(false);pause.setEnabled(false);cancel.setEnabled(false);start.setEnabled(false);
    }
    void attach(){
        if(backend!=null)return;
        backend=LookupService.lookup(BackendAPI.class);
        counter=LookupService.lookup(SendProgressService.class);
        backend.addUGSEventListener(this);ticker.start();refresh();
    }
    void detach(){ticker.stop();if(backend!=null)backend.removeUGSEventListener(this);backend=null;counter=null;}
    @Override public void UGSEvent(UGSEvent event){
        if(event instanceof FileStateEvent f && (f.getFileState()==FileState.OPENING_FILE||f.getFileState()==FileState.FILE_LOADED||f.getFileState()==FileState.FILE_UNLOADED)) outcome="";
        if(event instanceof StreamEvent s) {
            switch(s.getType()){
                case STREAM_STARTED -> outcome="running";
                case STREAM_CANCELED -> outcome="cancelled";
                case STREAM_COMPLETE -> outcome="finished";
                default -> { }
            }
        }
    }
    private void refresh(){
        var b=backend;var c=counter;if(b==null||c==null)return;
        boolean connected=b.isConnected(), running=b.isSendingFile();
        String mode=laserMode();
        boolean matches=mode.equals(profile.getSelectedIndex()==1?"1":"0");
        profileState.setText(!connected?"Déconnecté":mode.isEmpty()?"$32 inconnu — lancement indisponible":"$32="+mode+(matches?" · profil cohérent":" · profil incompatible"));
        profileState.setForeground(matches?new Color(26,120,83):new Color(163,77,24));
        profile.setEnabled(!running&&!busy);jog.setEnabled(!running&&!busy);probe.setEnabled(!busy&&!running&&profile.getSelectedIndex()==0);scan.setEnabled(probe.isEnabled());design.setEnabled(!busy&&!running&&(!connected||b.isIdle()));start.setEnabled(!busy&&canLaunch());
        state.setText(connected?b.getControllerState().name():"Déconnecté");state.setForeground(connected?new Color(163,224,198):Color.WHITE);
        Position w=connected?b.getWorkPosition():null,m=connected?b.getMachinePosition():null;
        Axis[] axes={Axis.X,Axis.Y,Axis.Z};
        for(int i=0;i<3;i++){
            work[i].setText(position(w,axes[i]));machine[i].setText("Machine : "+position(m,axes[i]));
        }
        var f=b.getGcodeFile();file.setText(f==null?"Aucun programme NC":f.getName());
        int n=Math.max(0,c.getNumRows()),done=Math.max(0,Math.min(n,c.getNumCompletedRows()));
        boolean finalIdle="finished".equals(outcome)&&connected&&b.getControllerState()==com.willwinder.universalgcodesender.listeners.ControllerState.IDLE&&b.isIdle()&&!running;
        int p=PcbProgress.percent(done,n,finalIdle);
        progress.setValue(f==null?0:p);percent.setText(f==null?"—":p+" %");
        String status=running?(b.isPaused()?"En pause":"En cours"):"cancelled".equals(outcome)?"Interrompu":finalIdle?"Terminé":n>0?"Prêt / non confirmé":"En attente";
        detail.setText(status+"  ·  "+done+" / "+n+" lignes acquittées"+(running&&done==n?" · fin des mouvements":""));
        elapsed.setText("Écoulé : "+duration(c.getDuration()));remaining.setText("Restant estimé : "+(running?duration(c.getRemainingDuration()):"—"));
        home.setEnabled(!busy&&connected&&b.isIdle()&&!running);
        pause.setEnabled(!busy&&connected&&b.canPause());cancel.setEnabled(!busy&&connected&&b.canCancel());
        pause.setText(b.isPaused()?"Reprendre":"Pause");
    }
    private void openNativeWindow(String id){
        Action a=Actions.forID("Window",id);
        if(a!=null)a.actionPerformed(new java.awt.event.ActionEvent(this,0,"open"));
        else JOptionPane.showMessageDialog(this,"Module UGS indisponible.");
    }
    private String laserMode(){
        var b=backend;
        if(b==null||!b.isConnected()||b.getController()==null)return "";
        try {
            var setting=b.getController().getFirmwareSettings().getSetting("$32");
            if(setting.isEmpty())return "";
            double v=Double.parseDouble(setting.get().getValue());
            return v==0?"0":v==1?"1":"";
        }catch(Exception e){return "";}
    }
    private boolean canLaunch(){
        var b=backend;
        return b!=null&&b.isConnected()&&b.isIdle()&&b.canSend()&&!b.isSendingFile()
            && laserMode().equals(profile.getSelectedIndex()==1?"1":"0");
    }
    private static String position(Position p,Axis a){if(p==null)return "—";double v=p.getPositionIn(Units.MM).get(a);return Double.isFinite(v)?String.format(Locale.ROOT,"%+.3f",v):"—";}
    private static String duration(long ms){if(ms<0)return "—";long s=ms/1000;return String.format(Locale.ROOT,"%02d:%02d:%02d",s/3600,(s/60)%60,s%60);}
    @FunctionalInterface interface Operation {void run() throws Exception;}
    private void perform(Operation op){
        if(busy)return;busy=true;refresh();
        new SwingWorker<Void,Void>(){
            protected Void doInBackground() throws Exception{op.run();return null;}
            protected void done(){busy=false;try{get();}catch(Exception ex){Throwable cause=ex instanceof ExecutionException&&ex.getCause()!=null?ex.getCause():ex;JOptionPane.showMessageDialog(PcbDashboard.this,cause.getMessage(),"NVPcb",JOptionPane.ERROR_MESSAGE);}refresh();}
        }.execute();
    }
}
