"""Install a private gPhoto2 runtime after PyInstaller has collected Qt."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

mac = sys.platform == "darwin"
windows = sys.platform == "win32"
app = Path("dist/LZ Passbild.app")
root = (app / "Contents/Resources" if mac else Path("dist/LZ Passbild")) / "camera"
root = root.resolve()
root.mkdir()
program = "gphoto2.exe" if windows else "gphoto2"
binary = Path(os.environ["GPHOTO2_BIN"] if "GPHOTO2_BIN" in os.environ else shutil.which(program))
prefix = binary.parent.parent
if mac:
    libs = Path(subprocess.check_output(["brew", "--prefix", "libgphoto2"], text=True).strip()) / "lib"
elif windows:
    libs = prefix / "lib"
else:
    libs = next(Path("/usr/lib").glob("*-linux-gnu*/libgphoto2")).parent


def output(*args):
    return subprocess.check_output(args, text=True)


def dependencies(source):
    if windows:
        import pefile
        with pefile.PE(str(source), fast_load=True) as pe:
            pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
            for entry in getattr(pe, "DIRECTORY_ENTRY_IMPORT", []):
                dll = binary.parent / entry.dll.decode()
                if dll.is_file():
                    yield str(dll), dll
    elif mac:
        for line in output("otool", "-L", source).splitlines()[1:]:
            path = line.strip().split(" (compatibility")[0]
            if path.startswith(("/usr/local/", "/opt/homebrew/")):
                yield path, Path(path)
            elif path.startswith(("@rpath/", "@loader_path/")):
                resolved = source.parent / Path(path).name
                if not resolved.is_file():
                    resolved = prefix / "lib" / Path(path).name
                if not resolved.is_file():
                    raise RuntimeError(f"Unresolved dependency: {source} -> {path}")
                yield path, resolved
    else:
        for path in re.findall(r"=> (/\S+)", output("ldd", source)):
            if not re.match(r"lib(c|m|pthread|dl|rt|resolv|util)\.so\.", Path(path).name):
                yield path, Path(path)


def install(source, target):
    if target.exists():
        return
    target.parent.mkdir(exist_ok=True)
    shutil.copyfile(source, target)
    target.chmod(0o755)
    changes = []
    for reference, dep in dependencies(source):
        install(dep, root / dep.name)
        if mac:
            relative = os.path.relpath(root / dep.name, target.parent)
            changes.extend(["-change", reference, "@loader_path/" + relative])
    if mac:
        if target.suffix == ".dylib":
            changes.extend(["-id", "@loader_path/" + target.name])
        if changes:
            subprocess.run(["install_name_tool", *changes, target], check=True)
        subprocess.run(["codesign", "--force", "--sign", "-", target], check=True)


install(binary, root / program)
suffix = ".dll" if windows else ".so"
for folder, dest in [("libgphoto2", "cams"), ("libgphoto2_port", "ports")]:
    for module in (libs / folder).glob("*/*" + suffix):
        install(module, root / dest / module.name)
for driver in ("cams/ptp2", "ports/usb1"):
    if not (root / (driver + suffix)).exists():
        raise RuntimeError(f"Missing camera driver: {driver}")
shutil.copytree("camera-licenses", root / "licenses")
if mac:
    subprocess.run(["codesign", "--force", "--sign", "-", app], check=True)
