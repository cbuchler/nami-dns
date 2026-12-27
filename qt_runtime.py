"""Find the system's Qt 5 runtime when Python is isolated on namiOS."""
import importlib.util
import os
from pathlib import Path
import re
import sys


def load():
    if importlib.util.find_spec("PyQt5"):
        return
    # namiOS ships PyQt with HPLIP. Read only the pinned paths in the current
    # system generation, never execute a wrapper or search arbitrary store builds.
    wrapper = Path("/run/current-system/sw/bin/hp-info")
    try:
        paths = wrapper.read_bytes()
        modules = (wrapper.resolve().parents[1] / "share/hplip/info.py").read_bytes()
    except OSError:
        return
    version = f"{sys.version_info.major}.{sys.version_info.minor}".encode()
    package = rb"/nix/store/[a-z0-9]{32}-python" + re.escape(version)
    sites = re.findall(package + rb"-pyqt5(?:-sip)?-[0-9.]+/lib/python[0-9.]+/site-packages", modules)
    plugins = re.findall(rb"/nix/store/[a-z0-9]{32}-qt(?:base|wayland|svg)-5[.0-9]+-bin/lib/qt-5[.0-9]+/plugins", paths)
    if sites and plugins:
        sys.path.extend(dict.fromkeys(map(os.fsdecode, sites)))
        from PyQt5.QtCore import QCoreApplication
        QCoreApplication.setLibraryPaths(list(dict.fromkeys(map(os.fsdecode, plugins))))
