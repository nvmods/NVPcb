(DRILL 1.1mm - 4 holes - ONLY substrate 1.6mm and spoilboard)
(GRBL 1.1 - G54 - mm - copper side up)
(XY zero at front-left of stock datum, PCB lower-left at X2 Y2)
(Z0 at actual bare copper. Probe after each tool change.)
(Check flatness, clamping, actual tool, spoilboard, travel.)
G21 G90 G17 G94
G54
M5
G0 Z2.000
M3 S1000
G4 P2
(SW1 pin 2)
G0 X16.500 Y17.500
G1 Z-0.600 F25
G0 Z2.000
G1 Z-1.200 F25
G0 Z2.000
G1 Z-1.800 F25
G0 Z2.000
(SW1 pin 1)
G0 X16.500 Y22.000
G1 Z-0.600 F25
G0 Z2.000
G1 Z-1.200 F25
G0 Z2.000
G1 Z-1.800 F25
G0 Z2.000
(SW1 pin 2)
G0 X23.000 Y17.500
G1 Z-0.600 F25
G0 Z2.000
G1 Z-1.200 F25
G0 Z2.000
G1 Z-1.800 F25
G0 Z2.000
(SW1 pin 1)
G0 X23.000 Y22.000
G1 Z-0.600 F25
G0 Z2.000
G1 Z-1.200 F25
G0 Z2.000
G1 Z-1.800 F25
G0 Z2.000
G0 Z2.000
M5
