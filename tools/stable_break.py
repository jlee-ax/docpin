"""QA process boundary: kill only this update, between pointer write and health."""
import json
import os
from pathlib import Path
import runpy
import sys


def main():
    home, owner, version = sys.argv[1:]
    home = Path(home).resolve()
    marker = home / "installation.json"
    if (json.loads(marker.read_bytes())["installation_id"] != owner
            or not (home / "run/update-offer.json").is_file()):
        raise RuntimeError("Wrong QA installation")
    attached = json.loads((home / "run/stable-channel.json").read_bytes())
    program = Path(attached["helper"]).resolve()
    if not program.is_relative_to(home / "control/updates") or program.name != "docpin_channel.py":
        raise RuntimeError("Not an isolated channel helper")
    offer = json.loads((home / "run/update-offer.json").read_bytes())

    def interrupt(event, args):
        if event == "os.rename" and Path(os.fsdecode(args[1])) == home / "run/activation.json":
            state = json.loads(marker.read_bytes())
            if (state.get("activation_pending") is True and state["current"]["version"] == version
                    and state["installation_id"] == owner):
                os._exit(73)

    sys.addaudithook(interrupt)
    sys.path.insert(0, str(program.parent))
    sys.argv = [str(program), "--home", str(home), "update", "--approve", offer["approval"]]
    runpy.run_path(str(program), run_name="__main__")


if __name__ == "__main__":
    main()
