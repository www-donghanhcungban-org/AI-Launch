using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;

namespace AILaunch
{
    public sealed class LaunchCommand
    {
        public string id { get; set; }
        public string label { get; set; }
        public string command { get; set; }
    }

    public sealed class Project
    {
        public string id { get; set; }
        public string name { get; set; }
        public string description { get; set; }
        public string path { get; set; }
        public string distro { get; set; }
        public string color { get; set; }
        public string icon { get; set; }
        public bool favorite { get; set; }
        public bool? showOnLauncher { get; set; }
        public string launcherMode { get; set; }
        public List<LaunchCommand> commands { get; set; }
        public string defaultCommandId { get; set; }
        public string lastOpened { get; set; }
    }

    public sealed class Settings
    {
        public string terminal { get; set; }
        public bool keepOpen { get; set; }
        public string theme { get; set; }
        public string defaultProjectPath { get; set; }
        public Settings() { terminal = "auto"; keepOpen = true; theme = "dark"; defaultProjectPath = "~"; }
    }

    public sealed class Config
    {
        public int version { get; set; }
        public List<Project> projects { get; set; }
        public Settings settings { get; set; }
        public Config() { version = 1; projects = new List<Project>(); settings = new Settings(); }
    }

    public sealed class SystemInfo
    {
        public string platform { get; set; }
        public bool wslAvailable { get; set; }
        public bool terminalAvailable { get; set; }
        public List<string> distros { get; set; }
        public string message { get; set; }
    }

    public sealed class Check
    {
        public string name { get; set; }
        public string status { get; set; }
        public string detail { get; set; }
    }

    public sealed class LaunchResult
    {
        public bool ok { get; set; }
        public string message { get; set; }
        public string path { get; set; }
    }

    public sealed class Selection
    {
        public string projectId { get; set; }
        public string commandId { get; set; }
        public string mode { get; set; }
    }

    public sealed class CloneRequest
    {
        public string url { get; set; }
        public string path { get; set; }
        public string distro { get; set; }
    }

    public sealed class CloneResult
    {
        public bool ok { get; set; }
        public string path { get; set; }
        public string distro { get; set; }
    }

    public static class Json
    {
        private static JavaScriptSerializer Serializer()
        {
            return new JavaScriptSerializer { MaxJsonLength = 2097152, RecursionLimit = 64 };
        }
        public static string Encode(object value) { return Serializer().Serialize(value); }
        public static T Decode<T>(string text) { return Serializer().Deserialize<T>(text); }
        public static T Copy<T>(T value) { return Decode<T>(Encode(value)); }
    }

    public static class Configuration
    {
        private static readonly Regex Identifier = new Regex(@"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$", RegexOptions.CultureInvariant);
        private static readonly Regex Color = new Regex(@"^#[0-9a-fA-F]{6}$", RegexOptions.CultureInvariant);
        private static readonly HashSet<string> ThemeKeys = new HashSet<string>(StringComparer.Ordinal) {
            "dark", "midnight", "ocean", "forest", "violet", "rose", "ember", "graphite",
            "cloud", "pearl", "sakura", "sand"
        };

        private static List<LaunchCommand> DefaultCommands()
        {
            return new List<LaunchCommand> {
                new LaunchCommand { id="codex", label="Codex", command="codex" },
                new LaunchCommand { id="claude", label="Claude Code", command="claude" },
                new LaunchCommand { id="dev", label="Dev server", command="npm run dev" }
            };
        }

        public static Config Defaults()
        {
            return new Config {
                projects = new List<Project> {
                    new Project { id="x-templates", name="X-Templates", description="Khởi tạo ý tưởng. Xây dựng sản phẩm.", path="~/projects/xtemplates", distro="", color="#a8f0c6", icon="layers", favorite=true, commands=DefaultCommands(), defaultCommandId="codex", lastOpened="" },
                    new Project { id="x-working", name="X-Working", description="Không gian làm việc cùng AI của bạn.", path="~/projects/x-working", distro="", color="#adbcff", icon="cube", commands=DefaultCommands(), defaultCommandId="claude", lastOpened="" },
                    new Project { id="agent-desktop", name="Agent Desktop", description="Kết nối công cụ. Điều phối các agent.", path="~/projects/agent-desktop", distro="", color="#ecc08d", icon="spark", commands=DefaultCommands(), defaultCommandId="codex", lastOpened="" }
                }
            };
        }

