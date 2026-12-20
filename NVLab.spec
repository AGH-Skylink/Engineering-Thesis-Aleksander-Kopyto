# Build on Windows with .venv312\Scripts\python.exe -m PyInstaller NVLab.spec
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules, collect_data_files, collect_dynamic_libs, copy_metadata

def runtime_modules(name):
    return '.testsuite' not in name and '.tests' not in name

hidden = collect_submodules('nv_lab') + collect_submodules('pyvisa_py', filter=runtime_modules) + collect_submodules('pyvisa', filter=runtime_modules)
hidden += collect_submodules('usb') + collect_submodules('libusb_package')
data = collect_data_files('qcodes') + copy_metadata('qcodes')
data += collect_data_files('libusb_package')
icon = Path(SPECPATH) / 'ui' / 'icon.jpg'
data.append((str(icon), 'ui'))
usb_binaries = collect_dynamic_libs('libusb_package')
for distribution in ('PyVISA','PyVISA-py','pulsestreamer','pyqtgraph','PyUSB','libusb-package'):
    data += copy_metadata(distribution)
a = Analysis(['scripts/frozen_entry.py'], pathex=['src'],
    binaries=usb_binaries, datas=data, hiddenimports=hidden,
    hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=['PyQt5','PyQt6','PySide2','IPython','jupyter','notebook'], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz,a.scripts,a.binaries,a.datas,[],name='NVLab',
    debug=False,bootloader_ignore_signals=False,strip=False,upx=False,
    console=False,disable_windowed_traceback=False,icon=str(icon))
