from sys import platform

binaries = []
if platform == 'win32':
    from PyInstaller.utils.hooks import collect_delvewheel_libs_directory
    _, binaries = collect_delvewheel_libs_directory('zxingcpp', libdir_name='zxing_cpp.libs')

analysis = Analysis(
    ['passbild.py'],
    binaries=binaries,
    datas=[('assets/yunet.onnx', 'assets'), ('assets/YUNET-LICENSE', 'assets'), ('assets/icon.png', 'assets')]
)
pyz = PYZ(analysis.pure)
icon = {'darwin': 'assets/icon.icns', 'win32': 'assets/icon.ico'}.get(platform)
exe = EXE(
    pyz, analysis.scripts, [], exclude_binaries=True, name='LZ Passbild',
    console=False, icon=icon, upx=False
)
dist = COLLECT(exe, analysis.binaries, analysis.datas, name='LZ Passbild', upx=False)
if platform == 'darwin':
    app = BUNDLE(
        dist, name='LZ Passbild.app', icon=icon, bundle_identifier='de.larszu.passbild',
        info_plist={'CFBundleShortVersionString': '0.4.1', 'NSCameraUsageDescription': 'Porträt aufnehmen oder privaten Studiocode scannen.', 'NSHighResolutionCapable': True}
    )
