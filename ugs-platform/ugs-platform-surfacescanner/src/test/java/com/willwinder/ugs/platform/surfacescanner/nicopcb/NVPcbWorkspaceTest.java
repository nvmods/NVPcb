/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

import java.util.ArrayList;
import java.util.List;
import org.junit.Test;
import static org.junit.Assert.assertEquals;

public class NVPcbWorkspaceTest {
    @Test public void migratesExistingR07LayoutWithoutClosingSpecialistWindows() {
        List<String> open = new ArrayList<>(List.of(
                "NVPcbTopComponent", "WelcomePageTopComponent",
                "MachineStatusTopComponent", "ugs-platform-plugin-toolboxTopComponent",
                "MacrosTopComponent", "JogTopComponent", "ConsoleTopComponent",
                "VisualizerTopComponent", "SerialConsoleTopComponent",
                "DesignerTopComponent", "AdvancedProbeTopComponent", "my-editor"));
        NVPcbWorkspace.closeDuplicates(open, id -> id, open::remove);
        assertEquals(List.of("NVPcbTopComponent", "DesignerTopComponent",
                "AdvancedProbeTopComponent", "my-editor"), open);
        // Applying the layout twice is safe, including when restoring saved windows.
        NVPcbWorkspace.closeDuplicates(open, id -> id, open::remove);
        assertEquals(4, open.size());
    }

    @Test public void freshWorkspaceDoesNotCloseItself() {
        List<String> open = new ArrayList<>(List.of("NVPcbTopComponent"));
        NVPcbWorkspace.closeDuplicates(open, id -> id, open::remove);
        assertEquals(List.of("NVPcbTopComponent"), open);
    }
}
