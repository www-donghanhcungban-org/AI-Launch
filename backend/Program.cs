using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;

[assembly: AssemblyTitle("AI-Launch")]
[assembly: AssemblyDescription("Your projects. One launch away.")]
[assembly: AssemblyProduct("AI-Launch")]
[assembly: AssemblyVersion("1.4.1.0")]
[assembly: AssemblyFileVersion("1.4.1.0")]

namespace AILaunch
{
    public static class Program
    {
        public const string Version = "1.4.1";
        private static string logPath;
        private static readonly object logGate = new object();

        public static void Log(string text)
        {
            try { lock (logGate) { if (!String.IsNullOrEmpty(logPath)) File.AppendAllText(logPath, DateTime.UtcNow.ToString("o") + " " + text + Environment.NewLine, Encoding.UTF8); } } catch { }
        }

        private static string Argument(string[] args, string key, string fallback)
        {
            for (int i = 0; i < args.Length - 1; i++) if (args[i] == key) return args[i + 1];
            return fallback;
        }

        [STAThread]
        public static int Main(string[] args)
        {
            string directory = Argument(args, "--config-dir", Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "AI-Launch"));
            string launcher = Argument(args, "--launcher", Assembly.GetExecutingAssembly().Location);
            string launchID = Argument(args, "--launch", "");
            string commandID = Argument(args, "--command", "");
            bool noOpen = Array.IndexOf(args, "--no-open") >= 0;
            string mutexName;
            using (var sha = SHA256.Create()) mutexName = "Local\\AILaunch-" + BitConverter.ToString(sha.ComputeHash(Encoding.UTF8.GetBytes(Path.GetFullPath(directory).ToLowerInvariant()))).Replace("-", "").Substring(0, 24);
            try { Directory.CreateDirectory(directory); }
            catch (Exception e) { Platform.ShowFatal("Không tạo được thư mục cấu hình AI-Launch.\n\n" + e.Message); return 1; }
            logPath = Path.Combine(directory, "ailaunch.log");
            try { if (File.Exists(logPath) && new FileInfo(logPath).Length > 1048576) File.Move(logPath, logPath + "." + DateTime.UtcNow.Ticks.ToString(CultureInfo.InvariantCulture) + ".old"); } catch { }
            try
            {
                if (!String.IsNullOrEmpty(launchID))
                {
                    if (LaunchInExisting(directory, launchID, commandID)) return 0;
                    var quickStore = new Store(directory);
                    var cfg = quickStore.Snapshot();
                    Project p; LaunchCommand cmd;
                    Configuration.Select(cfg, launchID, commandID, out p, out cmd);
                    LaunchResult result = Platform.LaunchProject(p, cmd, cfg.settings, "command");
                    if (!result.ok) throw new InvalidOperationException(result.message);
                    // The full app owns its recent-project history. A standalone
                    // shortcut must not overwrite an in-progress UI configuration.
                    return 0;
                }
                bool created;
                using (var mutex = new Mutex(true, mutexName, out created))
                {
                    if (!created)
                    {
                        if (FocusExisting(directory)) return 0;
                        Platform.ShowFatal("AI-Launch đang mở hoặc đang khởi động. Hãy quay lại cửa sổ AI-Launch đang có và thử lại sau vài giây.");
                        return 0;
                    }
                    try
                    {
                        var store = new Store(directory);
                        using (var server = new LocalServer(store, directory, launcher))
                        {
                            server.Start();
                            File.WriteAllText(Path.Combine(directory, "session.json"), Json.Encode(new { url = server.BaseURL, token = server.Token }), new UTF8Encoding(false));
                            if (!noOpen) Platform.OpenAppWindow(server.WindowURL, directory);
                            server.Wait();
                        }
                    }
                    finally
                    {
                        try { File.Delete(Path.Combine(directory, "session.json")); } catch { }
                        mutex.ReleaseMutex();
                    }
                }
                return 0;
            }
            catch (Exception e) { Log(e.ToString()); Platform.ShowFatal("AI-Launch chưa thể mở.\n\n" + e.Message + "\n\nNhật ký: " + logPath); return 1; }
        }

