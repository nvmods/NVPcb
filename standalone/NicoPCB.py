"""Desktop GUI for 3018 PCB surface probing. Python 3.7+ tkinter."""
from dataclasses import replace
import csv
import json
import math
import queue
import threading
import time
import sys
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from pathlib import Path
from autolevel_core import (SafetyError,parse_program,validate_grid,load_map,
                            compile_program,save_compensated,axis,need,MARGIN,
                            SCAN_TOL_DEFAULT,scan_tolerance)
from grbl import GRBL, SerialTransport, FakeTransport
from controller import (Controller, MapCheckError, FINISH_TOL, TOL,
                        TOOL_SEARCH_FEED, TOOL_SEARCH_MIN, TOOL_SEARCH_MAX, TOOL_MARGIN_DEFAULT, tool_search_window)
from finishing import (load_finish, inferred_diameter, board_bounds, project_key, covers,
                       compile_finish, edge_nodes, recovery_outline, finish_by_digest)
from multipass import at_depth, depth_plan, last_depth, validate_reuse, reference_points, rebind_project, scan_recheck_points

BASE=Path(__file__).resolve().parent
DATA_ROOT=Path(sys.executable).resolve().parent if getattr(sys,"frozen",False) else BASE
LAST_MAP=DATA_ROOT/"sessions"/"derniere_carte.json"
JOURNAL=DATA_ROOT/"sessions"/"journal_grbl.log"
ISO_TOOL="Fraise V – gravure"
BLUE="#235477"; BG="#101a26"; PANEL="#172534"; INK="#edf5fd"; MUTED="#93abc0"
FIELD="#101d2a"; BORDER="#304459"; BUTTON="#21374a"; ACCENT="#45c7ec"
ORANGE="#c76525"; RED="#b02e3a"; GREEN="#137854"

