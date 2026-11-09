# Windows x64, built from the BigRun venv; no recordings or local settings.
from pathlib import Path
from PIL import Image, ImageDraw
import winrt

repo = Path(SPECPATH).parents[2]
modules = repo / "agent/modules"
winrt_dir = Path(next(iter(winrt.__path__)))
icon = Path(workpath) / "bigrun.ico"
icon.parent.mkdir(parents=True, exist_ok=True)
mark = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
draw = ImageDraw.Draw(mark)
draw.rounded_rectangle((2, 2, 125, 125), radius=20, fill="#143b38")
draw.line([(12, 76), (38, 76), (55, 28), (72, 99), (90, 57), (115, 57)],
          fill="#6ae6b4", width=8, joint="curve")
mark.save(icon)
a = Analysis([str(modules / "acquisition/bigrun/launch.py")],
    pathex=[str(modules / p) for p in ("", "acquisition", "data-governance")],
    hiddenimports=["communication.runtime_contract", "communication.runtime_contract_v22",
                   *["winrt." + p.name.split(".")[0] for p in winrt_dir.glob("*.pyd")]],
    binaries=[(str(winrt_dir / "msvcp140.dll"), "winrt")],
    datas=[(str(icon), "."), (str(modules / "srp_session_store/config/session_store_config_v1.json"),
                             "srp_session_store/config")],
    excludes=["bigrun.calibration", "numpy", "scipy", "neurokit2", "matplotlib", "pytest", "PIL"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="BigRun-Connector",
          icon=str(icon), console=False, upx=False, disable_windowed_traceback=False)
