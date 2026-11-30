/* Native PE machine-code execution with simulated WinAPI. This is not a Windows runtime test. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stddef.h>
#include <setjmp.h>
#include <sys/mman.h>
#include <stdint.h>
#define start bootstrap_entry
#include "../bootstrap/bootstrap.c"
#undef start
_Static_assert(sizeof(STARTUPINFO)==104,"STARTUPINFO size");
_Static_assert(offsetof(STARTUPINFO,dwFlags)==60,"STARTUPINFO flags");
_Static_assert(sizeof(PROCESSINFO)==24,"PROCESSINFO size");
_Static_assert(sizeof(SECURITY)==24,"SECURITY size");
static jmp_buf end;
static int scenario,exitValue,creates,writes,compiled,launched,msg;
static char recordedCompiler[32768],recordedApp[32768];
static DWORD wc(WCHAR *d,const WCHAR*s) {DWORD n=0;while(s[n]){d[n]=s[n];n++;}d[n]=0;return n;}
static int contains(const WCHAR*s,const WCHAR*t){for(;*s;s++){const WCHAR*a=s,*b=t;while(*a&&*b&&*a==*b){a++;b++;}if(!*b)return 1;}return 0;}
static void narrow(char*d,const WCHAR*s){while(*s)*d++=*s<128?(char)*s++:(s++,'?');*d=0;}
static DWORD WIN mModule(HANDLE h,WCHAR*d,DWORD n){(void)h;(void)n;return wc(d,L"D:\\My Apps\\Li\u00ean\\AI-Launch.exe");}
static DWORD WIN mEnv(const WCHAR*k,WCHAR*d,DWORD n){(void)n;return wc(d,contains(k,L"WINDIR")?L"C:\\Windows":L"C:\\Users\\Li\u00ean Do\\AppData\\Local");}
static BOOL WIN mDir(const WCHAR*p,void*q){(void)p;(void)q;return 1;}
static DWORD WIN mAttrs(const WCHAR*p){if(contains(p,L"csc.exe"))return scenario==2?0xffffffff:0x80;if(contains(p,L"AILaunch.App.exe"))return scenario==1||compiled?0x80:0xffffffff;return 0xffffffff;}
static HANDLE WIN mOpen(const WCHAR*p,DWORD a,DWORD s,void*sa,DWORD c,DWORD flags,HANDLE t){(void)p;(void)a;(void)s;(void)sa;(void)c;(void)flags;(void)t;creates++;return (HANDLE)3;}
static BOOL WIN mWrite(HANDLE h,const void*p,DWORD n,DWORD*out,void*o){(void)h;(void)p;(void)o;*out=n;writes++;return 1;}
static BOOL WIN mClose(HANDLE h){(void)h;return 1;}
static BOOL WIN mCreate(const WCHAR*app,WCHAR*cmd,void*a,void*b,BOOL inherit,DWORD flags,void*env,const WCHAR*cwd,void*startup,void*info){
 (void)a;(void)b;(void)env;(void)cwd;
 PROCESSINFO*pi=info;STARTUPINFO*si=startup;
 if(si->cb!=104){fprintf(stderr,"Bad si size\n");exit(3);}
 if(contains(app,L"csc.exe")){
  narrow(recordedCompiler,cmd);compiled=scenario==0;
  if(!inherit || flags!=0x08000000){fprintf(stderr,"bad csc flags\n");exit(3);}
  pi->hProcess=(HANDLE)100;
 }else{narrow(recordedApp,cmd);launched++;pi->hProcess=(HANDLE)101;}
 pi->hThread=(HANDLE)200;return 1;
}
static DWORD WIN mWait(HANDLE h,DWORD ms){(void)ms;return h==(HANDLE)100&&scenario==4?258:0;}
static BOOL WIN mCode(HANDLE h,DWORD*c){(void)h;*c=scenario==3?1:0;return 1;}
static DWORD WIN mError(void){return 5;}
static void WIN mExit(DWORD code){exitValue=(int)code;longjmp(end,1);}
static HANDLE WIN mMutex(void*a,BOOL b,const WCHAR*n){(void)a;(void)b;(void)n;return (HANDLE)300;}
static BOOL WIN mRelease(HANDLE h){(void)h;return 1;}
static WCHAR * WIN mCmd(void){return L"dummy";}
static HANDLE WIN mFree(HANDLE h){(void)h;return 0;}
static WCHAR ** WIN mArgv(const WCHAR*s,int*n){(void)s;static WCHAR *args[]={L"D:\\My Apps\\AI-Launch.exe",L"--launch",L"proj with space",L"--command",L"custom\"quoted\\"};*n=5;return args;}
static int WIN mMessage(HANDLE h,const WCHAR*t,const WCHAR*title,unsigned int flags){(void)h;(void)title;(void)flags;char b[32768];narrow(b,t);printf("EXPECTED MESSAGE: %s\n",b);msg++;return 1;}

static uint32_t rd32(unsigned char*p){uint32_t v;memcpy(&v,p,4);return v;}
static uint64_t rd64(unsigned char*p){uint64_t v;memcpy(&v,p,8);return v;}
static uint16_t rd16(unsigned char*p){uint16_t v;memcpy(&v,p,2);return v;}
static void *lookup(const char*name){
 const char*names[]={"GetModuleFileNameW","GetEnvironmentVariableW","CreateDirectoryW","GetFileAttributesW","CreateFileW","WriteFile","CloseHandle","CreateProcessW","WaitForSingleObject","GetExitCodeProcess","GetLastError","ExitProcess","CreateMutexW","ReleaseMutex","GetCommandLineW","LocalFree","CommandLineToArgvW","MessageBoxW"};
 void*funcs[]={mModule,mEnv,mDir,mAttrs,mOpen,mWrite,mClose,mCreate,mWait,mCode,mError,mExit,mMutex,mRelease,mCmd,mFree,mArgv,mMessage};
 for(unsigned i=0;i<sizeof(names)/sizeof(names[0]);i++)if(!strcmp(name,names[i]))return funcs[i];
 fprintf(stderr,"Unknown import: %s\n",name);exit(7);
}
static void (*load_pe(const char*path))(void){
 FILE*f=fopen(path,"rb");if(!f){perror("open PE");exit(6);}fseek(f,0,SEEK_END);long size=ftell(f);rewind(f);unsigned char*file=malloc(size);if(fread(file,1,size,f)!=(size_t)size)exit(6);fclose(f);
 unsigned pe=rd32(file+0x3c),opt=pe+24;unsigned nsec=rd16(file+pe+6),optsize=rd16(file+pe+20);uint64_t preferred=rd64(file+opt+24);unsigned imagesize=rd32(file+opt+56),headersize=rd32(file+opt+60);
 unsigned char*image=mmap(NULL,imagesize,PROT_READ|PROT_WRITE|PROT_EXEC,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);if(image==MAP_FAILED){perror("mmap");exit(6);}memcpy(image,file,headersize);
 for(unsigned i=0;i<nsec;i++){unsigned at=opt+optsize+i*40,rva=rd32(file+at+12),rawsize=rd32(file+at+16),raw=rd32(file+at+20);if(rawsize&&raw){if(raw+rawsize>(unsigned)size||rva+rawsize>imagesize)exit(6);memcpy(image+rva,file+raw,rawsize);}}
 uint64_t delta=(uintptr_t)image-preferred;unsigned rel=rd32(file+opt+112+5*8),relsize=rd32(file+opt+116+5*8),endrel=rel+relsize;
 while(rel<endrel){unsigned page=rd32(image+rel),block=rd32(image+rel+4);if(block<8)exit(6);for(unsigned at=rel+8;at<rel+block;at+=2){unsigned r=rd16(image+at),typ=r>>12,off=r&0xfff;if(typ==10){uint64_t v=rd64(image+page+off)+delta;memcpy(image+page+off,&v,8);}else if(typ)exit(6);}rel+=block;}
 unsigned imp=rd32(file+opt+112+8);
 while(rd32(image+imp)){unsigned ilt=rd32(image+imp),iat=rd32(image+imp+16);while(rd64(image+ilt)){unsigned hint=(unsigned)rd64(image+ilt);void*fn=lookup((char*)(image+hint+2));memcpy(image+iat,&fn,8);ilt+=8;iat+=8;}imp+=20;}
 void(*entry)(void)=(void(*)(void))(image+rd32(file+opt+16));free(file);return entry;
}
int main(int argc,char**argv){
 scenario=argc>1?atoi(argv[1]):0;
 void*apis[]={mModule,mEnv,mDir,mAttrs,mOpen,mWrite,mClose,mCreate,mWait,mCode,mError,mExit,mMutex,mRelease,mCmd,mFree,0,mArgv,0,mMessage,0};
 memcpy(ailaunch_imports+512,apis,sizeof(apis));
 void(*entry)(void)=argc>2?load_pe(argv[2]):bootstrap_entry;
 if(!setjmp(end))entry();
 if(scenario<=1){
  if(exitValue!=0||launched!=1||msg){fprintf(stderr,"bad successful flow\n");return 1;}
  if(scenario==0 && (writes!=(argc>3?atoi(argv[3]):EMBEDDED_FILE_COUNT) || !strstr(recordedCompiler," /out:\"C:\\Users\\Li?n Do\\AppData\\Local") || strstr(recordedCompiler,"/out: "))){fprintf(stderr,"bad compiler command: %s\n",recordedCompiler);return 1;}
  if(scenario==1 && (writes||compiled)){fprintf(stderr,"cached path recompiled\n");return 1;}
  if(!strstr(recordedApp,"\"--launcher\" \"D:\\My Apps\\Li?n\\AI-Launch.exe\"")||!strstr(recordedApp,"\"--launch\" \"proj with space\"")){fprintf(stderr,"bad app command: %s\n",recordedApp);return 1;}
 }else if(exitValue!=1||launched||msg!=1){fprintf(stderr,"bad error flow\n");return 1;}
 printf("PASS native bootstrap scenario %d; extracted=%d, launched=%d\n",scenario,writes,launched);return 0;
}