class ScrollPane(tk.Frame):
    def __init__(self,parent,width=300):
        super().__init__(parent,bg=PANEL)
        self.canvas=tk.Canvas(self,bg=PANEL,highlightthickness=0,width=width,height=100)
        self.scroll=ttk.Scrollbar(self,orient="vertical",command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scroll.set)
        self.scroll.pack(side="right",fill="y");self.canvas.pack(side="left",fill="both",expand=True)
        self.inner=ttk.Frame(self.canvas)
        self.window=self.canvas.create_window((0,0),window=self.inner,anchor="nw")
        self.inner.bind("<Configure>",lambda e:self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>",lambda e:self.canvas.itemconfigure(self.window,width=e.width))

class OperationTabs(tk.Frame):
    def __init__(self,parent):
        super().__init__(parent,bg=PANEL)
        self.buttons={};self.pages={};self.current=1
        self.navigation=tk.Frame(self,bg=PANEL);self.navigation.pack(fill="x")
        self.content=tk.Frame(self,bg=PANEL);self.content.pack(fill="both",expand=True,pady=(5,0))
    def add(self,index,label):
        button=ttk.Button(self.navigation,text=label,command=lambda:self.select(index))
        button.pack(fill="x",pady=(0,3))
        self.buttons[index]=button
        pane=ScrollPane(self.content,width=310);self.pages[index]=pane
        return pane.inner
    def select(self,index):
        if index not in self.pages:return
        self.current=index
        for n,pane in self.pages.items():
            pane.pack_forget()
            self.buttons[n].configure(style="Primary.TButton" if n==index else "TButton")
        self.pages[index].pack(fill="both",expand=True)

class App:
    def __init__(self,root):
        self.root=root;self.root.title("NVPcb R13 — Atelier PCB autonome")
        self.root.geometry("1280x780");self.root.minsize(1000,640)
        if sys.platform=="win32":
            try:self.root.state("zoomed")
            except tk.TclError:pass
        self.root.configure(bg=BG)
        self.events=queue.Queue();self.g=None;self.cancel=threading.Event()
        self.pending_tag=None;self._log_failed=False
        self.hold_event=threading.Event();self.hold_stamp=0.;self.hold_widget=None;self.last_snapshot=None
        self.jog_mode=tk.StringVar(value="maintien")
        self.busy=False;self.program=None;self.measure=None;self.live_map=False
        self.partial=None;self.stats=None;self.homed=False;self.probe_ok=False
        self.final_depth=tk.StringVar(value="0.030");self.pass_step=tk.StringVar(value="0.030")
        self.pass_status=tk.StringVar(value="Aucune passe réalisée")
        self.ref_preview=[];self.map_matches=False
        self.full_board=tk.BooleanVar(value=False);self.finish_choice=tk.StringVar(value=ISO_TOOL);self.finish_info=tk.StringVar(value="Choisir le perçage ou le contour.")
        self.coords=tk.StringVar(value="X —   Y —   Z —")
        self.machine_coords=tk.StringVar(value="Machine : —")
        self.ref_status=tk.StringVar(value="Homing —  ·  XY —  ·  Z —")
        self.jog_xy=tk.StringVar(value="10");self.jog_z=tk.StringVar(value="0.1")
        self.probe_dist=tk.StringVar(value="30");self.probe_feed=tk.StringVar(value="10")
        self.tool_margin=tk.StringVar(value=str(TOOL_MARGIN_DEFAULT));self.tool_search_feed=tk.StringVar(value=str(int(TOOL_SEARCH_FEED)))
        self.port=tk.StringVar(value="COM36")
        self.nx=tk.StringVar(value="9");self.ny=tk.StringVar(value="8")
        self.scan_tol=tk.StringVar(value="{:.3f}".format(SCAN_TOL_DEFAULT))
        self.top=tk.StringVar(value="2.0");self.bottom=tk.StringVar(value="-1.0");self.feed=tk.StringVar(value="15")
        self.status=tk.StringVar(value="Hors ligne — aucun mouvement")
        self.src=tk.StringVar(value="Choisir un fichier de gravure NC")
        self.bounds=tk.StringVar(value="Aucune zone")
        self.summary=tk.StringVar(value="Aucune mesure")
        self.details=tk.StringVar(value="Ouvrez une gravure NC, puis lancez la simulation.")
        self.step=tk.StringVar(value="—")
        self.operation=tk.StringVar(value="Aucun programme NC");self.elapsed=tk.StringVar(value="Écoulé 00:00:00")
        self.started_at=None;self.last_observed=0.;self.view="nc"
        self.mapkind=tk.StringVar(value="APERÇU")
        self._ui()
        self.update_buttons()
        root.after(100,self.poll)
        root.after(60,self.jog_heartbeat)
        root.bind_all("<ButtonRelease-1>",self.release_hold,add="+")
        root.bind("<FocusOut>",self.focus_hold,add="+")
        root.bind("<Unmap>",self.focus_hold,add="+")
        root.protocol("WM_DELETE_WINDOW",self.on_close)
    def _ui(self):
        st=ttk.Style(self.root)
        try: st.theme_use("clam")
        except tk.TclError:pass
        st.configure(".",font=("Segoe UI",10),background=PANEL,foreground=INK,
                     fieldbackground=FIELD,bordercolor=BORDER,lightcolor=BORDER,darkcolor=BORDER,
                     troughcolor=FIELD,selectbackground=BLUE,selectforeground=INK)
        st.configure("TFrame",background=PANEL)
        st.configure("TLabel",background=PANEL,foreground=INK)
        st.configure("TButton",background=BUTTON,foreground=INK,padding=(7,5),borderwidth=1)
        st.map("TButton",background=[("disabled","#202e3d"),("pressed","#214969"),("active","#2b4d69")],
               foreground=[("disabled","#6c8298")])
        st.configure("Primary.TButton",background="#176ca8",foreground="white",font=("Segoe UI",10,"bold"),padding=(8,6))
        st.map("Primary.TButton",background=[("disabled","#1d394e"),("pressed","#175d8e"),("active","#2587c5")],
               foreground=[("disabled","#7993a8")])
        st.configure("Stop.TButton",background="#742934",foreground="white",font=("Segoe UI",10,"bold"),padding=(8,7))
        st.map("Stop.TButton",background=[("disabled","#3a2731"),("active","#aa3846")],
               foreground=[("disabled","#9e7580")])
        st.configure("TEntry",fieldbackground=FIELD,foreground=INK,insertcolor=INK,padding=4)
        st.map("TEntry",fieldbackground=[("disabled","#202e3d")],foreground=[("disabled","#8297a9")])
        st.configure("TCombobox",fieldbackground=FIELD,foreground=INK,background=BUTTON,arrowcolor=INK,padding=3)
        st.map("TCombobox",fieldbackground=[("readonly",FIELD),("disabled","#202e3d")],
               foreground=[("disabled","#8297a9"),("readonly",INK)],selectbackground=[("readonly",FIELD)],selectforeground=[("readonly",INK)])
        for style in ("TCheckbutton","TRadiobutton"):
            st.configure(style,background=PANEL,foreground=INK,indicatorcolor=FIELD)
            st.map(style,background=[("active",PANEL)],foreground=[("disabled",MUTED)],indicatorcolor=[("selected",ACCENT)])
        st.configure("Horizontal.TProgressbar",background=ACCENT,troughcolor=FIELD,bordercolor=FIELD,lightcolor=ACCENT,darkcolor=ACCENT)
        st.configure("Vertical.TScrollbar",background=BUTTON,troughcolor=FIELD,arrowcolor=MUTED,bordercolor=BORDER)
        st.configure("TNotebook",background=PANEL,borderwidth=0,tabmargins=0)
        st.configure("TNotebook.Tab",background=BUTTON,foreground=INK,padding=(8,6))
        st.map("TNotebook.Tab",background=[("selected","#235477"),("active","#2b4d69")])
        self.root.option_add("*TCombobox*Listbox.background",FIELD)
        self.root.option_add("*TCombobox*Listbox.foreground",INK)
        self.root.option_add("*TCombobox*Listbox.selectBackground",BLUE)

        header=tk.Frame(self.root,bg="#111e2c",padx=14,pady=10);header.pack(fill="x")
        tk.Label(header,text="NV",bg="#226ba5",fg="white",font=("Segoe UI",14,"bold"),padx=9,pady=5).pack(side="left")
        tk.Label(header,text="NVPcb R13",bg="#111e2c",fg=INK,font=("Segoe UI",19,"bold")).pack(side="left",padx=(9,14))
        tk.Label(header,text="CNC 3018  ·  GRBL 1.1",bg="#23435e",fg="#c7e6fb",font=("Segoe UI",10,"bold"),padx=10,pady=6).pack(side="left")
        self.connect_btn=ttk.Button(header,text="Connecter",style="Primary.TButton",command=self.connect);self.connect_btn.pack(side="right",padx=(4,0))
        self.disconnect_btn=ttk.Button(header,text="Déconnecter",command=self.disconnect);self.disconnect_btn.pack(side="right",padx=(4,0))
        self.port_entry=ttk.Combobox(header,textvariable=self.port,width=10,postcommand=self.refresh_ports,state="normal")
        self.port_entry.pack(side="right",padx=4)
        tk.Label(header,text="Port",bg="#111e2c",fg=MUTED).pack(side="right")
        tk.Label(header,textvariable=self.status,bg="#111e2c",fg=MUTED,font=("Segoe UI",9),wraplength=200,justify="right").pack(side="right",padx=12)
        self.refresh_ports()

        body=tk.Frame(self.root,bg=BG);body.pack(fill="both",expand=True,padx=10,pady=(8,6))
        body.columnconfigure(0,weight=0,minsize=274)
        body.columnconfigure(1,weight=1,minsize=290)
        body.columnconfigure(2,weight=0,minsize=345)
        body.rowconfigure(0,weight=1)
        def panel(parent):
            return tk.Frame(parent,bg=PANEL,highlightbackground=BORDER,highlightthickness=1,padx=10,pady=9)
        def title(parent,t):
            ttk.Label(parent,text=t,font=("Segoe UI",11,"bold")).pack(anchor="w",pady=(7,4))
        left=panel(body);left.grid(row=0,column=0,sticky="nsew",padx=(0,8))
        title(left,"Position pièce")
        self.dro_work=[tk.StringVar(value="—") for _ in range(3)]
        self.dro_machine=[tk.StringVar(value="M —") for _ in range(3)]
        for idx,a in enumerate("XYZ"):
            axis_card=tk.Frame(left,bg=FIELD,highlightbackground=BORDER,highlightthickness=1,padx=9,pady=4)
            axis_card.pack(fill="x",pady=(0,4))
            tk.Label(axis_card,text=a,bg=FIELD,fg=ACCENT,font=("Segoe UI",13,"bold")).pack(side="left",anchor="n")
            values=tk.Frame(axis_card,bg=FIELD);values.pack(side="right",fill="x",expand=True)
            tk.Label(values,textvariable=self.dro_work[idx],bg=FIELD,fg=INK,font=("Consolas",21,"bold"),anchor="e").pack(fill="x")
            tk.Label(values,textvariable=self.dro_machine[idx],bg=FIELD,fg=MUTED,font=("Consolas",9),anchor="e").pack(fill="x")
        row=ttk.Frame(left);row.pack(fill="x",pady=3)
        self.home_btn=ttk.Button(row,text="Homing ($H)",style="Primary.TButton",command=self.home);self.home_btn.pack(side="left",fill="x",expand=True,padx=(0,4))
        tk.Label(left,textvariable=self.ref_status,bg=PANEL,fg=MUTED,font=("Segoe UI",9),wraplength=248,justify="left").pack(anchor="w",pady=(2,4))
        # Scroll only the motion/probe controls; DRO and homing remain visible.
        prep=ScrollPane(left,width=248);prep.pack(fill="both",expand=True)
        prep=prep.inner
        title(prep,"Déplacements")
        mode=ttk.Frame(prep);mode.pack(fill="x")
        ttk.Radiobutton(mode,text="Maintien",variable=self.jog_mode,value="maintien").pack(side="left")
        ttk.Radiobutton(mode,text="Pas à pas",variable=self.jog_mode,value="pas").pack(side="left",padx=8)
        opts=ttk.Frame(prep);opts.pack(fill="x")
        ttk.Label(opts,text="Pas XY").pack(side="left")
        self.xy_step=ttk.Combobox(opts,textvariable=self.jog_xy,values=("0.1","0.5","1","5","10","25","50"),width=5,state="normal");self.xy_step.pack(side="left",padx=4)
        ttk.Label(opts,text="Pas Z").pack(side="left",padx=(3,0))
        self.z_step=ttk.Combobox(opts,textvariable=self.jog_z,values=("0.01","0.05","0.1","0.5","1","5"),width=5,state="normal");self.z_step.pack(side="left",padx=4)
        keys=ttk.Frame(prep);keys.pack(pady=5,fill="x")
        self.jog_buttons=[]
        for a,sign,r,c,t in [('Y',1,0,1,'Y +'),('X',-1,1,0,'X −'),('X',1,1,2,'X +'),('Y',-1,2,1,'Y −'),('Z',1,0,3,'Z +'),('Z',-1,2,3,'Z −')]:
            b=ttk.Button(keys,text=t,width=5,command=lambda a=a,sign=sign:self.jog(a,sign));b.grid(row=r,column=c,padx=2,pady=2);self.bind_jog(b,a,sign);self.jog_buttons.append(b)
        self.raise_btn=ttk.Button(keys,text="Z haut",command=self.raise_z,width=5);self.raise_btn.grid(row=1,column=3,padx=2,pady=2)
        self.refresh_btn=ttk.Button(keys,text="Lire",command=self.refresh,width=5);self.refresh_btn.grid(row=1,column=1,padx=2,pady=2)
        self.zero_btn=ttk.Button(prep,text="Zéro XY ici (G54)",command=self.zero_xy);self.zero_btn.pack(fill="x",pady=2)
        self.saved_xy_btn=ttk.Button(prep,text="Conserver XY mémorisé (G54)",command=self.use_saved_xy);self.saved_xy_btn.pack(fill="x",pady=2)
        title(prep,"Zéro Z depuis Z haut")
        self.probe_btn=ttk.Button(prep,text="Tester la continuité",command=self.verify_probe);self.probe_btn.pack(fill="x",pady=2)
        row=ttk.Frame(prep);row.pack(fill="x",pady=2)
        ttk.Label(row,text="Course max").pack(side="left")
        self.dist_entry=ttk.Entry(row,textvariable=self.probe_dist,width=5);self.dist_entry.pack(side="left",padx=4)
        ttk.Label(row,text="F fin").pack(side="left")
        self.zfeed_entry=ttk.Entry(row,textvariable=self.probe_feed,width=5);self.zfeed_entry.pack(side="left",padx=4)
        row=ttk.Frame(prep);row.pack(fill="x",pady=2)
        ttk.Label(row,text="F recherche (mm/min)").pack(side="left")
        self.initial_search_entry=ttk.Entry(row,textvariable=self.tool_search_feed,width=5);self.initial_search_entry.pack(side="right")
        self.z_btn=ttk.Button(prep,text="Palper Z depuis le haut",style="Primary.TButton",command=self.zero_z);self.z_btn.pack(fill="x",pady=2)
        self.diag_btn=ttk.Button(prep,text="Diagnostic entrées / broche",command=self.diagnostic_inputs)
        self.diag_btn.pack(fill="x",pady=2)
        ttk.Label(prep,text="Mode Pas : valeurs libres (point ou virgule). Maintien : relâcher pour arrêter. XY en position haute.",wraplength=236).pack(anchor="w",pady=2)

        center=panel(body);center.grid(row=0,column=1,sticky="nsew",padx=(0,8))
        center.rowconfigure(1,weight=1);center.columnconfigure(0,weight=1)
        topbar=tk.Frame(center,bg=PANEL);topbar.grid(row=0,column=0,sticky="ew",pady=(0,8))
        ttk.Label(topbar,text="Parcours NC",font=("Segoe UI",13,"bold")).pack(side="left")
        ttk.Button(topbar,text="NC",command=lambda:self.set_view("nc")).pack(side="right",padx=(4,0))
        ttk.Button(topbar,text="Carte Z",command=lambda:self.set_view("map")).pack(side="right",padx=4)
        ttk.Button(topbar,text="Cadrer",command=self.draw).pack(side="right")
        self.canvas=tk.Canvas(center,bg=FIELD,highlightbackground=BORDER,highlightthickness=1,height=260)
        self.canvas.grid(row=1,column=0,sticky="nsew")
        self.canvas.bind("<Configure>",lambda e:self.draw())
        info=tk.Frame(center,bg=PANEL);info.grid(row=2,column=0,sticky="ew",pady=(7,4))
        map_label=tk.Label(info,textvariable=self.mapkind,bg=PANEL,fg=ACCENT,font=("Segoe UI",9,"bold"),wraplength=470,justify="left",anchor="w");map_label.pack(fill="x")
        summary_label=tk.Label(info,textvariable=self.summary,bg=PANEL,fg=INK,font=("Segoe UI",11,"bold"),wraplength=470,justify="left",anchor="w");summary_label.pack(fill="x")
        self.detail_label=tk.Label(info,textvariable=self.details,bg=PANEL,fg=MUTED,font=("Segoe UI",9),wraplength=470,justify="left",anchor="w")
        self.detail_label.pack(fill="x")
        def adjust_info(e):
            for label in (map_label,summary_label,self.detail_label):label.configure(wraplength=max(200,e.width-26))
        center.bind("<Configure>",adjust_info)
        prog=tk.Frame(center,bg=FIELD,highlightbackground=BORDER,highlightthickness=1,padx=10,pady=8)
        prog.grid(row=3,column=0,sticky="ew",pady=(4,0))
        tk.Label(prog,text="PROGRAMME NC",bg=FIELD,fg=MUTED,font=("Segoe UI",9)).pack(anchor="w")
        row=tk.Frame(prog,bg=FIELD);row.pack(fill="x")
        tk.Label(row,textvariable=self.operation,bg=FIELD,fg=INK,font=("Segoe UI",11,"bold"),wraplength=290,anchor="w").pack(side="left",fill="x",expand=True)
        tk.Label(row,textvariable=self.step,bg=FIELD,fg=ACCENT,font=("Consolas",15,"bold")).pack(side="right")
        self.progress=ttk.Progressbar(prog,maximum=100,mode="determinate");self.progress.pack(fill="x",pady=(5,4))
        tk.Label(prog,textvariable=self.elapsed,bg=FIELD,fg=MUTED,font=("Segoe UI",9)).pack(anchor="w")
        right=panel(body);right.grid(row=0,column=2,sticky="nsew")
        title(right,"Atelier PCB")
        self.open_btn=ttk.Button(right,text="Ouvrir NC original…",style="Primary.TButton",command=self.open_program);self.open_btn.pack(fill="x",pady=(0,4))
        # Sections independantes; preserve existing numeric selection contract (1/2/3).
        self.tabs=OperationTabs(right)
        self.tabs.pack(fill="both",expand=True)
        work=self.tabs.add(1,"Cartographie Z")
        passes=self.tabs.add(2,"Isolation")
        suite=self.tabs.add(3,"Perçage / Détourage")
        title(work,"Fichier de gravure")
        ttk.Label(work,textvariable=self.src,wraplength=295).pack(anchor="w")
        ttk.Label(work,textvariable=self.bounds,wraplength=295).pack(anchor="w")
        title(work,"Maillage sur la zone du NC")
        self.full_check=ttk.Checkbutton(work,text="Inclure perçages et contours du projet",variable=self.full_board);self.full_check.pack(anchor="w")
        form=ttk.Frame(work);form.pack(fill="x")
        self.entries=[]
        specs=[("Points X",self.nx,"Points Y",self.ny),("Z haut",self.top,"Z bas",self.bottom),("F mm/min",self.feed,"Dérive mm",self.scan_tol)]
        for r,(a,v,b,w) in enumerate(specs):
            ttk.Label(form,text=a).grid(row=r,column=0,sticky="w",pady=2)
            e=ttk.Entry(form,textvariable=v,width=5);e.grid(row=r,column=1,padx=4);self.entries.append(e)
            if b:
                ttk.Label(form,text=b).grid(row=r,column=2,sticky="w",pady=2)
                e=ttk.Entry(form,textvariable=w,width=5);e.grid(row=r,column=3,padx=4);self.entries.append(e)
        self.scan_btn=ttk.Button(work,text="Cartographier le PCB",style="Primary.TButton",command=self.scan);self.scan_btn.pack(fill="x",pady=(5,2))
        self.scan_recheck_btn=ttk.Button(work,text="Recontrôler carte conservée",command=self.revalidate_scan);self.scan_recheck_btn.pack(fill="x",pady=2)
        self.demo_btn=ttk.Button(work,text="Simulation sans machine",command=self.run_demo);self.demo_btn.pack(fill="x",pady=2)
        title(passes,"Profondeurs totales sous cuivre (mm)")
        self.pass_entries=[]
        for label,var in (("Finale",self.final_depth),("Pas maxi/passe",self.pass_step)):
            row=ttk.Frame(passes);row.pack(fill="x",pady=2)
            ttk.Label(row,text=label).pack(side="left")
            e=ttk.Entry(row,textvariable=var,width=8);e.pack(side="right");self.pass_entries.append(e)
            e.bind("<FocusOut>",lambda event:self.refresh_plan());e.bind("<Return>",lambda event:self.refresh_plan())
        ttk.Label(passes,textvariable=self.pass_status,wraplength=295,font=("Segoe UI",9,"bold")).pack(anchor="w",pady=4)
        self.plus_btn=ttk.Button(passes,text="Repasse +0,010 mm",command=self.plus_pass);self.plus_btn.pack(fill="x",pady=2)
        self.iso_tool_btn=ttk.Button(passes,text="Référencer fraise V",command=self.iso_tool);self.iso_tool_btn.pack(fill="x",pady=2)
        self.pass_probe_btn=ttk.Button(passes,text="Tester les clips",command=self.verify_probe);self.pass_probe_btn.pack(fill="x",pady=2)
        self.recheck_btn=ttk.Button(passes,text="Contrôler / réactiver carte",command=self.recheck);self.recheck_btn.pack(fill="x",pady=2)
        self.dry_btn=ttk.Button(passes,text="Parcours à vide",command=lambda:self.job(True));self.dry_btn.pack(fill="x",pady=2)
        self.job_btn=ttk.Button(passes,text="Graver la prochaine passe",style="Primary.TButton",command=lambda:self.job(False));self.job_btn.pack(fill="x",pady=2)
        ttk.Label(passes,text="Entre deux passes : reconnecter les clips, contrôler la carte puis retirer les clips. Test mémorisé.",wraplength=295).pack(anchor="w",pady=3)
        title(suite,"Outil ou opération au choix")
        self.finish_box=ttk.Combobox(suite,textvariable=self.finish_choice,values=[ISO_TOOL],state="readonly",width=25)
        self.finish_box.pack(fill="x",pady=2)
        row=ttk.Frame(suite);row.pack(fill="x",pady=(0,3))
        self.import_finish_btn=ttk.Button(row,text="Ajouter NC…",command=self.import_finishes);self.import_finish_btn.pack(side="left",fill="x",expand=True,padx=(0,3))
        self.remove_finish_btn=ttk.Button(row,text="Retirer",command=self.remove_finish);self.remove_finish_btn.pack(side="right")
        self.finish_box.bind("<<ComboboxSelected>>",lambda e:self.update_buttons())
        ttk.Label(suite,textvariable=self.finish_info,wraplength=295).pack(anchor="w",pady=3)
        row=ttk.Frame(suite);row.pack(fill="x",pady=1)
        self.tool_prepare_btn=ttk.Button(row,text="Position référence",command=self.prepare_tool);self.tool_prepare_btn.pack(side="left",fill="x",expand=True,padx=(0,3))
        self.tool_cancel_btn=ttk.Button(row,text="Annuler réf.",command=self.cancel_tool);self.tool_cancel_btn.pack(side="right")
        row=ttk.Frame(suite);row.pack(fill="x",pady=2)
        self.tool_probe_btn=ttk.Button(row,text="Tester clips",command=self.verify_probe);self.tool_probe_btn.pack(side="left",fill="x",expand=True,padx=(0,3))
        self.finish_check_btn=ttk.Button(row,text="Recontrôler carte",command=lambda:self.recheck("finish"));self.finish_check_btn.pack(side="right",fill="x",expand=True)
        self.tool_zero_btn=ttk.Button(suite,text="Palper outil depuis Z haut",command=self.new_tool,style="Primary.TButton");self.tool_zero_btn.pack(fill="x",pady=1)
        row=ttk.Frame(suite);row.pack(fill="x",pady=1)
        ttk.Label(row,text="Marge max").pack(side="left")
        self.tool_margin_entry=ttk.Entry(row,textvariable=self.tool_margin,width=5);self.tool_margin_entry.pack(side="left",padx=3)
        ttk.Label(row,text="F recherche").pack(side="left",padx=(4,0))
        self.tool_search_entry=ttk.Entry(row,textvariable=self.tool_search_feed,width=5);self.tool_search_entry.pack(side="left",padx=3)
        row=ttk.Frame(suite);row.pack(fill="x",pady=1)
        for label,sign in (("Z −", -1),("Z +",1)):
            b=ttk.Button(row,text=label,command=lambda sign=sign:self.jog('Z',sign),width=5)
            b.pack(side="left",padx=2);self.bind_jog(b,'Z',sign);self.jog_buttons.append(b)
        ttk.Radiobutton(row,text="Maintien",variable=self.jog_mode,value="maintien").pack(side="left",padx=2)
        ttk.Radiobutton(row,text="Pas",variable=self.jog_mode,value="pas").pack(side="left")
        self.edge_btn=ttk.Button(suite,text="Compléter le contour",command=self.edges);self.edge_btn.pack(fill="x",pady=2)
        self.recover_btn=ttk.Button(suite,text="Reprendre usinage interrompu",command=self.recover)
        self.recover_btn.pack(fill="x",pady=2)
        self.finish_dry_btn=ttk.Button(suite,text="Parcours à vide",command=lambda:self.finish_job(True));self.finish_dry_btn.pack(fill="x",pady=2)
        self.finish_job_btn=ttk.Button(suite,text="Lancer l'opération",style="Primary.TButton",command=lambda:self.finish_job(False));self.finish_job_btn.pack(fill="x",pady=2)
        


        self.tabs.select(1)
        # Map persistence and export are always at hand.
        filebar=ttk.Frame(right);filebar.pack(fill="x",pady=(6,0))
        self.save_map_btn=ttk.Button(filebar,text="Sauver",command=self.save_map);self.save_map_btn.pack(side="left",fill="x",expand=True,padx=(0,3))
        self.load_map_btn=ttk.Button(filebar,text="Lire",command=self.open_map);self.load_map_btn.pack(side="left",fill="x",expand=True,padx=(0,3))
        self.last_map_btn=ttk.Button(filebar,text="Dernière",command=lambda:self.read_map(LAST_MAP));self.last_map_btn.pack(side="left",fill="x",expand=True)
        self.export_btn=ttk.Button(right,text="Exporter NC corrigé…",command=self.export_nc);self.export_btn.pack(fill="x",pady=(4,0))
        footer=panel(self.root);footer.pack(fill="x",padx=10,pady=(0,5))
        logarea=tk.Frame(footer,bg=PANEL);logarea.pack(side="left",fill="both",expand=True)
        ttk.Label(logarea,text="Journal GRBL",font=("Segoe UI",10,"bold")).pack(anchor="w",pady=(0,3))
        logr=tk.Frame(logarea,bg=FIELD);logr.pack(fill="both",expand=True)
        self.logbox=tk.Text(logr,height=4,bg=FIELD,fg="#d1e5f5",font=("Consolas",9),wrap="none",state="disabled",relief="flat",padx=6,pady=3)
        scrollbar=ttk.Scrollbar(logr,orient="vertical",command=self.logbox.yview)
        scrollbar.pack(side="right",fill="y");self.logbox.config(yscrollcommand=scrollbar.set);self.logbox.pack(side="left",fill="both",expand=True)
        actions=tk.Frame(footer,bg=PANEL);actions.pack(side="right",fill="y",padx=(12,0))
        self.run_btn=ttk.Button(actions,text="Lancer l'opération",style="Primary.TButton",command=self.run_selected)
        self.run_btn.pack(fill="x",pady=(0,4))
        self.stop_btn=ttk.Button(actions,text="■ ARRÊT / ANNULER",style="Stop.TButton",command=self.stop)
        self.stop_btn.pack(fill="x")
        tk.Label(self.root,text="G54  ·  Arrêt logiciel ≠ arrêt matériel  ·  Surveillance obligatoire",bg=BG,fg=MUTED,font=("Segoe UI",9)).pack(fill="x",pady=(0,5))
        self.root.bind_all("<MouseWheel>",self.scroll_wheel,add="+")
        self.root.after(500,self.tick_elapsed)
    def refresh_ports(self):
        try:
            from serial.tools import list_ports
            ports=sorted({p.device for p in list_ports.comports() if p.device.upper().startswith("COM")})
        except Exception:ports=[]
        self.port_entry.configure(values=ports)
    def scroll_wheel(self,event):
        widget=self.root.winfo_containing(event.x_root,event.y_root)
        while widget is not None:
            if isinstance(widget,ScrollPane):
                widget.canvas.yview_scroll(-int(event.delta/120 or (1 if event.delta>0 else -1)),"units")
                return "break"
            widget=getattr(widget,"master",None)
    def set_view(self,view):
        self.view=view
        self.draw()
    def run_selected(self):
        if self.busy:return
        # The existing buttons define allowed operations; do not bypass their states.
        if self.measure and self.measure.get("scan_pending"):
            self.tabs.select(1)
            b=self.scan_recheck_btn
        else:b={1:self.scan_btn,2:self.job_btn,3:self.finish_job_btn}[self.tabs.current]
        if str(b.cget("state"))!="disabled":b.invoke()
        else:messagebox.showinfo("Préparation requise","Voir les contrôles de la section active.")
    def tick_elapsed(self):
        if self.started_at is not None and self.busy:
            seconds=int(time.monotonic()-self.started_at)
            self.elapsed.set("Écoulé {:02d}:{:02d}:{:02d}".format(seconds//3600,seconds//60%60,seconds%60))
        self.root.after(500,self.tick_elapsed)
    def clear_dro(self):
        for v in getattr(self,"dro_work",[]):v.set("—")
        for v in getattr(self,"dro_machine",[]):v.set("M —")
    def observed_status(self,g,report):
        # Runs in the sole serial worker. No reads, writes or Tk calls here.
        if g.offset is None or 'MPos' not in report:return
        now=time.monotonic()
        if now-self.last_observed<.1:return
        self.last_observed=now
        snapshot=dict(report)
        snapshot['work']=tuple(x-o for x,o in zip(report['MPos'],report.get('WCO',g.offset)))
        self.events.put(("snapshot",snapshot))
    def log(self,s):
        s=str(s)
        self.events.put(("log",s))
        try:
            JOURNAL.parent.mkdir(exist_ok=True)
            with JOURNAL.open("a",encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S")+" "+s+"\n")
        except OSError:
            if not self._log_failed:
                self._log_failed=True
                self.events.put(("log","Journal disque indisponible ; journal écran toujours actif."))
    def update_buttons(self):
        def enable(w,v): w.configure(state="normal" if v else "disabled")
        ready=not self.busy; g=self.g
        home=bool(g and self.homed); xy=bool(home and g.xy_ready); z=bool(home and g.z_ready)
        matching=bool(self.measure is not None and self.program is not None and not self.measure.get("simulated",True) and self.map_matches)
        bound=bool(home and z and self.live_map and matching and g.live_map is self.measure and g.map_digest==self.program.digest)
        live=bool(ready and bound and g.reference_ok and self.stats is not None)
        enable(self.open_btn,ready and not (g and g.tool_pending));enable(self.connect_btn,ready and g is None)
        enable(self.port_entry,ready and g is None);enable(self.home_btn,ready and g is not None)
        enable(self.probe_btn,ready and home);enable(self.pass_probe_btn,ready and home);enable(self.disconnect_btn,ready and g is not None)
        enable(self.diag_btn,ready and home and not g.tool_pending)
        enable(self.scan_btn,ready and xy and z and self.probe_ok and self.program is not None and not g.tool_pending)
        enable(self.scan_recheck_btn,ready and home and self.probe_ok and bool(self.program and self.measure and self.measure.get("scan_pending") and not self.measure.get("simulated")) and not g.tool_pending)
        enable(self.saved_xy_btn,ready and home and not g.tool_pending)
        enable(self.full_check,ready and bool(self.program and self.program.finishes))
        enable(self.demo_btn,ready and g is None and self.program is not None)
        enable(self.stop_btn,self.busy);enable(self.run_btn,ready);enable(self.refresh_btn,ready and g is not None)
        for b in self.jog_buttons:enable(b,(ready and home) or b is self.hold_widget)
        for b in [self.raise_btn,self.zero_btn]:enable(b,ready and home)
        for b in [self.xy_step,self.z_step]:b.configure(state="normal" if ready and home else "disabled")
        enable(self.z_btn,ready and home and self.probe_ok and not g.tool_pending)
        enable(self.zero_btn,ready and home and not g.tool_pending)
        for e in self.entries+[self.dist_entry,self.zfeed_entry,self.initial_search_entry]+self.pass_entries:enable(e,ready)
        enable(self.plus_btn,ready and matching and last_depth(self.measure)<.10-1e-7)
        enable(self.recheck_btn,ready and home and self.probe_ok and matching and bool(self.ref_preview) and not g.tool_pending)
        engraving_ok=bool(live and not self.measure.get("recovery_drill") and not self.measure.get("recovery_outline") and g.reference_profile=="isolation" and g.tool_digest in (None,"isolation") and (not self.measure.get('done_finish') or g.tool_digest=="isolation"))
        enable(self.dry_btn,ready);enable(self.job_btn,ready);enable(self.export_btn,engraving_ok)
        enable(self.iso_tool_btn,ready)
        self.finish_box.configure(state="readonly" if ready else "disabled")
        has_ops=bool(self.program and self.program.finishes)
        enable(self.import_finish_btn,ready and self.program is not None and not (g and g.tool_pending))
        enable(self.remove_finish_btn,ready and has_ops and self.finish_choice.get()!=ISO_TOOL and not (g and g.tool_pending))
        pending=bool(g and g.tool_pending)
        # Reference buttons remain available even if a prerequisite is missing:
        # they explain it rather than silently disabling the workflow.
        enable(self.tool_prepare_btn,ready);enable(self.tool_zero_btn,ready);enable(self.tool_margin_entry,ready);enable(self.tool_search_entry,ready)
        enable(self.tool_cancel_btn,ready and pending)
        enable(self.recover_btn,ready and home and self.measure is not None and bool(self.measure.get("interrupted")) and not self.measure.get("outline_done") and not self.measure.get("simulated"))
        enable(self.tool_probe_btn,ready and home);enable(self.finish_check_btn,ready)
        selected=self.selected_tool()
        edge_possible=bool(selected and selected.mode=='outline' and selected.rectangular and bound and g.tool_digest==selected.digest and not covers(self.measure,selected.bounds))
        enable(self.edge_btn,ready and edge_possible and g.reference_ok and self.probe_ok and not self.measure.get('recovery_outline'))
        f=None
        if not self.program:self.finish_info.set("Ouvrir le NC original.")
        elif not self.measure:self.finish_info.set("Charger la carte JSON.")
        elif self.measure.get("interrupted"):self.finish_info.set("Usinage interrompu : utiliser Reprendre usinage après inspection.")
        elif not matching:self.finish_info.set("Carte invalide / différente du NC.")
        elif not home:self.finish_info.set("Connecter puis Homing.")
        elif not self.ref_preview:self.finish_info.set("Aucun point de référence intact.")
        elif self.finish_choice.get()==ISO_TOOL:self.finish_info.set("Fraise V · retour à Gravure après référence.")
        elif not has_ops:self.finish_info.set("Ajouter les fichiers NC de ce PCB.")
        else:
            try:
                f=self.selected_tool()
                done=(self.measure or {}).get('done_finish',[])
                state="Déjà fait (rejouable)" if f.digest in done else "À faire"
                label=("{} · Z -{:.3f} · pas {:.3f}".format("{} trous".format(f.count) if f.mode=="drill" else "{} passes".format(f.count),f.max_depth,f.max_step))
                self.finish_info.set("{} · Ø {:.1f} mm · {}".format(state,f.diameter,label))
                compile_finish(f,self.measure)
                if pending:self.finish_info.set(label+" · Z haut : remettre les clips puis palper.")
                elif not g.reference_ok or g.tool_digest!=f.digest:self.finish_info.set(label+" · "+("Recontrôler carte" if g.tool_digest==f.digest else "Palper outil depuis Z haut."))
            except Exception:
                self.finish_info.set("Zone hors carte ou profil incompatible : vérifier le maillage.")
        enable(self.finish_dry_btn,ready and self.finish_choice.get()!=ISO_TOOL);enable(self.finish_job_btn,ready and self.finish_choice.get()!=ISO_TOOL)
        enable(self.save_map_btn,ready and self.measure is not None);enable(self.load_map_btn,ready and not (g and g.tool_pending));enable(self.last_map_btn,ready and LAST_MAP.is_file() and not (g and g.tool_pending))
        def mark(v):return "OK" if v else "—"
        self.ref_status.set("Homing {} · XY {} · Z {} · Clips {}".format(mark(home),mark(xy),mark(z),mark(self.probe_ok)))
    def invalidate(self):
        self.live_map=False
        if self.measure is not None and not self.measure.get("simulated",True):
            self.mapkind.set("CARTE CONSERVÉE — NON VALIDÉE" if self.measure.get("scan_pending") else "CARTE À REVALIDER — CONTRÔLE COURT")
    def display_snapshot(self,s):
        self.last_snapshot=s
        self.coords.set("X {:.2f}  Y {:.2f}  Z {:.3f}".format(*s['work']))
        self.machine_coords.set("Machine : {:.2f}, {:.2f}, {:.2f}".format(*s['MPos']))
        for i,v in enumerate(self.dro_work):v.set("{:+.3f}".format(s["work"][i]))
        for i,v in enumerate(self.dro_machine):v.set("M {:+.3f}".format(s["MPos"][i]))
        self.draw_position()
    def refresh(self):self.begin("Lecture position",self.g.snapshot)
    def diagnostic_inputs(self):
        spin=messagebox.askyesnocancel("Diagnostic entrées / broche",
            "Aucun mouvement XYZ. Retirer LES DEUX clips et les éloigner des parties mobiles.\n"
            "Vérifier le foret, Z haut, espace libre, protection et arrêt matériel à portée.\n\n"
            "OUI : observer 5 s à l’arrêt puis 5 s en rotation S1000, sans usiner.\n"
            "NON : observer 5 s sans rotation.\nANNULER : ne rien faire.")
        if spin is None:return
        self.begin("Diagnostic entrées",lambda:self.g.test_inputs(spin=spin))
    def bind_jog(self,button,axis,sign):
        button.bind("<ButtonPress-1>",lambda e:self.press_hold(e,axis,sign))
        button.bind("<ButtonRelease-1>",self.release_hold)
        button.bind("<Leave>",self.release_hold)
    def press_hold(self,event,axis,sign):
        if self.jog_mode.get()=="pas":return None
        if self.busy or not self.g or not self.homed:return "break"
        self.hold_widget=event.widget;self.hold_event.set();self.hold_stamp=time.monotonic()
        self.invalidate()
        self.begin("Jog maintien",lambda:self.g.hold_jog(axis,sign,self.hold_active,
                    on_position=lambda s:self.events.put(("snapshot",s))))
        return "break"
    def hold_active(self):
        return self.hold_event.is_set() and time.monotonic()-self.hold_stamp<.35
    def release_hold(self,event=None):
        self.hold_event.clear()
    def focus_hold(self,event):
        if event.widget is self.root:self.release_hold()
    def jog_heartbeat(self):
        if self.hold_event.is_set():
            if self.jog_mode.get()!="maintien":self.release_hold()
            # On Windows, also check the physical button so a lost Tk release
            # can never leave a jog running. Loss of GUI heartbeat stops it too.
            if sys.platform=="win32":
                try:
                    import ctypes
                    if not ctypes.windll.user32.GetAsyncKeyState(1)&0x8000:self.release_hold()
                except Exception:self.release_hold()
            if self.hold_event.is_set():self.hold_stamp=time.monotonic()
        self.root.after(60,self.jog_heartbeat)
    def jog(self,a,sign):
        try:
            d=float((self.jog_z if a=='Z' else self.jog_xy).get().replace(",","."))
            need(math.isfinite(d) and .001<=d<=(5 if a=='Z' else 50),"Saisir un pas positif de 0,001 à {} mm.".format(5 if a=='Z' else 50))
            d*=sign
        except Exception as e:messagebox.showerror("Pas manuel",str(e));return
        if a=="Z" and d < -1 and not messagebox.askyesno("Descente de {:g} mm".format(-d),"La fraise est-elle clairement à plus de {:g} mm de tout obstacle ? Utilisez un petit pas près du cuivre.".format(-d)):return
        self.invalidate();self.begin("Déplacement "+a,lambda:self.g.jog(a,d))
    def raise_z(self):
        self.invalidate();self.begin("Remontée Z",self.g.raise_z)
    def use_saved_xy(self):
        if not self.g or not self.homed:return
        if not messagebox.askyesno("G54 mémorisé","Confirmer que le zéro XY enregistré correspond exactement au PCB actuellement fixé. Aucun mouvement et aucune écriture du G54."):return
        self.invalidate();self.begin("XY mémorisé confirmé",self.g.use_saved_xy)
    def zero_xy(self):
        if not messagebox.askyesno("Origine XY","Définir ici X=0 et Y=0 du PCB ? Aucun mouvement. Toute carte existante devra être contrôlée."):return
        keep=bool(self.g.z_ready and messagebox.askyesno("Z existant","Conserver le zéro Z déjà mesuré ? OUI uniquement si la plaque et l’outil sont exactement les mêmes."))
        self.invalidate();self.begin("Zéro XY",lambda:self.g.zero_xy(preserve_z=keep))
    def zero_z(self):
        if not self.g or not self.homed:
            messagebox.showinfo("Zéro Z","Connecter, faire le homing puis placer l’outil au-dessus du cuivre.");return
        if not self.probe_ok:
            self.verify_probe();return
        try:
            d=float(self.probe_dist.get().replace(",","."))
            f=float(self.probe_feed.get().replace(",","."))
            fast=float(self.tool_search_feed.get().replace(",","."))
            need(math.isfinite(d) and d>=.5 and 5<=f<=15 and TOOL_SEARCH_MIN<=fast<=TOOL_SEARCH_MAX,"Course ou avance invalide.")
            high=-self.g.settings[27];low=max(-self.g.travel[2]+MARGIN+.05,high-d)
        except Exception as e:messagebox.showerror("Palpage Z",str(e));return
        if not messagebox.askyesno("Zéro Z depuis le haut",
            "La pointe est-elle au-dessus de cuivre NU conducteur, à XY actuel ? Clips raccordés et broche arrêtée ?\n\n"
            "Remontée au Z haut machine puis G38.2 à F{:.1f}, course maximale {:.2f} mm (Z machine {:.3f}). Trois contacts fins à F{:.1f}. Épaisseur palpeur 0.\n"
            "Surveiller : une absence de contact peut faire heurter le PCB. Laisser l’arrêt matériel accessible.\n"
            "Un nouveau zéro initial invalide l’ancienne carte. Pour un outil changé sur une carte existante, utiliser Référencer fraise / outil. Continuer ?".format(fast,high-low,low,f)):return
        self.invalidate()
        self.begin("Zéro Z",lambda:self.g.zero_z_from_top(d,f,fast))
    def next_plan(self):
        need(self.program is not None and self.measure is not None,"NC et carte requis.")
        previous=last_depth(self.measure); final=float(self.final_depth.get().replace(",","."))
        if previous>0 and abs(final-previous)<1e-7:return [previous]
        return depth_plan(previous,final,float(self.pass_step.get().replace(",",".")))
    def refresh_plan(self):
        if not self.busy:self.recalc();self.update_buttons()
    def suggest_plan(self):
        if not self.program:return
        previous=last_depth(self.measure) if self.measure else 0.
        self.final_depth.set("{:.3f}".format(min(.100,previous+.010) if previous else abs(self.program.depth)))
        self.pass_step.set("0.010" if previous else "0.030")
        self.refresh_plan()
    def plus_pass(self):
        self.final_depth.set("{:.3f}".format(min(.100,last_depth(self.measure)+.010)))
        self.pass_step.set("0.010");self.refresh_plan()
    def recheck(self,profile="isolation"):
        if self.measure and self.measure.get("scan_pending"):
            self.revalidate_scan();return
        if profile=="finish":
            try:
                f,points=self.tool_context()
                need(f is not None,"Choisir le foret ou la fraise de détourage.")
            except Exception as e:messagebox.showerror("Contrôle finition",str(e));return
            if self.g.tool_digest!=f.digest or self.g.tool_pending:
                messagebox.showinfo("Contrôle finition","Référencer l’outil sélectionné avant un contrôle sans nouveau zéro.");return
            if not self.probe_ok:
                self.verify_probe();return
        try: points=reference_points(self.program,self.measure)
        except Exception as e:messagebox.showerror("Contrôle refusé",str(e));return
        listing="\n".join("• X {:.2f} / Y {:.2f} (Z {:+.3f})".format(*q) for q in points)
        legacy="\nAncienne carte R02 : confirmer que c'est exactement le NC utilisé lors du maillage." if 'program_digest' not in self.measure else ""
        if not messagebox.askyesno("Contrôle court de la carte","PCB, outil et origines inchangés ? Homing effectué sans refaire les zéros ?\n\nTous ces points doivent être sur cuivre nu intact, électriquement reliés au clip PCB. Vérifier visuellement les repères numérotés et libérer les trajets.\n"+listing+legacy+"\n\nBroche arrêtée, clips raccordés, arrêt matériel prêt. Deux contacts par point, aucune écriture du zéro. Tolérance carte : {:.3f} mm (répétabilité 0,010). Continuer ?".format(FINISH_TOL if profile=="finish" else TOL)):return
        self.invalidate();self.begin("Contrôle carte",lambda:self.g.recheck_map(self.program,self.measure,profile=profile))
    def job(self,dry):
        self.refresh_plan()
        if not self.g or not self.homed:
            messagebox.showinfo("Gravure","Connecter la CNC et faire Homing d’abord.");return
        if not self.program or not self.measure:
            messagebox.showinfo("Gravure","Ouvrir le NC original et charger la carte JSON ou la mesurer.");self.tabs.select(1);return
        if self.measure.get("recovery_drill") or self.measure.get("recovery_outline"):
            messagebox.showerror("Reprise","Terminer la reprise avant de graver.");return
        if self.measure.get("simulated") or not self.map_matches:
            messagebox.showerror("Gravure","Une carte réelle valide et correspondant au NC est nécessaire.");return
        if not self.live_map or self.g.live_map is not self.measure or not self.g.reference_ok or self.g.reference_profile!="isolation" or self.g.tool_pending or self.g.tool_digest not in (None,"isolation") or (self.measure.get("done_finish") and self.g.tool_digest!="isolation"):
            if messagebox.askyesno("Référence fraise V","Référencer la fraise V montée avant de graver ?"):
                self.iso_tool()
            return
        if self.stats is None:
            messagebox.showerror("Gravure","Profondeur finale ou carte invalide. Vérifier les paramètres.");return
        try: depth=self.next_plan()[0]
        except Exception as e:messagebox.showerror("Passes",str(e));return
        msg=("Retirer complètement les clips du palpeur. Vérifier la fixation, les brides, l'outil inchangé et l'espace libre.\n\n"
             "Parcours à vide à Z +{:.3f} mm, sans rotation.".format(self.stats['safe']) if dry else
             "Retirer complètement les clips du palpeur. PCB et outil inchangés, fixation et brides vérifiées, protection oculaire, aspiration et arrêt matériel à portée.\n\n"
             "Passe RÉELLE à {:.3f} mm sous la surface mesurée (profondeur totale). S1000.\nUne seule passe est lancée ; rester à la machine.".format(depth))
        if self.measure.get("done_finish"):msg+="\n\nDes trous sont déjà réalisés : confirmer que la fraise V est montée et la plaque toujours fixée."
        if abs(depth-last_depth(self.measure))<1e-7:msg+="\n\nRejouer la dernière profondeur sans approfondir."
        if not messagebox.askyesno("Parcours à vide" if dry else "Confirmer l'usinage RÉEL",msg):return
        self.progress['value']=0;self.step.set("0 %")
        p=self.program;m=self.measure
        if not dry and not self.mark_disk_pending({"mode":"isolation","digest":p.digest}):return
        if not dry:self.mapkind.set("GRAVURE EN COURS — CARTE UTILISÉE")
        self.begin("Parcours à vide" if dry else "Gravure réelle",lambda:self.g.run_job(p,m,dry,on_progress=lambda *a:self.events.put(("jobprogress",*a)),depth=depth,allow_after_drill=True,allow_repeat=True))
    def selected_tool(self):
        if not self.program or self.finish_choice.get()==ISO_TOOL:return None
        return next((f for f in self.program.finishes if f.name==self.finish_choice.get()),None)
    def tool_context(self):
        if not self.program:
            messagebox.showinfo("NC original","Ouvrir d’abord le NC isolation du PCB.")
            self.open_program()
        if self.measure is None:
            messagebox.showinfo("Carte requise","Charger le JSON de la carte mesurée. Aucun nouveau maillage n'est nécessaire si elle est encore valide.")
            self.open_map()
        self.tabs.select(3)
        need(self.g and self.homed,"Connecter la CNC et faire Homing ; ne pas refaire les zéros.")
        need(self.program and self.measure,"NC original et carte réelle requis.")
        need(not self.measure.get("simulated"),"Carte simulée : aucun mouvement réel.")
        validate_reuse(self.program,self.measure)
        f=self.selected_tool()
        self.g._recovery_tool(self.measure,f)
        need(self.finish_choice.get()==ISO_TOOL or f is not None,"Choisir une opération du projet.")
        points=reference_points(self.program,self.measure)
        return f,points
    def recover(self):
        try:
            need(self.g and self.homed,"Connecter puis effectuer le homing, sans refaire les zéros.")
            need(self.measure and self.measure.get("interrupted") and not self.measure.get("simulated"),"Charger la carte réelle interrompue.")
            if not self.program:
                self.open_program()
                need(self.program,"Ouvrir le NC original du projet.")
            if (self.measure.get("interrupted_job") or {}).get("mode")=="outline":
                f=recovery_outline(self.program,self.measure["interrupted_job"]["digest"])
                if not messagebox.askyesno("Reprise contour doux",
                        "Confirmer : arrêt pendant la PREMIÈRE passe (profondeur au plus 0,30 mm), plaque toujours parfaitement fixée, non déplacée ni déformée, outil contrôlé, coupleur et pince serrés. G54 XY inchangé. Aucun obstacle.\n\n"
                        "Conserver la carte ; ne jamais repalper le sillon déjà usiné. Repartir du début avec {}. Continuer ?".format(f.name)):
                    return
                keep=messagebox.askyesnocancel("Même fraise ?",
                    "La même fraise est-elle toujours montée, intacte, sans glissement ni modification de longueur, et G54 Z inchangé ?\n\n"
                    "Oui : conserver Z et faire seulement le contrôle court intérieur.\nNon : référencer l'outil sur cuivre intact.\nAnnuler : ne rien modifier.")
                if keep is None:return
                self.finish_choice.set(f.name)
                self.invalidate()
                self.begin("Préparation reprise",lambda:self.g.recover_outline(self.program,self.measure,confirmed=True,keep_tool=keep))
                return
            f=self.selected_tool()
            need(f and f.mode=="drill","Choisir le diamètre de perçage interrompu.")
            legacy="interrupted_job" not in self.measure
            legacy_text=("Ancienne carte sans type d’arrêt : confirmer que l’arrêt était au PREMIER trou du premier fichier de perçage, pas lors d’un détourage ou d’une gravure.\n\n" if legacy else "")
            need(not legacy or f==next((o for o in self.program.finishes if o.mode=="drill"),None),"Pour une carte ancienne non identifiée, choisir le premier perçage du projet.")
            if not messagebox.askyesno("Reprise contrôlée",legacy_text+
                "Machine inspectée, foret intact ou remplacé, coupleur Z serré, PCB et martyr immobiles, même G54 XY, aucun détourage commencé ?\n\n"
                "La reprise conservera la carte uniquement pour ce perçage. Il faudra re-référencer le foret et valider les 3 points. Le perçage recommencera au premier trou ; contrôler les trous déjà amorcés. Aucun mouvement maintenant. Continuer ?"):
                return
            self.invalidate()
            self.begin("Préparation reprise",lambda:self.g.recover_drill(self.program,self.measure,f,confirmed=True,legacy_first_hole=legacy))
        except Exception as e:messagebox.showerror("Reprise refusée",str(e))
    def iso_tool(self):
        if self.measure and self.measure.get("scan_pending"):
            self.revalidate_scan();return
        self.finish_choice.set(ISO_TOOL)
        if self.measure is None:
            self.zero_z();return
        self.tabs.select(3);self.update_buttons()
        self.new_tool()
    def prepare_tool(self):
        try:f,points=self.tool_context();x,y,z=points[0]
        except Exception as e:messagebox.showerror("Position référence",str(e));return
        label="fraise V" if f is None else "outil Ø {:.1f} mm".format(f.diameter)
        if not messagebox.askyesno("Position de référence","Broche arrêtée, clips retirés, trajet Z haut libre.\n\nDéplacement au point X{:.2f} Y{:.2f} sur cuivre intact. {} déjà monté ou à monter. Z restera en haut. Reconnecter les clips et cliquer Palper outil depuis Z haut. Aucune approche manuelle.".format(x,y,label)):return
        self.invalidate();self.begin("Position nouvel outil",lambda:self.g.prepare_tool(self.program,self.measure,f))
    def cancel_tool(self):
        self.release_hold();self.invalidate();self.begin("Référence annulée",self.g.cancel_tool)
    def new_tool(self):
        try:
            f,points=self.tool_context()
            d=float(self.tool_margin.get().replace(",","."))
            feed=float(self.probe_feed.get().replace(",","."))
            fast=float(self.tool_search_feed.get().replace(",","."))
            need(math.isfinite(d) and .5<=d and 5<=feed<=15 and TOOL_SEARCH_MIN<=fast<=TOOL_SEARCH_MAX,
                 "Marge minimum 0,5 mm ; avance recherche {:.0f} à {:.0f}, précise 5 à 15 mm/min.".format(TOOL_SEARCH_MIN,TOOL_SEARCH_MAX))
        except Exception as e:messagebox.showerror("Référence outil",str(e));return
        pos=(self.last_snapshot or {}).get("work")
        here=pos and next(((x,y,z) for x,y,z in points if abs(pos[0]-x)<=.02 and abs(pos[1]-y)<=.02),None)
        if not here:
            # Travel to an intact copper node at homing height, clips removed.
            # The second button press is after the operator has connected them.
            self.prepare_tool();return
        if not self.probe_ok:
            messagebox.showinfo("Palpeur","Tester les clips (contact / séparation), puis cliquer à nouveau sur Palper outil depuis Z haut.")
            self.verify_probe();return
        old=self.measure['offset'][2]+here[2]
        try:low,effective=tool_search_window(old,d,self.g.travel[2])
        except Exception as e:messagebox.showerror("Course Z",str(e));return
        if not messagebox.askyesno("Palpage automatique depuis Z haut",
            "Outil monté et immobile, broche arrêtée, trajet Z libre. Les clips sont correctement reliés à l'outil et au cuivre NU intact ; les fils ne gênent pas. Les trois points orange sont intacts et conducteurs.\n\n"
            "Marge souhaitée {:.2f} mm ; appliquée {:.2f} mm (plafond automatique de course).\n"
            "Remontée au Z haut machine puis recherche G38.2 à F{:.1f}, sur {:.2f} mm au maximum (limite Z machine {:.3f}). Trois contacts précis à F{:.1f}. Marge adaptée à la longueur de l’outil ?\n"
            "Si le contact électrique ne fonctionne pas, l’outil peut heurter le PCB : surveiller la descente et garder l'arrêt matériel accessible.\n\n"
            "Contrôle de la carte : {:.3f} mm ; répétabilité 0,010 mm. Seul G54 Z est recalé. Lancer ?".format(d,effective,fast,-self.g.settings[27]-low,low,feed,TOL if f is None else FINISH_TOL)):return
        self.invalidate();self.begin("Z nouvel outil",lambda:self.g.zero_new_tool(self.program,self.measure,d,feed,finish=f,use_current=True,from_top=True,search_feed=fast))
    def edges(self):
        try:
            f,points=self.tool_context()
            need(f and f.mode=="outline" and f.rectangular,"Contour rectangulaire requis ; sinon cartographie complète.")
            nodes=edge_nodes(f.bounds)
        except Exception as e:messagebox.showerror("Contour",str(e));return
        if not messagebox.askyesno("Complément contour","Les {} points X {:.2f}–{:.2f} / Y {:.2f}–{:.2f} sont-ils sur cuivre NU intact, conducteur et bien fixé ? Vérifier brides et fils.\n\nBroche arrêtée, clips raccordés : poursuivre ?".format(len(nodes),*f.bounds)):return
        self.progress['value']=0
        self.begin("Complément contour",lambda:self.g.measure_edges(self.program,self.measure,on_progress=lambda *a:self.events.put(("jobprogress",*a)),finish=f))
    def finish_job(self,dry):
        try:
            f,points=self.tool_context()
            need(f is not None,"Choisir un perçage ou le détourage.")
        except Exception as e:messagebox.showerror("Finition",str(e));return
        if not self.live_map or self.g.live_map is not self.measure or not self.g.reference_ok or self.g.tool_pending or self.g.tool_digest!=f.digest:
            if self.measure.get("recovery_outline") and self.g.tool_digest==f.digest and not self.g.tool_pending:
                messagebox.showinfo("Reprise contour","Z conservé. Raccorder les clips et utiliser Recontrôler carte (3 points intérieurs). Pas de nouveau zéro ni de palpage du contour.")
            elif messagebox.askyesno("Référence de l’outil","L’outil sélectionné doit être référencé. Le faire maintenant ?"):
                self.new_tool()
            return
        try:compile_finish(f,self.measure)
        except Exception as e:
            if f.mode=="outline" and not covers(self.measure,f.bounds):
                messagebox.showinfo("Contour","La carte ne couvre pas le contour. Si rectangulaire : utiliser Compléter le contour sur cuivre intact. Sinon : cartographie complète avant usinage.")
            else:messagebox.showerror("Finition",str(e))
            return
        unrecorded=last_depth(self.measure)<=0 or (f.mode=="outline" and any(o.digest not in self.measure.get("done_finish",[]) for o in self.program.finishes if o.mode=="drill"))
        repeat=f.digest in self.measure.get("done_finish",[])
        if unrecorded and not dry and not messagebox.askyesno("Étapes non enregistrées","Des étapes précédentes ne sont pas enregistrées. Confirmer volontairement cette opération sans les refaire ? Le détourage reste la dernière opération sur cette carte."):return
        if repeat and not dry and not messagebox.askyesno("Opération déjà effectuée","Rejouer cette opération ? Un second perçage peut agrandir les trous."):return
        info=("{} · profondeur maximale {:.3f} mm sous cuivre · incrément maximal {:.3f} mm. "
              "Vérifier l’épaisseur réelle et le martyr. Le fichier fixe les profondeurs ; la peau/les attaches ne sont pas garanties. "
              "Aucune autre opération CNC après détourage." if f.mode=="outline" else
              "Perçage {} · profondeur maximale {:.3f} mm sous cuivre · incrément maximal {:.3f} mm. Vérifier épaisseur et martyr.").format(f.name,f.max_depth,f.max_step)
        if not messagebox.askyesno("Parcours à vide" if dry else "Finition réelle","Outil Ø {:.1f} mm référencé, LES DEUX clips entièrement retirés. Vérifier fixation, brides, aspiration et protections.\n\n{}\n\n{}".format(f.diameter,info,"Parcours à vide, broche arrêtée." if dry else "Usinage réel ; rester près de l’arrêt matériel.")):return
        self.progress['value']=0;self.step.set("0 %")
        if not dry and not self.mark_disk_pending({"mode":f.mode,"digest":f.digest}):return
        name="Parcours finition à vide" if dry else ("Perçage" if f.mode=="drill" else "Détourage")
        self.begin(name,lambda:self.g.run_finish(self.program,f,self.measure,dry,on_progress=lambda *a:self.events.put(("jobprogress",*a)),allow_unrecorded=unrecorded,allow_repeat=repeat))
    def set_program(self,p):
        try:
            self.program=parse_program(p)
            self.partial=None
        except Exception as e:
            messagebox.showerror("Fichier refusé",str(e));return
        a=self.program
        self.src.set(a.filename)
        self.operation.set(a.filename);self.view="nc";self.progress["value"]=0;self.step.set("—")
        self.project_changed(reset_grid=True)
        self.full_board.set(bool(a.finishes))
        self.bounds.set("Isolation X {:.2f} à {:.2f} · Y {:.2f} à {:.2f} mm\n{} contours · Z {:+.3f} mm".format(*a.bounds,a.contours,a.depth))
        self.invalidate()
        if self.g:self.g.invalidate_map()
        self.log("NC validé : "+a.filename)
        self.suggest_plan()
        self.draw();self.update_buttons()
    def project_changed(self,reset_grid=False):
        a=self.program
        names=[ISO_TOOL]+[f.name for f in a.finishes]
        self.finish_box.configure(values=names)
        if self.finish_choice.get() not in names:self.finish_choice.set(ISO_TOOL)
        if reset_grid:
            b=board_bounds(a)
            self.nx.set(str(min(25,max(3,int(math.ceil((b[1]-b[0])/8))+1))))
            self.ny.set(str(min(25,max(3,int(math.ceil((b[3]-b[2])/8))+1))))
        self.full_board.set(bool(a.finishes))
        self.log("Projet : {} finition(s) · {} trous".format(len(a.finishes),sum(f.count for f in a.finishes if f.mode=="drill")))
        if self.g:self.g.invalidate_map()
        self.invalidate();self.recalc();self.draw()
    def change_finishes(self,items):
        new=replace(self.program,finishes=tuple(items))
        candidate=None
        if self.measure and not self.measure.get("simulated"):
            try:
                candidate=rebind_project(self.program,new,self.measure)
            except Exception:
                if not messagebox.askyesno("Modifier le projet","La carte actuelle ne couvre pas / ne correspond pas au nouveau projet. Il faudra mesurer une plaque adaptée et non usinée. Continuer ?"):return False
            else:
                if not messagebox.askyesno("Modifier le projet","Toutes les nouvelles opérations sont couvertes par la carte. Conserver les mesures et refaire uniquement un contrôle court, sans rescanner ?"):return False
        self.program=new
        if candidate is not None:self.measure=candidate
        self.project_changed(reset_grid=True);self.update_buttons()
        if candidate is not None:self.autosave()
        return True
    def import_finishes(self):
        if not self.program:return
        paths=filedialog.askopenfilenames(title="Importer les NC de perçage / détourage du PCB",filetypes=[("G-code","*.nc *.gcode *.tap"),("Tous","*.*")])
        if not paths:return
        try:
            items=list(self.program.finishes)
            for path in paths:
                default=inferred_diameter(path)
                d=simpledialog.askfloat("Diamètre outil",Path(path).name+"\nDiamètre réel/nominal en mm :",initialvalue=default if default is not None else 1.0,minvalue=.1,maxvalue=6,parent=self.root)
                if d is None:return
                f=load_finish(path,d)
                need(not any(o.name==f.name and o!=f for o in items),"Nom déjà utilisé : retirer d’abord l’ancienne opération.")
                if f not in items:items.append(f)
            if not messagebox.askyesno("Associer les NC","Confirmer : toutes les opérations concernent la même carte, le même G54 XY et le même côté cuivre.\n"+"\n".join("{} · {} · Ø {:.2f}".format(f.name,f.mode,f.diameter) for f in items)):return
            self.change_finishes(items)
        except Exception as e:messagebox.showerror("NC finition refusé",str(e))
    def remove_finish(self):
        f=self.selected_tool()
        if f is not None and messagebox.askyesno("Retirer l’opération","Retirer de ce projet : "+f.name+" ? Le fichier original ne sera pas supprimé."):
            self.change_finishes([o for o in self.program.finishes if o!=f])
    def open_program(self):
        p=filedialog.askopenfilename(initialdir=str(BASE/"exemples"),filetypes=[("G-code", "*.nc *.gcode *.tap"),("Tous les fichiers","*.*")])
        if p:self.set_program(p)
    def config(self):
        need(self.program is not None,"Charger un NC.")
        nx=int(self.nx.get());ny=int(self.ny.get());top=float(self.top.get().replace(",","."));bot=float(self.bottom.get().replace(",","."));feed=float(self.feed.get().replace(",","."))
        x0,x1,y0,y1=board_bounds(self.program) if self.full_board.get() else self.program.bounds
        xs=axis(x0,x1,nx);ys=axis(y0,y1,ny)
        need(1<=top<=5 and -2<=bot<=-.1 and 5<=feed<=20,"Z haut 1 à 5 ; Z bas −2 à −0,1 ; avance 5 à 20.")
        need((x1-x0)/(nx-1)<=15 and (y1-y0)/(ny-1)<=15,"Maillage trop lâche : espacement maximum 15 mm.")
        return ((x0,x1,y0,y1),nx,ny,top,bot,feed),xs,ys
    def begin(self,name,fn):
        if self.busy:return
        self.busy=True;self.status.set(name);self.cancel.clear();self.operation.set(name);self.started_at=time.monotonic()
        self.elapsed.set("Écoulé 00:00:00");self.update_buttons()
        def worker():
            try:
                result=fn()
                g=result if name=="Connexion réelle" else self.g
                if g is not None:
                    try:self.events.put(("snapshot",g.snapshot()))
                    except Exception:
                        if name=="Connexion réelle":g.close()
                        else:g.emergency()
                        raise
                self.events.put(("done",name,result))
            except MapCheckError as e:
                try:self.events.put(("snapshot",self.g.snapshot()))
                except Exception as other:
                    self.g.emergency();self.events.put(("error",name,str(other)));return
                self.events.put(("maprefused",name,str(e)))
            except Exception as e:self.events.put(("error",name,str(e)))
        threading.Thread(target=worker,daemon=True).start()
    def connect(self):
        p=self.port.get().strip().upper()
        if not (p.startswith("COM") and p[3:].isdigit()):
            messagebox.showerror("Port","Indiquer un port COM (ex. COM36).");return
        if not messagebox.askyesno("Connexion réelle","Les autres logiciels sont-ils déconnectés de "+p+" ?\nBroche arrêtée, machine immobile ?\nL'ouverture du port peut réinitialiser GRBL."):
            return
        def fn():
            g=Controller(SerialTransport(p),self.log,self.cancel)
            g.on_status=lambda status:self.observed_status(g,status)
            try:g.connect();return g
            except Exception:g.close();raise
        self.live_map=False
        self.begin("Connexion réelle",fn)
    def home(self):
        if not messagebox.askyesno("Homing réel","Retirez les fils de palpage, vérifiez l'absence d'obstacle sur tout le trajet de homing. Broche arrêtée.\n\nLa CNC va déplacer Z puis XY. Confirmer ?"):
            return
        # A new homing invalidates an existing live map for production.
        self.invalidate()
        self.begin("Homing",lambda:self.g.home())
    def verify_probe(self):
        if not messagebox.askyesno("Test de continuité","Ce test reste valable pendant la connexion si le câblage ne change pas. Si nécessaire, refaire le test ici.\n\nPendant 25 secondes, mettez les deux clips en contact brièvement, puis séparez-les. Machine immobile ; aucun mouvement."):
            return
        self.begin("Test du palpeur",self.g.verify_probe)
    def init_scan(self,xs,ys,simulation):
        self.measure=None;self.live_map=False;self.stats=None;self.ref_preview=[];self.map_matches=False
        self.partial={"x":xs,"y":ys,"z":[[None]*len(xs) for _ in ys]}
        self.mapkind.set("SIMULATION — PAS DE MACHINE" if simulation else "MESURE EN COURS — CARTE NON VALIDE")
        self.summary.set("0 point mesuré");self.details.set("Le maillage doit être entièrement mesuré avant correction.")
        self.view="map";self.progress["value"]=0;self.step.set("0 / "+str(len(xs)*len(ys)));self.draw()
    def scan(self):
        try:
            cfg,xs,ys=self.config()
            tolerance=scan_tolerance(float(self.scan_tol.get().replace(",",".")))
        except Exception as e:messagebox.showerror("Maillage",str(e));return
        info=("Confirmer :\n• G54 XY et Z préparés ici, même outil.\n"
              "• Cuivre nu CONTINU (pas d'îlots gravés), bien fixé.\n"
              "• Fils remis et reliés correctement ; broche arrêtée.\n"
              "• Toute la zone XY et le trajet depuis le homing sont libres.\n"
              "• Z haut est au-dessus de tout le cuivre et des obstacles.\n"
              "• Z bas est accessible dans la course ; arrêt matériel prêt.\n\n"
              "{} points, X {:.2f}–{:.2f}, Y {:.2f}–{:.2f}.\n"
              "Le scan peut durer 10–15 minutes. Restez à la machine.").format(len(xs)*len(ys),*cfg[0])
        if self.measure and self.measure.get('scan_pending'):
            if not messagebox.askyesno("Nouvelle carte","Une carte complète non validée est disponible. Lancer quand même une nouvelle cartographie ? La dernière carte sera remplacée si la mesure se termine."):return
        if not messagebox.askyesno("Palpage RÉEL",info):return
        self.init_scan(xs,ys,False)
        self.begin("Palpage réel",lambda:self.g.scan_program(self.program,cfg,on_point=lambda *a:self.events.put(("point",*a)),tolerance=tolerance))
    def revalidate_scan(self):
        try:
            need(self.g and self.homed and self.probe_ok,"Connecter, homing et test des clips requis. Ne pas refaire les zéros.")
            need(self.program and self.measure and self.measure.get("scan_pending") and not self.measure.get("simulated"),"Charger une carte réelle complète en attente et son NC.")
            validate_reuse(self.program,self.measure,allow_pending=True)
            tolerance=scan_tolerance(float(self.scan_tol.get().replace(",",".")))
            points=scan_recheck_points(self.measure)
        except Exception as e:messagebox.showerror("Recontrôle",str(e));return
        listing="\n".join("X {:.2f} Y {:.2f}, Z attendu {:+.3f}".format(*p) for p in points)
        if not messagebox.askyesno("Recontrôle de la carte conservée",
            "Même PCB immobile, même outil, G54 inchangé et cuivre intact sur les quatre points ? Clips raccordés, broche arrêtée, passage libre et arrêt matériel à portée.\n\n"+listing+
            "\n\n3 contacts par point, avance du scan d’origine, dérive maxi {:.3f} mm et répétabilité 0,010 mm. Une dérive de 0,030 mm représente toute une passe de gravure. Aucun zéro ni mesure de grille modifiés. Continuer ?".format(tolerance)):return
        self.invalidate()
        self.begin("Recontrôle cartographie",lambda:self.g.revalidate_scan(self.program,self.measure,tolerance))
    def run_demo(self):
        try:
            cfg,xs,ys=self.config();tolerance=scan_tolerance(float(self.scan_tol.get().replace(",",".")))
        except Exception as e:messagebox.showerror("Maillage",str(e));return
        self.init_scan(xs,ys,True)
        def fn():
            g=GRBL(FakeTransport(),self.log,self.cancel)
            try:
                g.connect();g.home();g.probe_verified=True
                m=g.scan(*cfg,on_point=lambda *a:self.events.put(("point",*a)),tolerance=tolerance);m["program_digest"]=self.program.digest;m["project_digest"]=project_key(self.program);return m
            finally:g.close()
        self.begin("Simulation",fn)
    def stop(self):
        self.release_hold();self.cancel.set()
        self.status.set("Arrêt demandé — couper si nécessaire")
        self.log("ANNULATION demandée. Utiliser l'arrêt matériel si nécessaire.")
    def disconnect(self):
        if self.g:
            try:self.g.close()
            except Exception as e:messagebox.showerror("Déconnexion",str(e));return
        self.g=None;self.homed=False;self.probe_ok=False;self.last_snapshot=None
        self.invalidate();self.coords.set("X —   Y —   Z —");self.machine_coords.set("Machine : —");self.clear_dro()
        self.status.set("Hors ligne — COM libéré");self.log("Port série libéré.")
        self.update_buttons()
    def recalc(self):
        self.stats=None;self.map_matches=False;self.ref_preview=[]
        if self.measure is None:
            self.pass_status.set("Aucune passe réalisée")
            return
        try:
            lo,hi=validate_grid(self.measure)
            self.summary.set("Min {:+.3f}  ·  Max {:+.3f}  ·  Écart {:.3f} mm".format(lo,hi,hi-lo))
            previous=last_depth(self.measure)
            self.pass_status.set("Dernière : {:.3f} mm".format(previous))
            if self.measure.get('scan_pending'):
                closure=self.measure['scan_initial_closure']
                self.details.set("Dérive finale {:+.3f} mm · limite {:.3f} · répétabilité {:.3f} mm. Carte conservée ; recontrôler les 4 points.".format(closure['drift'],closure['tolerance'],closure['repeat']))
                if self.program:
                    validate_reuse(self.program,self.measure,allow_pending=True)
                    self.ref_preview=scan_recheck_points(self.measure)
                return
            if self.program is not None:
                validate_reuse(self.program,self.measure);self.map_matches=True
                try:self.ref_preview=reference_points(self.program,self.measure)
                except Exception:pass
                plan=self.next_plan()
                _,self.stats=compile_program(at_depth(self.program,plan[0]),self.measure)
                s=self.stats
                self.pass_status.set("Dernière : {:.3f} mm · Prochaine : {:.3f} mm\n{} passe(s) restante(s)".format(previous,plan[0],len(plan)))
                self.details.set("Prochaine gravure : {:+.3f} mm sous cuivre · Z dégagement {:+.3f} mm.\nG54 : {}".format(s["depth"],s["safe"],self.measure["offset"]))
            else:self.details.set("Charger le NC original de cette carte.")
        except Exception as e:self.details.set("Correction refusée : "+str(e))
    def complete_map(self,m,live):
        self.measure=m;self.partial=None;self.live_map=live and not m["simulated"] and not m.get("scan_pending");self.view="map"
        self.mapkind.set("SIMULATION — EXPORT MACHINE BLOQUÉ" if m["simulated"] else
                         ("CARTE RÉELLE — À VÉRIFIER" if live else "CARTE IMPORTÉE — CONTRÔLE COURT REQUIS"))
        self.suggest_plan();self.recalc();self.draw()
        if m.get('scan_pending'):
            self.mapkind.set("CARTE CONSERVÉE — NON VALIDÉE");self.tabs.select(1)
        elif not m['simulated']:self.tabs.select(2)
    def mark_disk_pending(self,tag):
        try:
            LAST_MAP.parent.mkdir(exist_ok=True)
            tmp=LAST_MAP.with_suffix('.tmp')
            tmp.write_text(json.dumps(dict(self.measure,interrupted=True,interrupted_job=tag),indent=2),encoding='utf-8')
            tmp.replace(LAST_MAP)
            self.pending_tag=tag
            return True
        except Exception as e:
            messagebox.showerror("Sauvegarde obligatoire","Impossible de sécuriser la session : "+str(e));return False
    def autosave(self):
        if self.measure is None or self.measure.get('simulated',True):return
        try:
            LAST_MAP.parent.mkdir(exist_ok=True)
            tmp=LAST_MAP.with_suffix('.tmp');tmp.write_text(json.dumps(self.measure,indent=2),encoding='utf-8');tmp.replace(LAST_MAP)
            self.log('Carte et dernière profondeur sauvegardées : '+str(LAST_MAP))
        except Exception as e:
            self.log('Sauvegarde automatique impossible : '+str(e))
            messagebox.showwarning('Sauvegarde','Carte conservée en mémoire ; utiliser Sauver carte. '+str(e))
    def poll(self):
        try:
            for _ in range(400):
                e=self.events.get_nowait();typ=e[0]
                if typ=="log":
                    self.logbox.configure(state="normal")
                    self.logbox.insert("end",e[1]+"\n")
                    if int(self.logbox.index("end-1c").split(".")[0])>850:
                        self.logbox.delete("1.0","100.0")
                    self.logbox.see("end"); self.logbox.configure(state="disabled")
                elif typ=="snapshot":self.display_snapshot(e[1])
                elif typ=="jobprogress":
                    _,n,total=e
                    pct=min(99,int(100*n/max(total,1)))
                    self.progress["value"]=pct;self.step.set("{} %".format(pct))
                elif typ=="point":
                    _,i,j,z,n,total=e
                    if self.partial:
                        self.partial["z"][j][i]=z
                        self.progress["value"]=min(99,100*n/max(total,1));self.step.set("{}/{}".format(n,total))
                        self.summary.set("{} / {} points".format(n,total))
                        if n%4==0 or n==total:self.draw()
                elif typ=="done":
                    _,name,result=e;self.busy=False
                    if name in ("Gravure réelle","Parcours à vide","Perçage","Détourage","Parcours finition à vide","Complément contour","Palpage réel","Simulation"):
                        self.progress["value"]=100;self.step.set("100 %")
                    self.operation.set(name+" — terminé")
                    if name=="Jog maintien":self.release_hold();self.hold_widget=None
                    if name=="Connexion réelle":self.g=result;self.homed=False;self.probe_ok=False
                    elif name=="Homing":self.homed=True;self.probe_ok=False
                    elif name=="Zéro Z":self.measure=None;self.stats=None;self.ref_preview=[];self.map_matches=False;self.tabs.select(1);self.recalc();self.draw()
                    elif name=="Gravure réelle":
                        self.mapkind.set("PASSE TERMINÉE — CONTRÔLE COURT AVANT REPASSE")
                        self.live_map=True
                        if last_depth(self.measure)>=float(self.final_depth.get().replace(",","."))-1e-7:self.suggest_plan()
                        else:self.recalc()
                        self.autosave();self.tabs.select(2)
                    elif name=="Préparation reprise":
                        self.complete_map(result,False);self.autosave()
                        if result.get("recovery_outline"):
                            self.mapkind.set("REPRISE CONTOUR — Z CONSERVÉ, CONTRÔLE COURT" if self.g.tool_digest else "REPRISE CONTOUR — RÉFÉRENCER OUTIL")
                        else:self.mapkind.set("REPRISE PERÇAGE — RÉFÉRENCER LE FORET")
                        self.tabs.select(3)
                    elif name=="Position nouvel outil":
                        self.tabs.select(3)
                    elif name in ("Z nouvel outil","Complément contour"):
                        self.live_map=True;self.mapkind.set("CARTE FINITION VALIDÉE (±0,050 mm) — RETIRER CLIPS" if self.g.reference_profile=="finish" else "CARTE GRAVURE VALIDÉE (±0,010 mm) — RETIRER CLIPS")
                        self.recalc();self.draw();self.autosave();self.tabs.select(2 if self.finish_choice.get()==ISO_TOOL else 3)
                    elif name in ("Perçage","Détourage"):
                        self.live_map=name=="Perçage"
                        self.mapkind.set("CARTE CONSERVÉE — CHANGER OUTIL" if self.live_map else "PCB TERMINÉ — CARTE NON RÉUTILISABLE")
                        self.recalc();self.draw();self.autosave();self.tabs.select(3)
                    elif name=="Recontrôle cartographie":
                        self.complete_map(result,True);self.autosave()
                        self.mapkind.set("CARTE REVALIDÉE — RETIRER LES CLIPS")
                    elif name=="Contrôle carte":
                        self.live_map=True;self.mapkind.set("CARTE FINITION VALIDÉE (±0,050 mm) — RETIRER CLIPS" if self.g.reference_profile=="finish" else "CARTE GRAVURE VALIDÉE (±0,010 mm) — RETIRER CLIPS")
                        self.recalc();self.draw();self.autosave();self.tabs.select(3 if self.g.reference_profile=="finish" else 2)
                    elif name=="Diagnostic entrées":
                        messagebox.showinfo("Diagnostic terminé","Aucune entrée XYZP active observée pendant le test. La broche est arrêtée. Un parasite intermittent ou sous charge reste possible.")
                    elif name=="Test du palpeur":self.probe_ok=True
                    elif name in ("Palpage réel","Simulation"):
                        self.complete_map(result,name=="Palpage réel")
                        if name=="Palpage réel":
                            self.autosave()
                            if result.get("scan_pending"):
                                self.operation.set("Carte conservée — non validée")
                                messagebox.showwarning("Cartographie conservée","Tous les points sont sauvegardés. "+self.details.get()+"\n\nRefaire uniquement le contrôle court après inspection. Ne pas refaire les zéros ni déplacer la plaque ou changer l’outil.")
                    if name in ("Gravure réelle","Perçage","Détourage"):self.pending_tag=None
                    if self.g:self.homed=self.g.homed;self.probe_ok=self.g.probe_verified
                    self.status.set("Carte complète à recontrôler" if name=="Palpage réel" and self.measure and self.measure.get("scan_pending") else (("Connecté — "+name+" OK") if self.g else name+" terminée"))
                    self.update_buttons()
                elif typ=="maprefused":
                    _,name,msg=e;self.busy=False
                    self.operation.set(name+" — interrompu")
                    self.invalidate();self.homed=self.g.homed;self.probe_ok=self.g.probe_verified
                    self.mapkind.set("CARTE REFUSÉE — MACHINE IMMOBILE")
                    self.details.set(msg)
                    self.status.set("Contrôle hors tolérance — pas de reset")
                    self.log("CONTRÔLE REFUSÉ : "+msg)
                    if name in ("Complément contour","Recontrôle cartographie"):self.autosave()
                    self.draw();self.update_buttons()
                    messagebox.showwarning("Précision insuffisante",msg+"\n\nPas d’usinage autorisé. Le Z est dégagé et le homing conservé. Vérifier la plaque et relancer le contrôle seulement si tout est bien fixé.")
                elif typ=="error":
                    _,name,msg=e;self.busy=False
                    self.operation.set(name+" — interrompu")
                    if name=="Jog maintien":self.release_hold();self.hold_widget=None
                    if name in ("Gravure réelle","Perçage","Détourage") and self.measure:
                        self.measure["interrupted"]=True
                        if self.pending_tag is not None:self.measure["interrupted_job"]=self.pending_tag
                        self.pending_tag=None;self.autosave()
                    if name in ("Palpage réel","Simulation"):
                        self.measure=None;self.live_map=False;self.stats=None
                        self.mapkind.set("CARTE INVALIDE — ARRÊT")
                        self.details.set("Un point en défaut invalide la carte entière.")
                    if self.g:
                        self.invalidate();self.g.invalidate_map()
                        self.homed=self.g.homed;self.probe_ok=self.g.probe_verified
                        if name=="Test du palpeur":self.probe_ok=False
                        if not self.g.homed:
                            try:self.g.close()
                            except Exception:pass
                            self.g=None;self.homed=False;self.probe_ok=False;self.last_snapshot=None
                            self.live_map=False;self.coords.set("X —   Y —   Z —");self.machine_coords.set("Machine : —");self.clear_dro()
                            self.log("Port fermé. Reconnecter après contrôle physique.")
                    self.status.set("Erreur — vérifier la machine")
                    self.log("ERREUR : "+msg);self.draw();self.update_buttons()
                    messagebox.showerror("Opération interrompue",msg+"\n\nSi déplacement : vérifier physiquement la machine et refaire le homing avant reprise.")
        except queue.Empty:pass
        self.root.after(70,self.poll)
    def draw(self):
        if self.view=="nc":
            self.draw_nc();return
        c=self.canvas;c.delete("all")
        self.preview_transform=None
        w=max(c.winfo_width(),200);h=max(c.winfo_height(),160)
        m=self.measure or self.partial
        if m is None and self.program is None:
            c.create_text(w/2,h/2,text="Ouvrir un NC ou une carte Z",fill=MUTED,font=("Segoe UI",12));return
        if m:
            xs=m["x"];ys=m["y"];zs=m["z"]
        else:
            x0,x1,y0,y1=board_bounds(self.program) if self.full_board.get() else self.program.bounds
            try:nx=int(self.nx.get());ny=int(self.ny.get());xs=axis(x0,x1,nx);ys=axis(y0,y1,ny)
            except Exception:xs=[x0,x1];ys=[y0,y1]
            zs=[[None]*len(xs) for _ in ys]
        x0,x1=xs[0],xs[-1];y0,y1=ys[0],ys[-1]
        scale=min((w-105)/(x1-x0),(h-55)/(y1-y0))
        scale=max(scale,.1)
        xl=39+(w-105-(x1-x0)*scale)/2;yb=h-29-(h-55-(y1-y0)*scale)/2
        def xy(x,y):return xl+(x-x0)*scale,yb-(y-y0)*scale
        self.preview_transform=(xy,(x0,x1,y0,y1))
        known=[z for row in zs for z in row if z is not None]
        lo=min(known) if known else 0;hi=max(known) if known else 0
        def color(z):
            if z is None:return "#e9eff4"
            t=.5 if hi-lo<1e-8 else (z-lo)/(hi-lo)
            # blue -> pale ivory -> rust, perceptual contrast
            if t<.5:
                a=(39,101,171);b=(239,242,230);u=t*2
            else:a=(239,242,230);b=(196,75,31);u=(t-.5)*2
            return "#"+"".join("{:02x}".format(round(q+(r-q)*u)) for q,r in zip(a,b))
        for j,y in enumerate(ys):
            for i,x in enumerate(xs):
                l=x0 if i==0 else (xs[i-1]+x)/2
                r=x1 if i+1==len(xs) else (x+xs[i+1])/2
                b=y0 if j==0 else (ys[j-1]+y)/2
                t=y1 if j+1==len(ys) else (y+ys[j+1])/2
                z=zs[j][i]; a=xy(l,t);bb=xy(r,b)
                c.create_rectangle(*a,*bb,fill=color(z),outline="#d4e0e7")
        # Plot toolpaths only within preview bounds. Group each contour.
        if self.program:
            path=[]
            def trace():
                if len(path)>3:c.create_line(*path,fill="#334c58",width=.7)
            for l in self.program.lines:
                if l.kind=="plunge":
                    trace();path=list(xy(l.x,l.y)) if x0<=l.x<=x1 and y0<=l.y<=y1 else []
                elif l.kind=="cut":
                    if path and x0-1e-6<=l.x<=x1+1e-6 and y0-1e-6<=l.y<=y1+1e-6:path+=list(xy(l.x,l.y))
                    else:trace();path=[]
                elif l.kind=="retract":trace();path=[]
            trace()
        for j,y in enumerate(ys):
            for i,x in enumerate(xs):
                cx,cy=xy(x,y);z=zs[j][i]
                c.create_oval(cx-2.7,cy-2.7,cx+2.7,cy+2.7,fill="#354b60" if z is not None else "white",outline="#395d73")
                if z is not None and len(xs)<=10 and len(ys)<=10 and scale*min(xs[1]-xs[0],ys[1]-ys[0])>31:
                    c.create_text(cx,cy-8,text="{:+.2f}".format(z),fill="#172a39",font=("Segoe UI",7))
        if self.measure and not self.measure.get("simulated",True):
            for k,(x,y,z) in enumerate(self.ref_preview,1):
                cx,cy=xy(x,y)
                c.create_oval(cx-8,cy-8,cx+8,cy+8,outline="#d18916",width=2)
                c.create_text(cx+8,cy-10,text=str(k),fill="#a45b0b",font=("Segoe UI",9,"bold"))
        a=xy(x0,y1);b=xy(x1,y0);c.create_rectangle(*a,*b,outline=ACCENT,width=1.5)
        c.create_text(a[0],b[1]+12,text="{:.1f}".format(x0),fill=INK,font=("Segoe UI",8))
        c.create_text(b[0],b[1]+12,text="{:.1f} X".format(x1),fill=INK,font=("Segoe UI",8))
        c.create_text(a[0]-7,a[1],text="{:.1f} Y".format(y1),anchor="e",fill=INK,font=("Segoe UI",8))
        c.create_text(a[0]-7,b[1],text="{:.1f}".format(y0),anchor="e",fill=INK,font=("Segoe UI",8))
        if known:
            barx=w-47;bartop=18;barheight=h-53
            for i in range(40):
                z=hi-(hi-lo)*i/39
                c.create_rectangle(barx,bartop+i*barheight/40,barx+10,bartop+(i+1)*barheight/40,fill=color(z),outline="")
            c.create_text(barx+14,bartop,text="{:+.2f}".format(hi),anchor="w",font=("Segoe UI",7),fill=INK)
            c.create_text(barx+14,bartop+barheight,text="{:+.2f}".format(lo),anchor="w",font=("Segoe UI",7),fill=INK)
        self.draw_position()
    def draw_nc(self):
        c=self.canvas;c.delete("all");self.preview_transform=None
        w=max(c.winfo_width(),200);h=max(c.winfo_height(),160)
        # Display grid is visual only, never a source of machine commands.
        for x in range(20,w,35):c.create_line(x,0,x,h,fill="#1b2b3a")
        for y in range(20,h,35):c.create_line(0,y,w,y,fill="#1b2b3a")
        if not self.program:
            c.create_text(w/2,h/2,text="Ouvrir un NC pour afficher le parcours",fill=MUTED,font=("Segoe UI",11),width=max(160,w-40))
            return
        x0,x1,y0,y1=board_bounds(self.program)
        scale=min(max(1,w-100)/max(x1-x0,.001),max(1,h-80)/max(y1-y0,.001))
        xl=(w-(x1-x0)*scale)/2;yb=(h+(y1-y0)*scale)/2
        def xy(x,y):return xl+(x-x0)*scale,yb-(y-y0)*scale
        self.preview_transform=(xy,(x0,x1,y0,y1))
        c.create_rectangle(*xy(x0,y1),*xy(x1,y0),outline="#3b637b",dash=(4,4))
        path=[]
        def trace():
            if len(path)>3:c.create_line(*path,fill=ACCENT,width=1.25)
        for l in self.program.lines:
            if l.kind=="plunge":
                trace();path=list(xy(l.x,l.y))
            elif l.kind=="cut" and path:path+=list(xy(l.x,l.y))
            elif l.kind=="retract":trace();path=[]
        trace()
        # Original tool centre paths for all loaded jobs, separate from Z compensation.
        visible=set()
        for f in self.program.finishes:
            if f.mode=="outline":
                for a,b in f.segments:
                    if (a,b) not in visible:
                        c.create_line(*xy(*a),*xy(*b),fill="#90a5b8",dash=(4,3),width=1.2)
                        visible.add((a,b))
            else:
                for x,y in set(f.points):
                    cx,cy=xy(x,y);r=max(1.7,f.diameter*scale/2)
                    c.create_oval(cx-r,cy-r,cx+r,cy+r,outline="#f2bc78",width=1)
        c.create_text(12,13,text="NC originaux · isolation / perçages / contours · mm",fill=MUTED,anchor="w",font=("Segoe UI",9))
        c.create_text(xl,yb+15,text="X {:.1f}".format(x0),fill=MUTED,anchor="w",font=("Consolas",9))
        c.create_text(xy(x1,y0)[0],yb+15,text="{:.1f}".format(x1),fill=MUTED,anchor="e",font=("Consolas",9))
        c.create_text(xl-4,xy(x0,y1)[1]-10,text="Y {:.1f}".format(y1),fill=MUTED,anchor="w",font=("Consolas",9))
        self.draw_position()
    def draw_position(self):
        c=self.canvas;c.delete("tool_position")
        t=getattr(self,"preview_transform",None)
        if not t or not self.last_snapshot:return
        x,y,_=self.last_snapshot["work"];xy,bounds=t
        x0,x1,y0,y1=bounds
        if not (x0<=x<=x1 and y0<=y<=y1):return
        cx,cy=xy(x,y)
        c.create_oval(cx-6,cy-6,cx+6,cy+6,outline="#ffbc5a",width=2,tags="tool_position")
        c.create_line(cx-9,cy,cx+9,cy,fill="#ffbc5a",tags="tool_position")
        c.create_line(cx,cy-9,cx,cy+9,fill="#ffbc5a",tags="tool_position")
    def save_map(self):
        if self.measure is None:return
        default="SIMULATION_carte.json" if self.measure["simulated"] else "PCB_carte.json"
        p=filedialog.asksaveasfilename(defaultextension=".json",initialfile=default,filetypes=[("Carte JSON","*.json")])
        if not p:return
        try:
            # Reuse requires a validated short reference check.
            Path(p).write_text(json.dumps(self.measure,indent=2),encoding="utf-8")
            csvpath=Path(p).with_suffix(".csv")
            if not csvpath.exists():
                with csvpath.open("w",encoding="utf-8-sig",newline="") as f:
                    wr=csv.writer(f,delimiter=";");wr.writerow(["X mm","Y mm","Z travail mm","Simulation"])
                    for j,y in enumerate(self.measure["y"]):
                        for i,x in enumerate(self.measure["x"]):wr.writerow([x,y,self.measure["z"][j][i],self.measure["simulated"]])
            self.log("Carte sauvegardée : "+p)
        except Exception as e:messagebox.showerror("Sauvegarde",str(e))
    def open_map(self):
        p=filedialog.askopenfilename(initialdir=str(LAST_MAP.parent if LAST_MAP.parent.exists() else BASE),filetypes=[("Carte JSON","*.json")])
        if p:self.read_map(p)
    def read_map(self,p):
        try:
            m=load_map(p)
            if not m['simulated'] and 'last_depth' not in m:
                old=simpledialog.askfloat("Ancienne carte R02","Profondeur totale DÉJÀ gravée (mm), 0 si aucune. Exemple : 0,030.",initialvalue=.030,minvalue=0,maxvalue=.100,parent=self.root)
                if old is None:return
                m['last_depth']=round(old,4)
            last_depth(m)
            if self.g:self.g.invalidate_map()
            if 'scan_tolerance' in m:self.scan_tol.set("{:.3f}".format(scan_tolerance(m['scan_tolerance'])))
            self.complete_map(m,False)
            if m.get('scan_pending'):self.tabs.select(1)
            elif not m['simulated']:self.tabs.select(2)
        except Exception as e:messagebox.showerror("Carte refusée",str(e))
        self.update_buttons()
    def export_nc(self):
        try:
            self.refresh_plan()
            need(not (self.measure or {}).get("recovery_drill") and not (self.measure or {}).get("recovery_outline"),"Terminer la reprise avant export.")
            need(self.live_map and self.g and self.g.reference_ok and self.g.reference_profile=="isolation" and self.g.tool_digest in (None,"isolation") and self.g.live_map is self.measure and not self.measure["simulated"],"Carte réelle revalidée requise.")
            s=self.stats;need(s is not None,"Aucune correction valide.")
            ref=self.measure
            message=("Confirmer que le PCB, le G54 et l'outil sont inchangés depuis le scan.\n"
                     "Le NC corrigé suppose Z relatif au cuivre {:+.3f} mm.\n"
                     "Dégagement Z travail : {:+.3f} mm. Vérifier la course et les brides.\n"
                     "À la reconnexion gSender : vérifier le G54 {}, refaire homing si requis, "
                     "puis comparer le contact au point X{:.3f} Y{:.3f} avec Z{:+.3f} (écart max 0,010 mm). "
                     "Ne pas réinitialiser les zéros. En cas d'écart : rescanner.\n\nContinuer ?").format(
                     s["depth"],s["safe"],ref["offset"],ref["x"][0],ref["y"][0],ref["z"][0][0])
            if not messagebox.askyesno("Export d'usinage — contrôle obligatoire",message):return
            p=filedialog.asksaveasfilename(defaultextension=".nc",initialfile=Path(self.program.filename).stem+"_AUTOLEVEL_{:03d}um.nc".format(round(-s["depth"]*1000)),filetypes=[("GRBL NC","*.nc")])
            if not p:return
            save_compensated(p,at_depth(self.program,-s["depth"]),self.measure)
            self.log("Fichier compensé : "+p)
            messagebox.showinfo("NC enregistré","Fichier prêt à prévisualiser dans gSender.\nDébrancher le palpeur et libérer le port avant tout usinage.\nNe pas lancer avant contrôle physique de la référence. Après gravure externe, l’historique automatique ne sera pas mis à jour.")
        except Exception as e:messagebox.showerror("Export refusé",str(e))
    def on_close(self):
        self.release_hold()
        if self.busy:
            if messagebox.askyesno("Opération en cours","Demander l'arrêt ? Attendre l'arrêt complet avant de fermer."):
                self.stop()
            return
        if self.g:
            self.g.close()
        self.root.destroy()

if __name__=="__main__":
    if "--smoke-test" in sys.argv:
        from smoke_gui import smoke
        smoke()
    else:
        root=tk.Tk();App(root);root.mainloop()
