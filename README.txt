AI-LAUNCH 1.1.2 — WINDOWS x64 PROJECT LAUNCHER
===========================================

Open AI-Launch.exe on Windows 10/11 x64, edit a project's real WSL path,
choose a command, and launch. See docs/HUONG-DAN.html for the Vietnamese guide.

The three initial projects are examples, not cloned repositories.
All commands and paths are configurable in the UI. No AI service is bundled;
the selected CLI must already work inside the selected WSL distribution.

THEMES
  Open Settings / Appearance or the topbar palette button. Choose among 8 dark
  and 4 light themes, preview immediately, then Save settings. Cancel restores
  the saved theme. Preferences persist and travel with config exports.

LAYOUT
  backend/App.cs       Config models, validation, atomic local persistence
  backend/Program.cs   Local authenticated HTTP server, app lifecycle
  backend/Platform.cs  Windows, WSL, terminal, shortcuts and diagnostics
  ui/                  Offline HTML/CSS/JS desktop interface
  bootstrap/           Minimal Windows native x64 bootstrap
  assets/              App icon and manifest
  scripts/             Build and native verification tools
  tests/               Source-derived shell behavior tests

RUNTIME
  The downloaded AI-Launch.exe is a native PE32+ GUI executable. On first run
  it extracts this release's source and assets under LOCALAPPDATA/AI-Launch,
  uses the Windows .NET Framework 4.x csc.exe compiler to build the app locally,
  and opens it. Subsequent runs use that cached executable. Nothing is downloaded
  during this process. There is no runtime installer or administrator request.
  The UI is displayed in Edge app mode (Chrome/default browser fallback), backed
  by a loopback-only server on a random port. API access requires a per-session
  random token, with host and origin checks. The server stops after 180 seconds
  without a heartbeat; the explicit Quit action stops it immediately.

  App config: %APPDATA%\AI-Launch\config.json
  Backup:     %APPDATA%\AI-Launch\config.backup.json
  Logs:       %APPDATA%\AI-Launch\ailaunch.log
  Components: %LOCALAPPDATA%\AI-Launch\app-1.1.2-<content hash>\

BUILD NATIVE PORTABLE EXE ON LINUX
  Requires Python 3, GCC, GNU objcopy and ld with i386pep support.
  No network or package download is required by the build.
  python3 scripts/build_native.py --output dist/AI-Launch.exe
  python3 scripts/test_native.py
  python3 -m unittest discover -s tests -p 'test_shell_templates.py' -v

BUILD BACKEND DIRECTLY ON WINDOWS
  Double-click scripts/build-windows.cmd.
  This uses the OS .NET Framework compiler and puts the runnable backend plus
  UI files in dist/windows/. It is an alternative developer build; normal users
  only need AI-Launch.exe.

VERIFICATION AND LIMITS
  - Emitted native PE machine code executes in a Linux test harness with mocked
    WinAPI imports. It checks first-run extraction/compilation, cached startup,
    missing compiler, compiler error and compiler timeout, plus Unicode paths.
  - Embedded file hashes and PE import/resource bounds are checked.
  - Bash behavior is tested from actual source-derived C# string templates.
  - Frontend JavaScript syntax and DOM/API consistency have been inspected.
  - GitHub Actions compiles version 1.1.0 with the actual Windows Framework
    compiler and passes 13 direct-app checks plus 15 downloadable-EXE checks,
    including first-run/cached startup and theme persistence.
  - A live browser appearance check and end-to-end WSL project launch remain
    outside these automated checks.
  - This build is unsigned. No publisher Authenticode certificate is included.

DESIGN NOTES
  Only the configured command field is executed as Bash code. Project paths
  are quoted data. Failed directory navigation blocks the whole command.
  Encoded transport avoids Windows Terminal semicolon interpretation. Aliases
  and shell initialization are loaded via Bash's interactive login mode.
  Importing config never executes its commands. Diagnostics check availability
  without executing a project's configured command.
  Launch success means the terminal launch request was sent, not that the CLI
  completed successfully. Live output stays in the terminal.
  Desktop shortcuts point to the original EXE, which must remain in place.
  A standalone shortcut does not modify recent-project history if the full app
  is closed; this avoids overwriting concurrent UI configuration edits.

SOURCE LICENSE
  See LICENSE.txt. The source is included for inspection and customization.
