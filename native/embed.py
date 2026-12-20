"""python embed.py DLL: store the DLL inside uv_straight_pack_native_data.py of every package.

Installed 1.4.265 and older updaters reject archives with unknown files such as *.dll,
so the library travels as a Python module and is unpacked on first use.
"""
import base64,hashlib,sys,zlib
from pathlib import Path
data=Path(sys.argv[1]).read_bytes();root=Path(__file__).resolve().parent.parent
text=base64.b85encode(zlib.compress(data,9)).decode('ascii')
lines='\n'.join("    '%s'"%text[i:i+110] for i in range(0,len(text),110))
module=('"""Windows x64 build of native/src/lib.rs, written by native/embed.py. Do not edit."""\n'
        "SHA256 = '%s'\nDATA = (\n%s)\n"%(hashlib.sha256(data).hexdigest(),lines)).encode('ascii')
for maya in ('2024','2025','2026','2027'):(root/maya/'uv_straight_pack_native_data.py').write_bytes(module)
print(len(data),'->',len(module),'bytes')
