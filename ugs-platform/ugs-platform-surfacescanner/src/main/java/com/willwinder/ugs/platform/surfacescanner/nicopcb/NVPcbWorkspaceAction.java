/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import java.awt.event.ActionEvent;
import java.awt.event.ActionListener;
import com.willwinder.ugs.nbp.lib.services.LocalizingService;
import org.openide.awt.ActionID;
import org.openide.awt.ActionRegistration;
import org.openide.awt.ActionReference;

/** Return to the dedicated operator workspace, without restarting UGS or the controller. */
@ActionID(category="Window", id="com.willwinder.ugs.platform.surfacescanner.nicopcb.NVPcbWorkspaceAction")
@ActionRegistration(displayName="NVPcb - Espace atelier")
@ActionReference(path=LocalizingService.MENU_WINDOW, position=50)
public final class NVPcbWorkspaceAction implements ActionListener {
    @Override public void actionPerformed(ActionEvent event) {
        NVPcbWorkspace.showWorkspace(true);
    }
}