        private static bool HasControl(string s) { return s.IndexOfAny(new char[] {'\0', '\r', '\n'}) >= 0; }
        private static string Value(string s) { return s ?? ""; }

        public static void Validate(Config c)
        {
            if (c == null || c.version != 1) throw new ArgumentException("Định dạng cấu hình chưa được hỗ trợ. Hãy nhập tệp xuất từ AI-Launch phiên bản 1.");
            if (c.projects == null) c.projects = new List<Project>();
            if (c.projects.Count > 200) throw new ArgumentException("Một cấu hình hỗ trợ tối đa 200 dự án.");
            if (c.settings == null) c.settings = new Settings();
            if (c.settings.terminal != "auto" && c.settings.terminal != "windows-terminal" && c.settings.terminal != "console") throw new ArgumentException("Tùy chọn terminal không hợp lệ.");
            if (String.IsNullOrEmpty(c.settings.theme)) c.settings.theme = "dark";
            if (String.IsNullOrWhiteSpace(c.settings.defaultProjectPath)) c.settings.defaultProjectPath = "~";
            c.settings.defaultProjectPath = c.settings.defaultProjectPath.Trim();
            if (c.settings.defaultProjectPath.Length > 2048 || HasControl(c.settings.defaultProjectPath) || !(c.settings.defaultProjectPath.StartsWith("/", StringComparison.Ordinal) || c.settings.defaultProjectPath == "~" || c.settings.defaultProjectPath.StartsWith("~/", StringComparison.Ordinal)))
                throw new ArgumentException("Thư mục mặc định phải bắt đầu bằng / hoặc ~/ (ví dụ /home/liend hoặc ~/projects).");
            if (!ThemeKeys.Contains(c.settings.theme)) throw new ArgumentException("Giao diện không hợp lệ. Hãy chọn một trong 12 giao diện có sẵn trong Cài đặt.");
            var projectIDs = new HashSet<string>(StringComparer.Ordinal);
            foreach (Project p in c.projects)
            {
                if (p == null || !Identifier.IsMatch(Value(p.id)) || !projectIDs.Add(p.id)) throw new ArgumentException("Mã dự án không hợp lệ hoặc bị trùng.");
                p.name = Value(p.name).Trim(); p.path = Value(p.path).Trim(); p.distro = Value(p.distro).Trim();
                p.description = Value(p.description); p.lastOpened = Value(p.lastOpened);
                if (p.name.Length == 0 || p.name.Length > 80 || HasControl(p.name)) throw new ArgumentException("Tên dự án cần có từ 1 đến 80 ký tự, trên một dòng.");
                if (p.description.Length > 400) throw new ArgumentException("Mô tả dự án tối đa 400 ký tự.");
                if (p.path.Length > 2048 || HasControl(p.path) || !(p.path.StartsWith("/", StringComparison.Ordinal) || p.path == "~" || p.path.StartsWith("~/", StringComparison.Ordinal))) throw new ArgumentException("Đường dẫn của " + p.name + " phải bắt đầu bằng / hoặc ~/ (ví dụ ~/projects/xtemplates).");
                if (p.distro.Length > 128 || HasControl(p.distro) || p.distro.IndexOfAny(new char[] {';', '"', '/', '\\'}) >= 0 || p.distro.StartsWith("-", StringComparison.Ordinal)) throw new ArgumentException("Tên bản Linux của " + p.name + " không hợp lệ.");
                if (String.IsNullOrEmpty(p.color)) p.color = "#8af0c2";
                if (!Color.IsMatch(p.color)) throw new ArgumentException("Màu dự án phải có dạng #8af0c2.");
                if (String.IsNullOrEmpty(p.icon)) p.icon = "terminal";
                if (p.icon.Length > 40) throw new ArgumentException("Tên biểu tượng quá dài.");
                if (String.IsNullOrEmpty(p.launcherMode)) p.launcherMode = "terminal";
                if (p.launcherMode != "terminal" && p.launcherMode != "command" && p.launcherMode != "editor" && p.launcherMode != "folder")
                    throw new ArgumentException("Cách mở từ màn hình chính của " + p.name + " không hợp lệ.");
                if (p.commands == null || p.commands.Count < 1 || p.commands.Count > 24) throw new ArgumentException("Mỗi dự án cần có từ 1 đến 24 lệnh.");
                var commandIDs = new HashSet<string>(StringComparer.Ordinal);
                foreach (LaunchCommand cmd in p.commands)
                {
                    if (cmd == null || !Identifier.IsMatch(Value(cmd.id)) || !commandIDs.Add(cmd.id)) throw new ArgumentException("Mã lệnh không hợp lệ hoặc bị trùng trong " + p.name + ".");
                    cmd.label = Value(cmd.label).Trim(); cmd.command = Value(cmd.command).Replace("\r\n", "\n");
                    if (cmd.label.Length == 0 || cmd.label.Length > 60 || HasControl(cmd.label)) throw new ArgumentException("Tên lệnh cần có từ 1 đến 60 ký tự, trên một dòng.");
                    if (String.IsNullOrWhiteSpace(cmd.command) || Encoding.UTF8.GetByteCount(cmd.command) > 8192 || cmd.command.IndexOf('\0') >= 0) throw new ArgumentException("Nội dung lệnh cần có từ 1 đến 8192 byte và không chứa ký tự NUL.");
                }
                if (String.IsNullOrEmpty(p.defaultCommandId)) p.defaultCommandId = p.commands[0].id;
                if (!commandIDs.Contains(p.defaultCommandId)) throw new ArgumentException("Lệnh mặc định của " + p.name + " không tồn tại.");
                DateTime timestamp;
                if (p.lastOpened != "" && !DateTime.TryParse(p.lastOpened, CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind, out timestamp)) p.lastOpened = "";
            }
        }

