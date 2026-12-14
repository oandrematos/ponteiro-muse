using System;
using System.Collections.Generic;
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

        private const int PAD = 38;
        private const int WIN_SIZE = 116;
        private const int PORT = 47831;

        private int mx = 600;
        private int my = 400;
        private string styleName = "codex-black";
        private Color glowColor = ColorTranslator.FromHtml("#3B82F6");
        private float glowAlpha = 0.85f;
        private float glowStrength = 0.75f;
        private float baseSize = 26f;
        private bool animations = true;

        private Bitmap customCursorBmp = null;
        private int customHotX = 0;
        private int customHotY = 0;
        private int customVisH = 32;

        private TcpListener listener;
        private System.Windows.Forms.Timer idleCheckTimer;
        private System.Windows.Forms.Timer animTimer;

        private DateTime lastActivity = DateTime.UtcNow;
        private float opacity = 1.0f;
        private string fadeMode = null;
        private DateTime fadeStart;

        private float tiltDeg = 0f;
        private float tiltTarget = 0f;
        private DateTime lastMoveTime = DateTime.MinValue;

        private DateTime pressStart = DateTime.MinValue;
        private DateTime scrollPulseStart = DateTime.MinValue;
        private int scrollDir = 1;

        private class Ripple
        {
            public DateTime Start;
            public double Dur;
            public float R0, R1;
            public Color Col;
            public bool DoubleRing;
        }
        private readonly List<Ripple> ripples = new List<Ripple>();

        private static readonly string ConfigDir = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
            "ponteiro-muse"
        );
        private static readonly string ConfigFile = Path.Combine(ConfigDir, "config.txt");
        private static readonly string PidFile = Path.Combine(ConfigDir, "overlay.pid");

        [DllImport("user32.dll")]
        private static extern bool SetProcessDPIAware();

        [DllImport("user32.dll")]
        private static extern bool GetCursorPos(out POINT lpPoint);

        [DllImport("user32.dll")]
        private static extern bool SetCursorPos(int X, int Y);

        [DllImport("user32.dll")]
        private static extern void mouse_event(uint dwFlags, int dx, int dy, int dwData, UIntPtr dwExtraInfo);

        [DllImport("user32.dll")]
        private static extern IntPtr GetForegroundWindow();

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);

        [DllImport("user32.dll")]
        private static extern IntPtr WindowFromPoint(POINT Point);

        [DllImport("user32.dll")]
        private static extern IntPtr GetAncestor(IntPtr hwnd, uint gaFlags);

        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool UpdateLayeredWindow(
            IntPtr hwnd, IntPtr hdcDst, ref POINT pptDst, ref SIZE psize,
            IntPtr hdcSrc, ref POINT pptSrc, int crKey, ref BLENDFUNCTION pblend, int dwFlags);

        [DllImport("user32.dll")]
        private static extern IntPtr GetDC(IntPtr hWnd);

        [DllImport("user32.dll")]
        private static extern int ReleaseDC(IntPtr hWnd, IntPtr hDC);

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern IntPtr LoadImage(IntPtr hInst, string lpszName, uint uType, int cxDesired, int cyDesired, uint fuLoad);

        [DllImport("user32.dll")]
        private static extern bool DestroyIcon(IntPtr hIcon);

        [DllImport("user32.dll")]
        private static extern bool DrawIconEx(IntPtr hdc, int xLeft, int yTop, IntPtr hIcon, int cxWidth, int cyHeight, int istepIfAniCur, IntPtr hbrFlickerFreeDraw, int diFlags);

        [DllImport("user32.dll")]
        private static extern bool GetIconInfo(IntPtr hIcon, out ICONINFO piconinfo);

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

        [StructLayout(LayoutKind.Sequential)]
        private struct ICONINFO
        {
            public bool fIcon;
            public int xHotspot;
            public int yHotspot;
            public IntPtr hbmMask;
            public IntPtr hbmColor;
        }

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

            animTimer = new System.Windows.Forms.Timer { Interval = 16 };
            animTimer.Tick += OnAnimTick;

            idleCheckTimer = new System.Windows.Forms.Timer { Interval = 1000 };
            idleCheckTimer.Tick += (s, e) =>
            {
                if ((DateTime.UtcNow - lastActivity).TotalSeconds > 15.0 && Visible && fadeMode != "out")
                {
                    if (animations)
                    {
                        fadeMode = "out";
                        fadeStart = DateTime.UtcNow;
                        EnsureAnimLoop();
                    }
                    else
                    {
                        Hide();
                    }
                }
            };

            Load += (s, e) =>
            {
                RenderLayered();
                StartServer();
                idleCheckTimer.Start();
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

        private float EffectiveSize()
        {
            int sh = Screen.PrimaryScreen.Bounds.Height;
            if (sh > 1200)
                return baseSize * Math.Min(1.35f, Math.Max(1.0f, sh / 1440.0f));
            return baseSize;
        }

        private void LoadCustomCursor()
        {
            if (customCursorBmp != null) { customCursorBmp.Dispose(); customCursorBmp = null; }
            if (styleName == "codex-black" || styleName == "codex-white") return;

            string curPath = Path.Combine(@"C:\Windows\Cursors", styleName);
            if (!File.Exists(curPath)) return;

            IntPtr hCur = LoadImage(IntPtr.Zero, curPath, 2 /*IMAGE_CURSOR*/, 0, 0, 0x0010 /*LR_LOADFROMFILE*/);
            if (hCur == IntPtr.Zero) return;
            try
            {
                ICONINFO ii;
                if (GetIconInfo(hCur, out ii))
                {
                    customHotX = ii.xHotspot;
                    customHotY = ii.yHotspot;
                    if (ii.hbmMask != IntPtr.Zero) DeleteObject(ii.hbmMask);
                    if (ii.hbmColor != IntPtr.Zero) DeleteObject(ii.hbmColor);
                }
                else { customHotX = 0; customHotY = 0; }

                int sz = 64;
                var bmp = new Bitmap(sz, sz, PixelFormat.Format32bppArgb);
                using (var g = Graphics.FromImage(bmp))
                {
                    g.Clear(Color.Transparent);
                    IntPtr hdc = g.GetHdc();
                    DrawIconEx(hdc, 0, 0, hCur, sz, sz, 0, IntPtr.Zero, 3 /*DI_NORMAL*/);
                    g.ReleaseHdc(hdc);
                }

                int minY = sz, maxY = 0;
                for (int yy = 0; yy < sz; yy++)
                    for (int xx = 0; xx < sz; xx++)
                        if (bmp.GetPixel(xx, yy).A > 20) { if (yy < minY) minY = yy; if (yy > maxY) maxY = yy; }
                customVisH = (maxY >= minY) ? Math.Max(16, maxY - minY + 1) : 32;
                // Scale hotspot proportionally if cursor was drawn at 64px from 32px
                customHotX = (int)Math.Round(customHotX * (sz / 32.0));
                customHotY = (int)Math.Round(customHotY * (sz / 32.0));
                customCursorBmp = bmp;
            }
            finally { DestroyIcon(hCur); }
        }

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
                        string k = parts[0].Trim().ToLowerInvariant();
                        string v = parts[1].Trim();
                        if (k == "style") styleName = v;
                        else if (k == "color") glowColor = ColorTranslator.FromHtml(v);
                        else if (k == "alpha") float.TryParse(v, System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out glowAlpha);
                        else if (k == "glow") float.TryParse(v, System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out glowStrength);
                        else if (k == "size") float.TryParse(v, System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out baseSize);
                        else if (k == "animations") animations = (v.ToLowerInvariant() == "true" || v == "1");
                    }
                }
            }
            catch { }
            LoadCustomCursor();
        }

        private void EnsureAnimLoop()
        {
            if (!animTimer.Enabled) animTimer.Start();
        }

        private void WakeUp()
        {
            lastActivity = DateTime.UtcNow;
            if (!Visible)
            {
                opacity = animations ? 0.0f : 1.0f;
                Show();
                if (animations)
                {
                    fadeMode = "in";
                    fadeStart = DateTime.UtcNow;
                    EnsureAnimLoop();
                }
            }
            else if (fadeMode == "out")
            {
                fadeMode = "in";
                fadeStart = DateTime.UtcNow;
                EnsureAnimLoop();
            }
        }

        private void OnAnimTick(object sender, EventArgs e)
        {
            DateTime now = DateTime.UtcNow;
            bool keep = false;

            if (fadeMode == "in")
            {
                float t = Math.Min(1.0f, (float)((now - fadeStart).TotalSeconds / 0.15));
                opacity = t;
                if (t >= 1.0f) fadeMode = null;
                else keep = true;
            }
            else if (fadeMode == "out")
            {
                float t = Math.Min(1.0f, (float)((now - fadeStart).TotalSeconds / 0.25));
                opacity = 1.0f - t;
                if (t >= 1.0f)
                {
                    fadeMode = null;
                    Hide();
                    animTimer.Stop();
                    return;
                }
                keep = true;
            }

            if ((now - lastMoveTime).TotalSeconds > 0.08) tiltTarget = 0f;
            tiltDeg += (tiltTarget - tiltDeg) * 0.28f;
            if (Math.Abs(tiltDeg) > 0.12f || Math.Abs(tiltTarget) > 0.12f) keep = true;
            else tiltDeg = 0f;

            if (pressStart != DateTime.MinValue && (now - pressStart).TotalSeconds < 0.25) keep = true;
            if (scrollPulseStart != DateTime.MinValue && (now - scrollPulseStart).TotalSeconds < 0.25) keep = true;

            ripples.RemoveAll(rp => (now - rp.Start).TotalSeconds >= rp.Dur);
            if (ripples.Count > 0) keep = true;

            RenderLayered();
            if (!keep) animTimer.Stop();
        }

        private GraphicsPath BuildModernArrow(float size)
        {
            float s = size / 34.0f;
            var path = new GraphicsPath();
            path.AddBezier(0.0f * s, 3.0f * s, 0.0f * s, 0.6f * s, 2.2f * s, -0.4f * s, 4.2f * s, 0.9f * s);
            path.AddLine(4.2f * s, 0.9f * s, 25.5f * s, 17.5f * s);
            path.AddBezier(25.5f * s, 17.5f * s, 27.6f * s, 19.1f * s, 26.8f * s, 21.6f * s, 24.2f * s, 21.7f * s);
            path.AddLine(24.2f * s, 21.7f * s, 15.0f * s, 22.1f * s);
            path.AddLine(15.0f * s, 22.1f * s, 7.6f * s, 29.6f * s);
            path.AddBezier(7.6f * s, 29.6f * s, 5.6f * s, 31.6f * s, 2.4f * s, 31.8f * s, 1.2f * s, 29.9f * s);
            path.AddBezier(1.2f * s, 29.9f * s, 0.4f * s, 28.6f * s, 0.0f * s, 27.0f * s, 0.0f * s, 25.0f * s);
            path.AddLine(0.0f * s, 25.0f * s, 0.0f * s, 3.0f * s);
            path.CloseFigure();
            return path;
        }

        private void RenderLayered()
        {
            if (!IsHandleCreated) return;

            using (var bmp = new Bitmap(WIN_SIZE, WIN_SIZE, PixelFormat.Format32bppArgb))
            using (var g = Graphics.FromImage(bmp))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                g.Clear(Color.Transparent);

                if (opacity > 0.01f)
                {
                    DateTime now = DateTime.UtcNow;
                    float size = EffectiveSize();

                    // 1. Click ripples
                    foreach (var rp in ripples)
                    {
                        double dt = (now - rp.Start).TotalSeconds;
                        if (dt < 0 || dt >= rp.Dur) continue;
                        float p = (float)(dt / rp.Dur);
                        float ease = 1.0f - (float)Math.Pow(1.0 - p, 3);
                        float rad = rp.R0 + (rp.R1 - rp.R0) * ease;
                        int ra = Math.Max(0, Math.Min(255, (int)(0.52f * (1.0f - p) * opacity * 255)));
                        using (var pen = new Pen(Color.FromArgb(ra, rp.Col), 2.2f * (1.0f - 0.5f * p)))
                            g.DrawEllipse(pen, PAD - rad, PAD - rad, rad * 2, rad * 2);
                        if (rp.DoubleRing && rad > 9.0f)
                        {
                            float r2 = rad * 0.65f;
                            using (var pen2 = new Pen(Color.FromArgb((int)(ra * 0.8f), rp.Col), 1.6f))
                                g.DrawEllipse(pen2, PAD - r2, PAD - r2, r2 * 2, r2 * 2);
                        }
                    }

                    if (scrollPulseStart != DateTime.MinValue)
                    {
                        double sdt = (now - scrollPulseStart).TotalSeconds;
                        if (sdt < 0.25)
                        {
                            float sp = (float)(sdt / 0.25);
                            float syOff = scrollDir * 10.0f * sp;
                            int sa = Math.Max(0, Math.Min(255, (int)(0.55f * (1.0f - sp) * opacity * 255)));
                            using (var b = new SolidBrush(Color.FromArgb(sa, glowColor)))
                                g.FillEllipse(b, PAD + 1.0f, PAD + 1.0f + syOff, 6.4f, 6.4f);
                        }
                    }

                    float scale = 1.0f;
                    if (pressStart != DateTime.MinValue)
                    {
                        double pdt = (now - pressStart).TotalSeconds;
                        if (pdt < 0.09) scale = 1.0f - 0.08f * (float)(pdt / 0.09);
                        else if (pdt < 0.23)
                        {
                            float t = (float)((pdt - 0.09) / 0.14);
                            scale = 0.92f + 0.08f * (1.0f - (1.0f - t) * (1.0f - t));
                        }
                    }

                    if (customCursorBmp != null)
                    {
                        float cScale = size / (float)customVisH;
                        float gs = Math.Max(0f, Math.Min(1f, glowStrength)) * opacity;
                        var stC = g.Save();
                        g.TranslateTransform(PAD, PAD);
                        g.RotateTransform(tiltDeg);
                        g.ScaleTransform(scale, scale);

                        if (gs > 0.01f)
                        {
                            float[] rrs = { 5.5f, 3.2f, 1.6f };
                            float[] ras = { 0.05f, 0.09f, 0.16f };
                            for (int ri = 0; ri < 3; ri++)
                            {
                                using (var ia = new ImageAttributes())
                                {
                                    float[][] cm = {
                                        new float[] {0, 0, 0, 0, 0},
                                        new float[] {0, 0, 0, 0, 0},
                                        new float[] {0, 0, 0, 0, 0},
                                        new float[] {0, 0, 0, ras[ri] * gs, 0},
                                        new float[] {glowColor.R/255f, glowColor.G/255f, glowColor.B/255f, 0, 1}
                                    };
                                    ia.SetColorMatrix(new ColorMatrix(cm));
                                    for (int ai = 0; ai < 8; ai++)
                                    {
                                        double ang = ai * (Math.PI / 4.0);
                                        float ox = (float)(Math.Cos(ang) * rrs[ri]);
                                        float oy = (float)(Math.Sin(ang) * rrs[ri]);
                                        var dest = new RectangleF(ox - customHotX * cScale, oy - customHotY * cScale, customCursorBmp.Width * cScale, customCursorBmp.Height * cScale);
                                        g.DrawImage(customCursorBmp, new PointF[] { new PointF(dest.X, dest.Y), new PointF(dest.Right, dest.Y), new PointF(dest.X, dest.Bottom) },
                                            new RectangleF(0, 0, customCursorBmp.Width, customCursorBmp.Height), GraphicsUnit.Pixel, ia);
                                    }
                                }
                            }
                        }

                        var destMain = new RectangleF(-customHotX * cScale, -customHotY * cScale, customCursorBmp.Width * cScale, customCursorBmp.Height * cScale);
                        g.DrawImage(customCursorBmp, destMain);
                        g.Restore(stC);
                    }
                    else
                    {
                        using (var arrowPath = BuildModernArrow(size))
                        {
                            var stShadow = g.Save();
                            g.TranslateTransform(PAD, PAD + 4.0f);
                            g.RotateTransform(tiltDeg);
                            g.ScaleTransform(scale, scale);
                            float[] sw = { 7.0f, 4.5f, 2.2f };
                            float[] sa = { 0.05f, 0.09f, 0.16f };
                            for (int i = 0; i < 3; i++)
                            {
                                int a = Math.Max(0, Math.Min(255, (int)(sa[i] * opacity * 255)));
                                using (var pen = new Pen(Color.FromArgb(a, 0, 0, 0), sw[i]) { LineJoin = LineJoin.Round })
                                    g.DrawPath(pen, arrowPath);
                            }
                            using (var sb = new SolidBrush(Color.FromArgb(Math.Max(0, Math.Min(255, (int)(0.22f * opacity * 255))), 0, 0, 0)))
                                g.FillPath(sb, arrowPath);
                            g.Restore(stShadow);

                            var stBody = g.Save();
                            g.TranslateTransform(PAD, PAD);
                            g.RotateTransform(tiltDeg);
                            g.ScaleTransform(scale, scale);

                            float gs = Math.Max(0f, Math.Min(1f, glowStrength)) * opacity;
                            if (gs > 0.01f)
                            {
                                float[] gw = { 20f, 16f, 12.5f, 9.5f, 6.8f, 4.4f, 2.4f };
                                float[] ga = { 0.025f, 0.040f, 0.065f, 0.095f, 0.140f, 0.200f, 0.280f };
                                for (int i = 0; i < gw.Length; i++)
                                {
                                    int a = Math.Max(0, Math.Min(255, (int)(ga[i] * gs * 255)));
                                    using (var pen = new Pen(Color.FromArgb(a, glowColor), gw[i]) { LineJoin = LineJoin.Round })
                                        g.DrawPath(pen, arrowPath);
                                }
                            }

                            int bodyA = Math.Max(0, Math.Min(255, (int)(0.98f * opacity * 255)));
                            if (styleName == "codex-white")
                            {
                                using (var bodyBrush = new LinearGradientBrush(new PointF(0, 0), new PointF(0, size),
                                    Color.FromArgb(bodyA, 255, 255, 255), Color.FromArgb(bodyA, 232, 238, 247)))
                                using (var borderPen = new Pen(Color.FromArgb(Math.Max(0, Math.Min(255, (int)(0.88f * opacity * 255))), 15, 23, 42), 1.25f) { LineJoin = LineJoin.Round })
                                {
                                    g.FillPath(bodyBrush, arrowPath);
                                    g.DrawPath(borderPen, arrowPath);
                                }
                            }
                            else
                            {
                                using (var bodyBrush = new LinearGradientBrush(new PointF(0, 0), new PointF(0, size),
                                    Color.FromArgb(bodyA, 26, 26, 30), Color.FromArgb(bodyA, 0, 0, 0)))
                                using (var borderPen = new Pen(Color.FromArgb(Math.Max(0, Math.Min(255, (int)(0.92f * opacity * 255))), 255, 255, 255), 1.5f) { LineJoin = LineJoin.Round })
                                {
                                    g.FillPath(bodyBrush, arrowPath);
                                    g.DrawPath(borderPen, arrowPath);
                                }
                            }
                            g.Restore(stBody);
                        }
                    }
                }

                IntPtr screenDc = GetDC(IntPtr.Zero);
                IntPtr memDc = CreateCompatibleDC(screenDc);
                IntPtr hBitmap = bmp.GetHbitmap(Color.FromArgb(0));
                IntPtr oldBitmap = SelectObject(memDc, hBitmap);

                try
                {
                    POINT topPos = new POINT { X = mx - PAD, Y = my - PAD };
                    SIZE winSz = new SIZE { cx = WIN_SIZE, cy = WIN_SIZE };
                    POINT srcPos = new POINT { X = 0, Y = 0 };
                    BLENDFUNCTION blend = new BLENDFUNCTION { BlendOp = 0, BlendFlags = 0, SourceConstantAlpha = 255, AlphaFormat = 1 };
                    UpdateLayeredWindow(Handle, screenDc, ref topPos, ref winSz, memDc, ref srcPos, 0, ref blend, 2);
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
                                int nx = int.Parse(parts[1]), ny = int.Parse(parts[2]);
                                BeginInvoke((Action)(() =>
                                {
                                    int dx = nx - mx, dy = ny - my;
                                    mx = nx; my = ny;
                                    WakeUp();
                                    if (animations && (Math.Abs(dx) + Math.Abs(dy) > 1))
                                    {
                                        tiltTarget = Math.Max(-8.0f, Math.Min(8.0f, dx * 0.25f));
                                        lastMoveTime = DateTime.UtcNow;
                                        EnsureAnimLoop();
                                    }
                                    RenderLayered();
                                }));
                                writer.WriteLine("OK");
                            }
                            else if (cmd == "click")
                            {
                                string kind = parts.Length >= 2 ? parts[1].ToLowerInvariant() : "left";
                                BeginInvoke((Action)(() =>
                                {
                                    WakeUp();
                                    if (animations)
                                    {
                                        DateTime now = DateTime.UtcNow;
                                        pressStart = now;
                                        if (kind == "double")
                                        {
                                            ripples.Add(new Ripple { Start = now, Dur = 0.35, R0 = 6f, R1 = 26f, Col = glowColor, DoubleRing = false });
                                            ripples.Add(new Ripple { Start = now.AddMilliseconds(110), Dur = 0.35, R0 = 6f, R1 = 28f, Col = glowColor, DoubleRing = false });
                                        }
                                        else if (kind == "right")
                                            ripples.Add(new Ripple { Start = now, Dur = 0.38, R0 = 6f, R1 = 26f, Col = Color.FromArgb(168, 85, 247), DoubleRing = true });
                                        else
                                            ripples.Add(new Ripple { Start = now, Dur = 0.35, R0 = 6f, R1 = 26f, Col = glowColor, DoubleRing = false });
                                        EnsureAnimLoop();
                                    }
                                }));
                                writer.WriteLine("OK");
                            }
                            else if (cmd == "scroll")
                            {
                                string dir = parts.Length >= 2 ? parts[1].ToLowerInvariant() : "down";
                                BeginInvoke((Action)(() =>
                                {
                                    WakeUp();
                                    if (animations)
                                    {
                                        scrollPulseStart = DateTime.UtcNow;
                                        scrollDir = dir == "up" ? -1 : 1;
                                        EnsureAnimLoop();
                                    }
                                }));
                                writer.WriteLine("OK");
                            }
                            else if (cmd == "doclick" && parts.Length >= 4)
                            {
                                string btn = parts[1].ToLowerInvariant();
                                int cx = int.Parse(parts[2]), cy = int.Parse(parts[3]);
                                BeginInvoke((Action)(() =>
                                {
                                    WakeUp();
                                    POINT orig; GetCursorPos(out orig);
                                    try
                                    {
                                        SetCursorPos(cx, cy);
                                        Thread.Sleep(25);
                                        if (btn == "right") { mouse_event(0x0008, 0, 0, 0, UIntPtr.Zero); Thread.Sleep(25); mouse_event(0x0010, 0, 0, 0, UIntPtr.Zero); }
                                        else if (btn == "middle") { mouse_event(0x0020, 0, 0, 0, UIntPtr.Zero); Thread.Sleep(25); mouse_event(0x0040, 0, 0, 0, UIntPtr.Zero); }
                                        else { mouse_event(0x0002, 0, 0, 0, UIntPtr.Zero); Thread.Sleep(25); mouse_event(0x0004, 0, 0, 0, UIntPtr.Zero); }
                                        Thread.Sleep(25);
                                    }
                                    finally { SetCursorPos(orig.X, orig.Y); }
                                }));
                                writer.WriteLine("OK");
                            }
                            else if (cmd == "dodblclick" && parts.Length >= 3)
                            {
                                int cx = int.Parse(parts[1]), cy = int.Parse(parts[2]);
                                BeginInvoke((Action)(() =>
                                {
                                    WakeUp();
                                    POINT orig; GetCursorPos(out orig);
                                    try
                                    {
                                        SetCursorPos(cx, cy); Thread.Sleep(25);
                                        mouse_event(0x0002, 0, 0, 0, UIntPtr.Zero); Thread.Sleep(20); mouse_event(0x0004, 0, 0, 0, UIntPtr.Zero);
                                        Thread.Sleep(60);
                                        mouse_event(0x0002, 0, 0, 0, UIntPtr.Zero); Thread.Sleep(20); mouse_event(0x0004, 0, 0, 0, UIntPtr.Zero);
                                        Thread.Sleep(25);
                                    }
                                    finally { SetCursorPos(orig.X, orig.Y); }
                                }));
                                writer.WriteLine("OK");
                            }
                            else if (cmd == "doscroll" && parts.Length >= 5)
                            {
                                string dir = parts[1].ToLowerInvariant();
                                int amt = int.Parse(parts[2]), cx = int.Parse(parts[3]), cy = int.Parse(parts[4]);
                                BeginInvoke((Action)(() =>
                                {
                                    WakeUp();
                                    POINT orig; GetCursorPos(out orig);
                                    try
                                    {
                                        SetCursorPos(cx, cy); Thread.Sleep(25);
                                        for (int i = 0; i < amt; i++)
                                        {
                                            if (dir == "up") mouse_event(0x0800, 0, 0, 120, UIntPtr.Zero);
                                            else if (dir == "down") mouse_event(0x0800, 0, 0, -120, UIntPtr.Zero);
                                            else if (dir == "right") mouse_event(0x01000, 0, 0, 120, UIntPtr.Zero);
                                            else if (dir == "left") mouse_event(0x01000, 0, 0, -120, UIntPtr.Zero);
                                            Thread.Sleep(30);
                                        }
                                    }
                                    finally { SetCursorPos(orig.X, orig.Y); }
                                }));
                                writer.WriteLine("OK");
                            }
                            else if (cmd == "pos") { writer.WriteLine(mx + " " + my); }
                            else if (cmd == "syspos") { POINT p; GetCursorPos(out p); writer.WriteLine(p.X + " " + p.Y); }
                            else if (cmd == "wininfo")
                            {
                                var sb = new StringBuilder(512);
                                IntPtr fw = IntPtr.Zero;
                                if (parts.Length >= 3)
                                {
                                    int wx, wy;
                                    if (int.TryParse(parts[1], out wx) && int.TryParse(parts[2], out wy))
                                    {
                                        IntPtr ptWin = WindowFromPoint(new POINT { X = wx, Y = wy });
                                        if (ptWin != IntPtr.Zero) fw = GetAncestor(ptWin, 2 /*GA_ROOT*/);
                                        if (fw == IntPtr.Zero) fw = ptWin;
                                    }
                                }
                                if (fw == IntPtr.Zero) fw = GetForegroundWindow();
                                if (fw != IntPtr.Zero) GetWindowText(fw, sb, sb.Capacity);
                                writer.WriteLine(sb.ToString().Replace("\r", " ").Replace("\n", " "));
                            }
                            else if (cmd == "reload") { BeginInvoke((Action)(() => { LoadConfig(); RenderLayered(); })); writer.WriteLine("OK"); }
                            else if (cmd == "hide") { BeginInvoke((Action)(() => { Hide(); })); writer.WriteLine("OK"); }
                            else if (cmd == "stop") { writer.WriteLine("OK"); BeginInvoke((Action)(() => Close())); break; }
                            else if (cmd == "shot" && parts.Length >= 7)
                            {
                                string outPath = Encoding.UTF8.GetString(Convert.FromBase64String(parts[1]));
                                int rx = int.Parse(parts[2]), ry = int.Parse(parts[3]);
                                int rw = int.Parse(parts[4]), rh = int.Parse(parts[5]);
                                string fmt = parts[6].ToLowerInvariant();
                                if (rw <= 0 || rh <= 0) { rw = Screen.PrimaryScreen.Bounds.Width; rh = Screen.PrimaryScreen.Bounds.Height; }
                                using (var bmp = new Bitmap(rw, rh, PixelFormat.Format32bppArgb))
                                using (var g = Graphics.FromImage(bmp))
                                {
                                    g.CopyFromScreen(rx, ry, 0, 0, new Size(rw, rh), CopyPixelOperation.SourceCopy);
                                    bmp.Save(outPath, fmt == "jpeg" ? ImageFormat.Jpeg : ImageFormat.Png);
                                }
                                writer.WriteLine("OK " + rw + " " + rh);
                            }
                            else { writer.WriteLine("ERR"); }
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
            SetProcessDPIAware();
            Application.EnableVisualStyles();
            Application.Run(new OverlayForm());
        }
    }
}
