using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace PonteiroMuse
{
    public class ConfigForm : Form
    {
        private ComboBox styleBox;
        private TrackBar sizeBar, glowBar, alphaBar;
        private Button colorBtn;
        private CheckBox animChk;
        private PictureBox previewBox;
        private Color curColor = ColorTranslator.FromHtml("#3B82F6");
        private bool loading = true;

        private readonly string configDir;
        private readonly string configFile;
        private readonly Func<string, string> ipcFn;

        public ConfigForm(string cfgDir, string cfgFile, Func<string, string> ipc)
        {
            configDir = cfgDir;
            configFile = cfgFile;
            ipcFn = ipc;

            Text = "Ponteiro (Muse) — Configurações";
            ClientSize = new Size(430, 410);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;

            previewBox = new PictureBox { Left = 16, Top = 14, Width = 398, Height = 110, BackColor = Color.FromArgb(22, 27, 38), BorderStyle = BorderStyle.FixedSingle };
            previewBox.Paint += OnPaintPreview;
            Controls.Add(previewBox);

            int y = 140;
            Controls.Add(new Label { Text = "Estilo / Cursor:", Left = 16, Top = y + 4, Width = 120 });
            styleBox = new ComboBox { Left = 145, Top = y, Width = 269, DropDownStyle = ComboBoxStyle.DropDownList };
            styleBox.Items.Add("codex-black");
            styleBox.Items.Add("codex-white");
            string curDir = @"C:\Windows\Cursors";
            if (Directory.Exists(curDir))
            {
                var files = new List<string>();
                files.AddRange(Directory.GetFiles(curDir, "*.cur"));
                files.AddRange(Directory.GetFiles(curDir, "*.ani"));
                files.Sort(StringComparer.OrdinalIgnoreCase);
                foreach (var f in files) styleBox.Items.Add(Path.GetFileName(f));
            }
            Controls.Add(styleBox);

            y += 38;
            Controls.Add(new Label { Text = "Tamanho (px):", Left = 16, Top = y + 6, Width = 120 });
            sizeBar = new TrackBar { Left = 145, Top = y, Width = 269, Minimum = 16, Maximum = 64, Value = 26, TickFrequency = 6 };
            Controls.Add(sizeBar);

            y += 46;
            Controls.Add(new Label { Text = "Cor do Glow:", Left = 16, Top = y + 4, Width = 120 });
            colorBtn = new Button { Left = 145, Top = y, Width = 120, Height = 28, Text = "#3B82F6", BackColor = curColor, ForeColor = Color.White, FlatStyle = FlatStyle.Flat };
            colorBtn.Click += (s, e) =>
            {
                using (var cd = new ColorDialog { Color = curColor })
                {
                    if (cd.ShowDialog() == DialogResult.OK)
                    {
                        curColor = cd.Color;
                        colorBtn.BackColor = curColor;
                        colorBtn.Text = string.Format("#{0:X2}{1:X2}{2:X2}", curColor.R, curColor.G, curColor.B);
                        SaveAndApply();
                    }
                }
            };
            Controls.Add(colorBtn);

            y += 42;
            Controls.Add(new Label { Text = "Intensidade Glow:", Left = 16, Top = y + 6, Width = 120 });
            glowBar = new TrackBar { Left = 145, Top = y, Width = 269, Minimum = 0, Maximum = 100, Value = 75, TickFrequency = 10 };
            Controls.Add(glowBar);

            y += 46;
            Controls.Add(new Label { Text = "Opacidade:", Left = 16, Top = y + 6, Width = 120 });
            alphaBar = new TrackBar { Left = 145, Top = y, Width = 269, Minimum = 30, Maximum = 100, Value = 85, TickFrequency = 10 };
            Controls.Add(alphaBar);

            y += 46;
            animChk = new CheckBox { Text = "Animações (tilt, ripple de clique e fade)", Left = 145, Top = y, Width = 269, Checked = true };
            Controls.Add(animChk);

            LoadExisting();
            styleBox.SelectedIndexChanged += (s, e) => SaveAndApply();
            sizeBar.ValueChanged += (s, e) => SaveAndApply();
            glowBar.ValueChanged += (s, e) => SaveAndApply();
            alphaBar.ValueChanged += (s, e) => SaveAndApply();
            animChk.CheckedChanged += (s, e) => SaveAndApply();
            loading = false;
        }

        private void LoadExisting()
        {
            string st = "codex-black";
            if (File.Exists(configFile))
            {
                foreach (var l in File.ReadAllLines(configFile))
                {
                    var p = l.Split(new[] { '=' }, 2);
                    if (p.Length != 2) continue;
                    string k = p[0].Trim().ToLowerInvariant(), v = p[1].Trim();
                    if (k == "style") st = v;
                    else if (k == "color") { try { curColor = ColorTranslator.FromHtml(v); colorBtn.BackColor = curColor; colorBtn.Text = v; } catch { } }
                    else if (k == "size") { int sv; if (int.TryParse(v, out sv)) sizeBar.Value = Math.Max(16, Math.Min(64, sv)); }
                    else if (k == "glow") { float gv; if (float.TryParse(v, System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out gv)) glowBar.Value = Math.Max(0, Math.Min(100, (int)(gv * 100))); }
                    else if (k == "alpha") { float av; if (float.TryParse(v, System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out av)) alphaBar.Value = Math.Max(30, Math.Min(100, (int)(av * 100))); }
                    else if (k == "animations") animChk.Checked = (v.ToLowerInvariant() == "true" || v == "1");
                }
            }
            int idx = styleBox.Items.IndexOf(st);
            styleBox.SelectedIndex = idx >= 0 ? idx : 0;
        }

        private void SaveAndApply()
        {
            if (loading) return;
            Directory.CreateDirectory(configDir);
            string hex = string.Format("#{0:X2}{1:X2}{2:X2}", curColor.R, curColor.G, curColor.B);
            string st = styleBox.SelectedItem != null ? styleBox.SelectedItem.ToString() : "codex-black";
            string txt = string.Format(System.Globalization.CultureInfo.InvariantCulture,
                "style={0}\ncolor={1}\nsize={2}\nglow={3:0.00}\nalpha={4:0.00}\nanimations={5}\n",
                st, hex, sizeBar.Value, glowBar.Value / 100.0, alphaBar.Value / 100.0, animChk.Checked ? "true" : "false");
            File.WriteAllText(configFile, txt);
            try { ipcFn("reload"); } catch { }
            previewBox.Invalidate();
        }

        private void OnPaintPreview(object sender, PaintEventArgs e)
        {
            var g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            float sz = sizeBar.Value;
            float s = sz / 34.0f;
            float ox = previewBox.Width / 2f - 10f, oy = previewBox.Height / 2f - sz / 2f;
            using (var path = new GraphicsPath())
            {
                path.AddBezier(ox + 0f * s, oy + 3f * s, ox + 0f * s, oy + 0.6f * s, ox + 2.2f * s, oy - 0.4f * s, ox + 4.2f * s, oy + 0.9f * s);
                path.AddLine(ox + 4.2f * s, oy + 0.9f * s, ox + 25.5f * s, oy + 17.5f * s);
                path.AddBezier(ox + 25.5f * s, oy + 17.5f * s, ox + 27.6f * s, oy + 19.1f * s, ox + 26.8f * s, oy + 21.6f * s, ox + 24.2f * s, oy + 21.7f * s);
                path.AddLine(ox + 24.2f * s, oy + 21.7f * s, ox + 15.0f * s, oy + 22.1f * s);
                path.AddLine(ox + 15.0f * s, oy + 22.1f * s, ox + 7.6f * s, oy + 29.6f * s);
                path.AddBezier(ox + 7.6f * s, oy + 29.6f * s, ox + 5.6f * s, oy + 31.6f * s, ox + 2.4f * s, oy + 31.8f * s, ox + 1.2f * s, oy + 29.9f * s);
                path.AddBezier(ox + 1.2f * s, oy + 29.9f * s, ox + 0.4f * s, oy + 28.6f * s, ox + 0f * s, oy + 27f * s, ox + 0f * s, oy + 25f * s);
                path.CloseFigure();

                float gs = glowBar.Value / 100.0f;
                if (gs > 0.01f)
                {
                    foreach (var pair in new[] { new[] { 14f, 0.06f }, new[] { 8f, 0.12f }, new[] { 3.5f, 0.24f } })
                    {
                        using (var pen = new Pen(Color.FromArgb((int)(pair[1] * gs * 255), curColor), pair[0]) { LineJoin = LineJoin.Round })
                            g.DrawPath(pen, path);
                    }
                }
                bool isWhite = styleBox.SelectedItem != null && styleBox.SelectedItem.ToString() == "codex-white";
                using (var br = new SolidBrush(isWhite ? Color.White : Color.FromArgb(18, 18, 22)))
                using (var bp = new Pen(isWhite ? Color.FromArgb(20, 28, 45) : Color.White, 1.4f) { LineJoin = LineJoin.Round })
                {
                    g.FillPath(br, path);
                    g.DrawPath(bp, path);
                }
            }
        }
    }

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
        private static extern bool SetProcessDPIAware();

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
            if (dist < 2) { Ipc("move " + tx + " " + ty); return; }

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
                Ipc("move " + (int)Math.Round(bx + (rng.NextDouble() * 2 - 1) * env) + " " + (int)Math.Round(by + (rng.NextDouble() * 2 - 1) * env));
                Thread.Sleep(dtMs);
            }
            Ipc("move " + tx + " " + ty);
        }

        private static void WithCursorPreserved(Action fn)
        {
            POINT orig;
            GetCursorPos(out orig);
            try { fn(); }
            finally { Thread.Sleep(25); SetCursorPos(orig.X, orig.Y); }
        }

        private static void SendClickAt(int x, int y, string btn)
        {
            SetCursorPos(x, y);
            Thread.Sleep(25);
            if (btn == "right")
            {
                mouse_event(MOUSEEVENTF_RIGHTDOWN, 0, 0, 0, UIntPtr.Zero);
                Thread.Sleep(25);
                mouse_event(MOUSEEVENTF_RIGHTUP, 0, 0, 0, UIntPtr.Zero);
            }
            else if (btn == "middle")
            {
                mouse_event(MOUSEEVENTF_MIDDLEDOWN, 0, 0, 0, UIntPtr.Zero);
                Thread.Sleep(25);
                mouse_event(MOUSEEVENTF_MIDDLEUP, 0, 0, 0, UIntPtr.Zero);
            }
            else
            {
                mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, UIntPtr.Zero);
                Thread.Sleep(25);
                mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, UIntPtr.Zero);
            }
        }

        private static void DoClick(string btn, string kind = null)
        {
            var pos = GetMusePos();
            try { Ipc("click " + (kind ?? btn)); } catch { }
            Ipc(string.Format("doclick {0} {1} {2}", btn, pos.Item1, pos.Item2));
        }

        private static void UpdateConfigKey(string key, string val)
        {
            Directory.CreateDirectory(ConfigDir);
            var lines = new List<string>();
            bool found = false;
            if (File.Exists(ConfigFile))
            {
                foreach (var l in File.ReadAllLines(ConfigFile))
                {
                    if (l.StartsWith(key + "=", StringComparison.OrdinalIgnoreCase))
                    {
                        lines.Add(key + "=" + val);
                        found = true;
                    }
                    else if (!string.IsNullOrWhiteSpace(l)) lines.Add(l);
                }
            }
            if (!found) lines.Add(key + "=" + val);
            File.WriteAllLines(ConfigFile, lines);
            if (IsRunning()) Ipc("reload");
        }

        [STAThread]
        public static int Main(string[] args)
        {
            SetProcessDPIAware();
            if (args.Length == 0)
            {
                Console.WriteLine("Usage: ponteiro <start|stop|status|config|style|color|pos|move|click|double-click|right-click|scroll|drag|type|key|shot|update>");
                return 1;
            }

            string cmd = args[0].ToLowerInvariant();
            try
            {
                if (cmd == "config")
                {
                    Application.EnableVisualStyles();
                    Application.Run(new ConfigForm(ConfigDir, ConfigFile, Ipc));
                }
                else if (cmd == "style" && args.Length >= 2)
                {
                    UpdateConfigKey("style", args[1].Trim());
                    Console.WriteLine("Style set to " + args[1].Trim() + ".");
                }
                else if (cmd == "start")
                {
                    if (IsRunning()) { Console.WriteLine("Overlay already running."); return 0; }
                    string overlayExe = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "ponteiro-overlay.exe");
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
                    string col = "#3B82F6", st = "codex-black";
                    if (File.Exists(ConfigFile))
                        foreach (var l in File.ReadAllLines(ConfigFile))
                        {
                            if (l.StartsWith("color=")) col = l.Substring(6).Trim();
                            else if (l.StartsWith("style=")) st = l.Substring(6).Trim();
                        }
                    var mp = run ? GetMusePos() : null;
                    if (Array.Exists(args, a => a == "--json"))
                    {
                        string mpJson = mp != null ? string.Format("{{\"x\":{0},\"y\":{1}}}", mp.Item1, mp.Item2) : "null";
                        Console.WriteLine(string.Format("{{\"running\":{0},\"style\":\"{1}\",\"color\":\"{2}\",\"muse_position\":{3},\"system_cursor\":{{\"x\":{4},\"y\":{5}}}}}",
                            run ? "true" : "false", st, col, mpJson, sys.X, sys.Y));
                    }
                    else
                    {
                        Console.WriteLine("Overlay: " + (run ? "running" : "stopped"));
                        Console.WriteLine("Style:   " + st + "  Color: " + col);
                        if (mp != null) Console.WriteLine("Muse:    (" + mp.Item1 + ", " + mp.Item2 + ")");
                        Console.WriteLine("System:  (" + sys.X + ", " + sys.Y + ")");
                    }
                }
                else if (cmd == "color" && args.Length >= 2)
                {
                    string raw = args[1].Trim();
                    string hex = (NamedColors.ContainsKey(raw) ? NamedColors[raw] : (raw.StartsWith("#") ? raw : "#" + raw)).ToUpperInvariant();
                    UpdateConfigKey("color", hex);
                    Console.WriteLine("Glow color set to " + hex + ".");
                }
                else if (cmd == "pos")
                {
                    var p = GetMusePos();
                    Console.WriteLine(Array.Exists(args, a => a == "--json") ? string.Format("{{\"x\":{0},\"y\":{1}}}", p.Item1, p.Item2) : p.Item1 + " " + p.Item2);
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
                    if (ai >= 0 && ai + 2 < args.Length) { HumanMove(int.Parse(args[ai + 1]), int.Parse(args[ai + 2])); Thread.Sleep(40); }
                    if (cmd == "double-click" || cmd == "dblclick")
                    {
                        try { Ipc("click double"); } catch { }
                        var pos = GetMusePos();
                        Ipc(string.Format("dodblclick {0} {1}", pos.Item1, pos.Item2));
                    }
                    else if (cmd == "right-click" || cmd == "rclick") DoClick("right");
                    else DoClick((args.Length >= 2 && !args[1].StartsWith("-")) ? args[1] : "left");
                }
                else if (cmd == "scroll" && args.Length >= 2)
                {
                    string dir = args[1].ToLowerInvariant();
                    int amt = args.Length >= 3 ? int.Parse(args[2]) : 3;
                    var pos = GetMusePos();
                    try { Ipc("scroll " + dir); } catch { }
                    Ipc(string.Format("doscroll {0} {1} {2} {3}", dir, amt, pos.Item1, pos.Item2));
                }
                else if (cmd == "drag" && args.Length >= 5)
                {
                    int x1 = int.Parse(args[1]), y1 = int.Parse(args[2]), x2 = int.Parse(args[3]), y2 = int.Parse(args[4]);
                    HumanMove(x1, y1);
                    WithCursorPreserved(() =>
                    {
                        SetCursorPos(x1, y1); Thread.Sleep(25);
                        mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, UIntPtr.Zero);
                        Thread.Sleep(50);
                        HumanMove(x2, y2);
                        SetCursorPos(x2, y2); Thread.Sleep(25);
                        mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, UIntPtr.Zero);
                    });
                }
                else if (cmd == "type" && args.Length >= 2) { SendKeys.SendWait(args[1]); }
                else if (cmd == "key" && args.Length >= 2) { SendKeys.SendWait(args[1]); }
                else if (cmd == "shot" || cmd == "see" || cmd == "capture" || cmd == "screenshot")
                {
                    string outPath = Path.Combine(Path.GetTempPath(), "muse-screen.png");
                    if (args.Length >= 2 && !args[1].StartsWith("-")) outPath = args[1];
                    int rx = 0, ry = 0, rw = 0, rh = 0;
                    int ri = Array.IndexOf(args, "--region");
                    if (ri >= 0 && ri + 4 < args.Length) { rx = int.Parse(args[ri + 1]); ry = int.Parse(args[ri + 2]); rw = int.Parse(args[ri + 3]); rh = int.Parse(args[ri + 4]); }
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
                        using (var g = Graphics.FromImage(bmp)) { g.CopyFromScreen(rx, ry, 0, 0, new Size(rw, rh), CopyPixelOperation.SourceCopy); bmp.Save(outPath, isJpg ? ImageFormat.Jpeg : ImageFormat.Png); }
                    }
                    Console.WriteLine(Array.Exists(args, a => a == "--json") ? string.Format("{{\"path\":\"{0}\",\"width\":{1},\"height\":{2}}}", outPath.Replace("\\", "\\\\"), rw, rh) : outPath);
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
                        if (string.IsNullOrEmpty(remoteVer) || remoteVer == localVer) { if (!silent) Console.WriteLine("Up to date (" + localVer + ")."); return 0; }
                        string baseDl = "https://github.com/oandrematos/ponteiro-muse/releases/download/v" + remoteVer + "/";
                        bool wasRunning = IsRunning();
                        if (wasRunning) { try { Ipc("stop"); Thread.Sleep(400); } catch { } }
                        wc.DownloadFile(baseDl + "ponteiro-overlay.exe", Path.Combine(exeDir, "ponteiro-overlay.exe"));
                        wc.DownloadFile(baseDl + "ponteiro.exe", Path.Combine(exeDir, "ponteiro.exe.new"));
                        File.WriteAllText(verFile, remoteVer + "\n");
                        if (wasRunning) Process.Start(new ProcessStartInfo("schtasks", "/Run /TN \"PonteiroMuse\"") { CreateNoWindow = true, UseShellExecute = false });
                        if (!silent) Console.WriteLine("Updated " + localVer + " -> " + remoteVer + ".");
                    }
                }
                else { Console.Error.WriteLine("Invalid arguments for command: " + cmd); return 1; }
                return 0;
            }
            catch (Exception ex) { Console.Error.WriteLine("Error: " + ex.Message); return 1; }
        }
    }
}
