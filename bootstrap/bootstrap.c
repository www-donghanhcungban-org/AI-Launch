/* AI-Launch native Windows bootstrap. Standard WinAPI only; no bundled runtime. */
typedef unsigned short WCHAR;
typedef unsigned short WORD;
typedef unsigned int DWORD;
typedef unsigned long long SIZE_T;
typedef int BOOL;
typedef void *HANDLE;
#define WIN __attribute__((ms_abi))
#define INVALID_HANDLE ((HANDLE)(long long)-1)
#define MAXBUF 32768
#define IAT_OFFSET 512
__attribute__((section(".idata"),aligned(8),used)) unsigned char ailaunch_imports[4096] = { 1 };
__attribute__((used)) void *relocation_anchor = ailaunch_imports;
#define APIP(i,ret,args) ((ret (WIN *) args)(((void **)(void *)(ailaunch_imports+IAT_OFFSET))[i]))
#define GetModuleFileNameW APIP(0,DWORD,(HANDLE,WCHAR*,DWORD))
#define GetEnvironmentVariableW APIP(1,DWORD,(const WCHAR*,WCHAR*,DWORD))
#define CreateDirectoryW APIP(2,BOOL,(const WCHAR*,void*))
#define GetFileAttributesW APIP(3,DWORD,(const WCHAR*))
#define CreateFileW APIP(4,HANDLE,(const WCHAR*,DWORD,DWORD,void*,DWORD,DWORD,HANDLE))
#define WriteFile APIP(5,BOOL,(HANDLE,const void*,DWORD,DWORD*,void*))
#define CloseHandle APIP(6,BOOL,(HANDLE))
#define CreateProcessW APIP(7,BOOL,(const WCHAR*,WCHAR*,void*,void*,BOOL,DWORD,void*,const WCHAR*,void*,void*))
#define WaitForSingleObject APIP(8,DWORD,(HANDLE,DWORD))
#define GetExitCodeProcess APIP(9,BOOL,(HANDLE,DWORD*))
#define GetLastError APIP(10,DWORD,(void))
#define ExitProcess APIP(11,void,(DWORD))
#define CreateMutexW APIP(12,HANDLE,(void*,BOOL,const WCHAR*))
#define ReleaseMutex APIP(13,BOOL,(HANDLE))
#define GetCommandLineW APIP(14,WCHAR*,(void))
#define LocalFree APIP(15,HANDLE,(HANDLE))
/* IAT[16] is the kernel32 terminator. */
#define CommandLineToArgvW APIP(17,WCHAR**,(const WCHAR*,int*))
/* IAT[18] is the shell32 terminator. */
#define MessageBoxW APIP(19,int,(HANDLE,const WCHAR*,const WCHAR*,unsigned int))

typedef struct {
 DWORD cb; WCHAR *lpReserved,*lpDesktop,*lpTitle;
 DWORD dwX,dwY,dwXSize,dwYSize,dwXCountChars,dwYCountChars,dwFillAttribute,dwFlags;
 WORD wShowWindow,cbReserved2; unsigned char *lpReserved2;
 HANDLE hStdInput,hStdOutput,hStdError;
} STARTUPINFO;
typedef struct { HANDLE hProcess,hThread; DWORD dwProcessId,dwThreadId; } PROCESSINFO;
typedef struct { DWORD nLength; void *lpSecurityDescriptor; BOOL bInheritHandle; } SECURITY;
typedef struct { const WCHAR *name; const unsigned char *data; DWORD size; } EmbeddedFile;
#include "payload.h"

static WCHAR rootDir[MAXBUF], appDir[MAXBUF], filePath[MAXBUF], appExe[MAXBUF], originalExe[MAXBUF];
static WCHAR compiler[MAXBUF], windowsDir[MAXBUF], command[MAXBUF], buildLog[MAXBUF], message[MAXBUF];
static WCHAR lockName[160];
static HANDLE lockHandle;
static int lockHeld;
static DWORD lastFailure;
static unsigned int commandLength;

