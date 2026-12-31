#!/bin/zsh
# Builds dist/MoneyFlow.app and dist/MoneyFlow.dmg. Needs vendor/llama, vendor/model and vendor/embed.
set -e
cd "$(dirname "$0")"
PY=.venv/bin/python
VERSION=$($PY -c 'import moneyflow; print(moneyflow.__version__)')
[[ -x vendor/llama/llama-server && -n "$(ls vendor/model/*.gguf)" && -n "$(ls vendor/embed/*.gguf)" ]] || { echo "vendor files are missing"; exit 1 }
mkdir -p build/icon.iconset
$PY - <<'P'
import numpy as np, struct, zlib
n=1024; y,x=np.mgrid[0:n,0:n].astype(float); img=np.zeros((n,n,4),np.uint8)
def rr(x0,y0,x1,y1,r):
    dx=np.maximum(np.maximum(x0+r-x,x-(x1-r)),0); dy=np.maximum(np.maximum(y0+r-y,y-(y1-r)),0); return dx*dx+dy*dy<=r*r
img[rr(100,100,924,924,185)]=(27,100,190,255)
for a,b,w in ((330,650,42),(512,512,70),(694,374,98)):      # three bands widening from left to right
    t=np.clip((x-230)/564,0,1); s=t*t*(3-2*t); h=w*(.35+.65*s)*.62
    img[(np.abs(y-(a+(512-a)*(1-s)*.75))<=h)&(x>=230)&(x<=794)]=(255,255,255,255)
raw=b"".join(b"\0"+img[i].tobytes() for i in range(n))
ch=lambda t,d: struct.pack(">I",len(d))+t+d+struct.pack(">I",zlib.crc32(t+d))
open("build/icon.png","wb").write(b"\x89PNG\r\n\x1a\n"+ch(b"IHDR",struct.pack(">IIBBBBB",n,n,8,6,0,0,0))+ch(b"IDAT",zlib.compress(raw,9))+ch(b"IEND",b""))
P
for s in 16 32 128 256 512; do
  sips -z $s $s build/icon.png --out build/icon.iconset/icon_${s}x${s}.png >/dev/null
  sips -z $((s*2)) $((s*2)) build/icon.png --out build/icon.iconset/icon_${s}x${s}@2x.png >/dev/null
done
iconutil -c icns build/icon.iconset -o build/icon.icns
$PY -m PyInstaller --noconfirm --clean --log-level WARN --windowed --name MoneyFlow --icon build/icon.icns --osx-bundle-identifier local.moneyflow.app \
  --target-arch arm64 --add-data moneyflow/ui:moneyflow/ui --add-data moneyflow/data:moneyflow/data --exclude-module pytest --exclude-module tkinter --exclude-module numpy app.py
APP=dist/MoneyFlow.app
cp -cR vendor $APP/Contents/Resources/vendor
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" -c "Add :LSMinimumSystemVersion string 13.3" $APP/Contents/Info.plist
codesign --force --deep --sign - $APP
codesign --verify --deep --strict $APP && echo "signature ok"
rm -rf dist/MoneyFlow build/dmg; mkdir -p build/dmg; cp -cR $APP build/dmg/; ln -s /Applications build/dmg/Applications
hdiutil create -quiet -ov -volname MoneyFlow -srcfolder build/dmg -format ULFO dist/MoneyFlow.dmg
rm -rf build/dmg
du -sh $APP dist/MoneyFlow.dmg