        public static void Select(Config config, string projectID, string commandID, out Project project, out LaunchCommand command)
        {
            foreach (Project p in config.projects)
            {
                if (p.id != projectID) continue;
                if (String.IsNullOrEmpty(commandID)) commandID = p.defaultCommandId;
                foreach (LaunchCommand cmd in p.commands)
                {
                    if (cmd.id == commandID) { project = p; command = cmd; return; }
                }
                throw new ArgumentException("Không tìm thấy lệnh đã chọn. Hãy chọn lại lệnh.");
            }
            throw new ArgumentException("Không tìm thấy dự án. Dự án có thể đã được đổi hoặc xóa.");
        }
    }

    public sealed class Store
    {
        private readonly object gate = new object();
        private Config config;
        public readonly string FilePath;

        public Store(string directory)
        {
            Directory.CreateDirectory(directory);
            FilePath = Path.Combine(directory, "config.json");
            if (!File.Exists(FilePath)) { config = Configuration.Defaults(); Save(config, false); return; }
            var info = new FileInfo(FilePath);
            if (info.Length > 2097152) throw new InvalidDataException("config.json vượt quá 2 MB. Tệp hiện có được giữ nguyên.");
            try { config = Json.Decode<Config>(File.ReadAllText(FilePath, Encoding.UTF8)); Configuration.Validate(config); }
            catch (Exception e) { throw new InvalidDataException("Không đọc được config.json; tệp đã được giữ nguyên. Có thể khôi phục config.backup.json trong " + directory + ". Chi tiết: " + e.Message, e); }
        }

        public Config Snapshot() { lock (gate) { return Json.Copy(config); } }

        public void Update(Config value)
        {
            Configuration.Validate(value);
            lock (gate) { Save(value, true); config = Json.Copy(value); }
        }

        public void MarkOpened(string id)
        {
            lock (gate)
            {
                Config value = Json.Copy(config);
                foreach (Project p in value.projects) if (p.id == id) p.lastOpened = DateTime.UtcNow.ToString("o", CultureInfo.InvariantCulture);
                Save(value, false); config = value;
            }
        }

        private void Save(Config value, bool backup)
        {
            string temp = FilePath + "." + Guid.NewGuid().ToString("N") + ".tmp";
            byte[] bytes = new UTF8Encoding(false).GetBytes(Json.Encode(value));
            try
            {
                using (var file = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None)) { file.Write(bytes, 0, bytes.Length); file.Flush(true); }
                if (File.Exists(FilePath)) File.Replace(temp, FilePath, backup ? Path.Combine(Path.GetDirectoryName(FilePath), "config.backup.json") : null, true);
                else File.Move(temp, FilePath);
            }
            finally { if (File.Exists(temp)) File.Delete(temp); }
        }
    }
}
