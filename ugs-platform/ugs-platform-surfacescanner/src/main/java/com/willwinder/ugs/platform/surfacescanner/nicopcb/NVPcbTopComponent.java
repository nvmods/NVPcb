/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import com.willwinder.ugs.nbp.lib.Mode;
import com.willwinder.ugs.nbp.lib.services.LocalizingService;
import org.openide.awt.ActionID;
import org.openide.awt.ActionReference;
import org.openide.windows.TopComponent;

/** A dedicated UGS dockable window. R05 operator dashboard and PCB preparation. */
@TopComponent.Description(preferredID="NVPcbTopComponent")
@TopComponent.Registration(mode=Mode.OUTPUT,openAtStartup=false)
@ActionID(category="Window",id="com.willwinder.ugs.platform.surfacescanner.nicopcb.NVPcbTopComponent")
@ActionReference(path=LocalizingService.MENU_WINDOW_PLUGIN)
@TopComponent.OpenActionRegistration(displayName="NVPcb - Atelier PCB",preferredID="NVPcbTopComponent")
public final class NVPcbTopComponent extends TopComponent {
    private final PcbDashboard dashboard = new PcbDashboard();
    public NVPcbTopComponent() {
        setName("NVPcb – PCB");
        setToolTipText("NVPcb R05 : tableau de bord et préparation PCB");
        setLayout(new java.awt.BorderLayout());
        add(dashboard,java.awt.BorderLayout.NORTH);
        add(new PcbPreparationPanel(),java.awt.BorderLayout.CENTER);
    }
    @Override public void componentOpened(){dashboard.attach();}
    @Override public void componentClosed(){dashboard.detach();}
}
