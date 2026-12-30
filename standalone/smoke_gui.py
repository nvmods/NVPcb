"""Smoke test of the actual standalone Tk GUI, without serial or movement."""
import tkinter as tk
from NicoPCB import App, BASE
import time

def smoke():
    root=tk.Tk()
    app=App(root)
    try:
        # Source and packaged runs use exactly the same controls.
        for size in ('1280x780','1024x720'):
            if root.state()=='zoomed':root.state('normal')
            root.geometry(size);root.update()
            assert app.canvas.winfo_width()>200
            assert str(app.home_btn.cget('state'))=='disabled'
            assert str(app.stop_btn.cget('state'))=='disabled'
            assert app.g is None
            app.set_program(BASE/'exemples'/'00_Test_20x10_Z30um.nc')
            root.update()
            assert app.program.depth == -.03
            assert app.canvas.find_all()
            for tab in (1,2,3,1):
                app.tabs.select(tab);root.update()
                assert app.tabs.current==tab
            app.set_view('map');root.update()
            assert app.canvas.find_all()
            app.set_view('nc');root.update()
        app.set_program(BASE/'exemples'/'Carrefour_V2_R03'/'01_Isolation_Z30um.nc')
        root.update()
        assert len(app.program.finishes)==6
        assert sum(f.count for f in app.program.finishes if f.mode=='drill')==90
        assert app.config()[0][0]==(1.,97.,1.,97.)
        assert len(app.finish_box.cget("values"))==7
        app.tabs.select(3);root.update()
        app.finish_choice.set(app.program.finishes[0].name)
        app.update_buttons()
        assert app.selected_tool().count==56
        app.set_program(BASE/'exemples'/'00_Test_20x10_Z30um.nc')
        app.tabs.select(1);root.update()
        # Real event loop drives an offline scan. No serial port ever opened.
        app.run_demo()
        deadline=time.monotonic()+30
        while app.busy and time.monotonic()<deadline:
            root.update()
            time.sleep(.02)
        assert not app.busy and app.measure and app.measure['simulated']
        assert app.g is None
        assert str(app.export_btn.cget('state'))=='disabled'
        assert app.progress['value']==100
        assert app.tabs.current==1
        # No serial: verify new preparation controls and arbitrary comma step using fake GRBL.
        from controller import Controller, WorkshopFake
        g=Controller(WorkshopFake());g.connect();g.home();g.probe_verified=True
        app.g=g;app.homed=True;app.probe_ok=True;app.update_buttons()
        assert str(app.z_btn.cget('state'))=='normal'
        assert str(app.scan_btn.cget('state'))=='disabled'
        assert str(app.saved_xy_btn.cget('state'))=='normal'
        assert str(app.xy_step.cget('state'))=='normal'
        assert str(app.z_step.cget('state'))=='normal'
        app.jog_mode.set('pas');app.jog_xy.set('1,375')
        start=g.snapshot()['MPos'][0]
        app.jog('X',1)
        deadline=time.monotonic()+10
        while app.busy and time.monotonic()<deadline:
            root.update();time.sleep(.02)
        assert not app.busy and abs(g.snapshot()['MPos'][0]-start-1.375)<.001
        # A pending complete real-shaped map must expose the recheck but block export.
        from copy import deepcopy
        pending=deepcopy(app.measure)
        pending.update(simulated=False,scan_pending=True)
        app.complete_map(pending,False);app.update_buttons()
        assert app.tabs.current==1
        assert str(app.scan_recheck_btn.cget('state'))=='normal'
        assert str(app.export_btn.cget('state'))=='disabled'
        assert not app.live_map and app.stats is None
        g.close();app.g=None
        print("GUI smoke: source, 3 sections, scan, custom jog and pending map OK")
    finally:
        root.destroy()

if __name__=='__main__':smoke()
