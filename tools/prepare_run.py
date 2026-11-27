"""Precompute whole chains. Also available through the public run command."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fieldshift.app import main

if __name__ == "__main__":
    main()
