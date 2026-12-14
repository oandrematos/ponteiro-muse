using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace PonteiroMuse
{
    public class PonteiroCli
    {
        private const int PORT = 47831;
        private static readonly string ConfigDir = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
            "ponteiro-muse"
        );
        private static readonly string ConfigFile = Path.Combine(ConfigDir, "config.txt");

        private static readonly Dictionary<string, string> NamedColors = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            {"cyan", "#00E5FF"}, {"purple", "#A855F7"}, {"magenta", "#EC4899"},
            {"pink", "#F472B6"}, {"gold", "#FACC15"}, {"yellow", "#EAB308"},
            {"green", "#22C55E"}, {"red", "#EF4444"}, {"blue", "#3B82F6"},
            {"orange", "#F97316"}, {"white", "#FFFFFF"}
        };

        [DllImport("user32.dll")]
        private static extern bool GetCursorPos(out POINT lpPoint);

        [DllImport("user32.dll")]
        private static extern bool SetCursorPos(int X, int Y);

        [DllImport("user32.dll")]
        private static extern void mouse_event(uint dwFlags, int dx, int dy, int dwData, UIntPtr dwExtraInfo);

        [StructLayout(LayoutKind.Sequential)]
        private struct POINT { public int X, Y; }

        private const uint MOUSEEVENTF_LEFTDOWN = 0x0002;
        private const uint MOUSEEVENTF_LEFTUP = 0x0004;
        private const uint MOUSEEVENTF_RIGHTDOWN = 0x0008;
        private const uint MOUSEEVENTF_RIGHTUP = 0x0010;
        private const uint MOUSEEVENTF_MIDDLEDOWN = 0x0020;
        private const uint MOUSEEVENTF_MIDDLEUP = 0x0040;
        private const uint MOUSEEVENTF_WHEEL = 0x0800;
        private const uint MOUSEEVENTF_HWHEEL = 0x01000;

        private static string Ipc(string cmd)
        {
            using (var client = new TcpClient("127.0.0.1", PORT))
            using (var stream = client.GetStream())
            using (var writer = new StreamWriter(stream, Encoding.UTF8) { AutoFlush = true })
            using (var reader = new StreamReader(stream, Encoding.UTF8))
            {
                writer.WriteLine(cmd);
                return reader.ReadLine() ?? "";
            }
        }

        private static bool IsRunning()
        {
            try { return Ipc("pos").Contains(" "); }
            catch { return false; }
        }

        private static Tuple<int, int> GetMusePos()
        {
            var parts = Ipc("pos").Trim().Split(' ');
            return Tuple.Create(int.Parse(parts[0]), int.Parse(parts[1]));
        }

        private static void HumanMove(int tx, int ty, double? durationOpt = null)
        {
            var cur = GetMusePos();
            int sx = cur.Item1, sy = cur.Item2;
            double dx = tx - sx, dy = ty - sy;
            double dist = Math.Sqrt(dx * dx + dy * dy);
            if (dist < 2)
            {
                Ipc("move " + tx + " " + ty);
                return;
            }

            var rng = new Random();
            double duration = durationOpt ?? Math.Max(0.10, Math.Min(0.65, (0.10 + 0.00032 * dist) * (0.9 + rng.NextDouble() * 0.2)));
            double px = -dy / dist, py = dx / dist;
            double arcMag = Math.Min(65.0, dist * (0.05 + rng.NextDouble() * 0.08)) * (rng.Next(2) == 0 ? 1 : -1);

            double c1x = sx + dx * (0.22 + rng.NextDouble() * 0.16) + px * arcMag * (0.6 + rng.NextDouble() * 0.5);
            double c1y = sy + dy * (0.22 + rng.NextDouble() * 0.16) + py * arcMag * (0.6 + rng.NextDouble() * 0.5);
            double c2x = sx + dx * (0.62 + rng.NextDouble() * 0.18) + px * arcMag * (0.2 + rng.NextDouble() * 0.5);
            double c2y = sy + dy * (0.62 + rng.NextDouble() * 0.18) + py * arcMag * (0.2 + rng.NextDouble() * 0.5);

            int steps = Math.Max(10, (int)(duration / 0.01));
            int dtMs = Math.Max(5, (int)(duration * 1000.0 / steps));

            for (int i = 1; i < steps; i++)
            {
                double t = (double)i / steps;
                double u = 10 * Math.Pow(t, 3) - 15 * Math.Pow(t, 4) + 6 * Math.Pow(t, 5);
                double omt = 1.0 - u;
                double bx = Math.Pow(omt, 3) * sx + 3 * Math.Pow(omt, 2) * u * c1x + 3 * omt * Math.Pow(u, 2) * c2x + Math.Pow(u, 3) * tx;
                double by = Math.Pow(omt, 3) * sy + 3 * Math.Pow(omt, 2) * u * c1y + 3 * omt * Math.Pow(u, 2) * c2y + Math.Pow(u, 3) * ty;
                double env = Math.Sin(Math.PI * t);
                int nx = (int)Math.Round(bx + (rng.NextDouble() * 2 - 1) * env);
                int ny = (int)Math.Round(by + (rng.NextDouble() * 2 - 1) * env);
                Ipc("move " + nx + " " + ny);
                Thread.Sleep(dtMs);
            }
            Ipc("move " + tx + " " + ty);
        }

        private static void WithCursorPreserved(Action fn)
        {
            POINT orig;
            GetCursorPos(out orig);
            try { fn(); }
            finally { SetCursorPos(orig.X, orig.Y); }
        }

        private static void DoClick(string btn, string kind = null)
        {
            var pos = GetMusePos();
            try { Ipc("click " + (kind ?? btn)); } catch { }
            WithCursorPreserved(() =>
            {
                SetCursorPos(pos.Item1, pos.Item2);
                if (btn == "right") { mouse_event(MOUSEEVENTF_RIGHTDOWN | MOUSEEVENTF_RIGHTUP, 0, 0, 0, UIntPtr.Zero); }
                else if (btn == "middle") { mouse_event(MOUSEEVENTF_MIDDLEDOWN | MOUSEEVENTF_MIDDLEUP, 0, 0, 0, UIntPtr.Zero); }
                else { mouse_event(MOUSEEVENTF_LEFTDOWN | MOUSEEVENTF_LEFTUP, 0, 0, 0, UIntPtr.Zero); }
            });
        }

        public static int Main(string[] args)
        {
            if (args.Length == 0)
            {
                Console.WriteLine("Usage: ponteiro <start|stop|status|color|pos|move|click|double-click|right-click|scroll|drag|type|key|shot>");
                return 1;
            }

            string cmd = args[0].ToLowerInvariant();
            try
            {
                if (cmd == "start")
                {
                    if (IsRunning()) { Console.WriteLine("Overlay already running."); return 0; }
                    string exeDir = AppDomain.CurrentDomain.BaseDirectory;
                    string overlayExe = Path.Combine(exeDir, "ponteiro-overlay.exe");
                    Process.Start(new ProcessStartInfo(overlayExe) { UseShellExecute = true });
                    Thread.Sleep(400);
                    Console.WriteLine(IsRunning() ? "Overlay started." : "Started (check interactive session).");
                }
                else if (cmd == "stop")
                {
                    if (!IsRunning()) { Console.WriteLine("Overlay is not running."); return 0; }
                    Ipc("stop");
                    Console.WriteLine("Overlay stopped.");
                }
                else if (cmd == "status")
                {
                    bool run = IsRunning();
                    POINT sys; GetCursorPos(out sys);
                    string col = "#00E5FF";
                    if (File.Exists(ConfigFile))
                        foreach (var l in File.ReadAllLines(ConfigFile))
                            if (l.StartsWith("color=")) col = l.Substring(6).Trim();
                    var mp = run ? GetMusePos() : null;
                    if (Array.Exists(args, a => a == "--json"))
                    {
                        string mpJson = mp != null ? string.Format("{{\"x\":{0},\"y\":{1}}}", mp.Item1, mp.Item2) : "null";
                        Console.WriteLine(string.Format("{{\"running\":{0},\"color\":\"{1}\",\"muse_position\":{2},\"system_cursor\":{{\"x\":{3},\"y\":{4}}}}}",
                            run ? "true" : "false", col, mpJson, sys.X, sys.Y));
                    }
                    else
                    {
                        Console.WriteLine("Overlay: " + (run ? "running" : "stopped"));
                        Console.WriteLine("Color:   " + col);
                        if (mp != null) Console.WriteLine("Muse:    (" + mp.Item1 + ", " + mp.Item2 + ")");
                        Console.WriteLine("System:  (" + sys.X + ", " + sys.Y + ")");
                    }
                }
                else if (cmd == "color" && args.Length >= 2)
                {
                    string raw = args[1].Trim();
                    string hex = NamedColors.ContainsKey(raw) ? NamedColors[raw] : (raw.StartsWith("#") ? raw : "#" + raw);
                    Directory.CreateDirectory(ConfigDir);
                    File.WriteAllText(ConfigFile, "color=" + hex.ToUpperInvariant() + "\nalpha=0.45\n");
                    if (IsRunning()) Ipc("reload");
                    Console.WriteLine("Glow color set to " + hex.ToUpperInvariant() + ".");
                }
                else if (cmd == "pos")
                {
                    var p = GetMusePos();
                    Console.WriteLine(Array.Exists(args, a => a == "--json")
                        ? string.Format("{{\"x\":{0},\"y\":{1}}}", p.Item1, p.Item2)
                        : p.Item1 + " " + p.Item2);
                }
                else if (cmd == "move" && args.Length >= 3)
                {
                    int x = int.Parse(args[1]), y = int.Parse(args[2]);
                    double? dur = null;
                    int di = Array.IndexOf(args, "--duration");
                    if (di >= 0 && di + 1 < args.Length) dur = double.Parse(args[di + 1], System.Globalization.CultureInfo.InvariantCulture);
                    HumanMove(x, y, dur);
                }
                else if (cmd == "click" || cmd == "double-click" || cmd == "dblclick" || cmd == "right-click" || cmd == "rclick")
                {
                    int ai = Array.IndexOf(args, "--at");
                    if (ai >= 0 && ai + 2 < args.Length)
                    {
                        HumanMove(int.Parse(args[ai + 1]), int.Parse(args[ai + 2]));
                        Thread.Sleep(40);
                    }
                    if (cmd == "double-click" || cmd == "dblclick")
                    {
                        try { Ipc("click double"); } catch { }
                        WithCursorPreserved(() =>
                        {
                            var pos = GetMusePos();
                            SetCursorPos(pos.Item1, pos.Item2);
                            mouse_event(MOUSEEVENTF_LEFTDOWN | MOUSEEVENTF_LEFTUP, 0, 0, 0, UIntPtr.Zero);
                            Thread.Sleep(70);
                            mouse_event(MOUSEEVENTF_LEFTDOWN | MOUSEEVENTF_LEFTUP, 0, 0, 0, UIntPtr.Zero);
                        });
                    }
                    else if (cmd == "right-click" || cmd == "rclick")
                    {
                        DoClick("right");
                    }
                    else
                    {
                        string btn = (args.Length >= 2 && !args[1].StartsWith("-")) ? args[1] : "left";
                        DoClick(btn);
                    }
                }
                else if (cmd == "scroll" && args.Length >= 2)
                {
                    string dir = args[1].ToLowerInvariant();
                    int amt = args.Length >= 3 ? int.Parse(args[2]) : 3;
                    var pos = GetMusePos();
                    try { Ipc("scroll " + dir); } catch { }
                    WithCursorPreserved(() =>
                    {
                        SetCursorPos(pos.Item1, pos.Item2);
                        for (int i = 0; i < amt; i++)
                        {
                            if (dir == "up") mouse_event(MOUSEEVENTF_WHEEL, 0, 0, 120, UIntPtr.Zero);
                            else if (dir == "down") mouse_event(MOUSEEVENTF_WHEEL, 0, 0, -120, UIntPtr.Zero);
                            else if (dir == "right") mouse_event(MOUSEEVENTF_HWHEEL, 0, 0, 120, UIntPtr.Zero);
                            else if (dir == "left") mouse_event(MOUSEEVENTF_HWHEEL, 0, 0, -120, UIntPtr.Zero);
                            Thread.Sleep(35);
                        }
                    });
                }
                else if (cmd == "drag" && args.Length >= 5)
                {
                    int x1 = int.Parse(args[1]), y1 = int.Parse(args[2]), x2 = int.Parse(args[3]), y2 = int.Parse(args[4]);
                    HumanMove(x1, y1);
                    WithCursorPreserved(() =>
                    {
                        SetCursorPos(x1, y1);
                        mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, UIntPtr.Zero);
                        Thread.Sleep(50);
                        HumanMove(x2, y2);
                        SetCursorPos(x2, y2);
                        mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, UIntPtr.Zero);
                    });
                }
                else if (cmd == "type" && args.Length >= 2)
                {
                    SendKeys.SendWait(args[1]);
                }
                else if (cmd == "key" && args.Length >= 2)
                {
                    SendKeys.SendWait(args[1]);
                }
                else if (cmd == "shot" || cmd == "see" || cmd == "capture" || cmd == "screenshot")
                {
                    string outPath = Path.Combine(Path.GetTempPath(), "muse-screen.png");
                    if (args.Length >= 2 && !args[1].StartsWith("-")) outPath = args[1];
                    int rx = 0, ry = 0, rw = 0, rh = 0;
                    int ri = Array.IndexOf(args, "--region");
                    if (ri >= 0 && ri + 4 < args.Length)
                    {
                        rx = int.Parse(args[ri + 1]); ry = int.Parse(args[ri + 2]);
                        rw = int.Parse(args[ri + 3]); rh = int.Parse(args[ri + 4]);
                    }
                    bool isJpg = outPath.EndsWith(".jpg", StringComparison.OrdinalIgnoreCase) || Array.Exists(args, a => a == "jpeg");
                    string fmt = isJpg ? "jpeg" : "png";
                    if (IsRunning())
                    {
                        string pathB64 = Convert.ToBase64String(Encoding.UTF8.GetBytes(outPath));
                        string resp = Ipc(string.Format("shot {0} {1} {2} {3} {4} {5}", pathB64, rx, ry, rw, rh, fmt));
                        var sp = resp.Split(' ');
                        if (sp.Length >= 3 && sp[0] == "OK") { rw = int.Parse(sp[1]); rh = int.Parse(sp[2]); }
                    }
                    else
                    {
                        if (rw <= 0 || rh <= 0) { rw = Screen.PrimaryScreen.Bounds.Width; rh = Screen.PrimaryScreen.Bounds.Height; }
                        using (var bmp = new Bitmap(rw, rh, PixelFormat.Format32bppArgb))
                        using (var g = Graphics.FromImage(bmp))
                        {
                            g.CopyFromScreen(rx, ry, 0, 0, new Size(rw, rh), CopyPixelOperation.SourceCopy);
                            bmp.Save(outPath, isJpg ? ImageFormat.Jpeg : ImageFormat.Png);
                        }
                    }
                    Console.WriteLine(Array.Exists(args, a => a == "--json")
                        ? string.Format("{{\"path\":\"{0}\",\"width\":{1},\"height\":{2}}}", outPath.Replace("\\", "\\\\"), rw, rh)
                        : outPath);
                }
                else if (cmd == "update")
                {
                    bool silent = Array.Exists(args, a => a == "--silent");
                    string exeDir = AppDomain.CurrentDomain.BaseDirectory;
                    string verFile = Path.Combine(exeDir, "VERSION");
                    string localVer = (File.Exists(verFile) ? File.ReadAllText(verFile).Trim() : "0.0.0").TrimStart('v');
                    System.Net.ServicePointManager.SecurityProtocol = System.Net.SecurityProtocolType.Tls12;
                    using (var wc = new System.Net.WebClient())
                    {
                        wc.Headers.Add("User-Agent", "ponteiro-muse-ota");
                        string json = wc.DownloadString("https://api.github.com/repos/oandrematos/ponteiro-muse/releases/latest");
                        var mTag = System.Text.RegularExpressions.Regex.Match(json, "\"tag_name\"\\s*:\\s*\"v?([^\"]+)\"");
                        string remoteVer = mTag.Success ? mTag.Groups[1].Value.Trim() : "";
                        if (string.IsNullOrEmpty(remoteVer) || remoteVer == localVer)
                        {
                            if (!silent) Console.WriteLine("Up to date (" + localVer + ").");
                            return 0;
                        }
                        string baseDl = "https://github.com/oandrematos/ponteiro-muse/releases/download/v" + remoteVer + "/";
                        bool wasRunning = IsRunning();
                        if (wasRunning) { try { Ipc("stop"); Thread.Sleep(400); } catch { } }
                        wc.DownloadFile(baseDl + "ponteiro-overlay.exe", Path.Combine(exeDir, "ponteiro-overlay.exe"));
                        wc.DownloadFile(baseDl + "ponteiro.exe", Path.Combine(exeDir, "ponteiro.exe.new"));
                        File.WriteAllText(verFile, remoteVer + "\n");
                        if (wasRunning)
                        {
                            Process.Start(new ProcessStartInfo("schtasks", "/Run /TN \"PonteiroMuse\"") { CreateNoWindow = true, UseShellExecute = false });
                        }
                        if (!silent) Console.WriteLine("Updated " + localVer + " -> " + remoteVer + ".");
                    }
                }
                else
                {
                    Console.Error.WriteLine("Invalid arguments for command: " + cmd);
                    return 1;
                }
                return 0;
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine("Error: " + ex.Message);
                return 1;
            }
        }
    }
}
