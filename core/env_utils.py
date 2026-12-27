import os
import sys


def clean_subprocess_env(base_env=None, strip_ide_venv=False, project_dir=None):
    """
    Returns an environment dict safe for spawning external Linux host tools
    (node, gcc, php, python3, bash, git, ffmpeg, Xephyr, etc.) even when
    Linux AI Builder is running as a PyInstaller frozen .deb/.rpm package.

    PyInstaller sets LD_LIBRARY_PATH to its bundled `_internal` directory and
    stores the original value in LD_LIBRARY_PATH_ORIG. Passing that polluted
    LD_LIBRARY_PATH to host binaries causes shared-library mismatches
    (e.g. libstdc++/libssl/libicu errors).
    """
    env = dict(base_env) if base_env is not None else os.environ.copy()

    meipass = getattr(sys, "_MEIPASS", "") or ""
    is_frozen = bool(getattr(sys, "frozen", False))

    if is_frozen:
        if "LD_LIBRARY_PATH_ORIG" in env:
            orig_ld = env["LD_LIBRARY_PATH_ORIG"]
            if orig_ld:
                env["LD_LIBRARY_PATH"] = orig_ld
            else:
                env.pop("LD_LIBRARY_PATH", None)
        else:
            ld_val = env.get("LD_LIBRARY_PATH", "")
            if ld_val and meipass:
                meipass_real = os.path.realpath(meipass)
                parts = [
                    p for p in ld_val.split(os.pathsep)
                    if p and not os.path.realpath(p).startswith(meipass_real)
                ]
                if parts:
                    env["LD_LIBRARY_PATH"] = os.pathsep.join(parts)
                else:
                    env.pop("LD_LIBRARY_PATH", None)
            elif meipass:
                env.pop("LD_LIBRARY_PATH", None)

        # Strip PyInstaller Qt/Python overrides that can break child processes
        for qt_var in (
            "QT_PLUGIN_PATH",
            "QT_QPA_PLATFORM_PLUGIN_PATH",
            "QML2_IMPORT_PATH",
            "QML_IMPORT_PATH",
            "PYTHONHOME",
            "PYTHONPATH",
        ):
            val = env.get(qt_var, "")
            if val and (not meipass or meipass in val or "_internal" in val):
                env.pop(qt_var, None)

    if strip_ide_venv and not is_frozen and sys.prefix != sys.base_prefix:
        ide_venv = os.path.realpath(sys.prefix)
        proj_real = os.path.realpath(project_dir) if project_dir else ""
        if not proj_real or not ide_venv.startswith(proj_real + os.sep):
            if env.get("VIRTUAL_ENV") and os.path.realpath(env["VIRTUAL_ENV"]) == ide_venv:
                env.pop("VIRTUAL_ENV", None)
            env.pop("PYTHONHOME", None)
            if "PATH" in env:
                filtered = [
                    p for p in env["PATH"].split(os.pathsep)
                    if p and not os.path.realpath(p).startswith(ide_venv)
                ]
                env["PATH"] = os.pathsep.join(filtered)

    return env
