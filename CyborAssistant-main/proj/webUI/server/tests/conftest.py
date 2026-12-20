from pathlib import Path
import sys

WEBUI_ROOT = Path(__file__).resolve().parents[2]
if str(WEBUI_ROOT) not in sys.path:
    sys.path.insert(0, str(WEBUI_ROOT))
