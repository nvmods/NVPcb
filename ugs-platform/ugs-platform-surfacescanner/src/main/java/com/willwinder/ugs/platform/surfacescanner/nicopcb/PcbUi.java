/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import javax.swing.*;
import javax.swing.border.*;
import javax.swing.plaf.basic.BasicProgressBarUI;
import javax.swing.plaf.basic.BasicScrollBarUI;
import java.awt.*;

/** Local theme: does not modify the global NetBeans/UGS look-and-feel. */
final class PcbUi {
    static final Color BG=c(16,24,34), PANEL=c(23,35,49), FIELD=c(16,27,40), BORDER=c(43,60,78),
        TEXT=c(237,245,253), MUTED=c(145,166,187), CYAN=c(85,194,235), GREEN=c(115,219,178), GOLD=c(255,203,120),
        BUTTON=c(34,54,74), PRIMARY=c(33,121,183), ACTIVE=c(39,79,112), RED=c(99,45,59), PAUSE=c(99,70,37);
    private PcbUi(){}
    static Color c(int r,int g,int b){return new Color(r,g,b);}
    static Font font(int size,boolean bold){return new Font(Font.SANS_SERIF,bold?Font.BOLD:Font.PLAIN,size);}
    static JLabel label(String s,int size,Color color,boolean bold){JLabel l=new JLabel(s);l.setFont(font(size,bold));l.setForeground(color);return l;}
    static JLabel title(String s){return label(s,13,TEXT,true);}
    static JLabel muted(String s){return label(s,10,MUTED,false);}
    static JPanel panel(LayoutManager layout){JPanel p=new JPanel(layout);p.setOpaque(true);p.setBackground(PANEL);return p;}
    static JPanel row(Component... cs){JPanel p=panel(new GridLayout(1,cs.length,5,0));for(Component c:cs)p.add(c);return p;}
    static JPanel stack(){JPanel p=panel(null);p.setLayout(new BoxLayout(p,BoxLayout.Y_AXIS));return p;}
    static JPanel scrollStack(){return new ScrollColumn();}
    private static final class ScrollColumn extends JPanel implements Scrollable {
        ScrollColumn(){setBackground(PANEL);setLayout(new BoxLayout(this,BoxLayout.Y_AXIS));}
        public Dimension getPreferredScrollableViewportSize(){return getPreferredSize();}
        public int getScrollableUnitIncrement(Rectangle r,int o,int d){return 16;}
        public int getScrollableBlockIncrement(Rectangle r,int o,int d){return Math.max(16,r.height-16);}
        public boolean getScrollableTracksViewportWidth(){return true;}
        public boolean getScrollableTracksViewportHeight(){return false;}
    }
    static JPanel card(LayoutManager layout){JPanel p=panel(layout);p.setBorder(new CompoundBorder(new LineBorder(BORDER,1,true),new EmptyBorder(9,10,9,10)));return p;}
    static JPanel fieldPanel(LayoutManager layout){JPanel p=panel(layout);p.setBackground(FIELD);p.setBorder(new CompoundBorder(new LineBorder(BORDER,1,true),new EmptyBorder(5,7,5,7)));return p;}
    static void add(JPanel stack,JComponent c,int height){c.setAlignmentX(Component.LEFT_ALIGNMENT);c.setMaximumSize(new Dimension(Integer.MAX_VALUE,height));c.setPreferredSize(new Dimension(c.getPreferredSize().width,height));stack.add(c);}
    static void gap(JPanel p,int h){p.add(Box.createVerticalStrut(h));}
    static void separator(JPanel p){JSeparator s=new JSeparator();s.setForeground(BORDER);s.setBackground(BORDER);add(p,s,1);}
    static JButton button(String text){return button(text,BUTTON);}
    static JButton button(String text,Color color){JButton b=new JButton(text){
        @Override protected void paintComponent(Graphics g0){
            Graphics2D g=(Graphics2D)g0.create();g.setRenderingHint(RenderingHints.KEY_ANTIALIASING,RenderingHints.VALUE_ANTIALIAS_ON);
            Color base=isEnabled()?getBackground():getBackground().darker();
            if(isEnabled()&&getModel().isPressed())base=base.darker();else if(isEnabled()&&getModel().isRollover())base=base.brighter();
            g.setColor(base);g.fillRoundRect(0,0,getWidth()-1,getHeight()-1,9,9);
            g.setColor(isFocusOwner()?CYAN:BORDER.brighter());g.drawRoundRect(0,0,getWidth()-1,getHeight()-1,9,9);
            g.setFont(getFont());g.setColor(isEnabled()?getForeground():MUTED);FontMetrics m=g.getFontMetrics();
            String s=getText();if(s!=null){int direction="↖↑↗←→↙↓↘".indexOf(s);
                if(direction>=0&&s.length()==1){int[] dx={-1,0,1,-1,1,-1,0,1},dy={-1,-1,-1,0,0,1,1,1};double length=Math.hypot(dx[direction],dy[direction]);
                    double ux=dx[direction]/length,uy=dy[direction]/length,cx=getWidth()/2.0,cy=getHeight()/2.0;
                    double x1=cx-ux*5,y1=cy-uy*5,x2=cx+ux*6,y2=cy+uy*6;
                    g.setStroke(new BasicStroke(1.7f,BasicStroke.CAP_ROUND,BasicStroke.JOIN_ROUND));g.draw(new java.awt.geom.Line2D.Double(x1,y1,x2,y2));
                    g.draw(new java.awt.geom.Line2D.Double(x2,y2,x2-ux*4-uy*3,y2-uy*4+ux*3));g.draw(new java.awt.geom.Line2D.Double(x2,y2,x2-ux*4+uy*3,y2-uy*4-ux*3));
                }else{if(m.stringWidth(s)>getWidth()-6){while(s.length()>1&&m.stringWidth(s+"…")>getWidth()-6)s=s.substring(0,s.length()-1);s+="…";}
                    g.drawString(s,getHorizontalAlignment()==SwingConstants.LEFT?7:Math.max(3,(getWidth()-m.stringWidth(s))/2),(getHeight()-m.getHeight())/2+m.getAscent());}
            }
            g.dispose();
        }
    };b.setBackground(color);b.setForeground(TEXT);b.setFont(font(11,true));b.setContentAreaFilled(false);b.setBorderPainted(false);b.setOpaque(false);b.setFocusPainted(false);b.setMargin(new Insets(3,5,3,5));b.setPreferredSize(new Dimension(95,29));b.setMinimumSize(new Dimension(26,24));b.setToolTipText(text);return b;}
    static void input(JComponent component){
        component.setFont(font(11,false));component.setForeground(TEXT);component.setBackground(FIELD);
        if(component instanceof JSpinner spinner&&spinner.getEditor() instanceof JSpinner.DefaultEditor editor){input(editor.getTextField());editor.getTextField().setBorder(new EmptyBorder(2,5,2,2));}
        if(component instanceof JTextField field){field.setCaretColor(TEXT);field.setSelectionColor(ACTIVE);field.setBorder(new CompoundBorder(new LineBorder(BORDER),new EmptyBorder(3,5,3,5)));}
        if(component instanceof JCheckBox)component.setBackground(PANEL);
    }
    static void area(JTextArea a){a.setFont(new Font(Font.MONOSPACED,Font.PLAIN,10));a.setBackground(FIELD);a.setForeground(TEXT);a.setCaretColor(TEXT);a.setBorder(new EmptyBorder(4,5,4,5));}
    static JScrollPane scroll(Component c){JScrollPane sp=new JScrollPane(c);sp.setBorder(BorderFactory.createEmptyBorder());sp.getViewport().setBackground(PANEL);sp.setBackground(PANEL);
        for(JScrollBar bar:new JScrollBar[]{sp.getVerticalScrollBar(),sp.getHorizontalScrollBar()}){
            bar.setUI(new BasicScrollBarUI(){
                @Override protected void configureScrollBarColors(){thumbColor=BORDER.brighter();trackColor=FIELD;thumbDarkShadowColor=BORDER;thumbLightShadowColor=BORDER;thumbHighlightColor=BORDER;}
                @Override protected JButton createDecreaseButton(int o){return tiny();}
                @Override protected JButton createIncreaseButton(int o){return tiny();}
                private JButton tiny(){JButton b=new JButton();b.setPreferredSize(new Dimension(0,0));return b;}
            });bar.setPreferredSize(new Dimension(9,9));
        }return sp;}
    static void progress(JProgressBar b){b.setUI(new BasicProgressBarUI());b.setForeground(CYAN);b.setBackground(FIELD);b.setBorderPainted(false);b.setPreferredSize(new Dimension(100,7));}
}
