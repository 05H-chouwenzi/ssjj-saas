"""Where the data of the project lives.

The code lives in layers under the project root; the data it reads stays
beside it.  Every module asks this one place instead of guessing a path
relative to its own file.
"""
from pathlib import Path


# The project root, whichever package a module sits in.
ROOT = Path(__file__).resolve().parents[1]

# Keyword vocabularies and the like.
CONFIG = ROOT / 'config'

# Small images matched against the screen.
TEMPLATES = ROOT / 'templates'

# Captures of the real client, used by the tests.
SAMPLES = ROOT / 'samples'

# Scratch files; nothing here is part of the program.
TMP = ROOT / 'tmp'
