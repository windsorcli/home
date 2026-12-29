import os
import sys

# The scripts import each other by name, as they do in their ConfigMap.
sys.path.insert(0, os.path.dirname(__file__))
