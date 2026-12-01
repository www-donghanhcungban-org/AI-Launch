#!/usr/bin/env python3
"""Build AI-Launch's dependency-free native x64 Windows bootstrap on Linux.

The PE contains reviewed C# source and UI assets. On Windows it uses the OS .NET
Framework compiler once, then runs the cached desktop app. No downloads, admin
privileges, execution-policy changes, third-party packers, or runtime installer.
Requires Python 3, gcc, objcopy, ld (GNU binutils with i386pep emulation).
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import tempfile

APP_VERSION = '1.1.2'
MANIFEST = b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity version="1.1.2.0" processorArchitecture="*" name="AILaunch.App" type="win32"/>
  <description>AI-Launch WSL Project Launcher</description>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges>
    <requestedExecutionLevel level="asInvoker" uiAccess="false"/>
  </requestedPrivileges></security></trustInfo>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1"><application>
    <supportedOS Id="{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}"/>
  </application></compatibility>
  <application xmlns="urn:schemas-microsoft-com:asm.v3"><windowsSettings>
    <dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true/pm</dpiAware>
    <dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2, PerMonitor</dpiAwareness>
    <longPathAware xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">true</longPathAware>
  </windowsSettings></application>
</assembly>
'''
KERNEL_IMPORTS = ['GetModuleFileNameW','GetEnvironmentVariableW','CreateDirectoryW',
 'GetFileAttributesW','CreateFileW','WriteFile','CloseHandle','CreateProcessW',
 'WaitForSingleObject','GetExitCodeProcess','GetLastError','ExitProcess',
 'CreateMutexW','ReleaseMutex','GetCommandLineW','LocalFree']
IMPORTS = [('KERNEL32.dll', KERNEL_IMPORTS), ('SHELL32.dll',['CommandLineToArgvW']),
           ('USER32.dll',['MessageBoxW'])]

def run(*args):
    subprocess.run([str(x) for x in args], check=True)

def align(value, alignment=4): return (value + alignment-1) & ~(alignment-1)

def c_wide(value):
    # Names in our payload are limited to controlled ASCII build-time names.
    return 'L"' + value.replace('\\','\\\\').replace('"','\\"') + '"'

def elf_to_coff(src: Path, out: Path):
    """Copy sections/symbols with objcopy; emit relocations from the ELF directly.

    BFD's cross-format relocation conversion varies between binutils releases:
    it can discard section symbols or fail with a nonexistent symbol index.
    Never send relocations through that path. A temporary ELF copy has its RELA
    sections disabled, and the original records supply the final COFF tables.
    """
    e = src.read_bytes()
    if e[:6] != b'\x7fELF\x02\x01': raise ValueError('Expected little-endian ELF64')
    shoff=struct.unpack_from('<Q',e,40)[0]
    shsize,shnum,shstr=struct.unpack_from('<HHH',e,58)
    sh=[struct.unpack_from('<IIQQQQIIQQ',e,shoff+i*shsize) for i in range(shnum)]
    ss=e[sh[shstr][4]:sh[shstr][4]+sh[shstr][5]]
    def sname(s): return ss[s[0]:].split(b'\0')[0].decode()
    rels={}
    neutral=bytearray(e)
    for index,section in enumerate(sh):
        if section[1]==9: raise ValueError('ELF REL relocations are unsupported; expected RELA')
        if section[1]!=4: continue
        target=sname(sh[section[7]])
        records=rels.setdefault(target,[])
        symtab=sh[section[6]]
        strtab=sh[symtab[6]]
        names=e[strtab[4]:strtab[4]+strtab[5]]
        for pos in range(section[4],section[4]+section[5],section[9]):
            off,info,add=struct.unpack_from('<QQq',e,pos)
            sym=struct.unpack_from('<IBBHQQ',e,symtab[4]+(info>>32)*symtab[9])
            name=names[sym[0]:].split(b'\0')[0].decode()
            secname=sname(sh[sym[3]]) if (sym[1]&15)==3 else None
            records.append((off,info&0xffffffff,add,name,secname))
        # SHT_NULL is ignored by BFD, including its original symbol references.
        struct.pack_into('<IIQQQQIIQQ',neutral,shoff+index*shsize,
                         section[0],0,0,0,0,0,0,0,0,0)
    with tempfile.NamedTemporaryFile(suffix='.elf',dir=src.parent) as temporary:
        temporary.write(neutral); temporary.flush()
        run('objcopy','-O','pe-x86-64','--remove-section=.comment',
            '--remove-section=.note.GNU-stack',temporary.name,out)
    c=bytearray(out.read_bytes())
    ns=struct.unpack_from('<H',c,2)[0]
    syoff,nsy=struct.unpack_from('<II',c,8)
    if not syoff and not nsy:
        if any(rels.values()): raise ValueError('Relocations without symbols')
        return
    op=struct.unpack_from('<H',c,16)[0]
    strs=c[syoff+nsy*18:]
    symbol_indices={}
    i=0
    while i<nsy:
        at=syoff+i*18
        name_bytes=c[at:at+8]
        if name_bytes[:4]==b'\0'*4:
            offset=struct.unpack_from('<I',name_bytes,4)[0]
            name=strs[offset:].split(b'\0')[0].decode()
        else: name=name_bytes.split(b'\0')[0].decode()
        if name in symbol_indices: raise ValueError('Ambiguous COFF symbol: '+name)
        symbol_indices[name]=i
        i+=1+c[at+17]  # Auxiliary entries are not independent symbols.
    sections=[]
    section_symbol_indices={}
    section_records=[]
    for i in range(ns):
        at=20+op+i*40
        name=c[at:at+8].split(b'\0')[0].decode()
        if name.startswith('/'):
            name=strs[int(name[1:]):].split(b'\0')[0].decode()
        sections.append((at,name))
        section_symbol_indices[name]=nsy+i
        section_records.append(struct.pack('<8sIhHBB',('xlsec%03d'%i).encode(),0,i+1,0,3,0))
    relocation_bytes=bytearray()
    for at,name in sections:
        raw=struct.unpack_from('<I',c,at+20)[0]
        size=struct.unpack_from('<I',c,at+16)[0]
        if struct.unpack_from('<H',c,at+32)[0]:
            raise ValueError('objcopy unexpectedly emitted relocations')
        first=len(relocation_bytes)
        count=0
        for off,typ,add,symname,section_name in rels.get(name,[]):
            if typ==0: continue  # R_X86_64_NONE
            if section_name is not None:
                symbol=section_symbol_indices[section_name]
            else:
                if symname not in symbol_indices:
                    raise ValueError('Missing COFF relocation symbol: '+symname)
                symbol=symbol_indices[symname]
            if typ in (2,4): # ELF PC32 / PLT32 => COFF REL32 (implicit -4)
                coff_type,width,value=4,4,add+4
            elif typ==1: # Absolute 64-bit address, also emitted into PE .reloc.
                coff_type,width,value=1,8,add
            elif typ in (10,11):
                coff_type,width,value=2,4,add
            else:
                raise ValueError(f'Unsupported ELF relocation {typ} in {name}')
            if not raw or off+width>size:
                raise ValueError('Relocation outside section data: '+name)
            c[raw+off:raw+off+width]=(value&((1<<(width*8))-1)).to_bytes(width,'little')
            relocation_bytes.extend(struct.pack('<IIH',off,symbol,coff_type))
            count+=1
        if count>65535: raise ValueError('Too many COFF relocations in '+name)
        struct.pack_into('<I',c,at+24,syoff+first if count else 0)
        struct.pack_into('<H',c,at+32,count)
    symbols=c[syoff:syoff+nsy*18]
    c=c[:syoff]+relocation_bytes+symbols+b''.join(section_records)+strs
    struct.pack_into('<II',c,8,syoff+len(relocation_bytes),nsy+ns)
    flags=struct.unpack_from('<H',c,18)[0]
    struct.pack_into('<H',c,18,flags&~1) # Relocations are present, not stripped.
    out.write_bytes(c)

def version_block(key, value=b'', children=(), text=False):
    # All nested blocks start on a DWORD boundary.
    header=bytearray(struct.pack('<HHH',0,len(value)//2 if text else len(value),int(text)))
    header.extend(key.encode('utf-16le')+b'\0\0')
    header.extend(b'\0'*(align(len(header))-len(header)))
    header.extend(value)
    for child in children:
        header.extend(b'\0'*(align(len(header))-len(header)))
        header.extend(child)
    struct.pack_into('<H',header,0,len(header))
    return bytes(header)

def version_resource():
    strings={
        'CompanyName':'AI-Launch',
        'FileDescription':'AI-Launch WSL Project Launcher',
        'FileVersion':APP_VERSION+'.0',
        'InternalName':'AILaunch.Bootstrap',
        'OriginalFilename':'AI-Launch.exe',
        'ProductName':'AI-Launch',
        'ProductVersion':APP_VERSION,
        'LegalCopyright':'Copyright 2026 AI-Launch',
    }
    entries=[version_block(k,(v+'\0').encode('utf-16le'),text=True) for k,v in strings.items()]
    table=version_block('040904B0',children=entries,text=True)
    stringinfo=version_block('StringFileInfo',children=[table],text=True)
    var=version_block('Translation',struct.pack('<HH',0x409,1200))
    varinfo=version_block('VarFileInfo',children=[var],text=True)
    major,minor,patch = (int(part) for part in APP_VERSION.split('.'))
    version_ms,version_ls = (major<<16)|minor,patch<<16
    fixed=struct.pack('<13I',0xFEEF04BD,0x10000,version_ms,version_ls,version_ms,version_ls,0x3f,0,0x40004,1,0,0,0)
    return version_block('VS_VERSION_INFO',fixed,[stringinfo,varinfo])

def make_resources(icon: bytes | None):
    entries={(24,1,0x409):MANIFEST,(16,1,0x409):version_resource()}
    if icon:
        reserved,kind,count=struct.unpack_from('<HHH',icon,0)
        if reserved!=0 or kind!=1 or not (1<=count<=32): raise ValueError('Invalid icon file')
        group=bytearray(struct.pack('<HHH',0,1,count))
        for i in range(count):
            at=6+i*16
            w,h,colors,res,planes,bpp,size,off=struct.unpack_from('<BBBBHHII',icon,at)
            if off+size>len(icon): raise ValueError('Invalid icon image bounds')
            entries[(3,i+1,0x409)]=icon[off:off+size]
            group.extend(struct.pack('<BBBBHHIH',w,h,colors,res,planes,bpp,size,i+1))
        entries[(14,1,0x409)]=bytes(group)
    tree={}
    for (typ,name,lang),data in entries.items(): tree.setdefault(typ,{}).setdefault(name,{})[lang]=data
    buf=bytearray()
    leaves=[]
    def alloc(n):
        buf.extend(b'\0'*(align(len(buf))-len(buf))); at=len(buf);buf.extend(b'\0'*n);return at
    def directory(items):
        at=alloc(16+8*len(items))
        struct.pack_into('<IIHHHH',buf,at,0,0,0,0,0,len(items))
        for i,(key,val) in enumerate(sorted(items.items())):
            if isinstance(val,dict): dst=directory(val)|0x80000000
            else:
                dst=alloc(16);leaves.append((dst,val))
            struct.pack_into('<II',buf,at+16+i*8,key,dst)
        return at
    assert directory(tree)==0
    for at,data in leaves:
        off=alloc(len(data));buf[off:off+len(data)]=data
        struct.pack_into('<IIII',buf,at,off,len(data),0,0)
    return bytes(buf),[at for at,data in leaves]

def pe_info(data):
    pe=struct.unpack_from('<I',data,0x3c)[0]
    if data[pe:pe+4]!=b'PE\0\0':raise ValueError('Invalid PE signature')
    machine,ns,stamp,symoff,nsym,optsize,flags=struct.unpack_from('<HHIIIHH',data,pe+4)
    if machine!=0x8664:raise ValueError('Expected x64 PE')
    opt=pe+24
    imagebase=struct.unpack_from('<Q',data,opt+24)[0]
    strings=data[symoff+18*nsym:]
    sections=[]
    for i in range(ns):
        at=opt+optsize+i*40
        name=bytes(data[at:at+8]).split(b'\0')[0].decode()
        if name.startswith('/'):
            name=bytes(strings[int(name[1:]):]).split(b'\0')[0].decode()
        vs,rva,rawsize,raw=struct.unpack_from('<IIII',data,at+8)
        sections.append({'name':name,'rva':rva,'size':vs,'raw':raw,'rawsize':rawsize,'header':at})
    symbols={}
    i=0
    while i<nsym:
        at=symoff+i*18
        nb=data[at:at+8]
        if nb[:4]==b'\0'*4:
            st=struct.unpack_from('<I',nb,4)[0]
            name=bytes(strings[st:]).split(b'\0')[0].decode(errors='replace')
        else:name=bytes(nb).split(b'\0')[0].decode(errors='replace')
        val,sec,typ,cls,aux=struct.unpack_from('<IhHBB',data,at+8)
        if 1<=sec<=len(sections):symbols[name]=(sections[sec-1]['rva']+val,sections[sec-1]['raw']+val)
        i+=aux+1
    return opt,sections,symbols

def patch_pe(path, resource_data_entries):
    data=bytearray(path.read_bytes())
    opt,sections,symbols=pe_info(data)
    rva,raw=symbols['ailaunch_imports']
    data[raw:raw+4096]=b'\0'*4096
    iat_off=512;name_off=1024;ilt_off=256;iat_index=0
    for di,(dll,names) in enumerate(IMPORTS):
        dll_pos=name_off
        dll_bytes=dll.encode()+b'\0';data[raw+name_off:raw+name_off+len(dll_bytes)]=dll_bytes
        name_off=align(name_off+len(dll_bytes),2)
        this_ilt=ilt_off;this_iat=iat_off+iat_index*8
        for name in names:
            hint_name=b'\0\0'+name.encode()+b'\0'
            data[raw+name_off:raw+name_off+len(hint_name)]=hint_name
            struct.pack_into('<Q',data,raw+ilt_off,rva+name_off)
            struct.pack_into('<Q',data,raw+iat_off+iat_index*8,rva+name_off)
            name_off=align(name_off+len(hint_name),2);ilt_off+=8;iat_index+=1
        ilt_off+=8;iat_index+=1
        struct.pack_into('<IIIII',data,raw+di*20,rva+this_ilt,0,0,rva+dll_pos,rva+this_iat)
    if name_off>4096 or ilt_off>iat_off:raise ValueError('Import table overflow')
    # Data directories in PE32+ start at optional header +112.
    struct.pack_into('<II',data,opt+112+8,rva,(len(IMPORTS)+1)*20)
    struct.pack_into('<II',data,opt+112+12*8,rva+iat_off,iat_index*8)
    res=next(x for x in sections if x['name']=='.rsrc')
    for at in resource_data_entries:
        old=struct.unpack_from('<I',data,res['raw']+at)[0]
        struct.pack_into('<I',data,res['raw']+at,old+res['rva'])
    struct.pack_into('<II',data,opt+112+2*8,res['rva'],res['size'])
    # Recompute standard PE checksum after changing imports/resources.
    struct.pack_into('<I',data,opt+64,0)
    total=0
    if len(data)%2:data.append(0)
    for i in range(0,len(data),2):
        total+=data[i]|data[i+1]<<8;total=(total&0xffff)+(total>>16)
    total=(total&0xffff)+(total>>16)
    total+=len(data)
    struct.pack_into('<I',data,opt+64,total)
    path.write_bytes(data)
    return sections

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parent.parent)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--icon',type=Path)
    args=parser.parse_args();root=args.root.resolve()
    output=(args.output or root/'dist'/'AI-Launch.exe').resolve();output.parent.mkdir(parents=True,exist_ok=True)
    backend=sorted((root/'backend').glob('*.cs'))
    if not backend:raise SystemExit('No backend/*.cs files exist yet')
    ui=sorted(p for p in (root/'ui').rglob('*') if p.is_file())
    required={'index.html','app.css','app.js'}
    if not required.issubset({p.name for p in ui}):raise SystemExit('Missing index.html/app.css/app.js')
    payload=[]
    for p in backend+ui:
        name=p.relative_to(root).as_posix().replace('/','\\')
        if any(ord(c)>127 for c in name):raise SystemExit('Non-ASCII build asset path unsupported')
        payload.append((name,p.read_bytes()))
    icon_path=args.icon
    if not icon_path:
        icon_path=next((p for p in [root/'assets'/'app.ico',root/'assets'/'icon.ico',root/'ui'/'icon.ico'] if p.exists()),None)
    icon=icon_path.read_bytes() if icon_path else None
    if icon:payload.append(('app.ico',icon))
    payload.append(('app.manifest',MANIFEST))
    bootstrap=root/'bootstrap'/'bootstrap.c'
    identity=hashlib.sha256()
    identity.update(bootstrap.read_bytes());identity.update(Path(__file__).read_bytes())
    for name,data in payload:identity.update(name.encode()+b'\0'+data+b'\0')
    build_id=APP_VERSION+'-'+identity.hexdigest()[:12]
    resource,res_entries=make_resources(icon)
    with tempfile.TemporaryDirectory(prefix='ailaunch-build-',dir=root) as td:
        td=Path(td)
        header=['/* Generated embedded app files. */',
                f'#define APP_DIRECTORY {c_wide("app-"+build_id)}',
                f'#define APP_BUILD_ID {c_wide(build_id)}',
                f'#define HAS_APP_ICON {int(bool(icon))}',
                f'#define EMBEDDED_FILE_COUNT {len(payload)}',
                f'#define BACKEND_FILE_COUNT {len(backend)}']
        for i,(name,data) in enumerate(payload):
            header.append(f'static const unsigned char payload_{i}[] = {{')
            for k in range(0,len(data),24):header.append(','.join(str(b) for b in data[k:k+24])+',')
            header.append('};')
        header.append('static const EmbeddedFile embeddedFiles[] = {')
        for i,(name,data) in enumerate(payload):header.append('{'+f'{c_wide(name)},payload_{i},{len(data)}'+'},')
        header.append('};\nstatic const WCHAR *backendFiles[] = {')
        header.extend(c_wide(p.relative_to(root).as_posix().replace('/','\\'))+',' for p in backend)
        header.append('};')
        (td/'payload.h').write_text('\n'.join(header))
        run('gcc','-c','-Os','-std=c11','-fshort-wchar','-ffreestanding','-fno-builtin',
            '-fno-stack-protector','-fno-asynchronous-unwind-tables','-fno-unwind-tables',
            '-mno-red-zone','-fpie','-Wall','-Wextra','-I',td,
            '-o',td/'bootstrap.o',bootstrap)
        elf_to_coff(td/'bootstrap.o',td/'bootstrap.obj')
        (td/'resources.bin').write_bytes(resource)
        # GNU as ELF object, then convert its relocation-free resource section.
        (td/'resources.s').write_text('.section .rsrc,"a",@progbits\n.balign 4\n.incbin "'+str(td/'resources.bin')+'"\n')
        run('gcc','-c','-o',td/'resources.o',td/'resources.s')
        elf_to_coff(td/'resources.o',td/'resources.obj')
        run('ld','-m','i386pep','--image-base','0x140000000','--subsystem','windows',
            '--entry','start','--enable-reloc-section','--dynamicbase','--nxcompat',
            '--high-entropy-va','--major-os-version','6','--minor-os-version','0',
            '--major-subsystem-version','6','--minor-subsystem-version','0',
            '--no-insert-timestamp','-o',output,td/'bootstrap.obj',td/'resources.obj')
        sections=patch_pe(output,res_entries)
    meta={'name':'AI-Launch','version':APP_VERSION,'build_id':build_id,
          'file':str(output),'size_bytes':output.stat().st_size,
          'sha256':hashlib.sha256(output.read_bytes()).hexdigest(),
          'architecture':'Windows x64 (PE32+, GUI)',
          'native_imports':{k:v for k,v in IMPORTS},
          'payload_files':[{'name':n,'bytes':len(d),'sha256':hashlib.sha256(d).hexdigest()} for n,d in payload],
          'requirements':['Windows 10/11 x64','.NET Framework 4.x compiler supplied by Windows'],
          'first_run':'Extract assets to LocalAppData; compile C# with installed csc.exe; launch app'}
    output.with_suffix('.build.json').write_text(json.dumps(meta,indent=2,ensure_ascii=False)+'\n')
    print(json.dumps({k:meta[k] for k in ['file','build_id','size_bytes','sha256','architecture']},indent=2))

if __name__=='__main__':main()
