"""Names for the historical R01 regression fixture, never used in production."""
from pathlib import Path
from autolevel_core import parse_program
from finishing import load_finish
SRC=Path(__file__).resolve().parents[1]/'exemples'/'01_Isolation_Z30um.nc'
P=parse_program(SRC)
KNOWN={f.name:(f.digest,f.diameter,f.count if f.mode=='drill' else 0) for f in P.finishes}
OUTLINE=next(f.bounds for f in P.finishes if f.mode=='outline')
SKIN_NAME=next(f.name for f in P.finishes if f.skin and not f.gentle)
GENTLE_SKIN_NAME=next(f.name for f in P.finishes if f.skin and f.gentle)
THROUGH_NAME=next(f.name for f in P.finishes if f.mode=='outline' and not f.skin)
