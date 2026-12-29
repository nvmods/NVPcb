/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import com.willwinder.ugs.nbp.lib.Mode;
import com.willwinder.ugs.nbp.lib.services.LocalizingService;
import org.openide.awt.ActionID;
import org.openide.awt.ActionReference;
import org.openide.windows.TopComponent;

/** A dedicated UGS dockable window. R01 is deliberately offline-only. */
@TopComponent.Description(preferredID="NVPcbTopComponent")
@TopComponent.Registration(mode=Mode.OUTPUT,openAtStartup=false)
@ActionID(category="Window",id="com.willwinder.ugs.platform.surfacescanner.nicopcb.NVPcbTopComponent")
@ActionReference(path=LocalizingService.MENU_WINDOW_PLUGIN)
@TopComponent.OpenActionRegistration(displayName="NVPcb - Préparation PCB",preferredID="NVPcbTopComponent")
public final class NVPcbTopComponent extends TopComponent {
    public NVPcbTopComponent() {
        setName("NVPcb – PCB");
        setToolTipText("NVPcb R01 : préparation et compensation hors ligne");
        setLayout(new java.awt.BorderLayout());
        add(new PcbPreparationPanel(),java.awt.BorderLayout.CENTER);
    }
}
