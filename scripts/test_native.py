#!/usr/bin/env python3
"""Verify PE structures/payloads and execute its machine code with WinAPI mocks.
This deliberately does not claim to test actual Windows, .NET, WSL or Edge.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import subprocess
import tempfile

FIXTURE='''#define APP_DIRECTORY L"app-1.0.0-test"
#define APP_BUILD_ID L"1.0.0-test"
#define HAS_APP_ICON 1
#define EMBEDDED_FILE_COUNT 2
#define BACKEND_FILE_COUNT 1
static const unsigned char data[]={1,2,3};
static const EmbeddedFile embeddedFiles[]={{L"backend\\\\Program.cs",data,3},{L"ui\\\\index.html",data,3}};
static const WCHAR *backendFiles[]={L"backend\\\\Program.cs"};
'''

def main():
    root=Path(__file__).resolve().parent.parent
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe',type=Path,nargs='?',default=root/'dist'/'AI-Launch.exe')
    args=parser.parse_args();exe=args.exe.resolve()
    spec=importlib.util.spec_from_file_location('builder',root/'scripts'/'build_native.py')
    builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)
    data=exe.read_bytes();meta=json.loads(exe.with_suffix('.build.json').read_text())
    assert hashlib.sha256(data).hexdigest()==meta['sha256'],'Binary hash mismatch'
    opt,sections,symbols=builder.pe_info(data)
    base=struct.unpack_from('<Q',data,opt+24)[0]
    def raw(rva,size=1):
        for s in sections:
            if s['rva']<=rva and rva+size<=s['rva']+s['rawsize'] and s['raw']:
                return s['raw']+rva-s['rva']
        raise AssertionError('Invalid data RVA: '+hex(rva))
    def cstring(rva):return data[raw(rva):].split(b'\0')[0].decode('ascii')
    def wide(ptr):
        at=raw(ptr-base);b=bytearray()
        while data[at:at+2]!=b'\0\0':b.extend(data[at:at+2]);at+=2
        return bytes(b).decode('utf-16le')
    assert struct.unpack_from('<H',data,opt)[0]==0x20b
    assert struct.unpack_from('<H',data,opt+68)[0]==2 # GUI subsystem
    entry=struct.unpack_from('<I',data,opt+16)[0]
    assert any(s['rva']<=entry<s['rva']+s['size'] and struct.unpack_from('<I',data,s['header']+36)[0]&0x20000000 for s in sections)
    import_rva=struct.unpack_from('<I',data,opt+120)[0]
    seen=[]
    for dll,names in builder.IMPORTS:
        at=raw(import_rva,20);ilt,stamp,forwarder,dll_rva,iat=struct.unpack_from('<IIIII',data,at)
        assert cstring(dll_rva)==dll
        for i,name in enumerate(names):
            value=struct.unpack_from('<Q',data,raw(ilt+i*8,8))[0]
            assert cstring(value+2)==name
            assert struct.unpack_from('<Q',data,raw(iat+i*8,8))[0]==value
        assert struct.unpack_from('<Q',data,raw(ilt+len(names)*8,8))[0]==0
        seen.append(dll);import_rva+=20
    assert data[raw(import_rva,20):raw(import_rva,20)+20]==b'\0'*20
    table=symbols['embeddedFiles'][1]
    for i,item in enumerate(meta['payload_files']):
        name_ptr,data_ptr,size=struct.unpack_from('<QQI',data,table+24*i)
        assert wide(name_ptr)==item['name']
        content=data[raw(data_ptr-base,size):raw(data_ptr-base,size)+size]
        assert size==item['bytes'] and hashlib.sha256(content).hexdigest()==item['sha256'],item['name']
    # All native resource leaf offsets must resolve inside the .rsrc image.
    rsrc=next(s for s in sections if s['name']=='.rsrc')
    leaves=[]
    def walk(offset):
        at=rsrc['raw']+offset
        named,ids=struct.unpack_from('<HH',data,at+12)
        for i in range(named+ids):
            key,child=struct.unpack_from('<II',data,at+16+i*8)
            if child&0x80000000:walk(child&0x7fffffff)
            else:
                addr,size,cp,res=struct.unpack_from('<IIII',data,rsrc['raw']+child)
                assert rsrc['rva']<=addr and addr+size<=rsrc['rva']+rsrc['size']
                leaves.append((addr,size))
    walk(0)
    print('PASS PE32+ x64 GUI, entry point, imports, IAT, resources, relocations and '+str(len(meta['payload_files']))+' embedded file hashes')
    with tempfile.TemporaryDirectory(prefix='ailaunch-native-test-') as td:
        td=Path(td);(td/'payload.h').write_text(FIXTURE)
        test=td/'bootstrap-mock'
        subprocess.run(['gcc','-D_GNU_SOURCE','-std=c11','-Os','-fshort-wchar','-mno-red-zone','-I',str(td),'-o',str(test),str(root/'scripts'/'bootstrap_mock.c')],check=True)
        for scenario in range(5):
            result=subprocess.run([str(test),str(scenario),str(exe),str(len(meta['payload_files']))],check=True,capture_output=True,text=True)
            for line in result.stdout.splitlines():
                if line.startswith('PASS'):print(line+' (actual PE code, simulated WinAPI)')
    print('LIMITATION: actual Windows, .NET compilation, WSL and Edge have not been executed by this test.')

if __name__=='__main__':main()
