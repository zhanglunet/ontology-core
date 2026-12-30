"""ontology-core as one command: the checks in tools/, plus looking things up."""
import json
import os
import sys

# Installed, the tools and the core lie inside this package; in the
# repository they lie next to it. The tools import each other by bare name.
_HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = next(d for d in (os.path.join(_HERE, "tools"), os.path.join(_HERE, "..", "tools"))
             if os.path.isfile(os.path.join(d, "validate.py")))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

with open(os.path.join(TOOLS, "..", "core", "core.json"), encoding="utf-8") as _f:
    CORE = json.load(_f)
__version__ = CORE["version"]