static unsigned int wlen(const WCHAR *s) { unsigned int n=0; while(s[n]) n++; return n; }
static void clear(void *p, unsigned int n) { unsigned char *b=p; while(n--) *b++=0; }
static int copy(WCHAR *out,const WCHAR *s) {
 unsigned int i=0; for(;s[i];i++){ if(i>=MAXBUF-1) return 0; out[i]=s[i]; } out[i]=0; return 1;
}
static int append(WCHAR *out,const WCHAR *s) {
 unsigned int i=wlen(out),j=0; while(s[j]){ if(i>=MAXBUF-1) return 0; out[i++]=s[j++]; } out[i]=0; return 1;
}
static int join(WCHAR *out,const WCHAR *a,const WCHAR *b) {
 if(!copy(out,a)) return 0;
 unsigned int n=wlen(out);
 if(n && out[n-1]!=L'\\') { if(!append(out,L"\\")) return 0; }
 return append(out,b);
}
static void decimal(WCHAR *out,DWORD n) {
 WCHAR d[16]; unsigned int c=0,i=0; do {d[c++]=(WCHAR)(L'0'+n%10); n/=10;} while(n);
 while(c) out[i++]=d[--c];
 out[i]=0;
}
static void releaseLock(void) {
 if(lockHandle) { if(lockHeld) ReleaseMutex(lockHandle); CloseHandle(lockHandle); lockHandle=0; }
}
static void fail(const WCHAR *text,DWORD code) {
 copy(message,text);
 if(code) { WCHAR n[16]; decimal(n,code); append(message,L"\n\nWindows error: "); append(message,n); }
 if(buildLog[0]) { append(message,L"\n\nChi tiet / Details:\n"); append(message,buildLog); }
 MessageBoxW(0,message,L"AI-Launch",0x10);
 releaseLock(); ExitProcess(1);
}
static int exists(const WCHAR *p) { DWORD a=GetFileAttributesW(p); return a!=0xffffffff && !(a&0x10); }
static int directories(const WCHAR *p) {
 /* All embedded names are build-time constants, never config paths. */
 WCHAR *s=filePath; unsigned int i;
 if(p!=s && !copy(s,p)) return 0;
 for(i=3;s[i];i++) if(s[i]==L'\\') {
  WCHAR save=s[i]; s[i]=0;
  if(!CreateDirectoryW(s,0) && GetLastError()!=183) {s[i]=save; return 0;} s[i]=save;
 }
 if(!CreateDirectoryW(s,0) && GetLastError()!=183) return 0;
 return 1;
}
static int writeFile(const WCHAR *path,const unsigned char *data,DWORD size) {
 HANDLE f=CreateFileW(path,0x40000000,1,0,2,0x80,0);
 if(f==INVALID_HANDLE) { lastFailure=GetLastError(); return 0; }
 DWORD written=0; BOOL ok=WriteFile(f,data,size,&written,0); lastFailure=GetLastError(); CloseHandle(f);
 return ok && written==size;
}
static void addChar(WCHAR c) {
 if(commandLength>=MAXBUF-2) fail(L"Command line qua dai / Command line is too long.",0);
 command[commandLength++]=c; command[commandLength]=0;
}
static void addRaw(const WCHAR *s) { while(*s) addChar(*s++); }
/* Windows argv quoting, including backslashes immediately before quotes. */
static void addQuoted(const WCHAR *s) {
 addChar(L'"');
 while(*s) {
  unsigned int n=0;
  while(*s==L'\\') {n++;s++;}
  if(*s==L'"') { for(unsigned int i=0;i<n*2+1;i++)addChar(L'\\'); addChar(*s++); }
  else if(!*s) { for(unsigned int i=0;i<n*2;i++)addChar(L'\\'); break; }
  else {for(unsigned int i=0;i<n;i++)addChar(L'\\'); addChar(*s++);}
 }
 addChar(L'"');
}
static void addArgument(const WCHAR *s) { if(commandLength) addChar(L' '); addQuoted(s); }
static void compileApp(void) {
 if(!GetEnvironmentVariableW(L"WINDIR",windowsDir,MAXBUF)) fail(L"Khong tim thay thu muc Windows / Cannot find Windows directory.",GetLastError());
 join(compiler,windowsDir,L"Microsoft.NET\\Framework64\\v4.0.30319\\csc.exe");
 if(!exists(compiler)) join(compiler,windowsDir,L"Microsoft.NET\\Framework\\v4.0.30319\\csc.exe");
 if(!exists(compiler)) fail(L"AI-Launch can .NET Framework 4.x co san trong Windows 10/11. Khong tim thay csc.exe.\n\nAI-Launch requires the Windows .NET Framework 4.x compiler. Please repair or enable .NET Framework, then open AI-Launch again.",0);
 for(unsigned int i=0;i<EMBEDDED_FILE_COUNT;i++) {
  if(!join(filePath,appDir,embeddedFiles[i].name)) fail(L"Duong dan qua dai / Path is too long.",0);
  /* Build nested asset directories without keeping a second large stack buffer. */
  for(unsigned int j=wlen(appDir)+1;filePath[j];j++) if(filePath[j]==L'\\') {
   WCHAR save=filePath[j];filePath[j]=0;
   if(!CreateDirectoryW(filePath,0)&&GetLastError()!=183)fail(L"Khong tao duoc thu muc / Could not create app directory.",GetLastError());
   filePath[j]=save;
  }
  if(!writeFile(filePath,embeddedFiles[i].data,embeddedFiles[i].size)) fail(L"Khong giai nen duoc ung dung / Could not extract app files.",lastFailure?lastFailure:GetLastError());
 }
 commandLength=0;command[0]=0;addArgument(compiler);
 addRaw(L" /nologo /target:winexe /optimize+ /platform:anycpu /codepage:65001 /utf8output /r:System.dll /r:System.Core.dll /r:System.Web.Extensions.dll");
 addRaw(L" /out:"); addQuoted(appExe);
 if(HAS_APP_ICON) { join(filePath,appDir,L"app.ico"); addRaw(L" /win32icon:"); addQuoted(filePath); }
 join(filePath,appDir,L"app.manifest"); addRaw(L" /win32manifest:"); addQuoted(filePath);
 for(unsigned int i=0;i<BACKEND_FILE_COUNT;i++) {join(filePath,appDir,backendFiles[i]);addArgument(filePath);}
 SECURITY sa;clear(&sa,sizeof(sa));sa.nLength=sizeof(sa);sa.bInheritHandle=1;
 HANDLE log=CreateFileW(buildLog,0x40000000,1,&sa,2,0x80,0);
 HANDLE input=CreateFileW(L"NUL",0x80000000,3,&sa,3,0x80,0);
 if(log==INVALID_HANDLE || input==INVALID_HANDLE) fail(L"Khong ghi duoc nhat ky khoi tao / Cannot open setup log.",GetLastError());
 STARTUPINFO si;PROCESSINFO pi;clear(&si,sizeof(si));clear(&pi,sizeof(pi));si.cb=sizeof(si);si.dwFlags=0x101;si.wShowWindow=0;si.hStdInput=input;si.hStdOutput=log;si.hStdError=log;
 BOOL started=CreateProcessW(compiler,command,0,0,1,0x08000000,0,appDir,&si,&pi);
 DWORD startError=GetLastError(); CloseHandle(log);CloseHandle(input);
 if(!started) fail(L"Khong khoi tao duoc ung dung / Could not initialize AI-Launch.",startError);
 DWORD wait=WaitForSingleObject(pi.hProcess,60000),exitCode=1;
 if(wait==0) GetExitCodeProcess(pi.hProcess,&exitCode);
 CloseHandle(pi.hThread);CloseHandle(pi.hProcess);
 if(wait==258) fail(L"Windows van dang khoi tao AI-Launch. Hay doi mot lat va mo lai ung dung.\n\nWindows is still preparing AI-Launch. Wait a moment, then open it again.",0);
 if(wait!=0||exitCode!=0||!exists(appExe)) fail(L"Khoi tao AI-Launch chua thanh cong. Gui file build.log de kiem tra.\n\nAI-Launch setup failed. See build.log for compiler details.",exitCode);
}
void start(void) {
 DWORD n=GetModuleFileNameW(0,originalExe,MAXBUF);
 if(!n || n>=MAXBUF) fail(L"Khong doc duoc duong dan ung dung / Cannot determine launcher path.",GetLastError());
 n=GetEnvironmentVariableW(L"LOCALAPPDATA",rootDir,MAXBUF);
 if(!n) n=GetEnvironmentVariableW(L"APPDATA",rootDir,MAXBUF);
 if(!n||n>=MAXBUF-150)fail(L"Khong tim thay AppData / Cannot find the Windows app-data folder.",0);
 if(!append(rootDir,L"\\AI-Launch"))fail(L"Duong dan qua dai / Path is too long.",0);
 if(!directories(rootDir))fail(L"Khong tao duoc thu muc AI-Launch / Cannot create AI-Launch app folder.",GetLastError());
 join(appDir,rootDir,APP_DIRECTORY);
 if(!directories(appDir))fail(L"Khong tao duoc thu muc AI-Launch / Cannot create AI-Launch app folder.",GetLastError());
 join(appExe,appDir,L"AILaunch.App.exe"); join(buildLog,appDir,L"build.log");
 /* One extraction/compiler per release, even after a double click. */
 unsigned int i=0;const WCHAR *lp=L"Local\\AILaunch-Bootstrap-";while(*lp)lockName[i++]=*lp++;
 lp=APP_BUILD_ID;while(*lp&&i<158)lockName[i++]=*lp++;lockName[i]=0;
 lockHandle=CreateMutexW(0,0,lockName);
 if(!lockHandle)fail(L"Khong khoa duoc qua trinh khoi tao / Cannot lock app setup.",GetLastError());
 DWORD waited=WaitForSingleObject(lockHandle,65000);
 if(waited!=0&&waited!=0x80)fail(L"AI-Launch dang khoi tao o cua so khac. Hay thu lai sau.\n\nAI-Launch setup is already running. Please try again shortly.",0);
 lockHeld=1;
 if(!exists(appExe)) compileApp();
 commandLength=0;command[0]=0;addArgument(appExe);addArgument(L"--launcher");addArgument(originalExe);addArgument(L"--assets");join(filePath,appDir,L"ui");addArgument(filePath);
 int argc=0;WCHAR **argv=CommandLineToArgvW(GetCommandLineW(),&argc);
 if(argv) {for(int k=1;k<argc;k++)addArgument(argv[k]);LocalFree(argv);}
 STARTUPINFO si;PROCESSINFO pi;clear(&si,sizeof(si));clear(&pi,sizeof(pi));si.cb=sizeof(si);
 if(!CreateProcessW(appExe,command,0,0,0,0,0,appDir,&si,&pi))fail(L"Khong mo duoc AI-Launch / Could not open AI-Launch.",GetLastError());
 CloseHandle(pi.hThread);CloseHandle(pi.hProcess);releaseLock();ExitProcess(0);
}
