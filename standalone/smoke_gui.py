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
        print("GUI smoke: 1280x780 / 1024x720, 3 sections, NC and simulated map OK")
    finally:
        root.destroy()

if __name__=='__main__':smoke()
