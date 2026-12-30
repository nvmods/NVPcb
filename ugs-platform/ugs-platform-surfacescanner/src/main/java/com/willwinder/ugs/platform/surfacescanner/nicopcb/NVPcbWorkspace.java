/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import java.awt.Frame;
import java.awt.GraphicsEnvironment;
import java.util.Collection;
import java.util.List;
import java.util.Set;
import java.util.function.Consumer;
import java.util.function.Function;
import org.openide.windows.OnShowing;
import org.openide.windows.WindowManager;

import com.willwinder.ugs.nbp.lib.Mode;

/** Restores the PCB workbench after the NetBeans window system loads its saved layout. */
@OnShowing
public final class NVPcbWorkspace implements Runnable {
    // Close only the redundant stock windows. Designer, settings, probe and editor
    // windows remain available and their content is never discarded by this operation.
    private static final Set<String> STOCK_WINDOWS = Set.of(
            "WelcomePageTopComponent", "MachineStatusTopComponent",
            "ugs-platform-plugin-toolboxTopComponent", "MacrosTopComponent",
            "JogTopComponent", "ConsoleTopComponent", "VisualizerTopComponent",
            "SerialConsoleTopComponent");

    static <T> void closeDuplicates(Collection<T> opened, Function<T,String> id, Consumer<T> close) {
        for (T component : List.copyOf(opened)) {
            String name = id.apply(component);
            if (name != null && STOCK_WINDOWS.contains(name)) {
                close.accept(component);
            }
        }
    }

    @Override public void run() {
        if (!GraphicsEnvironment.isHeadless()) {
            WindowManager.getDefault().invokeWhenUIReady(() -> showWorkspace(true));
        }
    }

    static void showWorkspace(boolean maximizeMainWindow) {
        WindowManager wm = WindowManager.getDefault();
        var workspace = wm.findTopComponent("NVPcbTopComponent");
        if (workspace == null) {
            // The module may be disabled; don't close other windows in that case.
            return;
        }
        // Open first. Never leave the operator with no workspace if reopening fails.
        var primary = wm.findMode(Mode.EDITOR_PRIMARY);
        if (primary != null && wm.findMode(workspace) != primary) {
            primary.dockInto(workspace);
        }
        workspace.open();
        if (!workspace.isOpened()) return;

        closeDuplicates(wm.getRegistry().getOpened(), wm::findTopComponentID, component -> component.close());
        workspace.requestActive();

        if (maximizeMainWindow) {
            Frame frame = wm.getMainWindow();
            if (frame != null) {
                frame.setExtendedState((frame.getExtendedState() & ~Frame.ICONIFIED) | Frame.MAXIMIZED_BOTH);
            }
        }
    }
}
