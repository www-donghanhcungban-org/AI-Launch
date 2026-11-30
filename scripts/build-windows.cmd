@echo off
setlocal
cd /d "%~dp0.."
set "AILAUNCH_CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%AILAUNCH_CSC%" set "AILAUNCH_CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%AILAUNCH_CSC%" (
  echo Cannot find the Windows .NET Framework 4.x compiler.
  exit /b 1
)
if not exist "dist\windows" mkdir "dist\windows"
"%AILAUNCH_CSC%" /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 /utf8output /r:System.dll /r:System.Core.dll /r:System.Web.Extensions.dll /win32icon:"assets\app.ico" /win32manifest:"assets\app.manifest" /out:"dist\windows\AILaunch.App.exe" backend\*.cs
if errorlevel 1 exit /b 1
xcopy "ui" "dist\windows\ui\" /E /I /Y >nul
if errorlevel 1 exit /b 1
echo Built dist\windows\AILaunch.App.exe
endlocal
