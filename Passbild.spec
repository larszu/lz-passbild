from sys import platform

analysis = Analysis(
    ['passbild.py'],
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
        info_plist={'CFBundleShortVersionString': '0.2.0', 'NSCameraUsageDescription': 'Porträt aufnehmen oder privaten Studiocode scannen.', 'NSHighResolutionCapable': True}
    )