        private static bool FocusExisting(string directory)
        {
            for (int attempt = 0; attempt < 8; attempt++)
            {
                try
                {
                    var session = Json.Decode<Dictionary<string, string>>(File.ReadAllText(Path.Combine(directory, "session.json"), Encoding.UTF8));
                    string url; string token; Uri uri;
                    if (session == null || !session.TryGetValue("url", out url) || !session.TryGetValue("token", out token) || !Uri.TryCreate(url, UriKind.Absolute, out uri) || uri.Scheme != "http" || uri.Host != "127.0.0.1") return false;
                    var request = (HttpWebRequest)WebRequest.Create(url + "/api/focus");
                    request.Proxy = null; request.Timeout = 1500; request.ReadWriteTimeout = 1500;
                    request.Method = "POST"; request.ContentType = "application/json";
                    request.Headers["X-AILaunch-Token"] = token; request.ContentLength = 2;
                    using (Stream stream = request.GetRequestStream()) { byte[] body = Encoding.ASCII.GetBytes("{}"); stream.Write(body, 0, body.Length); }
                    using (var response = request.GetResponse()) { }
                    return true;
                }
                catch { Thread.Sleep(250); }
            }
            return false;
        }

        private static bool LaunchInExisting(string directory, string projectID, string commandID)
        {
            Dictionary<string, string> session;
            try { session = Json.Decode<Dictionary<string, string>>(File.ReadAllText(Path.Combine(directory, "session.json"), Encoding.UTF8)); }
            catch { return false; }
            string url;
            string token;
            if (session == null || !session.TryGetValue("url", out url) || !session.TryGetValue("token", out token)) return false;
            Uri uri;
            if (!Uri.TryCreate(url, UriKind.Absolute, out uri) || uri.Scheme != "http" || uri.Host != "127.0.0.1") return false;
            var request = (HttpWebRequest)WebRequest.Create(url + "/api/launch");
            request.Proxy = null; request.Timeout = 10000; request.ReadWriteTimeout = 10000;
            request.Method = "POST"; request.ContentType = "application/json"; request.Headers["X-AILaunch-Token"] = token;
            byte[] payload = Encoding.UTF8.GetBytes(Json.Encode(new { projectId=projectID, commandId=commandID, mode="command" }));
            request.ContentLength = payload.Length;
            try
            {
                using (Stream stream = request.GetRequestStream()) stream.Write(payload, 0, payload.Length);
                using (var response = request.GetResponse())
                using (var reader = new StreamReader(response.GetResponseStream(), Encoding.UTF8))
                {
                    LaunchResult result = Json.Decode<LaunchResult>(reader.ReadToEnd());
                    if (result == null || !result.ok) throw new InvalidOperationException(result == null ? "Không xác nhận được yêu cầu mở dự án." : result.message);
                }
                return true;
            }
            catch (WebException e)
            {
                if (e.Status == WebExceptionStatus.ConnectFailure || e.Status == WebExceptionStatus.NameResolutionFailure) return false;
                if (e.Response != null)
                {
                    string detail = "";
                    using (var reader = new StreamReader(e.Response.GetResponseStream(), Encoding.UTF8))
                    {
                        var body = Json.Decode<Dictionary<string, object>>(reader.ReadToEnd());
                        object value;
                        if (body != null && body.TryGetValue("error", out value)) detail=Convert.ToString(value, CultureInfo.InvariantCulture);
                        else if (body != null && body.TryGetValue("message", out value)) detail=Convert.ToString(value, CultureInfo.InvariantCulture);
                    }
                    throw new InvalidOperationException("Chưa mở được dự án. " + detail, e);
                }
                throw new InvalidOperationException("Chưa xác nhận được yêu cầu mở. Hãy xem terminal hoặc cửa sổ AI-Launch trước khi thử lại.", e);
            }
        }
    }

    internal sealed class Request
    {
        public string Method;
        public string Path;
        public string Target;
        public string Body;
        public readonly Dictionary<string, string> Headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        public string Header(string key) { string value; return Headers.TryGetValue(key, out value) ? value : ""; }
    }

    public sealed class LocalServer : IDisposable
    {
        private readonly Store store;
        private readonly string directory;
        private readonly string launcher;
        private readonly string assetDirectory;
        private readonly TcpListener listener;
        private readonly ManualResetEvent stopped = new ManualResetEvent(false);
        private readonly Semaphore slots = new Semaphore(12, 12);
        private readonly object systemGate = new object();
        private readonly object launchGate = new object();
        private readonly object cloneGate = new object();
        private readonly object activityGate = new object();
        private SystemInfo system;
        private bool detecting;
        private volatile bool disposed;
        private DateTime lastHeartbeat = DateTime.UtcNow;
        private DateTime lastFocus = DateTime.MinValue;
        private Timer watchdog;
        public string BaseURL { get; private set; }
        public string Token { get; private set; }
        public string WindowURL { get { return BaseURL + "/?token=" + Token; } }

        public LocalServer(Store store, string directory, string launcher)
        {
            this.store = store; this.directory = directory; this.launcher = launcher;
            assetDirectory = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "ui");
            byte[] secret = new byte[32]; using (var rng = new RNGCryptoServiceProvider()) rng.GetBytes(secret);
            Token = BitConverter.ToString(secret).Replace("-", "").ToLowerInvariant();
            listener = new TcpListener(IPAddress.Loopback, 0);
            system = new SystemInfo { platform="windows", wslAvailable=false, terminalAvailable=false, distros=new List<string>(), message="Đang kiểm tra môi trường Windows và WSL…" };
        }

        public void Start()
        {
            listener.Start(16);
            BaseURL = "http://127.0.0.1:" + ((IPEndPoint)listener.LocalEndpoint).Port.ToString(CultureInfo.InvariantCulture);
            new Thread(AcceptLoop) { IsBackground = true, Name = "AILaunch HTTP" }.Start();
            // State requests wait for this once; the UI opens immediately while detection runs.
            ThreadPool.QueueUserWorkItem(delegate { RefreshSystem(); });
            watchdog = new Timer(delegate { DateTime activity; lock (activityGate) activity = lastHeartbeat; if ((DateTime.UtcNow - activity).TotalSeconds > 180) Stop(); }, null, 15000, 15000);
        }

        private SystemInfo RefreshSystem()
        {
            lock (systemGate)
            {
                if (!detecting)
                {
                    detecting = true;
                    try { system = Platform.DetectSystem(); if (system.distros == null) system.distros = new List<string>(); }
                    catch (Exception e) { system.message = e.Message; Program.Log("Detection: " + e); }
                }
                return system;
            }
        }

        public void Wait() { stopped.WaitOne(); }
        public void Stop() { if (disposed) return; stopped.Set(); try { listener.Stop(); } catch { } }
        public void Dispose() { disposed = true; stopped.Set(); if (watchdog != null) watchdog.Dispose(); try { listener.Stop(); } catch { } }

        private void AcceptLoop()
        {
            while (!stopped.WaitOne(0))
            {
                try
                {
                    var client = listener.AcceptTcpClient();
                    if (!slots.WaitOne(0)) { client.Close(); continue; }
                    ThreadPool.QueueUserWorkItem(delegate { try { Handle(client); } finally { client.Close(); slots.Release(); } });
                }
                catch (SocketException) { if (!stopped.WaitOne(0)) Thread.Sleep(100); }
                catch (ObjectDisposedException) { return; }
            }
        }

        private static Request ReadRequest(NetworkStream stream)
        {
            var bytes = new List<byte>();
            int b;
            while ((b = stream.ReadByte()) >= 0)
            {
                bytes.Add((byte)b);
                if (bytes.Count > 16384) throw new InvalidDataException("Request headers too large.");
                int n = bytes.Count;
                if (n >= 4 && bytes[n - 4] == 13 && bytes[n - 3] == 10 && bytes[n - 2] == 13 && bytes[n - 1] == 10) break;
            }
            if (b < 0) throw new EndOfStreamException();
            string[] lines = Encoding.ASCII.GetString(bytes.ToArray()).Split(new string[] {"\r\n"}, StringSplitOptions.None);
            string[] first = lines[0].Split(' ');
            if (first.Length != 3 || !first[1].StartsWith("/", StringComparison.Ordinal)) throw new InvalidDataException("Invalid request.");
            var r = new Request { Method=first[0], Target=first[1], Path=first[1].Split('?')[0] };
            for (int i = 1; i < lines.Length; i++)
            {
                if (lines[i].Length == 0) continue;
                int colon = lines[i].IndexOf(':');
                if (colon <= 0) throw new InvalidDataException("Invalid header.");
                string key = lines[i].Substring(0, colon).Trim();
                if (r.Headers.ContainsKey(key)) throw new InvalidDataException("Duplicate header.");
                r.Headers.Add(key, lines[i].Substring(colon + 1).Trim());
            }
            if (r.Header("Transfer-Encoding") != "") throw new InvalidDataException("Chunked requests are not supported.");
            int length = 0;
            string contentLength = r.Header("Content-Length");
            if (contentLength != "" && (!Int32.TryParse(contentLength, out length) || length < 0 || length > 2097152)) throw new InvalidDataException("Invalid request size.");
            byte[] body = new byte[length]; int offset = 0;
            while (offset < body.Length) { int count = stream.Read(body, offset, body.Length - offset); if (count == 0) throw new EndOfStreamException(); offset += count; }
            r.Body = new UTF8Encoding(false, true).GetString(body);
            return r;
        }

        private static bool EqualToken(string a, string b)
        {
            if (a == null || a.Length != b.Length) return false;
            int diff = 0; for (int i = 0; i < a.Length; i++) diff |= a[i] ^ b[i]; return diff == 0;
        }

        private void Handle(TcpClient client)
        {
            client.ReceiveTimeout = 6000; client.SendTimeout = 10000;
            using (NetworkStream stream = client.GetStream())
            {
                try
                {
                    Request r = ReadRequest(stream);
                    string expectedHost = BaseURL.Substring("http://".Length);
                    if (r.Header("Host") != expectedHost) { SendJson(stream, 403, new { error="Yêu cầu không hợp lệ." }); return; }
                    string origin = r.Header("Origin");
                    if (origin != "" && origin != BaseURL) { SendJson(stream, 403, new { error="Nguồn yêu cầu không hợp lệ." }); return; }
                    if (r.Path.StartsWith("/api/", StringComparison.Ordinal))
                    {
                        if (!EqualToken(r.Header("X-AILaunch-Token"), Token)) { SendJson(stream, 401, new { error="Phiên đã hết hạn. Hãy mở lại AI-Launch.exe." }); return; }
                        lock (activityGate) lastHeartbeat = DateTime.UtcNow;
                        HandleAPI(stream, r); return;
                    }
                    if (r.Method != "GET" && r.Method != "HEAD") { SendJson(stream, 405, new { error="Method not allowed." }); return; }
                    if (r.Path == "/health") { SendJson(stream, 200, new { ok=true, version=Program.Version }); return; }
                    string relative;
                    string contentType;
                    switch (r.Path)
                    {
                        case "/": case "/index.html": relative="index.html"; contentType="text/html; charset=utf-8"; break;
                        case "/app.css": relative="app.css"; contentType="text/css; charset=utf-8"; break;
                        case "/app.js": relative="app.js"; contentType="application/javascript; charset=utf-8"; break;
                        case "/favicon.svg": relative="favicon.svg"; contentType="image/svg+xml"; break;
                        case "/icon.svg": relative="icon.svg"; contentType="image/svg+xml"; break;
                        case "/favicon.ico": relative="favicon.ico"; contentType="image/x-icon"; break;
                        default: SendJson(stream, 404, new { error="Not found." }); return;
                    }
                    string file = Path.Combine(assetDirectory, relative);
                    if (!File.Exists(file)) { SendJson(stream, 404, new { error="Not found." }); return; }
                    Send(stream, 200, contentType, File.ReadAllBytes(file), null, r.Method == "HEAD");
                }
                catch (ArgumentException e) { TryError(stream, 400, e.Message); }
                catch (InvalidDataException e) { TryError(stream, 400, e.Message); }
                catch (Exception e) { Program.Log(e.ToString()); TryError(stream, 500, "Chưa thực hiện được: " + e.Message); }
            }
        }

        private void HandleAPI(NetworkStream stream, Request r)
        {
            if (r.Method == "GET" && r.Path == "/api/state")
            {
                SendJson(stream, 200, new { config=store.Snapshot(), system=RefreshSystem(), version=Program.Version, configPath=store.FilePath }); return;
            }
            if (r.Method == "GET" && r.Path == "/api/export")
            {
                Send(stream, 200, "application/json; charset=utf-8", Encoding.UTF8.GetBytes(Json.Encode(store.Snapshot())), "attachment; filename=\"ai-launch-config.json\"", false); return;
            }
            if (r.Method != "POST") { SendJson(stream, 405, new { error="Method not allowed." }); return; }
            if (!r.Header("Content-Type").StartsWith("application/json", StringComparison.OrdinalIgnoreCase) && r.Body.Length > 0) { SendJson(stream, 415, new { error="Cần nội dung JSON." }); return; }
            if (r.Path == "/api/heartbeat") { SendJson(stream, 200, new { ok=true }); return; }
            if (r.Path == "/api/focus")
            {
                lock (activityGate) { if ((DateTime.UtcNow - lastFocus).TotalSeconds > 2) { Platform.OpenAppWindow(WindowURL, directory); lastFocus = DateTime.UtcNow; } }
                SendJson(stream, 200, new { ok=true }); return;
            }
            if (r.Path == "/api/quit")
            {
                SendJson(stream, 200, new { ok=true }); ThreadPool.QueueUserWorkItem(delegate { Thread.Sleep(300); Stop(); }); return;
            }
            if (r.Path == "/api/config")
            {
                Config cfg = Json.Decode<Config>(r.Body); store.Update(cfg); SendJson(stream, 200, new { config=store.Snapshot() }); return;
            }
            if (r.Path == "/api/refresh-system")
            {
                lock (systemGate) detecting = false;
                SendJson(stream, 200, new { system=RefreshSystem() }); return;
            }
            if (r.Path == "/api/clone")
            {
                CloneRequest request;
                try { request = Json.Decode<CloneRequest>(r.Body); }
                catch (ArgumentException) { throw new ArgumentException("Yêu cầu tải kho mã không hợp lệ."); }
                catch (InvalidOperationException) { throw new ArgumentException("Yêu cầu tải kho mã không hợp lệ."); }
                if (!Monitor.TryEnter(cloneGate)) { SendJson(stream, 409, new { error="Đang tải một kho mã khác. Hãy đợi thao tác đó hoàn tất." }); return; }
                try { SendJson(stream, 200, Platform.CloneRepository(request)); }
                catch (InvalidOperationException e) { TryError(stream, 400, e.Message); }
                finally { Monitor.Exit(cloneGate); }
                return;
            }
            if (r.Path != "/api/preview" && r.Path != "/api/launch" && r.Path != "/api/diagnostics" && r.Path != "/api/shortcut") { SendJson(stream, 404, new { error="Not found." }); return; }
            Selection selected = Json.Decode<Selection>(r.Body);
            if (selected == null) throw new ArgumentException("Hãy chọn một dự án.");
            Config config = store.Snapshot();
            Project project; LaunchCommand command;
            Configuration.Select(config, selected.projectId, selected.commandId, out project, out command);
            if (r.Path == "/api/preview") { SendJson(stream, 200, new { display=Platform.PreviewCommand(project, command, config.settings), script=Platform.BuildLaunchScript(project, command, config.settings) }); return; }
            if (r.Path == "/api/diagnostics")
            {
                List<Check> checks = Platform.DiagnoseProject(project, command);
                bool ok = true; foreach (Check check in checks) if (check.status == "error") ok=false;
                SendJson(stream, 200, new { checks=checks, ok=ok }); return;
            }
            if (r.Path == "/api/shortcut") { SendJson(stream, 200, Platform.CreateShortcut(project, command, launcher)); return; }
            string mode = String.IsNullOrEmpty(selected.mode) ? "command" : selected.mode;
            if (mode != "command" && mode != "terminal" && mode != "folder" && mode != "editor") throw new ArgumentException("Chế độ mở không hợp lệ.");
            if (!Monitor.TryEnter(launchGate)) { SendJson(stream, 409, new { error="Một yêu cầu mở đang được xử lý. Hãy thử lại sau một chút." }); return; }
            try
            {
                LaunchResult result = Platform.LaunchProject(project, command, config.settings, mode);
                if (result.ok) { try { store.MarkOpened(project.id); } catch (Exception e) { Program.Log("Recent launch write: " + e); result.message += " Chưa lưu được lịch sử mở."; } }
                SendJson(stream, result.ok ? 200 : 400, result);
            }
            finally { Monitor.Exit(launchGate); }
        }

        private static void TryError(NetworkStream stream, int code, string message) { try { SendJson(stream, code, new { error=message }); } catch { } }
        private static void SendJson(NetworkStream stream, int status, object value) { Send(stream, status, "application/json; charset=utf-8", Encoding.UTF8.GetBytes(Json.Encode(value)), null, false); }

        private static void Send(NetworkStream stream, int status, string contentType, byte[] bytes, string disposition, bool head)
        {
            string reason = status == 200 ? "OK" : status == 400 ? "Bad Request" : status == 401 ? "Unauthorized" : status == 403 ? "Forbidden" : status == 404 ? "Not Found" : status == 409 ? "Conflict" : status == 405 ? "Method Not Allowed" : status == 415 ? "Unsupported Media Type" : "Internal Server Error";
            var headers = new StringBuilder();
            headers.Append("HTTP/1.1 ").Append(status).Append(' ').Append(reason).Append("\r\nContent-Type: ").Append(contentType);
            headers.Append("\r\nContent-Length: ").Append(bytes.Length.ToString(CultureInfo.InvariantCulture));
            headers.Append("\r\nConnection: close\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\nX-Frame-Options: DENY\r\nReferrer-Policy: no-referrer\r\nCross-Origin-Resource-Policy: same-origin");
            headers.Append("\r\nContent-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'");
            if (disposition != null) headers.Append("\r\nContent-Disposition: ").Append(disposition);
            headers.Append("\r\n\r\n");
            byte[] headerBytes = Encoding.ASCII.GetBytes(headers.ToString());
            stream.Write(headerBytes, 0, headerBytes.Length); if (!head) stream.Write(bytes, 0, bytes.Length); stream.Flush();
        }
    }
}
