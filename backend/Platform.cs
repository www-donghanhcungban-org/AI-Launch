using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

namespace AILaunch
{
    // All project paths are shell data. Only the explicit command field is code.
    // The application never runs a project's command while checking or importing it.
    public static class Platform
    {
        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct STARTUPINFO
        {
            public uint cb;
            public string lpReserved;
            public string lpDesktop;
            public string lpTitle;
            public uint dwX, dwY, dwXSize, dwYSize, dwXCountChars, dwYCountChars;
            public uint dwFillAttribute, dwFlags;
            public short wShowWindow, cbReserved2;
            public IntPtr lpReserved2, hStdInput, hStdOutput, hStdError;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct PROCESS_INFORMATION
        {
            public IntPtr hProcess, hThread;
            public uint dwProcessId, dwThreadId;
        }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, ExactSpelling = true, SetLastError = true)]
        private static extern bool CreateProcessW(string application, StringBuilder commandLine,
            IntPtr processAttributes, IntPtr threadAttributes, bool inheritHandles,
            uint creationFlags, IntPtr environment, string currentDirectory,
            ref STARTUPINFO startup, out PROCESS_INFORMATION process);

        [DllImport("kernel32.dll")]
        private static extern bool CloseHandle(IntPtr handle);

        [DllImport("shell32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
        private static extern IntPtr ShellExecuteW(IntPtr hwnd, string operation,
            string file, string parameters, string directory, int showCommand);

        [DllImport("shell32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
        private static extern int SetCurrentProcessExplicitAppUserModelID(string appId);

        [DllImport("user32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
        private static extern int MessageBoxW(IntPtr hwnd, string text, string caption, uint type);

        private sealed class ProcessOutput
        {
            public int exitCode;
            public string text;
            public string stdout;
            public bool timedOut;
        }

        private static string Env(string name) { return Environment.GetEnvironmentVariable(name) ?? ""; }

        private static string ExistingExecutable(params string[] candidates)
        {
            foreach (string candidate in candidates)
            {
                if (String.IsNullOrEmpty(candidate)) continue;
                try
                {
                    if (Path.IsPathRooted(candidate))
                    {
                        if (File.Exists(candidate)) return candidate;
                    }
                    else
                    {
                        foreach (string directory in Env("PATH").Split(Path.PathSeparator))
                        {
                            if (String.IsNullOrWhiteSpace(directory) || !Path.IsPathRooted(directory.Trim('"'))) continue;
                            string path = Path.Combine(directory.Trim('"'), candidate);
                            if (File.Exists(path)) return path;
                        }
                    }
                }
                catch (Exception) { }
            }
            return "";
        }

        private static string WslExecutable()
        {
            return ExistingExecutable(Path.Combine(Env("SystemRoot"), "System32", "wsl.exe"), "wsl.exe");
        }

        private static string TerminalExecutable()
        {
            return ExistingExecutable("wt.exe", Path.Combine(Env("LOCALAPPDATA"), "Microsoft", "WindowsApps", "wt.exe"));
        }

        // Standard Windows argv quoting. This never invokes cmd.exe or PowerShell.
        public static string QuoteArgument(string value)
        {
            if (value == null) value = "";
            StringBuilder result = new StringBuilder("\"");
            int slashes = 0;
            foreach (char ch in value)
            {
                if (ch == '\\') { slashes++; continue; }
                if (ch == '"')
                {
                    result.Append('\\', slashes * 2 + 1);
                    result.Append('"');
                }
                else
                {
                    result.Append('\\', slashes);
                    result.Append(ch);
                }
                slashes = 0;
            }
            result.Append('\\', slashes * 2);
            result.Append('"');
            return result.ToString();
        }

        private static string JoinArguments(IEnumerable<string> args)
        {
            List<string> quoted = new List<string>();
            // wsl.exe parses its control flags from the raw command line: quoting
            // flags such as --list can cause it to treat them as Linux commands.
            foreach (string arg in args)
                quoted.Add(String.IsNullOrEmpty(arg) || arg.IndexOfAny(new char[] { ' ', '\t', '\n', '\v', '"' }) >= 0
                    ? QuoteArgument(arg) : arg);
            return String.Join(" ", quoted.ToArray());
        }

        private static string DecodeOutput(byte[] data)
        {
            bool unicode = data.Length >= 2 && data[0] == 255 && data[1] == 254;
            int zeros = 0;
            for (int i = 1; i < data.Length; i += 2) if (data[i] == 0) zeros++;
            if (data.Length >= 4 && zeros > data.Length / 8) unicode = true;
            return (unicode ? Encoding.Unicode : Encoding.UTF8).GetString(data).Trim('\ufeff', '\0', '\r', '\n', ' ', '\t');
        }

        private static void ReadPipe(Stream stream, MemoryStream destination)
        {
            try
            {
                byte[] buffer = new byte[4096];
                int count;
                while ((count = stream.Read(buffer, 0, buffer.Length)) > 0)
                {
                    int remaining = 65536 - (int)destination.Length;
                    if (remaining > 0) destination.Write(buffer, 0, Math.Min(count, remaining));
                }
            }
            catch (Exception) { }
        }

        private static ProcessOutput HiddenOutput(string executable, string[] arguments, int timeout)
        {
            using (Process process = new Process())
            {
                process.StartInfo = new ProcessStartInfo(executable, JoinArguments(arguments));
                process.StartInfo.UseShellExecute = false;
                process.StartInfo.CreateNoWindow = true;
                process.StartInfo.RedirectStandardOutput = true;
                process.StartInfo.RedirectStandardError = true;
                process.Start();
                MemoryStream stdout = new MemoryStream();
                MemoryStream stderr = new MemoryStream();
                Thread readOut = new Thread(delegate() { ReadPipe(process.StandardOutput.BaseStream, stdout); });
                Thread readErr = new Thread(delegate() { ReadPipe(process.StandardError.BaseStream, stderr); });
                readOut.IsBackground = readErr.IsBackground = true;
                readOut.Start();
                readErr.Start();
                bool exited = process.WaitForExit(timeout);
                if (!exited)
                {
                    try { process.Kill(); } catch (Exception) { }
                    try { process.WaitForExit(1500); } catch (Exception) { }
                }
                bool outDone = readOut.Join(2000);
                bool errDone = readErr.Join(2000);
                if (!outDone) try { process.StandardOutput.Close(); } catch (Exception) { }
                if (!errDone) try { process.StandardError.Close(); } catch (Exception) { }
                if (!outDone) outDone = readOut.Join(500);
                if (!errDone) errDone = readErr.Join(500);
                string text = outDone ? DecodeOutput(stdout.ToArray()) : "";
                string outputOnly = text;
                string error = errDone ? DecodeOutput(stderr.ToArray()) : "";
                if (!String.IsNullOrEmpty(error)) text += "\n" + error;
                int code = exited ? process.ExitCode : -1;
                return new ProcessOutput { exitCode = code, text = text.Trim(), stdout = outputOnly, timedOut = !exited };
            }
        }

        public static SystemInfo DetectSystem()
        {
            SystemInfo system = new SystemInfo {
                platform = "windows", distros = new List<string>(),
                wslAvailable = false, terminalAvailable = TerminalExecutable() != ""
            };
            string wsl = WslExecutable();
            if (wsl == "")
            {
                system.message = "Chưa tìm thấy WSL. Cài Ubuntu/WSL trước khi mở dự án.";
                return system;
            }
            try
            {
                ProcessOutput output = HiddenOutput(wsl, new string[] { "--list", "--quiet" }, 10000);
                if (output.exitCode != 0)
                {
                    string detail = output.text.Length > 500 ? output.text.Substring(0, 500) : output.text;
                    system.message = output.timedOut ? "WSL không phản hồi kịp. Hãy kiểm tra lại." :
                        "Không kiểm tra được WSL (mã " + output.exitCode + ")." + (detail == "" ? "" : " " + detail);
                    return system;
                }
                foreach (string raw in output.stdout.Split('\n'))
                {
                    string name = raw.Trim().TrimStart('*').Trim();
                    if (name != "") system.distros.Add(name);
                }
                system.wslAvailable = system.distros.Count > 0;
                if (!system.wslAvailable) system.message = "WSL có sẵn nhưng chưa có bản Linux nào. Cài Ubuntu rồi thử lại.";
                else if (system.terminalAvailable) system.message = "WSL và Windows Terminal đã sẵn sàng.";
                else system.message = "WSL đã sẵn sàng. Các lệnh sẽ mở trong cửa sổ console.";
            }
            catch (Exception ex) { system.message = "Chưa kiểm tra được WSL: " + ex.Message; }
            return system;
        }

        // Use Ubuntu on WSL 2 when the project does not name a distribution.
        // Unknown/localized output falls back to WSL's own default.
        public static string PreferredUbuntu(string verbose)
        {
            string first = "";
            foreach (string line in (verbose ?? "").Split('\n'))
            {
                Match match = Regex.Match(line.TrimEnd('\r'), @"^\s*\*?\s*(.+?)\s{2,}\S+\s+2\s*$");
                if (!match.Success) continue;
                string name = match.Groups[1].Value.Trim();
                if (!Regex.IsMatch(name, @"^Ubuntu(?:[-_][A-Za-z0-9._-]+)?$", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)) continue;
                if (String.Equals(name, "Ubuntu", StringComparison.OrdinalIgnoreCase)) return name;
                if (first == "") first = name;
            }
            return first;
        }

        private static string ResolveDistro(Project p)
        {
            if (!String.IsNullOrEmpty(p.distro)) return p.distro;
            string wsl = WslExecutable();
            if (wsl == "") return "";
            try
            {
                ProcessOutput output = HiddenOutput(wsl, new string[] { "--list", "--verbose" }, 5000);
                return output.exitCode == 0 ? PreferredUbuntu(output.stdout) : "";
            }
            catch (Exception) { return ""; }
        }

        public static string ShellQuote(string value)
        {
            return "'" + (value ?? "").Replace("'", "'\"'\"'") + "'";
        }

        private static string PowershellQuote(string value)
        {
            return "'" + (value ?? "").Replace("'", "''") + "'";
        }

        public static string DirectoryScript(string path, bool pauseOnError)
        {
            string pause = pauseOnError ? "  if [ -t 0 ]; then read -r -p 'Nhan Enter de dong cua so... ' _ailaunch_reply; fi\n" : "";
            return "_ailaunch_dir=" + ShellQuote(path) + "\n" +
                "case \"$_ailaunch_dir\" in\n" +
                "  '~') _ailaunch_dir=\"$HOME\" ;;\n" +
                "  '~/'*) _ailaunch_dir=\"$HOME/${_ailaunch_dir:2}\" ;;\n" +
                "esac\n" +
                // Recover only the recognizable duplicate of the actual HOME,
                // and only when the original is absent and the correction exists.
                "if [ -n \"$HOME\" ] && [ \"$HOME\" != / ] && [ ! -e \"$_ailaunch_dir\" ]; then\n" +
                "  _ailaunch_home=${HOME%/}\n" +
                "  case \"$_ailaunch_dir\" in\n" +
                "    \"$_ailaunch_home$_ailaunch_home\"|\"$_ailaunch_home$_ailaunch_home/\"*)\n" +
                "      _ailaunch_corrected=${_ailaunch_dir#\"$_ailaunch_home\"}\n" +
                "      if [ -d \"$_ailaunch_corrected\" ]; then\n" +
                "        printf '[AI-Launch] Duong dan bi lap HOME; dang dung: %s\\n' \"$_ailaunch_corrected\" >&2\n" +
                "        _ailaunch_dir=\"$_ailaunch_corrected\"\n" +
                "      fi ;;\n" +
                "  esac\n" +
                "fi\n" +
                "if ! builtin cd -- \"$_ailaunch_dir\"; then\n" +
                "  printf '\\n[AI-Launch] Khong mo duoc thu muc: %s\\nKiem tra lai duong dan trong AI-Launch.\\n' \"$_ailaunch_dir\" >&2\n" +
                pause + "  exit 44\nfi\n";
        }

        public static string BuildLaunchScript(Project p, LaunchCommand c, Settings settings)
        {
            string encodedCommand = Convert.ToBase64String(Encoding.UTF8.GetBytes(c.command));
            string script = DirectoryScript(p.path, true) +
                "printf '\\033[38;2;121;230;181m[AI-Launch] %s\\033[0m\\n\\n' " + ShellQuote(p.name + " / " + c.label) + "\n" +
                "_ailaunch_command=$(printf '%s' " + ShellQuote(encodedCommand) + " | base64 --decode)\n" +
                // Only the explicitly configured command is evaluated. The
                // outer login shell has already initialized aliases and nvm.
                // A subshell preserves cwd and stops `exit` from closing the
                // wrapper before keepOpen/error handling can run.
                "set +e\n(\n  eval -- \"$_ailaunch_command\"\n)\n" +
                "_ailaunch_status=$?\n";
            if (settings.keepOpen)
            {
                script += "printf '\\n[AI-Launch] Lenh da ket thuc (ma thoat: %s).\\n' \"$_ailaunch_status\"\nexec bash -i\n";
            }
            else
            {
                script += "if [ \"$_ailaunch_status\" -ne 0 ]; then\n" +
                    "  printf '\\n[AI-Launch] Lenh ket thuc voi ma loi %s.\\n' \"$_ailaunch_status\" >&2\n" +
                    "  if [ -t 0 ]; then read -r -p 'Nhan Enter de dong cua so... ' _ailaunch_reply; fi\nfi\n" +
                    "exit \"$_ailaunch_status\"\n";
            }
            return script;
        }

        public static string EncodedBashBootstrap(string script)
        {
            // No semicolons/newlines/user quotes reach Windows Terminal's parser.
            return "source <(printf %s " + Convert.ToBase64String(Encoding.UTF8.GetBytes(script)) + " | base64 --decode)";
        }

        private const string CloneHost = @"(?:[A-Za-z0-9][A-Za-z0-9.-]*|\[[0-9A-Fa-f:.]+\])";
        private const string CloneUser = @"[A-Za-z0-9_][A-Za-z0-9_.-]*";
        private static readonly Regex CloneHttpsUrl = new Regex(@"\Ahttps://" + CloneHost + @"(?::[0-9]{1,5})?/[^/].*\z", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
        private static readonly Regex CloneSshUrl = new Regex(@"\Assh://(?:" + CloneUser + "@)?" + CloneHost + @"(?::[0-9]{1,5})?/[^/].*\z", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
        private static readonly Regex CloneScpUrl = new Regex(@"\A" + CloneUser + "@" + CloneHost + @":(?![-:])(?<path>.+)\z", RegexOptions.CultureInvariant);

        private static bool ContainsControls(string value)
        {
            foreach (char c in value) if (Char.IsControl(c)) return true;
            return false;
        }

        private static void ValidateCloneRequest(CloneRequest request)
        {
            if (request == null) throw new ArgumentException("Hãy nhập địa chỉ kho mã và thư mục đích.");
            string url = request.url ?? "";
            if (url.Length > 2048 || ContainsControls(url))
                throw new ArgumentException("Địa chỉ kho mã quá dài hoặc chứa ký tự không hợp lệ.");
            url = url.Trim();
            Uri uri;
            Match scp = CloneScpUrl.Match(url);
            bool networkUrl = (CloneHttpsUrl.IsMatch(url) || CloneSshUrl.IsMatch(url)) &&
                Uri.TryCreate(url, UriKind.Absolute, out uri) && uri.HostNameType != UriHostNameType.Unknown &&
                uri.Port != 0 && uri.AbsolutePath.Trim('/') != "";
            if (Regex.IsMatch(url, @"[\s\\?#]") || ContainsControls(Uri.UnescapeDataString(url)) ||
                (!networkUrl && !(scp.Success && scp.Groups["path"].Value.Trim('/') != "")))
                throw new ArgumentException("Dùng địa chỉ HTTPS hoặc SSH của kho mã. Địa chỉ HTTPS không được kèm tài khoản hay token. Hãy bỏ phần truy vấn hoặc fragment.");
            if (networkUrl)
            {
                int colon = url.IndexOf(':');
                url = url.Substring(0, colon).ToLowerInvariant() + url.Substring(colon);
            }

            string path = request.path ?? "";
            if (path.Length > 2048 || ContainsControls(path))
                throw new ArgumentException("Đường dẫn đích quá dài hoặc chứa ký tự không hợp lệ.");
            path = path.Trim();
            bool fromHome = path.StartsWith("~/", StringComparison.Ordinal);
            string[] parts = path.Split(new char[] {'/'}, StringSplitOptions.RemoveEmptyEntries);
            if ((!fromHome && !path.StartsWith("/", StringComparison.Ordinal)) || parts.Length <= (fromHome ? 1 : 0) ||
                Array.IndexOf(parts, ".") >= 0 || Array.IndexOf(parts, "..") >= 0)
                throw new ArgumentException("Nhập thư mục đích đầy đủ, ví dụ ~/projects/my-repo hoặc /home/ban/my-repo. Không dùng . hoặc .. trong đường dẫn.");

            string distro = request.distro ?? "";
            if (distro.Length > 128 || ContainsControls(distro) || distro.IndexOfAny(new char[] {';', '"', '/', '\\'}) >= 0 || distro.Trim().StartsWith("-", StringComparison.Ordinal))
                throw new ArgumentException("Tên bản Linux không hợp lệ.");
            request.url = url;
            request.path = fromHome ? String.Join("/", parts) : "/" + String.Join("/", parts);
            request.distro = distro.Trim();
        }

        public static string BuildCloneScript(CloneRequest request)
        {
            string transport = request.url.StartsWith("https://", StringComparison.OrdinalIgnoreCase) ? "https" : "ssh";
            return "url=" + ShellQuote(request.url) + "\n" +
                "dest=" + ShellQuote(request.path) + "\n" +
                "export GIT_ALLOW_PROTOCOL=" + ShellQuote(transport) + "\n" +
                "command -v git >/dev/null 2>&1 || exit 61\n" +
                "case \"$dest\" in\n" +
                "  '~/'*) [[ $HOME == /* ]] || exit 62; dest=\"${HOME%/}/${dest:2}\" ;;\n" +
                "esac\n" +
                "[[ $dest != *[[:cntrl:]]* ]] || exit 62\n" +
                "if [[ -e $dest || -L $dest ]]; then exit 63; fi\n" +
                "parent=${dest%/*}\n" +
                "mkdir -p -- \"${parent:-/}\" >/dev/null 2>&1 || exit 64\n" +
                "if ! mkdir -- \"$dest\" >/dev/null 2>&1; then\n" +
                "  if [[ -e $dest || -L $dest ]]; then exit 63; fi\n" +
                "  exit 65\n" +
                "fi\n" +
                // Only remove the reserved target when it is empty. Keep any data left after failure.
                "trap 'rmdir -- \"$dest\" >/dev/null 2>&1 || :' EXIT\n" +
                "trap 'exit 124' TERM\n" +
                "cd / || exit 66\n" +
                "unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_CONFIG_COUNT GIT_CONFIG_PARAMETERS\n" +
                "export GIT_TERMINAL_PROMPT=0 GCM_INTERACTIVE=Never GIT_ASKPASS=/bin/false SSH_ASKPASS=/bin/false SSH_ASKPASS_REQUIRE=never\n" +
                "export GIT_SSH_VARIANT=ssh GIT_SSH_COMMAND='/usr/bin/ssh -oBatchMode=yes -oStrictHostKeyChecking=yes -oConnectionAttempts=1 -oConnectTimeout=15'\n" +
                // Only the selected transport can be used, including after an insteadOf rewrite.
                // Credentials and raw remote messages stay out of the API response and log.
                "git -c core.hooksPath=/dev/null -c http.followRedirects=false clone --no-checkout --no-recurse-submodules --template= -- \"$url\" \"$dest\" </dev/null >/dev/null 2>&1 || exit 66\n" +
                // Keep the ordinary working tree without running configured checkout filters or hooks.
                "GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_ATTR_NOSYSTEM=1 git -c core.hooksPath=/dev/null -c submodule.recurse=false -C \"$dest\" reset --hard </dev/null >/dev/null 2>&1 || exit 67\n" +
                "trap - EXIT TERM\n" +
                "printf '__AILAUNCH_CLONE_OK__\\n%s\\n%s\\n' \"$dest\" \"$WSL_DISTRO_NAME\"\n";
        }

        public static CloneResult CloneRepository(CloneRequest request)
        {
            ValidateCloneRequest(request);
            string wsl = WslExecutable();
            if (wsl == "") throw new InvalidOperationException("Chưa tìm thấy wsl.exe. Hãy cài WSL và Ubuntu trước.");
            string distro = ResolveDistro(new Project { distro = request.distro });
            var args = new List<string>();
            if (distro != "") { args.Add("--distribution"); args.Add(distro); }
            args.AddRange(new string[] { "--exec", "/usr/bin/env", "-u", "BASH_ENV", "-u", "ENV",
                "/usr/bin/timeout", "--kill-after=5s", "110s", "/bin/bash", "--noprofile", "--norc", "-c",
                EncodedBashBootstrap(BuildCloneScript(request)) });
            ProcessOutput output = HiddenOutput(wsl, args.ToArray(), 120000);
            if (output.timedOut || output.exitCode == 124 || output.exitCode == 137)
                throw new InvalidOperationException("Hết thời gian tải kho mã. Kiểm tra thư mục đích trước khi thử lại.");
            switch (output.exitCode)
            {
                case 61: throw new InvalidOperationException("Chưa tìm thấy Git trong bản Linux đã chọn. Cài Git rồi thử lại.");
                case 62: throw new InvalidOperationException("Không xác định được thư mục home trong WSL. Hãy nhập đường dẫn tuyệt đối.");
                case 63: throw new InvalidOperationException("Thư mục đích đã tồn tại. Chọn một đường dẫn mới.");
                case 64: case 65: throw new InvalidOperationException("Không tạo được thư mục đích. Kiểm tra đường dẫn và quyền ghi trong WSL.");
                case 66: throw new InvalidOperationException("Git không tải được kho mã. Kiểm tra URL, kết nối và quyền truy cập. Với SSH, hãy thiết lập khóa và xác nhận máy chủ trong Ubuntu trước.");
                case 67: throw new InvalidOperationException("Đã tải dữ liệu Git nhưng chưa chuẩn bị được tệp làm việc. Hãy kiểm tra thư mục đích trong Ubuntu.");
                case 0:
                    string[] lines = output.stdout.Replace("\r\n", "\n").Split('\n');
                    int marker = Array.IndexOf(lines, "__AILAUNCH_CLONE_OK__");
                    if (marker >= 0 && marker + 1 < lines.Length && lines[marker + 1].StartsWith("/", StringComparison.Ordinal) && !ContainsControls(lines[marker + 1]))
                    {
                        string actualDistro = marker + 2 < lines.Length ? lines[marker + 2] : "";
                        return new CloneResult { ok = true, path = lines[marker + 1], distro = actualDistro != "" && !ContainsControls(actualDistro) ? actualDistro : distro };
                    }
                    break;
            }
            throw new InvalidOperationException("Không xác nhận được kết quả tải kho mã. Kiểm tra bản Linux và thư mục đích trong WSL.");
        }

        private static string[] WslArguments(Project p, string script)
        {
            List<string> args = new List<string>();
            string distro = ResolveDistro(p);
            if (!String.IsNullOrEmpty(distro)) { args.Add("--distribution"); args.Add(distro); }
            args.Add("--exec"); args.Add("bash"); args.Add("-lic"); args.Add(EncodedBashBootstrap(script));
            return args.ToArray();
        }

        public static string PreviewCommand(Project p, LaunchCommand c, Settings settings)
        {
            string result = "wsl.exe";
            string distro = ResolveDistro(p);
            if (!String.IsNullOrEmpty(distro)) result += " --distribution " + PowershellQuote(distro);
            string path = ShellQuote(p.path);
            if (p.path == "~") path = "\"$HOME\"";
            else if (p.path.StartsWith("~/", StringComparison.Ordinal)) path = "\"$HOME\"/" + ShellQuote(p.path.Substring(2));
            return result + " --exec bash -lic " + PowershellQuote("builtin cd -- " + path + " && eval -- " + ShellQuote(c.command));
        }

        private static void ValidateLaunch(Project p, LaunchCommand c)
        {
            if (p == null || c == null) throw new ArgumentException("Thiếu cấu hình dự án hoặc lệnh.");
            if (String.IsNullOrWhiteSpace(p.name)) throw new ArgumentException("Tên dự án đang để trống.");
            if (String.IsNullOrWhiteSpace(p.path)) throw new ArgumentException("Hãy nhập đường dẫn thư mục dự án.");
            if (p.path != "~" && !p.path.StartsWith("~/", StringComparison.Ordinal) && !p.path.StartsWith("/", StringComparison.Ordinal))
                throw new ArgumentException("Đường dẫn phải bắt đầu bằng / hoặc ~/; ví dụ ~/projects/xtemplates.");
            if ((p.path + p.distro).IndexOfAny(new char[] { '\0', '\r', '\n' }) >= 0)
                throw new ArgumentException("Đường dẫn hoặc tên bản Linux chứa ký tự không hợp lệ.");
            if (String.IsNullOrWhiteSpace(c.command)) throw new ArgumentException("Hãy nhập lệnh cần chạy.");
            if (c.command.IndexOf('\0') >= 0) throw new ArgumentException("Lệnh chứa ký tự NUL không hợp lệ.");
            if (Encoding.UTF8.GetByteCount(c.command) > 10000)
                throw new ArgumentException("Lệnh quá dài. Lưu nội dung vào một file script trong dự án rồi chạy file đó.");
        }

        private static string TerminalTitle(string value)
        {
            StringBuilder title = new StringBuilder();
            foreach (char ch in value)
            {
                if (Char.IsControl(ch)) continue;
                title.Append(ch == ';' ? '·' : ch);
            }
            return title.ToString();
        }

        private static void CreateDetached(string executable, string[] args, bool newConsole)
        {
            string commandLine = QuoteArgument(executable) + " " + JoinArguments(args);
            if (commandLine.Length > 30000)
                throw new ArgumentException("Lệnh vượt giới hạn của Windows. Hãy lưu lệnh thành file script rồi chạy file đó.");
            STARTUPINFO startup = new STARTUPINFO();
            startup.cb = (uint)Marshal.SizeOf(typeof(STARTUPINFO));
            PROCESS_INFORMATION process;
            if (!CreateProcessW(executable, new StringBuilder(commandLine), IntPtr.Zero, IntPtr.Zero,
                false, newConsole ? 0x00000010u : 0u, IntPtr.Zero, null, ref startup, out process))
                throw new Win32Exception(Marshal.GetLastWin32Error());
            CloseHandle(process.hThread);
            CloseHandle(process.hProcess);
        }

        public static LaunchResult LaunchProject(Project p, LaunchCommand c, Settings settings, string mode)
        {
            ValidateLaunch(p, c);
            string script;
            if (String.IsNullOrEmpty(mode) || mode == "command") script = BuildLaunchScript(p, c, settings);
            else if (mode == "terminal") script = DirectoryScript(p.path, true) + "exec bash -i\n";
            else if (mode == "folder") script = DirectoryScript(p.path, false) + "explorer.exe .\n";
            else if (mode == "editor") script = DirectoryScript(p.path, false) + "code .\n";
            else throw new ArgumentException("Chế độ mở không hợp lệ.");
            string wsl = WslExecutable();
            if (wsl == "") throw new InvalidOperationException("Chưa tìm thấy wsl.exe. Hãy cài WSL và Ubuntu trước.");
            string[] args = WslArguments(p, script);
            if (mode == "folder" || mode == "editor")
            {
                ProcessOutput output = HiddenOutput(wsl, args, 20000);
                if (output.timedOut) throw new InvalidOperationException("WSL phản hồi quá lâu. Mở Ubuntu một lần rồi thử lại.");
                // Explorer may return 1 after successfully handing off to an
                // existing Explorer instance. Failed cwd exits 44 instead.
                if (output.exitCode != 0 && !(mode == "folder" && output.exitCode == 1))
                {
                    string detail = output.text.Length > 1200 ? output.text.Substring(0, 1200) : output.text;
                    throw new InvalidOperationException((mode == "editor"
                        ? "Chưa mở được VS Code. Kiểm tra lệnh code trong Ubuntu. "
                        : "Chưa mở được thư mục. ") + detail);
                }
                return new LaunchResult { ok = true, message = mode == "editor"
                    ? "Đã gửi yêu cầu mở dự án trong VS Code."
                    : "Đã gửi yêu cầu mở thư mục trong File Explorer." };
            }
            string terminal = TerminalExecutable();
            if (settings.terminal == "windows-terminal" && terminal == "")
                throw new InvalidOperationException("Chưa tìm thấy Windows Terminal. Chọn Tự động hoặc Console trong Cài đặt.");
            bool useTerminal = settings.terminal != "console" && terminal != "" && (p.distro ?? "").IndexOf(';') < 0;
            if (useTerminal)
            {
                List<string> terminalArgs = new List<string>(new string[] {
                    "-w", "new", "new-tab", "--title", TerminalTitle(p.name + " · " + c.label),
                    "--suppressApplicationTitle", wsl
                });
                terminalArgs.AddRange(args);
                try
                {
                    CreateDetached(terminal, terminalArgs.ToArray(), false);
                    return new LaunchResult { ok = true, message = "Đã gửi lệnh mở Windows Terminal. Xem kết quả chạy trong terminal." };
                }
                catch (Exception)
                {
                    if (settings.terminal == "windows-terminal") throw;
                }
            }
            CreateDetached(wsl, args, true);
            return new LaunchResult { ok = true, message = "Đã gửi lệnh mở console WSL. Xem kết quả chạy trong terminal." };
        }

        private static string ExecutableToCheck(string command)
        {
            string[] words = Regex.Split((command ?? "").Trim(), @"\s+");
            if (words.Length == 0 || !Regex.IsMatch(words[0], @"^[A-Za-z0-9_./+-]+$") || words[0].StartsWith("-", StringComparison.Ordinal)) return "";
            return words[0];
        }

        public static List<Check> DiagnoseProject(Project p, LaunchCommand c)
        {
            List<Check> checks = new List<Check>();
            try { ValidateLaunch(p, c); }
            catch (Exception ex) { checks.Add(new Check { name = "Cấu hình", status = "error", detail = ex.Message }); return checks; }
            SystemInfo system = DetectSystem();
            if (!system.wslAvailable)
            {
                checks.Add(new Check { name = "WSL", status = "error", detail = system.message });
                return checks;
            }
            checks.Add(new Check { name = "WSL", status = "ok", detail = "Đã tìm thấy " + String.Join(", ", system.distros.ToArray()) + "." });
            if (!String.IsNullOrEmpty(p.distro))
            {
                bool found = false;
                foreach (string distro in system.distros) if (String.Equals(distro, p.distro, StringComparison.OrdinalIgnoreCase)) found = true;
                if (!found)
                {
                    checks.Add(new Check { name = "Bản Linux", status = "error", detail = "Không tìm thấy bản " + p.distro + ". Hãy chọn tên đúng trong cấu hình dự án." });
                    return checks;
                }
            }
            string wsl = WslExecutable();
            try
            {
                ProcessOutput pathOutput = HiddenOutput(wsl, WslArguments(p, DirectoryScript(p.path, false) + "printf '\\n__AILAUNCH_PATH_OK__\\n'\npwd -P\n"), 12000);
                int marker = pathOutput.text.IndexOf("__AILAUNCH_PATH_OK__", StringComparison.Ordinal);
                if (pathOutput.exitCode != 0 || marker < 0)
                {
                    checks.Add(new Check { name = "Thư mục dự án", status = "error", detail = "Không truy cập được " + p.path + ". Kiểm tra đường dẫn và thử mở Ubuntu trước." });
                    return checks;
                }
                string resolved = pathOutput.text.Substring(marker + "__AILAUNCH_PATH_OK__".Length).Trim();
                int newline = resolved.IndexOf('\n');
                if (newline >= 0) resolved = resolved.Substring(0, newline).Trim();
                checks.Add(new Check { name = "Thư mục dự án", status = "ok", detail = resolved });
                string executable = ExecutableToCheck(c.command);
                if (executable == "")
                {
                    checks.Add(new Check { name = "Lệnh", status = "warning", detail = "Lệnh có cú pháp shell tùy chỉnh. AI-Launch không thực thi lệnh trong bước kiểm tra." });
                }
                else
                {
                    string checkScript = DirectoryScript(p.path, false) + "if command -v -- " + ShellQuote(executable) +
                        " >/dev/null 2>&1; then\n printf '__AILAUNCH_COMMAND_OK__\\n'\nelse\n exit 45\nfi\n";
                    ProcessOutput commandOutput = HiddenOutput(wsl, WslArguments(p, checkScript), 12000);
                    bool found = commandOutput.exitCode == 0 && commandOutput.text.IndexOf("__AILAUNCH_COMMAND_OK__", StringComparison.Ordinal) >= 0;
                    checks.Add(new Check { name = "Lệnh " + executable, status = found ? "ok" : "warning", detail = found
                        ? "Đã tìm thấy trong môi trường Bash. Lệnh chưa được chạy."
                        : "Chưa tìm thấy lệnh trong Bash. Cài công cụ hoặc kiểm tra PATH/.bashrc trong Ubuntu." });
                }
            }
            catch (Exception ex) { checks.Add(new Check { name = "Kiểm tra Ubuntu", status = "error", detail = ex.Message }); }
            checks.Add(new Check { name = "Windows Terminal", status = system.terminalAvailable ? "ok" : "warning", detail = system.terminalAvailable
                ? "Đã tìm thấy Windows Terminal." : "Chưa có Windows Terminal; chế độ Tự động sẽ dùng console WSL." });
            return checks;
        }

        private static string ShortcutFilename(string name)
        {
            StringBuilder clean = new StringBuilder();
            foreach (char ch in name) clean.Append(ch < 32 || "<>:\"/\\|?*".IndexOf(ch) >= 0 ? '-' : ch);
            string value = clean.ToString().Trim(' ', '.');
            if (value.Length > 100) value = value.Substring(0, 100);
            return "AI-Launch - " + value + ".lnk";
        }

        public static LaunchResult CreateShortcut(Project p, LaunchCommand c, string exePath)
        {
            if (!File.Exists(exePath)) throw new InvalidOperationException("Không tìm thấy file AI-Launch.exe gốc để tạo shortcut.");
            string desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
            if (!Directory.Exists(desktop)) throw new InvalidOperationException("Không tìm thấy thư mục Desktop.");
            string filename = ShortcutFilename(p.name + " - " + c.label);
            string path = Path.Combine(desktop, filename);
            int suffix = 2;
            while (File.Exists(path))
            {
                path = Path.Combine(desktop, Path.GetFileNameWithoutExtension(filename) + " (" + suffix.ToString() + ").lnk");
                suffix++;
                if (suffix > 1000) throw new InvalidOperationException("Đã có quá nhiều shortcut cùng tên trên Desktop.");
            }
            object shell = null;
            object shortcut = null;
            try
            {
                Type shellType = Type.GetTypeFromProgID("WScript.Shell");
                if (shellType == null) throw new InvalidOperationException("Windows Script Host không khả dụng.");
                shell = Activator.CreateInstance(shellType);
                shortcut = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { path });
                Type shortcutType = shortcut.GetType();
                shortcutType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, shortcut, new object[] { exePath });
                shortcutType.InvokeMember("Arguments", BindingFlags.SetProperty, null, shortcut,
                    new object[] { JoinArguments(new string[] { "--launch", p.id, "--command", c.id }) });
                shortcutType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, shortcut, new object[] { Path.GetDirectoryName(exePath) });
                shortcutType.InvokeMember("IconLocation", BindingFlags.SetProperty, null, shortcut, new object[] { exePath + ",0" });
                shortcutType.InvokeMember("Description", BindingFlags.SetProperty, null, shortcut, new object[] { "Mở " + p.name + " với " + c.label + " qua AI-Launch" });
                shortcutType.InvokeMember("Save", BindingFlags.InvokeMethod, null, shortcut, new object[0]);
            }
            finally
            {
                if (shortcut != null && Marshal.IsComObject(shortcut)) Marshal.FinalReleaseComObject(shortcut);
                if (shell != null && Marshal.IsComObject(shell)) Marshal.FinalReleaseComObject(shell);
            }
            return new LaunchResult { ok = true, path = path,
                message = "Đã tạo shortcut trên Desktop. Giữ file AI-Launch.exe ở vị trí hiện tại để shortcut hoạt động." };
        }

        public static void OpenAppWindow(string url, string configDir)
        {
            try { SetCurrentProcessExplicitAppUserModelID("AILaunch.Desktop"); } catch (Exception) { }
            string profile = Path.Combine(configDir, "browser-profile");
            Directory.CreateDirectory(profile);
            string pf = Env("ProgramFiles");
            string pf86 = Env("ProgramFiles(x86)");
            string local = Env("LOCALAPPDATA");
            string browser = ExistingExecutable(
                Path.Combine(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
                Path.Combine(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
                Path.Combine(local, "Microsoft", "Edge", "Application", "msedge.exe"), "msedge.exe",
                Path.Combine(pf, "Google", "Chrome", "Application", "chrome.exe"),
                Path.Combine(pf86, "Google", "Chrome", "Application", "chrome.exe"),
                Path.Combine(local, "Google", "Chrome", "Application", "chrome.exe"), "chrome.exe");
            if (browser != "")
            {
                try
                {
                    CreateDetached(browser, new string[] { "--app=" + url, "--user-data-dir=" + profile,
                        "--no-first-run", "--no-default-browser-check", "--disable-background-mode", "--window-size=1340,900" }, false);
                    return;
                }
                catch (Exception) { }
            }
            long result = ShellExecuteW(IntPtr.Zero, "open", url, null, null, 1).ToInt64();
            if (result <= 32) throw new InvalidOperationException("Không mở được giao diện. Cài Microsoft Edge hoặc Chrome rồi thử lại.");
        }

        public static void ShowFatal(string message)
        {
            MessageBoxW(IntPtr.Zero, message, "AI-Launch", 0x10);
        }
    }
}
