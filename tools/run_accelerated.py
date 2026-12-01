"""Run the standard Equinox Agronomics CLI with the verified root-zone substitution in each worker."""
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from fieldshift import acceleration,app,simulation
from fieldshift.simulation import initialize as initialize_standard


def initialize_accelerated(frames,settings,root):
    acceleration.enable()
    initialize_standard(frames,settings,root)


if __name__=="__main__":
    # Fail before dispatch if this environment has a different upstream kernel.
    acceleration.enable()
    simulation.initialize=initialize_accelerated
    try:
        app.main()
    finally:
        simulation.initialize=initialize_standard
        acceleration.disable()
