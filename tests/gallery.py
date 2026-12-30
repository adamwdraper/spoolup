"""Render the three shipped resources into a standalone, offline review page."""
import json
import sys
from pathlib import Path

from spoolup.mcp.views import RESOURCES, resource

if __name__ == "__main__":
    apps = {r["uri"].split("/")[-1]: resource(r["uri"])["text"] for r in RESOURCES}
    template = Path(__file__).with_suffix(".html").read_text()
    css = Path(__file__).parents[1] / "spoolup/mcp/ui.css"
    template = template.replace("APP_STYLES", css.read_text())
    bundle = json.dumps(apps).replace("<", r"\u003c")
    Path(sys.argv[1]).write_text(template.replace("/*RESOURCES*/null", bundle))
