/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import com.willwinder.universalgcodesender.listeners.ControllerState;
import com.willwinder.universalgcodesender.listeners.MessageListener;
import com.willwinder.universalgcodesender.listeners.UGSEventListener;
import com.willwinder.universalgcodesender.model.*;
import com.willwinder.universalgcodesender.model.UnitUtils.Units;
import com.willwinder.universalgcodesender.model.events.*;
import com.willwinder.universalgcodesender.services.LookupService;
import com.willwinder.universalgcodesender.services.JogService;
import com.willwinder.universalgcodesender.services.SendProgressService;
import com.willwinder.universalgcodesender.utils.ContinuousJogWorker;
import org.openide.awt.Actions;
import javax.swing.*;
import javax.swing.border.EmptyBorder;
import java.awt.*;
import java.awt.event.*;
import java.io.File;
import java.util.ArrayList;
import java.util.Locale;
import java.util.Objects;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ExecutionException;

/** R06 operator workspace. All machine I/O goes through the existing UGS backend. */
final class PcbDashboard extends JPanel implements UGSEventListener {
    private final JLabel state=PcbUi.muted("Déconnecté"), file=PcbUi.title("Aucun programme NC"),
        percent=PcbUi.label("—",28,PcbUi.CYAN,true), detail=PcbUi.muted("En attente d’un programme"),
        elapsed=PcbUi.muted("Écoulé : —"), remaining=PcbUi.muted("Restant : —"), dimensions=PcbUi.muted("—"),
        profileState=PcbUi.muted("Mode GRBL non lu");
    private final JLabel[] work=new JLabel[3], machine=new JLabel[3];
    private final JButton[] zeros=new JButton[3];
    private final JProgressBar progress=new JProgressBar(0,100){
        @Override protected void paintComponent(Graphics g0){Graphics2D g=(Graphics2D)g0.create();g.setRenderingHint(RenderingHints.KEY_ANTIALIASING,RenderingHints.VALUE_ANTIALIAS_ON);
            int h=Math.max(2,Math.min(8,getHeight()));int y=(getHeight()-h)/2;g.setColor(PcbUi.FIELD);g.fillRoundRect(0,y,getWidth(),h,h,h);g.setColor(PcbUi.CYAN);
            int w=(int)Math.round(getWidth()*getPercentComplete());if(w>0)g.fillRoundRect(0,y,w,h,h,h);g.dispose();}
    };
    private final JButton laserNc=PcbUi.button("Ouvrir NC laser");
    private final JButton pause=PcbUi.button("Ⅱ Pause",PcbUi.PAUSE), cancel=PcbUi.button("■ Arrêter",PcbUi.RED),
        home=PcbUi.button("Homing"), zeroXY=PcbUi.button("Zéro XY"), start=PcbUi.button("▶ Lancer",PcbUi.PRIMARY),
        connect=PcbUi.button("Connecter"), cnc=PcbUi.button("CNC 3018",PcbUi.ACTIVE), laser=PcbUi.button("Laser GRBL"),
        open=PcbUi.button("Ouvrir NC"), importDesign=PcbUi.button("Importer SVG / PCB",PcbUi.PRIMARY),
        probe=PcbUi.button("Palper Z",PcbUi.PRIMARY), changeTool=PcbUi.button("Changer outil"),
        pathTab=PcbUi.button("2D",PcbUi.ACTIVE), mapTab=PcbUi.button("Carte Z");
    private final JTextField port=new JTextField(7);
    private final JSpinner step=new JSpinner(new SpinnerNumberModel(1.0,.01,10.0,.1)), feed=new JSpinner(new SpinnerNumberModel(500,10,1000,10));
    private final JCheckBox hold=new JCheckBox("Maintien");
    private final JCheckBox rapid=new JCheckBox("Rapides");
    private final JTextArea journal=new JTextArea(3,25);
    private final ArrayBlockingQueue<String> logs=new ArrayBlockingQueue<>(512);
    private final ArrayList<JButton> jogButtons=new ArrayList<>();
    private final PcbToolpathPanel toolpath=new PcbToolpathPanel();
    private final PcbPreparationPanel preparation;
    private final JPanel canvasCards=PcbUi.panel(new CardLayout()), rightCards=PcbUi.panel(new CardLayout());
    private final Timer ticker=new Timer(200,e->refresh());
    private final MessageListener messageListener=(type,message)->{if(message!=null){String s=message.length()>1024?message.substring(0,1024):message;if(!logs.offer(s)){logs.poll();logs.offer(s);}}};
    private BackendAPI backend;
    private SendProgressService counter;
    private JogService jogService;
    private ContinuousJogWorker continuous;
    private JButton held;
    private Window attachedWindow;
    private final WindowAdapter windowGuard=new WindowAdapter(){@Override public void windowDeactivated(WindowEvent e){stopHold();}@Override public void windowLostFocus(WindowEvent e){stopHold();}};
    private boolean busy,laserSelected,streamKnown,fileLoading,stopPending;
    private volatile long eventGeneration;
    private String outcome="";
    private File previewFile;
    private boolean previewDirty=true;
    PcbDashboard(){
        super(new BorderLayout(8,8));setBackground(PcbUi.BG);setBorder(new EmptyBorder(8,8,8,8));
        preparation=new PcbPreparationPanel(this::importDesign,this::openNc,this::openScan,()->selectMap(true));
        add(buildHeader(),BorderLayout.NORTH);
        JPanel body=new JPanel(new BorderLayout(8,0));body.setOpaque(false);
        JPanel left=buildLeft();left.setPreferredSize(new Dimension(200,510));body.add(left,BorderLayout.WEST);
        rightCards.add(preparation,"cnc");rightCards.add(buildLaser(),"laser");rightCards.setPreferredSize(new Dimension(236,510));body.add(rightCards,BorderLayout.EAST);
        body.add(buildCenter(),BorderLayout.CENTER);add(body,BorderLayout.CENTER);
        add(buildFooter(),BorderLayout.SOUTH);
        addHierarchyListener(e->{if((e.getChangeFlags()&HierarchyEvent.SHOWING_CHANGED)!=0){if(!isShowing())stopHold();else watchWindow();}});
        cnc.addActionListener(e->selectProfile(false));laser.addActionListener(e->selectProfile(true));
        connect.addActionListener(e->toggleConnection());open.addActionListener(e->openNc());importDesign.addActionListener(e->importDesign());
        home.addActionListener(e->{if(canHome())perform(()->{if(!canHomeIgnoringBusy())throw new IllegalStateException("État machine modifié.");backend.performHomingCycle();});});
        zeroXY.addActionListener(e->zero(new PartialPosition(0.0,0.0,null,Units.MM)));
        probe.addActionListener(e->openProbe());changeTool.addActionListener(e->changeTool());
        start.addActionListener(e->launch());pause.addActionListener(e->{var b=backend;if(b!=null&&!busy&&!stopPending&&held==null&&(b.canPause()||b.isPaused()))perform(b::pauseResume);});
        cancel.addActionListener(e->{var b=backend;if(held!=null){stopHold();return;}if(b!=null&&b.canCancel())stopProgram(b);});
        pathTab.addActionListener(e->selectMap(false));mapTab.addActionListener(e->selectMap(true));rapid.addActionListener(e->toolpath.setRapid(rapid.isSelected()));
        hold.addActionListener(e->stopHold());PcbUi.input(hold);PcbUi.input(rapid);
        refresh();
    }
    private JPanel buildHeader(){
        JPanel h=PcbUi.card(new BorderLayout(9,0));
        JPanel logo=PcbUi.panel(new BorderLayout(5,0));JLabel nv=PcbUi.label("NV",15,Color.WHITE,true);nv.setOpaque(true);nv.setBackground(PcbUi.PRIMARY);nv.setHorizontalAlignment(SwingConstants.CENTER);nv.setPreferredSize(new Dimension(32,32));logo.add(nv,BorderLayout.WEST);logo.add(PcbUi.label("NVPcb R06",19,PcbUi.TEXT,true),BorderLayout.CENTER);h.add(logo,BorderLayout.WEST);
        JPanel mode=PcbUi.panel(new FlowLayout(FlowLayout.LEADING,5,0));cnc.setPreferredSize(new Dimension(94,30));laser.setPreferredSize(new Dimension(94,30));mode.add(cnc);mode.add(laser);h.add(mode,BorderLayout.CENTER);
        JPanel link=PcbUi.panel(new FlowLayout(FlowLayout.RIGHT,5,0));PcbUi.input(port);port.setPreferredSize(new Dimension(77,28));port.setToolTipText("Port GRBL configuré dans UGS ; modifiable avant connexion.");
        link.add(state);link.add(port);link.add(connect);h.add(link,BorderLayout.EAST);return h;
    }
    private JPanel buildLeft(){
        JPanel shell=PcbUi.card(new BorderLayout()), p=PcbUi.scrollStack();
        JPanel head=PcbUi.panel(new BorderLayout());head.add(PcbUi.title("Position pièce"),BorderLayout.WEST);head.add(PcbUi.muted("mm"),BorderLayout.EAST);PcbUi.add(p,head,19);PcbUi.gap(p,5);
        for(int i=0;i<3;i++){final Axis axis=new Axis[]{Axis.X,Axis.Y,Axis.Z}[i];
            JPanel a=PcbUi.fieldPanel(new BorderLayout(5,1));JLabel name=PcbUi.label(axis.name(),15,PcbUi.CYAN,true);
            work[i]=PcbUi.label("—",22,PcbUi.TEXT,true);work[i].setFont(new Font(Font.MONOSPACED,Font.BOLD,22));work[i].setHorizontalAlignment(SwingConstants.RIGHT);
            machine[i]=PcbUi.muted("M —");machine[i].setHorizontalAlignment(SwingConstants.RIGHT);zeros[i]=PcbUi.button("0");
            zeros[i].setPreferredSize(new Dimension(24,22));zeros[i].setToolTipText("Définir zéro "+axis.name()+" dans le repère actif");
            zeros[i].addActionListener(e->zero(PartialPosition.from(axis,0.0,Units.MM)));
            JPanel line=PcbUi.panel(new BorderLayout(3,0));line.setBackground(PcbUi.FIELD);line.add(name,BorderLayout.WEST);line.add(work[i],BorderLayout.CENTER);line.add(zeros[i],BorderLayout.EAST);
            a.add(line,BorderLayout.CENTER);a.add(machine[i],BorderLayout.SOUTH);PcbUi.add(p,a,53);PcbUi.gap(p,5);
        }
        PcbUi.add(p,PcbUi.row(zeroXY,home),28);PcbUi.gap(p,7);PcbUi.separator(p);PcbUi.gap(p,6);
        PcbUi.add(p,PcbUi.title("Déplacements"),18);PcbUi.gap(p,5);
        JPanel pad=PcbUi.panel(new BorderLayout(6,0)),xy=PcbUi.panel(new GridLayout(3,3,4,4)),z=PcbUi.panel(new GridLayout(2,1,0,5));
        String[] glyph={"↖","↑","↗","←","⌂","→","↙","↓","↘"};int n=0;
        for(int dy=1;dy>=-1;dy--)for(int dx=-1;dx<=1;dx++){if(dx==0&&dy==0){JButton h=PcbUi.button(glyph[n],PcbUi.ACTIVE);h.setToolTipText("Homing machine");h.addActionListener(e->home.doClick());xy.add(h);jogButtons.add(h);}else xy.add(jog(glyph[n],dx,dy,0));n++;}
        z.add(jog("Z+",0,0,1));z.add(jog("Z−",0,0,-1));z.setPreferredSize(new Dimension(39,90));pad.add(xy,BorderLayout.CENTER);pad.add(z,BorderLayout.EAST);PcbUi.add(p,pad,96);
        PcbUi.gap(p,6);PcbUi.add(p,PcbUi.muted("Pas (mm)"),14);step.setEditor(new JSpinner.NumberEditor(step,"0.00"));PcbUi.input(step);
        PcbUi.add(p,PcbUi.row(step,hold),27);PcbUi.gap(p,5);PcbUi.add(p,PcbUi.muted("Avance (mm/min)"),14);PcbUi.input(feed);PcbUi.add(p,feed,26);
        PcbUi.gap(p,7);PcbUi.separator(p);PcbUi.gap(p,6);PcbUi.add(p,PcbUi.row(probe,changeTool),29);
        JScrollPane s=PcbUi.scroll(p);s.setHorizontalScrollBarPolicy(ScrollPaneConstants.HORIZONTAL_SCROLLBAR_NEVER);s.getVerticalScrollBar().setUnitIncrement(15);shell.add(s,BorderLayout.CENTER);return shell;
    }
    private JPanel buildCenter(){
        JPanel c=new JPanel(new BorderLayout(0,8));c.setOpaque(false);
        JPanel view=PcbUi.card(new BorderLayout(0,6));
        JPanel header=PcbUi.panel(new BorderLayout(3,0));header.add(PcbUi.title("Parcours NC"),BorderLayout.WEST);
        JPanel tabs=PcbUi.panel(new FlowLayout(FlowLayout.RIGHT,4,0));pathTab.setPreferredSize(new Dimension(42,26));mapTab.setPreferredSize(new Dimension(65,26));
        JButton fit=PcbUi.button("Cadrer");fit.setPreferredSize(new Dimension(56,26));fit.addActionListener(e->toolpath.fit());tabs.add(pathTab);tabs.add(mapTab);tabs.add(fit);header.add(tabs,BorderLayout.EAST);view.add(header,BorderLayout.NORTH);
        canvasCards.add(toolpath,"path");canvasCards.add(preparation.mapView(),"map");view.add(canvasCards,BorderLayout.CENTER);
        JPanel legend=PcbUi.panel(new BorderLayout());JPanel legendItems=PcbUi.panel(new FlowLayout(FlowLayout.LEFT,5,0));legendItems.add(PcbUi.label("● Acquitté",10,PcbUi.CYAN,false));legendItems.add(PcbUi.muted("● Programmé"));legendItems.add(PcbUi.label("⊕ Outil",10,PcbUi.GOLD,false));legend.add(legendItems,BorderLayout.WEST);
        JPanel info=PcbUi.panel(new FlowLayout(FlowLayout.RIGHT,4,0));info.add(rapid);info.add(dimensions);legend.add(info,BorderLayout.EAST);view.add(legend,BorderLayout.SOUTH);
        c.add(view,BorderLayout.CENTER);
        JPanel job=PcbUi.card(new BorderLayout(0,5));JPanel r=PcbUi.panel(new BorderLayout());JPanel files=PcbUi.stack();PcbUi.add(files,PcbUi.muted("PROGRAMME NC"),13);PcbUi.add(files,file,22);r.add(files,BorderLayout.CENTER);r.add(percent,BorderLayout.EAST);job.add(r,BorderLayout.NORTH);
        PcbUi.progress(progress);job.add(progress,BorderLayout.CENTER);JPanel stats=PcbUi.panel(new BorderLayout(5,0));stats.add(detail,BorderLayout.CENTER);JPanel times=PcbUi.panel(new FlowLayout(FlowLayout.RIGHT,4,0));times.add(elapsed);times.add(remaining);stats.add(times,BorderLayout.EAST);job.add(stats,BorderLayout.SOUTH);job.setPreferredSize(new Dimension(250,100));c.add(job,BorderLayout.SOUTH);return c;
    }
    private JPanel buildLaser(){JPanel card=PcbUi.card(new BorderLayout());JPanel p=PcbUi.stack();
        PcbUi.add(p,PcbUi.title("Atelier laser"),20);PcbUi.gap(p,7);PcbUi.add(p,importDesign,31);PcbUi.gap(p,5);laserNc.addActionListener(e->openNc());PcbUi.add(p,laserNc,28);PcbUi.gap(p,10);
        PcbUi.add(p,PcbUi.muted("<html>Contours, remplissage et raster<br>dans le Designer UGS.</html>"),38);PcbUi.gap(p,6);
        PcbUi.add(p,PcbUi.muted("<html>Mode $32=1 requis au lancement.<br>Aucun paramètre firmware modifié.</html>"),38);
        card.add(p,BorderLayout.NORTH);return card;}
    private JPanel buildFooter(){
        JPanel f=PcbUi.card(new BorderLayout(12,0));JPanel log=PcbUi.panel(new BorderLayout(0,3));log.add(PcbUi.title("Journal GRBL"),BorderLayout.NORTH);journal.setEditable(false);PcbUi.area(journal);log.add(PcbUi.scroll(journal),BorderLayout.CENTER);f.add(log,BorderLayout.CENTER);
        JPanel actions=PcbUi.panel(new BorderLayout(0,6));actions.add(profileState,BorderLayout.NORTH);actions.add(PcbUi.row(start,pause,cancel),BorderLayout.CENTER);actions.setPreferredSize(new Dimension(310,54));f.add(actions,BorderLayout.EAST);f.setPreferredSize(new Dimension(450,81));return f;
    }
    private JButton jog(String label,int dx,int dy,int dz){
        JButton b=PcbUi.button(label);b.setFont(PcbUi.font(15,true));jogButtons.add(b);
        b.addActionListener(e->{if(!hold.isSelected()&&canManual()){try{step.commitEdit();feed.commitEdit();double s=((Number)step.getValue()).doubleValue();double f=((Number)feed.getValue()).doubleValue();
                    PartialPosition p=new PartialPosition(dx==0?null:dx*s,dy==0?null:dy*s,dz==0?null:dz*s,Units.MM);
                    perform(()->{if(!idle())throw new IllegalStateException("Machine non Idle.");backend.adjustManualLocation(p,dz==0?f:Math.min(f,300));});
                }catch(Exception ex){error(ex.getMessage());}}});
        b.addMouseListener(new MouseAdapter(){
            @Override public void mousePressed(MouseEvent e){if(SwingUtilities.isLeftMouseButton(e)&&hold.isSelected())beginHold(b,dx,dy,dz);}
            @Override public void mouseReleased(MouseEvent e){if(held==b)stopHold();}
            @Override public void mouseExited(MouseEvent e){if(held==b)stopHold();}
        });
        b.addFocusListener(new FocusAdapter(){@Override public void focusLost(FocusEvent e){if(held==b)stopHold();}});
        return b;
    }
    private void beginHold(JButton b,int dx,int dy,int dz){
        if(!canManual()||continuous==null||jogService==null||!backend.getController().getCapabilities().hasContinuousJogging())return;
        try{feed.commitEdit();int f=((Number)feed.getValue()).intValue();jogService.setUnits(Units.MM);jogService.setFeedRate(dz==0?f:Math.min(f,300));
            held=b;continuous.setDirection(dx,dy,dz);continuous.start();refresh();
        }catch(Exception ex){stopHold();error(ex.getMessage());}
    }
    private void stopHold(){
        if(held==null)return;held=null;
        if(continuous!=null)continuous.stop();
        BackendAPI b=backend;if(jogService!=null&&b!=null&&b.isConnected()&&(b.getControllerState()==ControllerState.JOG||b.getControllerState()==ControllerState.IDLE))jogService.cancelJog();
    }
    private void watchWindow(){
        Window window=SwingUtilities.getWindowAncestor(this);
        if(window==attachedWindow)return;if(attachedWindow!=null){attachedWindow.removeWindowListener(windowGuard);attachedWindow.removeWindowFocusListener(windowGuard);}
        attachedWindow=window;if(window!=null){window.addWindowListener(windowGuard);window.addWindowFocusListener(windowGuard);}
    }
    void attach(){
        if(backend!=null)return;
        backend=LookupService.lookup(BackendAPI.class);counter=LookupService.lookup(SendProgressService.class);
        if(backend==null){refresh();return;}eventGeneration++;backend.addUGSEventListener(this);backend.addMessageListener(messageListener);
        jogService=new JogService(backend);continuous=new ContinuousJogWorker(backend,jogService); // constructor registers worker
        port.setText(backend.getSettings().getPort());previewDirty=true;watchWindow();ticker.start();refresh();
    }
    void detach(){
        stopHold();ticker.stop();eventGeneration++;if(continuous!=null){continuous.destroy();continuous=null;}
        if(backend!=null){backend.removeUGSEventListener(this);backend.removeMessageListener(messageListener);}
        if(attachedWindow!=null){attachedWindow.removeWindowListener(windowGuard);attachedWindow.removeWindowFocusListener(windowGuard);attachedWindow=null;}
        backend=null;counter=null;jogService=null;previewFile=null;previewDirty=true;streamKnown=false;fileLoading=false;outcome="";toolpath.load(null);logs.clear();
    }
    @Override public void UGSEvent(UGSEvent event){
        long current=eventGeneration;
        SwingUtilities.invokeLater(()->{if(current!=eventGeneration||backend==null)return;
            if(event instanceof FileStateEvent f&&(f.getFileState()==FileState.OPENING_FILE||f.getFileState()==FileState.FILE_LOADED||f.getFileState()==FileState.FILE_UNLOADED)){
                outcome="";streamKnown=false;previewDirty=true;fileLoading=f.getFileState()==FileState.OPENING_FILE;toolpath.clearAcknowledged();
                if(f.getFileState()==FileState.OPENING_FILE||f.getFileState()==FileState.FILE_UNLOADED){toolpath.load(null);previewFile=null;}
            }
            if(event instanceof StreamEvent s){switch(s.getType()){
                case STREAM_STARTED -> {outcome="running";streamKnown=true;toolpath.clearAcknowledged();}
                case STREAM_CANCELED -> {outcome="cancelled";streamKnown=false;}
                case STREAM_COMPLETE -> {outcome="finished";streamKnown=false;}
                default -> { }
            }}
            if(event instanceof CommandEvent e&&streamKnown&&e.getCommandEventType()==CommandEventType.COMMAND_COMPLETE&&e.getCommand().isOk()&&!e.getCommand().isImmediate())toolpath.acknowledge(e.getCommand().getCommandNumber());
        });
    }
    private void refresh(){
        var b=backend;var c=counter;boolean connected=b!=null&&b.isConnected(),running=b!=null&&b.isSendingFile();
        ControllerState st=b==null?ControllerState.DISCONNECTED:b.getControllerState();
        if(held!=null&&(!connected||running||st!=ControllerState.JOG&&st!=ControllerState.IDLE))stopHold();
        boolean manual=canManual(),free=!busy&&!stopPending&&!running&&held==null;
        state.setText(connected?st.name():(st==ControllerState.CONNECTING?"Connexion…":"Déconnecté"));state.setForeground(connected?PcbUi.GREEN:PcbUi.MUTED);
        connect.setText(connected?"Déconnecter":"Connecter");
        connect.setEnabled(b!=null&&free&&(st==ControllerState.DISCONNECTED||connected&&st!=ControllerState.CONNECTING));port.setEnabled(b!=null&&free&&st==ControllerState.DISCONNECTED);
        cnc.setEnabled(free);laser.setEnabled(free);open.setEnabled(b!=null&&free&&(!connected||idle()));importDesign.setEnabled(open.isEnabled());laserNc.setEnabled(open.isEnabled());preparation.setInputEnabled(open.isEnabled(),manual&&!laserSelected);
        String mode=laserMode();boolean matches=mode.equals(laserSelected?"1":"0");
        profileState.setText(!connected?"Déconnecté · "+(laserSelected?"Laser GRBL":"CNC 3018"):mode.isEmpty()?"$32 inconnu — lancement indisponible":"$32="+mode+(matches?" · profil cohérent":" · profil incompatible")+"  ·  "+st);
        profileState.setForeground(matches?PcbUi.GREEN:PcbUi.MUTED);
        Position w=connected?b.getWorkPosition():null,m=connected?b.getMachinePosition():null;
        Axis[] axes={Axis.X,Axis.Y,Axis.Z};for(int i=0;i<3;i++){work[i].setText(position(w,axes[i]));machine[i].setText("M "+position(m,axes[i]));zeros[i].setEnabled(manual);}
        toolpath.setTool(w);dimensions.setText(toolpath.dimensions());
        for(JButton j:jogButtons)j.setEnabled(manual||held==j);step.setEnabled(manual&&held==null);feed.setEnabled(manual&&held==null);
        hold.setEnabled(held==null&&manual&&b.getController()!=null&&b.getController().getCapabilities().hasContinuousJogging());
        home.setEnabled(canHome());zeroXY.setEnabled(manual);probe.setEnabled(manual&&!laserSelected);changeTool.setEnabled(probe.isEnabled());mapTab.setEnabled(!laserSelected);
        preparation.setMachineBusy(running||busy||stopPending||held!=null);start.setEnabled(canLaunch());pause.setEnabled(b!=null&&!busy&&!stopPending&&held==null&&(b.canPause()||b.isPaused()));cancel.setEnabled(held!=null||!stopPending&&b!=null&&b.canCancel());
        pause.setText(b!=null&&b.isPaused()?"▶ Reprendre":"Ⅱ Pause");
        File f=b==null?null:b.getGcodeFile(),processed=b==null?null:b.getProcessedGcodeFile();
        if(!fileLoading&&(previewDirty||!Objects.equals(processed,previewFile))){previewDirty=false;previewFile=processed;toolpath.load(processed);}
        file.setText(f==null?"Aucun programme NC":f.getName());file.setToolTipText(f==null?null:f.getAbsolutePath());
        int n=c==null?0:Math.max(0,c.getNumRows()),done=c==null?0:Math.max(0,Math.min(n,c.getNumCompletedRows()));
        boolean finalIdle="finished".equals(outcome)&&connected&&st==ControllerState.IDLE&&!running;int p=PcbProgress.percent(done,n,finalIdle);
        progress.setValue(f==null?0:p);percent.setText(f==null?"—":p+" %");detail.setText(f==null?"Aucun NC":done+" / "+n+" acquittées"+("cancelled".equals(outcome)?" · interrompu":finalIdle?" · terminé":""));
        elapsed.setText("Écoulé "+(c==null?"—":duration(c.getDuration())));remaining.setText("Restant "+(running&&c!=null?duration(c.getRemainingDuration()):"—"));
        String msg;StringBuilder pending=new StringBuilder();for(int i=0;i<200&&(msg=logs.poll())!=null;i++){pending.append(msg);if(!msg.endsWith("\n"))pending.append('\n');}
        if(pending.length()>0){journal.append(pending.toString());if(journal.getDocument().getLength()>10000)try{journal.getDocument().remove(0,journal.getDocument().getLength()-8000);}catch(Exception ignored){}journal.setCaretPosition(journal.getDocument().getLength());}
    }
    private void selectProfile(boolean selected){if(busy||held!=null||backend!=null&&backend.isSendingFile())return;laserSelected=selected;
        cnc.setBackground(selected?PcbUi.BUTTON:PcbUi.ACTIVE);laser.setBackground(selected?PcbUi.ACTIVE:PcbUi.BUTTON);cnc.repaint();laser.repaint();((CardLayout)rightCards.getLayout()).show(rightCards,selected?"laser":"cnc");
        if(selected)selectMap(false);refresh();}
    private void selectMap(boolean selected){if(selected&&laserSelected)return;((CardLayout)canvasCards.getLayout()).show(canvasCards,selected?"map":"path");pathTab.setBackground(selected?PcbUi.BUTTON:PcbUi.ACTIVE);mapTab.setBackground(selected?PcbUi.ACTIVE:PcbUi.BUTTON);pathTab.repaint();mapTab.repaint();}
    private boolean idle(){var b=backend;return b!=null&&b.isConnected()&&b.getControllerState()==ControllerState.IDLE&&!b.isSendingFile();}
    private boolean canManual(){return !busy&&!stopPending&&held==null&&idle();}
    private boolean canHomeIgnoringBusy(){var b=backend;return b!=null&&b.isConnected()&&!b.isSendingFile()&&held==null&&(b.getControllerState()==ControllerState.IDLE||b.getControllerState()==ControllerState.ALARM);}
    private boolean canHome(){return !busy&&!stopPending&&canHomeIgnoringBusy();}
    private boolean canLaunch(){return !busy&&!stopPending&&!fileLoading&&held==null&&idle()&&backend.canSend()&&laserMode().equals(laserSelected?"1":"0");}
    private void toggleConnection(){var b=backend;if(b==null||busy||stopPending||held!=null||b.isSendingFile())return;
        if(b.isConnected()){perform(b::disconnect);return;}
        if(b.getControllerState()!=ControllerState.DISCONNECTED)return;String requested=port.getText().trim();if(requested.isEmpty()){error("Choisir le port série.");return;}
        String firmware=b.getSettings().getFirmwareVersion();String baud=b.getSettings().getPortRate();if(firmware==null||!firmware.toLowerCase(Locale.ROOT).startsWith("grbl")){error("Sélectionner le firmware GRBL dans la barre UGS.");return;}
        try{int rate=Integer.parseInt(baud);perform(()->{b.getSettings().setPort(requested);b.connect(firmware,requested,rate);});}catch(Exception e){error("Débit série UGS invalide.");}}
    private void zero(PartialPosition p){if(canManual())perform(()->{if(!idle())throw new IllegalStateException("Machine non Idle.");backend.setWorkPosition(p);});}
    private void launch(){if(!canLaunch())return;boolean selected=laserSelected;
        String m=selected?"Vérifier foyer, capot, ventilation et puissance S du NC. Mode $32=1.":"Vérifier G54, outil, brides et NC. La carte doit être revalidée. Ce bouton envoie le fichier UGS, pas une compensation automatique.";
        if(JOptionPane.showConfirmDialog(this,m,"Lancer le programme",JOptionPane.OK_CANCEL_OPTION)!=JOptionPane.OK_OPTION)return;
        perform(()->{if(!idle()||!backend.canSend()||!laserMode().equals(selected?"1":"0"))throw new IllegalStateException("Profil machine ou état modifié.");backend.send();});
    }
    private void stopProgram(BackendAPI b){if(stopPending)return;stopPending=true;refresh();new SwingWorker<Void,Void>(){protected Void doInBackground()throws Exception{if(b.isConnected()&&b.canCancel())b.cancel();return null;}protected void done(){stopPending=false;try{get();}catch(Exception e){error(e.getMessage());}refresh();}}.execute();}
    private void openNc(){var b=backend;if(b==null||busy||stopPending||held!=null||b.isSendingFile()||b.isConnected()&&!idle())return;JFileChooser c=new JFileChooser();if(c.showOpenDialog(this)==JFileChooser.APPROVE_OPTION){File f=c.getSelectedFile();perform(()->{if(b.isSendingFile()||b.isConnected()&&!idle())throw new IllegalStateException("Machine occupée.");b.setGcodeFile(f);});}}
    private void importDesign(){var b=backend;if(b==null||busy||stopPending||held!=null||b.isSendingFile()||b.isConnected()&&!idle())return;Action a=Actions.forID("File","NVPcbImportAction");if(a==null)error("Module Designer indisponible.");else a.actionPerformed(new ActionEvent(this,0,"import"));}
    private void openProbe(){if(canManual()&&!laserSelected)openNativeWindow("com.willwinder.ugs.platform.probe.ProbeTopComponent.renamed");}
    private void openScan(){if(canManual()&&!laserSelected)openNativeWindow("com.willwinder.ugs.platform.surfacescanner.AutoLevelerTopComponent");}
    private void changeTool(){if(!canManual()||laserSelected)return;
        int choice=JOptionPane.showConfirmDialog(this,"Changement manuel : dégager l’outil avec les déplacements Z, arrêter et isoler la broche avant de toucher l’outil. Après montage, référencer l’outil et revalider la carte. Ouvrir le palpeur UGS ?","Changer outil",JOptionPane.OK_CANCEL_OPTION);
        if(choice==JOptionPane.OK_OPTION)openProbe();}
    private void openNativeWindow(String id){Action a=Actions.forID("Window",id);if(a==null)error("Module UGS indisponible.");else a.actionPerformed(new ActionEvent(this,0,"open"));}
    private String laserMode(){var b=backend;if(b==null||!b.isConnected()||b.getController()==null)return "";try{var s=b.getController().getFirmwareSettings().getSetting("$32");if(s.isEmpty())return "";double v=Double.parseDouble(s.get().getValue());return v==0?"0":v==1?"1":"";}catch(Exception e){return "";}}
    private static String position(Position p,Axis a){if(p==null)return "—";double v=p.getPositionIn(Units.MM).get(a);return Double.isFinite(v)?String.format(Locale.ROOT,"%.3f",v):"—";}
    private static String duration(long ms){if(ms<0)return "—";long s=ms/1000;return String.format(Locale.ROOT,"%02d:%02d:%02d",s/3600,(s/60)%60,s%60);}
    private void error(String msg){JOptionPane.showMessageDialog(this,msg==null?"Erreur UGS":msg,"NVPcb",JOptionPane.ERROR_MESSAGE);}
    @FunctionalInterface interface Operation{void run()throws Exception;}
    private void perform(Operation op){if(busy||stopPending)return;busy=true;refresh();new SwingWorker<Void,Void>(){
        protected Void doInBackground()throws Exception{op.run();return null;}
        protected void done(){busy=false;try{get();}catch(Exception e){Throwable cause=e instanceof ExecutionException&&e.getCause()!=null?e.getCause():e;error(cause.getMessage());}refresh();}
    }.execute();}
}
