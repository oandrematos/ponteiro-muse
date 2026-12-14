using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace PonteiroMuse
{
    public class OverlayForm : Form
    {
        private const int WS_EX_LAYERED = 0x80000;
        private const int WS_EX_TRANSPARENT = 0x20;
        private const int WS_EX_TOPMOST = 0x8;
        private const int WS_EX_TOOLWINDOW = 0x80;
        private const int WS_EX_NOACTIVATE = 0x08000000;

        private const int PAD = 14;
        private const int WIN_SIZE = 54;
        private const int PORT = 47831;

        private int mx = 600;
        private int my = 400;
        private Color glowColor = ColorTranslator.FromHtml("#3B82F6");
        private float glowAlpha = 0.55f;
        private TcpListener listener;
        private System.Windows.Forms.Timer idleTimer;
        private bool isHidden = false;

        private static readonly string ConfigDir = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
            "ponteiro-muse"
        );
        private static readonly string ConfigFile = Path.Combine(ConfigDir, "config.txt");
        private static readonly string PidFile = Path.Combine(ConfigDir, "overlay.pid");

        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool UpdateLayeredWindow(
            IntPtr hwnd, IntPtr hdcDst, ref POINT pptDst, ref SIZE psize,
            IntPtr hdcSrc, ref POINT pptSrc, int crKey, ref BLENDFUNCTION pblend, int dwFlags);

        [DllImport("user32.dll")]
        private static extern IntPtr GetDC(IntPtr hWnd);

        [DllImport("user32.dll")]
        private static extern int ReleaseDC(IntPtr hWnd, IntPtr hDC);

        [DllImport("gdi32.dll")]
        private static extern IntPtr CreateCompatibleDC(IntPtr hDC);

        [DllImport("gdi32.dll")]
        private static extern bool DeleteDC(IntPtr hdc);

        [DllImport("gdi32.dll")]
        private static extern IntPtr SelectObject(IntPtr hDC, IntPtr hObject);

        [DllImport("gdi32.dll")]
        private static extern bool DeleteObject(IntPtr hObject);

        [StructLayout(LayoutKind.Sequential)]
        private struct POINT { public int X, Y; }

        [StructLayout(LayoutKind.Sequential)]
        private struct SIZE { public int cx, cy; }

        [StructLayout(LayoutKind.Sequential, Pack = 1)]
        private struct BLENDFUNCTION
        {
            public byte BlendOp;
            public byte BlendFlags;
            public byte SourceConstantAlpha;
            public byte AlphaFormat;
        }

        public OverlayForm()
        {
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            TopMost = true;
            Width = WIN_SIZE;
            Height = WIN_SIZE;
            StartPosition = FormStartPosition.Manual;
            Location = new Point(mx - PAD, my - PAD);

            LoadConfig();
            Directory.CreateDirectory(ConfigDir);
            File.WriteAllText(PidFile, System.Diagnostics.Process.GetCurrentProcess().Id.ToString());

            Load += (s, e) =>
            {
                RenderLayered();
                StartServer();
                idleTimer = new System.Windows.Forms.Timer { Interval = 15000 };
                idleTimer.Tick += (ts, te) =>
                {
                    idleTimer.Stop();
                    if (!isHidden)
                    {
                        isHidden = true;
                        Hide();
                    }
                };
                idleTimer.Start();
            };
            FormClosing += (s, e) =>
            {
                try { if (listener != null) listener.Stop(); } catch { }
                try { if (File.Exists(PidFile)) File.Delete(PidFile); } catch { }
            };
        }

        protected override CreateParams CreateParams
        {
            get
            {
                CreateParams cp = base.CreateParams;
                cp.ExStyle |= WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE;
                return cp;
            }
        }

        protected override bool ShowWithoutActivation { get { return true; } }

        private void LoadConfig()
        {
            try
            {
                if (File.Exists(ConfigFile))
                {
                    foreach (var line in File.ReadAllLines(ConfigFile))
                    {
                        var parts = line.Split(new[] { '=' }, 2);
                        if (parts.Length != 2) continue;
                        if (parts[0].Trim() == "color")
                            glowColor = ColorTranslator.FromHtml(parts[1].Trim());
                        else if (parts[0].Trim() == "alpha")
                            float.TryParse(parts[1].Trim(), System.Globalization.NumberStyles.Float,
                                System.Globalization.CultureInfo.InvariantCulture, out glowAlpha);
                    }
                }
            }
            catch { }
        }

        private void RenderLayered()
        {
            if (!IsHandleCreated) return;

            using (var bmp = new Bitmap(WIN_SIZE, WIN_SIZE, PixelFormat.Format32bppArgb))
            using (var g = Graphics.FromImage(bmp))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                g.Clear(Color.Transparent);

                // Modern Codex-style arrow with blue contour glow
                PointF[] arrow = new PointF[]
                {
                    new PointF(PAD + 0.0f, PAD + 0.0f),
                    new PointF(PAD + 0.0f, PAD + 22.0f),
                    new PointF(PAD + 5.4f, PAD + 17.0f),
                    new PointF(PAD + 9.4f, PAD + 25.5f),
                    new PointF(PAD + 12.2f, PAD + 24.2f),
                    new PointF(PAD + 8.2f, PAD + 15.7f),
                    new PointF(PAD + 15.4f, PAD + 15.7f)
                };

                using (var path = new GraphicsPath())
                {
                    path.AddPolygon(arrow);
                    float[] widths = { 9.0f, 5.5f, 2.6f };
                    float[] alphas = { glowAlpha * 0.08f, glowAlpha * 0.16f, glowAlpha * 0.30f };
                    for (int i = 0; i < 3; i++)
                    {
                        int a = Math.Max(0, Math.Min(255, (int)(alphas[i] * 255)));
                        using (var pen = new Pen(Color.FromArgb(a, glowColor), widths[i]) { LineJoin = LineJoin.Round })
                            g.DrawPath(pen, path);
                    }

                    using (var bodyBrush = new LinearGradientBrush(
                        new PointF(PAD, PAD), new PointF(PAD + 15f, PAD + 25f),
                        Color.FromArgb(245, 30, 41, 59), Color.FromArgb(245, 13, 18, 30)))
                    using (var borderPen = new Pen(Color.FromArgb(240, 255, 255, 255), 1.3f) { LineJoin = LineJoin.Round })
                    {
                        g.FillPath(bodyBrush, path);
                        g.DrawPath(borderPen, path);
                    }
                }

                IntPtr screenDc = GetDC(IntPtr.Zero);
                IntPtr memDc = CreateCompatibleDC(screenDc);
                IntPtr hBitmap = bmp.GetHbitmap(Color.FromArgb(0));
                IntPtr oldBitmap = SelectObject(memDc, hBitmap);

                try
                {
                    POINT topPos = new POINT { X = mx - PAD, Y = my - PAD };
                    SIZE size = new SIZE { cx = WIN_SIZE, cy = WIN_SIZE };
                    POINT srcPos = new POINT { X = 0, Y = 0 };
                    BLENDFUNCTION blend = new BLENDFUNCTION
                    {
                        BlendOp = 0,
                        BlendFlags = 0,
                        SourceConstantAlpha = 255,
                        AlphaFormat = 1
                    };
                    UpdateLayeredWindow(Handle, screenDc, ref topPos, ref size, memDc, ref srcPos, 0, ref blend, 2);
                }
                finally
                {
                    SelectObject(memDc, oldBitmap);
                    DeleteObject(hBitmap);
                    DeleteDC(memDc);
                    ReleaseDC(IntPtr.Zero, screenDc);
                }
            }
        }

        private void StartServer()
        {
            listener = new TcpListener(IPAddress.Loopback, PORT);
            listener.Start();
            var t = new Thread(() =>
            {
                while (true)
                {
                    try
                    {
                        using (var client = listener.AcceptTcpClient())
                        using (var stream = client.GetStream())
                        using (var reader = new StreamReader(stream, Encoding.UTF8))
                        using (var writer = new StreamWriter(stream, Encoding.UTF8) { AutoFlush = true })
                        {
                            string line = reader.ReadLine();
                            if (string.IsNullOrEmpty(line)) continue;
                            var parts = line.Trim().Split(' ');
                            string cmd = parts[0].ToLowerInvariant();

                            if (cmd == "move" && parts.Length >= 3)
                            {
                                int nx = int.Parse(parts[1]);
                                int ny = int.Parse(parts[2]);
                                BeginInvoke((Action)(() =>
                                {
                                    mx = nx;
                                    my = ny;
                                    if (isHidden)
                                    {
                                        isHidden = false;
                                        Show();
                                    }
                                    if (idleTimer != null)
                                    {
                                        idleTimer.Stop();
                                        idleTimer.Start();
                                    }
                                    RenderLayered();
                                }));
                                writer.WriteLine("OK");
                            }
                            else if (cmd == "pos")
                            {
                                writer.WriteLine(mx + " " + my);
                            }
                            else if (cmd == "reload")
                            {
                                BeginInvoke((Action)(() =>
                                {
                                    LoadConfig();
                                    RenderLayered();
                                }));
                                writer.WriteLine("OK");
                            }
                            else if (cmd == "stop")
                            {
                                writer.WriteLine("OK");
                                BeginInvoke((Action)(() => Close()));
                                break;
                            }
                            else if (cmd == "shot" && parts.Length >= 7)
                            {
                                string outPath = Encoding.UTF8.GetString(Convert.FromBase64String(parts[1]));
                                int rx = int.Parse(parts[2]), ry = int.Parse(parts[3]);
                                int rw = int.Parse(parts[4]), rh = int.Parse(parts[5]);
                                string fmt = parts[6].ToLowerInvariant();
                                if (rw <= 0 || rh <= 0)
                                {
                                    rw = Screen.PrimaryScreen.Bounds.Width;
                                    rh = Screen.PrimaryScreen.Bounds.Height;
                                }
                                using (var bmp = new Bitmap(rw, rh, PixelFormat.Format32bppArgb))
                                using (var g = Graphics.FromImage(bmp))
                                {
                                    g.CopyFromScreen(rx, ry, 0, 0, new Size(rw, rh), CopyPixelOperation.SourceCopy);
                                    bmp.Save(outPath, fmt == "jpeg" ? ImageFormat.Jpeg : ImageFormat.Png);
                                }
                                writer.WriteLine("OK " + rw + " " + rh);
                            }
                            else
                            {
                                writer.WriteLine("ERR");
                            }
                        }
                    }
                    catch { break; }
                }
            }) { IsBackground = true };
            t.Start();
        }

        [STAThread]
        public static void Main()
        {
            Application.EnableVisualStyles();
            Application.Run(new OverlayForm());
        }
    }
}
