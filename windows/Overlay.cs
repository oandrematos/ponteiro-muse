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

        private const int ARROW_PAD = 38;
        private const int ARROW_WIN = 116;
        private const int CHAR_PAD = 140;
        private const int CHAR_WIN = 280;
        private const int PORT = 47831;

        private int mx = 600;
        private int my = 400;
        private string styleName = "invincible-2d";
        private Color glowColor = ColorTranslator.FromHtml("#3B82F6");
        private float glowAlpha = 0.85f;
        private float glowStrength = 0.75f;
        private float baseSize = 115f;
        private bool animations = true;
        private bool permanent = true;
        private bool cursorPhysics = true;
        private bool paused = false;

        private Bitmap customCursorBmp = null;
        private int customHotX = 0;
        private int customHotY = 0;
        private int customVisH = 32;

        // Invincible-2D sprite cache & physics state
        private readonly Dictionary<string, Bitmap> charRaw = new Dictionary<string, Bitmap>();
        private readonly Dictionary<string, Bitmap> charScaled = new Dictionary<string, Bitmap>();
        private float charScaledForSize = -1f;
        private readonly Dictionary<string, PointF> charHotspots = new Dictionary<string, PointF>
        {
            { "fly", new PointF(0.82f, 0.34f) },
            { "idle", new PointF(0.52f, 0.92f) },
            { "stand", new PointF(0.52f, 0.92f) },
            { "walk", new PointF(0.54f, 0.95f) },
            { "sit", new PointF(0.55f, 0.72f) },
            { "hang", new PointF(0.52f, 0.08f) },
            { "climb", new PointF(0.62f, 0.50f) },
            { "punch", new PointF(0.92f, 0.34f) },
            { "touch", new PointF(0.90f, 0.32f) },
            { "sleep", new PointF(0.50f, 0.88f) },
            { "land", new PointF(0.54f, 0.94f) },
            { "jump", new PointF(0.52f, 0.85f) },
            { "wave", new PointF(0.52f, 0.92f) },
            { "hero_pose", new PointF(0.52f, 0.92f) },
            { "dash", new PointF(0.86f, 0.36f) },
            { "dodge", new PointF(0.52f, 0.60f) },
            { "hit", new PointF(0.50f, 0.55f) },
            { "dizzy", new PointF(0.50f, 0.92f) },
            { "angry", new PointF(0.50f, 0.92f) },
            { "chase", new PointF(0.65f, 0.50f) },
            { "laugh", new PointF(0.50f, 0.92f) },
            { "curious", new PointF(0.55f, 0.92f) },
            { "happy", new PointF(0.50f, 0.92f) },
            { "fall_panic", new PointF(0.50f, 0.55f) },
            { "peek", new PointF(0.12f, 0.55f) },
            { "lean", new PointF(0.24f, 0.92f) },
            { "yawn", new PointF(0.50f, 0.92f) },
            { "grab_cursor", new PointF(0.85f, 0.45f) },
            { "read", new PointF(0.50f, 0.92f) },
            { "cheer", new PointF(0.50f, 0.92f) },
            { "shrug", new PointF(0.50f, 0.92f) },
            { "salute", new PointF(0.50f, 0.92f) },
        };

        private float fx = 600f, fy = 400f;
        private float vx = 0f, vy = 0f;
        private int facing = 1;
        private DateTime physLastTime = DateTime.UtcNow;
        private bool autoActive = false;
        private string autoPose = "idle";
        private string autoNextPose = null;
        private string autoLastKind = "";
        private DateTime autoStart = DateTime.UtcNow;
        private double autoDur = 2.0;
        private DateTime autoPauseUntil = DateTime.MinValue;
        private int autoSx = 600, autoSy = 400, autoTx = 600, autoTy = 400;
        private IntPtr autoWinHwnd = IntPtr.Zero;
        private RECT autoWinRect;
        private bool hasAutoWinRect = false;
        private DateTime lastWinPoll = DateTime.MinValue;

        private int lastUserMx = -1, lastUserMy = -1;
        private DateTime lastMousePoll = DateTime.MinValue;
        private DateTime hitCooldownUntil = DateTime.MinValue;
        private DateTime dodgeCooldownUntil = DateTime.MinValue;
        private DateTime waveCooldownUntil = DateTime.MinValue;
        private int anger = 0;

        private bool flungActive = false;
        private float flungX = 0f, flungY = 0f, flungVx = 0f, flungVy = 0f;
        private DateTime flungUntil = DateTime.MinValue;

        private readonly Random rng = new Random();
        private readonly List<WinPlatform> cachedPlatforms = new List<WinPlatform>();
        private DateTime lastPlatRefresh = DateTime.MinValue;

        private struct WinPlatform
        {
            public IntPtr Hwnd;
            public int X1, X2, Y, H;
        }

        private NotifyIcon trayIcon;
        private ToolStripMenuItem pauseMenuItem;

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
        private string pressKind = "left";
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

        [DllImport("user32.dll")]
        private static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);
        private delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);

        [DllImport("user32.dll")]
        private static extern bool IsWindowVisible(IntPtr hWnd);

        [DllImport("user32.dll")]
        private static extern bool IsIconic(IntPtr hWnd);

        [DllImport("user32.dll")]
        private static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);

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
        private struct RECT { public int Left, Top, Right, Bottom; }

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
            StartPosition = FormStartPosition.Manual;

            LoadConfig();
            Directory.CreateDirectory(ConfigDir);
            File.WriteAllText(PidFile, System.Diagnostics.Process.GetCurrentProcess().Id.ToString());

            var scr = Screen.PrimaryScreen.Bounds;
            mx = Math.Max(150, scr.Width / 2);
            my = Math.Max(150, scr.Height / 2);
            fx = mx;
            fy = my;

            int pad = CurrentPad();
            int winSz = CurrentWinSize();
            Width = winSz;
            Height = winSz;
            Location = new Point(mx - pad, my - pad);

            SetupTrayIcon();

            animTimer = new System.Windows.Forms.Timer { Interval = 16 };
            animTimer.Tick += OnAnimTick;

            idleCheckTimer = new System.Windows.Forms.Timer { Interval = 1000 };
            idleCheckTimer.Tick += (s, e) =>
            {
                if (paused) return;
                double idleSec = (DateTime.UtcNow - lastActivity).TotalSeconds;
                if (IsCharacterStyle() && permanent)
                {
                    if (idleSec > 2.5 && !autoActive && Visible)
                    {
                        autoActive = true;
                        autoPauseUntil = DateTime.MinValue;
                        PickNextAutoAction();
                        EnsureAnimLoop();
                    }
                    return;
                }
                if (idleSec > 15.0 && Visible && fadeMode != "out")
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
                if (IsCharacterStyle() && animations)
                {
                    autoActive = true;
                    PickNextAutoAction();
                    EnsureAnimLoop();
                }
            };
            FormClosing += (s, e) =>
            {
                try { if (trayIcon != null) { trayIcon.Visible = false; trayIcon.Dispose(); } } catch { }
                try { if (listener != null) listener.Stop(); } catch { }
                try { if (File.Exists(PidFile)) File.Delete(PidFile); } catch { }
            };
        }

        private Icon BuildTrayIcon()
        {
            using (var bmp = new Bitmap(32, 32, PixelFormat.Format32bppArgb))
            using (var g = Graphics.FromImage(bmp))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                g.Clear(Color.Transparent);
                using (var bg = new SolidBrush(Color.FromArgb(14, 165, 233)))
                using (var border = new Pen(Color.FromArgb(15, 23, 42), 2.2f))
                {
                    g.FillEllipse(bg, 2, 2, 28, 28);
                    g.DrawEllipse(border, 2, 2, 28, 28);
                }
                using (var yel = new SolidBrush(Color.FromArgb(250, 204, 21)))
                {
                    g.FillEllipse(yel, 12, 6, 8, 8);
                    g.FillRectangle(yel, 13, 15, 6, 11);
                }
                IntPtr hIcon = bmp.GetHicon();
                return Icon.FromHandle(hIcon);
            }
        }

        private void SetupTrayIcon()
        {
            var menu = new ContextMenuStrip();
            var header = new ToolStripMenuItem("Invincible — Ponteiro Muse v2.0.0") { Enabled = false };
            pauseMenuItem = new ToolStripMenuItem("Pausar Invincible", null, (s, e) =>
            {
                paused = !paused;
                if (paused)
                {
                    pauseMenuItem.Text = "Retomar Invincible";
                    autoActive = false;
                    animTimer.Stop();
                    Hide();
                }
                else
                {
                    pauseMenuItem.Text = "Pausar Invincible";
                    Show();
                    WakeUp();
                    if (IsCharacterStyle() && animations)
                    {
                        autoActive = true;
                        PickNextAutoAction();
                        EnsureAnimLoop();
                    }
                    RenderLayered();
                }
            });
            var exitItem = new ToolStripMenuItem("Encerrar Invincible", null, (s, e) =>
            {
                try { if (trayIcon != null) { trayIcon.Visible = false; trayIcon.Dispose(); } } catch { }
                Application.Exit();
            });
            menu.Items.Add(header);
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add(pauseMenuItem);
            menu.Items.Add(exitItem);

            trayIcon = new NotifyIcon
            {
                Icon = BuildTrayIcon(),
                Text = "Invincible (Ponteiro Muse) — Clique direito para encerrar",
                ContextMenuStrip = menu,
                Visible = true,
            };
            trayIcon.DoubleClick += (s, e) => pauseMenuItem.PerformClick();
        }

        private bool IsCharacterStyle()
        {
            return styleName == "invincible-2d" && charRaw.Count > 0;
        }

        private int CurrentPad() { return IsCharacterStyle() ? CHAR_PAD : ARROW_PAD; }
        private int CurrentWinSize() { return IsCharacterStyle() ? CHAR_WIN : ARROW_WIN; }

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
            if (IsCharacterStyle())
                return Math.Max(72f, Math.Min(160f, baseSize < 55f ? 115f : baseSize));
            int sh = Screen.PrimaryScreen.Bounds.Height;
            if (sh > 1200)
                return baseSize * Math.Min(1.35f, Math.Max(1.0f, sh / 1440.0f));
            return baseSize;
        }

        private void LoadCharacterSprites()
        {
            if (charRaw.Count > 0) return;
            string baseDir = AppDomain.CurrentDomain.BaseDirectory;
            string[] candidates = {
                Path.Combine(baseDir, "characters", "invincible-2d"),
                Path.Combine(baseDir, "invincible-2d"),
            };
            string dir = null;
            foreach (var c in candidates)
            {
                if (Directory.Exists(c)) { dir = c; break; }
            }
            if (dir == null) return;
            foreach (var file in Directory.GetFiles(dir, "*.png"))
            {
                string key = Path.GetFileNameWithoutExtension(file).ToLowerInvariant();
                try
                {
                    using (var tmp = new Bitmap(file))
                        charRaw[key] = new Bitmap(tmp);
                }
                catch { }
            }
        }

        private Bitmap GetScaledSprite(string key, float size)
        {
            if (Math.Abs(size - charScaledForSize) > 1f)
            {
                foreach (var b in charScaled.Values) b.Dispose();
                charScaled.Clear();
                charScaledForSize = size;
            }
            Bitmap cached;
            if (charScaled.TryGetValue(key, out cached)) return cached;

            Bitmap raw;
            if (!charRaw.TryGetValue(key, out raw))
                if (!charRaw.TryGetValue("idle_0", out raw))
                    if (!charRaw.TryGetValue("fly_0", out raw)) return null;

            float refDim = (key.StartsWith("sleep") || key.StartsWith("fly") || key == "dash" || key == "chase" || key == "hit")
                ? Math.Max(raw.Width, raw.Height)
                : raw.Height;
            float sc = size / Math.Max(1f, refDim);
            int nw = Math.Max(8, (int)Math.Round(raw.Width * sc));
            int nh = Math.Max(8, (int)Math.Round(raw.Height * sc));
            var dst = new Bitmap(nw, nh, PixelFormat.Format32bppArgb);
            using (var g = Graphics.FromImage(dst))
            {
                g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                g.SmoothingMode = SmoothingMode.AntiAlias;
                g.DrawImage(raw, 0, 0, nw, nh);
            }
            charScaled[key] = dst;
            return dst;
        }

        private void LoadCustomCursor()
        {
            if (customCursorBmp != null) { customCursorBmp.Dispose(); customCursorBmp = null; }
            if (styleName == "codex-black" || styleName == "codex-white" || styleName == "invincible-2d") return;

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
                        else if (k == "permanent") permanent = (v.ToLowerInvariant() == "true" || v == "1");
                        else if (k == "cursor_physics") cursorPhysics = (v.ToLowerInvariant() == "true" || v == "1");
                    }
                }
            }
            catch { }
            LoadCharacterSprites();
            LoadCustomCursor();
        }

        private void EnsureAnimLoop()
        {
            if (!animTimer.Enabled) animTimer.Start();
        }

        private void WakeUp()
        {
            lastActivity = DateTime.UtcNow;
            autoActive = false;
            if (!Visible && !paused)
            {
                opacity = animations ? 0.0f : 1.0f;
                Show();
                if (animations || IsCharacterStyle())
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

        private Point ClampToScreen(int x, int y)
        {
            var scr = Screen.PrimaryScreen.Bounds;
            int m = IsCharacterStyle() ? (int)(EffectiveSize() * 0.96f) : 16;
            int cx = Math.Max(m, Math.Min(scr.Width - m, x));
            int cy = Math.Max(m, Math.Min(scr.Height - m, y));
            return new Point(cx, cy);
        }

        private void RefreshPlatforms(int margin)
        {
            DateTime now = DateTime.UtcNow;
            if ((now - lastPlatRefresh).TotalSeconds < 1.0 && cachedPlatforms.Count > 0) return;
            lastPlatRefresh = now;
            cachedPlatforms.Clear();
            var scr = Screen.PrimaryScreen.Bounds;
            cachedPlatforms.Add(new WinPlatform
            {
                Hwnd = IntPtr.Zero,
                X1 = margin,
                X2 = Math.Max(margin + 40, scr.Width - margin),
                Y = scr.Height - margin,
                H = 44
            });

            EnumWindows((hWnd, lParam) =>
            {
                if (hWnd == Handle || !IsWindowVisible(hWnd) || IsIconic(hWnd)) return true;
                RECT r;
                if (!GetWindowRect(hWnd, out r)) return true;
                int w = r.Right - r.Left;
                int h = r.Bottom - r.Top;
                if (w > 200 && h > 140 && r.Top < scr.Height - margin)
                {
                    int x1 = Math.Max(margin, r.Left + 36);
                    int x2 = Math.Min(scr.Width - margin, r.Right - 36);
                    int py = Math.Max(margin, r.Top);
                    if (x2 > x1 + 50)
                        cachedPlatforms.Add(new WinPlatform { Hwnd = hWnd, X1 = x1, X2 = x2, Y = py, H = Math.Min(h, scr.Height - py - margin) });
                }
                return true;
            }, IntPtr.Zero);
        }

        private void PickNextAutoAction()
        {
            DateTime now = DateTime.UtcNow;
            var scr = Screen.PrimaryScreen.Bounds;
            int m = (int)(EffectiveSize() * 0.96f);
            var cl = ClampToScreen((int)Math.Round(fx), (int)Math.Round(fy));
            autoSx = cl.X; autoSy = cl.Y;
            fx = autoSx; fy = autoSy;

            if (autoPose == "sleep")
            {
                autoPose = "yawn";
                autoStart = now;
                autoDur = 1.2;
                autoNextPose = null;
                return;
            }

            if (autoNextPose != null)
            {
                string kind = autoNextPose;
                autoNextPose = null;
                autoPose = kind;
                autoStart = now;
                vx *= 0.2f; vy = 0f;
                if (kind == "walk")
                {
                    RefreshPlatforms(m);
                    var p = cachedPlatforms[rng.Next(cachedPlatforms.Count)];
                    autoTx = rng.Next(p.X1, Math.Max(p.X1 + 20, p.X2));
                    autoTy = autoSy;
                    autoDur = Math.Max(1.0, Math.Min(2.8, Math.Abs(autoTx - autoSx) / 125.0));
                }
                else
                {
                    autoTx = autoSx; autoTy = autoSy;
                    autoDur = 2.6 + rng.NextDouble() * 2.2;
                }
                return;
            }

            RefreshPlatforms(m);
            string[] choices = { "fly", "dash", "walk", "sit", "hang", "climb", "jump", "wave", "hero_pose", "peek", "lean", "read", "curious", "sleep", "flip" };
            string chosen = choices[rng.Next(choices.Length)];
            if (chosen == autoLastKind) chosen = choices[(rng.Next(choices.Length))];
            autoLastKind = chosen;
            autoStart = now;
            autoWinHwnd = IntPtr.Zero;
            hasAutoWinRect = false;

            WinPlatform plat = cachedPlatforms[cachedPlatforms.Count > 1 && rng.NextDouble() < 0.75 ? rng.Next(1, cachedPlatforms.Count) : 0];

            if (chosen == "wave" || chosen == "hero_pose" || chosen == "flip" || chosen == "read" || chosen == "curious")
            {
                autoPose = chosen;
                autoTx = autoSx; autoTy = autoSy;
                autoDur = chosen == "flip" ? 0.72 : (2.0 + rng.NextDouble() * 1.4);
            }
            else if (chosen == "peek" || chosen == "lean")
            {
                autoPose = "fly";
                autoTx = rng.Next(2) == 0 ? m : scr.Width - m;
                autoTy = rng.Next(m + 40, Math.Max(m + 80, scr.Height - m - 60));
                autoDur = 1.2;
                autoNextPose = chosen;
            }
            else if (chosen == "fly" || chosen == "dash")
            {
                autoPose = chosen;
                var pt = ClampToScreen(rng.Next(m, Math.Max(m + 20, scr.Width - m)), rng.Next(m, Math.Max(m + 20, scr.Height - m)));
                autoTx = pt.X; autoTy = pt.Y;
                double dist = Math.Sqrt((autoTx - autoSx) * (autoTx - autoSx) + (autoTy - autoSy) * (autoTy - autoSy));
                autoDur = Math.Max(0.7, Math.Min(2.2, dist / (chosen == "dash" ? 450.0 : 280.0)));
            }
            else if (chosen == "jump")
            {
                autoPose = "jump";
                var pt = ClampToScreen(rng.Next(plat.X1, Math.Max(plat.X1 + 20, plat.X2)), plat.Y);
                autoTx = pt.X; autoTy = pt.Y;
                double dist = Math.Sqrt((autoTx - autoSx) * (autoTx - autoSx) + (autoTy - autoSy) * (autoTy - autoSy));
                autoDur = Math.Max(0.55, Math.Min(1.15, dist / 380.0));
                float g = 1350f;
                vx = (float)((autoTx - autoSx) / autoDur);
                vy = (float)((autoTy - autoSy - 0.5 * g * autoDur * autoDur) / autoDur);
                autoNextPose = "land";
            }
            else
            {
                autoPose = "fly";
                int tx = chosen == "climb" ? (rng.Next(2) == 0 ? plat.X1 : plat.X2) : rng.Next(plat.X1, Math.Max(plat.X1 + 20, plat.X2));
                int ty = chosen == "climb" ? Math.Min(scr.Height - m, plat.Y + Math.Min(160, plat.H)) : plat.Y;
                var pt = ClampToScreen(tx, ty);
                autoTx = pt.X; autoTy = pt.Y;
                autoWinHwnd = plat.Hwnd;
                if (autoWinHwnd != IntPtr.Zero) hasAutoWinRect = GetWindowRect(autoWinHwnd, out autoWinRect);
                double dist = Math.Sqrt((autoTx - autoSx) * (autoTx - autoSx) + (autoTy - autoSy) * (autoTy - autoSy));
                autoDur = Math.Max(0.65, Math.Min(2.0, dist / 300.0));
                autoNextPose = chosen;
            }
        }

        private void OnAnimTick(object sender, EventArgs e)
        {
            if (paused) { animTimer.Stop(); return; }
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

            if (pressStart != DateTime.MinValue && (now - pressStart).TotalSeconds < 0.34) keep = true;
            if (scrollPulseStart != DateTime.MinValue && (now - scrollPulseStart).TotalSeconds < 0.25) keep = true;

            ripples.RemoveAll(rp => (now - rp.Start).TotalSeconds >= rp.Dur);
            if (ripples.Count > 0) keep = true;

            float dt = Math.Min(0.05f, Math.Max(0.004f, (float)(now - physLastTime).TotalSeconds));
            physLastTime = now;

            if (IsCharacterStyle() && Visible && animations)
            {
                keep = true;
                if (autoActive)
                {
                    var scr = Screen.PrimaryScreen.Bounds;
                    if (flungActive)
                    {
                        float damp = (float)Math.Pow(0.91, dt * 60.0);
                        flungVx *= damp; flungVy *= damp;
                        flungX += flungVx * dt; flungY += flungVy * dt;
                        if (flungX < 12 || flungX > scr.Width - 12) { flungVx *= -0.65f; flungX = Math.Max(12, Math.Min(scr.Width - 12, flungX)); }
                        if (flungY < 12 || flungY > scr.Height - 12) { flungVy *= -0.65f; flungY = Math.Max(12, Math.Min(scr.Height - 12, flungY)); }
                        SetCursorPos((int)flungX, (int)flungY);
                        lastUserMx = (int)flungX; lastUserMy = (int)flungY;
                        if (now >= flungUntil || Math.Sqrt(flungVx * flungVx + flungVy * flungVy) < 65f) flungActive = false;
                    }
                    else if ((now - lastMousePoll).TotalSeconds > 0.025)
                    {
                        lastMousePoll = now;
                        POINT pt;
                        if (GetCursorPos(out pt))
                        {
                            float dxM = lastUserMx >= 0 ? (pt.X - lastUserMx) : 0f;
                            float dyM = lastUserMy >= 0 ? (pt.Y - lastUserMy) : 0f;
                            float uspd = (float)Math.Sqrt(dxM * dxM + dyM * dyM);
                            lastUserMx = pt.X; lastUserMy = pt.Y;
                            float dist = (float)Math.Sqrt((pt.X - fx) * (pt.X - fx) + (pt.Y - fy) * (pt.Y - fy));

                            if (dist < 240f && (autoPose == "sit" || autoPose == "idle" || autoPose == "hero_pose" || autoPose == "happy"))
                            {
                                facing = pt.X >= fx ? 1 : -1;
                                if (dist < 160f && uspd > 0.8f && uspd < 5.5f && now > waveCooldownUntil)
                                {
                                    anger = Math.Max(0, anger - 1);
                                    waveCooldownUntil = now.AddSeconds(7.5);
                                    autoPose = rng.Next(2) == 0 ? "wave" : "salute";
                                    autoStart = now;
                                    autoDur = 1.8;
                                }
                            }
                            if (dist < 64f && uspd > 13f && now > hitCooldownUntil && autoPose != "angry" && autoPose != "chase" && autoPose != "punch")
                            {
                                hitCooldownUntil = now.AddSeconds(0.65);
                                anger = Math.Min(4, anger + 1);
                                autoNextPose = null;
                                autoPose = "hit";
                                autoStart = now;
                                autoDur = 0.52;
                                double ang = uspd > 0.1f ? Math.Atan2(dyM, dxM) : Math.Atan2(fy - pt.Y, fx - pt.X);
                                float imp = Math.Min(980f, 440f + uspd * 14f);
                                vx = (float)(Math.Cos(ang) * imp);
                                vy = (float)(Math.Sin(ang) * imp - 120f);
                                facing = vx > 0 ? -1 : 1;
                            }
                            else if (dist < 85f && uspd > 7f && uspd <= 13f && now > dodgeCooldownUntil && autoPose != "hit" && autoPose != "angry" && autoPose != "chase")
                            {
                                dodgeCooldownUntil = now.AddSeconds(1.5);
                                autoPose = "dodge";
                                autoNextPose = null;
                                autoStart = now;
                                autoDur = 0.55;
                                double ang = Math.Atan2(fy - pt.Y, fx - pt.X);
                                var tgt = ClampToScreen((int)(fx + Math.Cos(ang) * 230), (int)(fy + Math.Sin(ang) * 160));
                                autoTx = tgt.X; autoTy = tgt.Y;
                                vx = (float)(Math.Cos(ang) * 520f);
                                vy = (float)(Math.Sin(ang) * 410f);
                            }
                        }
                    }

                    // Window-ride tracking
                    if (autoWinHwnd != IntPtr.Zero && (now - lastWinPoll).TotalSeconds > 0.75)
                    {
                        lastWinPoll = now;
                        RECT curR;
                        if (!IsWindowVisible(autoWinHwnd) || IsIconic(autoWinHwnd) || !GetWindowRect(autoWinHwnd, out curR))
                        {
                            autoWinHwnd = IntPtr.Zero;
                            autoPose = "fall";
                            autoStart = now;
                            autoDur = 0.55;
                            vy = 60f;
                        }
                        else if (hasAutoWinRect)
                        {
                            int dxW = curR.Left - autoWinRect.Left;
                            int dyW = curR.Top - autoWinRect.Top;
                            if (dxW != 0 || dyW != 0)
                            {
                                var cl = ClampToScreen((int)(fx + dxW), (int)(fy + dyW));
                                fx = cl.X; fy = cl.Y;
                                var clt = ClampToScreen(autoTx + dxW, autoTy + dyW);
                                autoTx = clt.X; autoTy = clt.Y;
                            }
                            autoWinRect = curR;
                        }
                    }

                    if (now >= autoPauseUntil)
                    {
                        double elapsed = (now - autoStart).TotalSeconds;
                        if (autoPose == "fly" || autoPose == "dash" || autoPose == "dodge")
                        {
                            float kf = autoPose == "fly" ? 13.5f : 24f;
                            float cf = autoPose == "fly" ? 5.4f : 6.8f;
                            float ax = kf * (autoTx - fx) - cf * vx;
                            float ay = kf * (autoTy - fy) - cf * vy;
                            vx += ax * dt; vy += ay * dt;
                            fx += vx * dt; fy += vy * dt;
                            if (Math.Abs(vx) > 15f)
                            {
                                facing = vx > 0 ? 1 : -1;
                                tiltTarget = Math.Max(-14f, Math.Min(14f, vx * 0.018f));
                                lastMoveTime = now;
                            }
                            double rem = Math.Sqrt((autoTx - fx) * (autoTx - fx) + (autoTy - fy) * (autoTy - fy));
                            if (rem < 12.0 || elapsed >= autoDur + 1.0)
                            {
                                if (autoNextPose == null) autoPauseUntil = now.AddSeconds(0.4 + rng.NextDouble() * 0.7);
                                PickNextAutoAction();
                            }
                        }
                        else if (autoPose == "hit")
                        {
                            vx *= (float)Math.Pow(0.94, dt * 60.0);
                            vy = vy * (float)Math.Pow(0.95, dt * 60.0) + 480f * dt;
                            fx += vx * dt; fy += vy * dt;
                            if (elapsed >= autoDur)
                            {
                                if (anger >= 2 && cursorPhysics) { autoPose = "angry"; autoStart = now; autoDur = 0.6; }
                                else PickNextAutoAction();
                            }
                        }
                        else if (autoPose == "angry")
                        {
                            vx *= 0.8f; vy *= 0.8f;
                            if (lastUserMx >= 0) facing = lastUserMx >= fx ? 1 : -1;
                            if (elapsed >= autoDur) { autoPose = "chase"; autoStart = now; autoDur = 2.6; }
                        }
                        else if (autoPose == "chase")
                        {
                            float tx = lastUserMx >= 0 ? lastUserMx : fx;
                            float ty = lastUserMy >= 0 ? lastUserMy : fy;
                            float dxC = tx - fx, dyC = ty - fy;
                            float distC = Math.Max(1f, (float)Math.Sqrt(dxC * dxC + dyC * dyC));
                            vx += (dxC / distC * 2400f - vx * 3.2f) * dt;
                            vy += (dyC / distC * 2400f - vy * 3.2f) * dt;
                            fx += vx * dt; fy += vy * dt;
                            facing = dxC >= 0 ? 1 : -1;
                            if (distC < 64f)
                            {
                                autoPose = "punch"; autoStart = now; autoDur = 0.42; anger = 0;
                                if (cursorPhysics)
                                {
                                    double pang = Math.Atan2(dyC, dxC);
                                    flungActive = true;
                                    flungX = tx; flungY = ty;
                                    flungVx = (float)(Math.Cos(pang) * 2800.0);
                                    flungVy = (float)(Math.Sin(pang) * 2200.0);
                                    flungUntil = now.AddSeconds(0.75);
                                }
                                autoNextPose = "laugh";
                            }
                            else if (elapsed >= autoDur) { anger = 0; PickNextAutoAction(); }
                        }
                        else if (autoPose == "jump")
                        {
                            vy += 1350f * dt;
                            fx += vx * dt; fy += vy * dt;
                            if (Math.Abs(vx) > 10f) facing = vx > 0 ? 1 : -1;
                            if (elapsed >= autoDur) { vx *= 0.25f; vy = 0f; PickNextAutoAction(); }
                        }
                        else if (autoPose == "fall")
                        {
                            vy = Math.Min(820f, vy + 1450f * dt);
                            fy += vy * dt;
                            if (elapsed >= autoDur) { vy = -140f; PickNextAutoAction(); }
                        }
                        else if (autoPose == "walk")
                        {
                            float p = (float)Math.Min(1.0, elapsed / Math.Max(0.1, autoDur));
                            float ease = p * p * (3f - 2f * p);
                            float nfx = autoSx + (autoTx - autoSx) * ease;
                            float nfy = autoSy + (autoTy - autoSy) * ease;
                            vx = (nfx - fx) / dt; vy = (nfy - fy) / dt;
                            fx = nfx; fy = nfy;
                            if (Math.Abs(vx) > 5f) facing = vx > 0 ? 1 : -1;
                            if (p >= 1f) { vx = 0f; vy = 0f; autoPauseUntil = now.AddSeconds(0.5 + rng.NextDouble() * 0.9); PickNextAutoAction(); }
                        }
                        else
                        {
                            vx *= 0.84f; vy *= 0.84f;
                            fx += vx * dt; fy += vy * dt;
                            if (elapsed >= autoDur)
                            {
                                if (autoPose != "land") autoPauseUntil = now.AddSeconds(0.35 + rng.NextDouble() * 0.8);
                                PickNextAutoAction();
                            }
                        }

                        var cl = ClampToScreen((int)Math.Round(fx), (int)Math.Round(fy));
                        if (cl.X != (int)Math.Round(fx)) vx *= -0.45f;
                        if (cl.Y != (int)Math.Round(fy)) vy *= -0.45f;
                        fx = cl.X; fy = cl.Y;
                        mx = cl.X; my = cl.Y;
                    }
                }
            }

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

        private string PickCharFrameKey(string pose, double tNow, out string hotKey)
        {
            if (pose == "fall" && charRaw.ContainsKey("fall_panic")) { hotKey = "fall_panic"; return "fall_panic"; }
            if (pose == "climb" && charRaw.ContainsKey("climb_0"))
            {
                hotKey = "climb";
                return ((int)(tNow * 5.5) % 2 == 0) ? "climb_0" : "climb_1";
            }
            if (pose != "fly" && pose != "walk" && pose != "idle" && charRaw.ContainsKey(pose))
            {
                hotKey = pose;
                return pose;
            }
            if (pose == "walk" && charRaw.ContainsKey("walk_0"))
            {
                hotKey = "walk";
                return "walk_" + ((int)(tNow * 9.0) % 4);
            }
            if ((pose == "idle" || pose == "hero_pose" || pose == "wave") && charRaw.ContainsKey("idle_0"))
            {
                hotKey = "idle";
                return "idle_" + ((int)(tNow * 7.5) % 4);
            }
            hotKey = "fly";
            return "fly_" + ((int)(tNow * 12.0) % 4);
        }

        private void RenderLayered()
        {
            if (!IsHandleCreated) return;
            int pad = CurrentPad();
            int winSz = CurrentWinSize();

            using (var bmp = new Bitmap(winSz, winSz, PixelFormat.Format32bppArgb))
            using (var g = Graphics.FromImage(bmp))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                g.Clear(Color.Transparent);

                if (opacity > 0.01f)
                {
                    DateTime now = DateTime.UtcNow;
                    double tNow = (now - DateTime.MinValue).TotalSeconds;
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
                            g.DrawEllipse(pen, pad - rad, pad - rad, rad * 2, rad * 2);
                        if (rp.DoubleRing && rad > 9.0f)
                        {
                            float r2 = rad * 0.65f;
                            using (var pen2 = new Pen(Color.FromArgb((int)(ra * 0.8f), rp.Col), 1.6f))
                                g.DrawEllipse(pen2, pad - r2, pad - r2, r2 * 2, r2 * 2);
                        }
                    }

                    if (IsCharacterStyle())
                    {
                        string pose = "idle";
                        double poseP = 0.0;
                        if (pressStart != DateTime.MinValue)
                        {
                            double pdt = (now - pressStart).TotalSeconds;
                            double dur = (pressKind == "right" || pressKind == "double") ? 0.34 : 0.28;
                            if (pdt < dur) { pose = (pressKind == "right" || pressKind == "double") ? "punch" : "touch"; poseP = pdt / dur; }
                        }
                        else if (autoActive)
                        {
                            pose = autoPose ?? "idle";
                            poseP = Math.Min(1.0, (now - autoStart).TotalSeconds / Math.Max(0.1, autoDur));
                        }

                        string hotKey;
                        string frameKey = PickCharFrameKey(pose, tNow, out hotKey);
                        Bitmap sp = GetScaledSprite(frameKey, size);
                        if (sp != null)
                        {
                            PointF hnorm;
                            if (!charHotspots.TryGetValue(hotKey, out hnorm)) hnorm = new PointF(0.5f, 0.5f);
                            float bob = (pose == "idle" || pose == "fly" || pose == "wave") ? (float)Math.Sin(tNow * 3.4) * 4.0f : 0f;
                            float extraRot = pose == "flip" ? (float)(poseP * 360.0) : 0f;

                            var st = g.Save();
                            g.TranslateTransform(pad, pad + bob);
                            g.RotateTransform(tiltDeg + extraRot);
                            g.ScaleTransform(facing, 1f);
                            g.DrawImage(sp, -sp.Width * hnorm.X, -sp.Height * hnorm.Y, sp.Width, sp.Height);
                            g.Restore(st);
                        }
                    }
                    else
                    {
                        if (scrollPulseStart != DateTime.MinValue)
                        {
                            double sdt = (now - scrollPulseStart).TotalSeconds;
                            if (sdt < 0.25)
                            {
                                float sp = (float)(sdt / 0.25);
                                float syOff = scrollDir * 10.0f * sp;
                                int sa = Math.Max(0, Math.Min(255, (int)(0.55f * (1.0f - sp) * opacity * 255)));
                                using (var b = new SolidBrush(Color.FromArgb(sa, glowColor)))
                                    g.FillEllipse(b, pad + 1.0f, pad + 1.0f + syOff, 6.4f, 6.4f);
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
                            var stC = g.Save();
                            g.TranslateTransform(pad, pad);
                            g.RotateTransform(tiltDeg);
                            g.ScaleTransform(scale, scale);
                            var destMain = new RectangleF(-customHotX * cScale, -customHotY * cScale, customCursorBmp.Width * cScale, customCursorBmp.Height * cScale);
                            g.DrawImage(customCursorBmp, destMain);
                            g.Restore(stC);
                        }
                        else
                        {
                            using (var arrowPath = BuildModernArrow(size))
                            {
                                var stBody = g.Save();
                                g.TranslateTransform(pad, pad);
                                g.RotateTransform(tiltDeg);
                                g.ScaleTransform(scale, scale);
                                int bodyA = Math.Max(0, Math.Min(255, (int)(0.98f * opacity * 255)));
                                using (var bodyBrush = new LinearGradientBrush(new PointF(0, 0), new PointF(0, size),
                                    Color.FromArgb(bodyA, 26, 26, 30), Color.FromArgb(bodyA, 0, 0, 0)))
                                using (var borderPen = new Pen(Color.FromArgb(Math.Max(0, Math.Min(255, (int)(0.92f * opacity * 255))), 255, 255, 255), 1.5f) { LineJoin = LineJoin.Round })
                                {
                                    g.FillPath(bodyBrush, arrowPath);
                                    g.DrawPath(borderPen, arrowPath);
                                }
                                g.Restore(stBody);
                            }
                        }
                    }
                }

                IntPtr screenDc = GetDC(IntPtr.Zero);
                IntPtr memDc = CreateCompatibleDC(screenDc);
                IntPtr hBitmap = bmp.GetHbitmap(Color.FromArgb(0));
                IntPtr oldBitmap = SelectObject(memDc, hBitmap);

                try
                {
                    POINT topPos = new POINT { X = mx - pad, Y = my - pad };
                    SIZE winSzPt = new SIZE { cx = winSz, cy = winSz };
                    POINT srcPos = new POINT { X = 0, Y = 0 };
                    BLENDFUNCTION blend = new BLENDFUNCTION { BlendOp = 0, BlendFlags = 0, SourceConstantAlpha = 255, AlphaFormat = 1 };
                    UpdateLayeredWindow(Handle, screenDc, ref topPos, ref winSzPt, memDc, ref srcPos, 0, ref blend, 2);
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
                                    var cl = ClampToScreen(nx, ny);
                                    int dx = cl.X - mx, dy = cl.Y - my;
                                    mx = cl.X; my = cl.Y;
                                    fx = mx; fy = my;
                                    if (dx < -2) facing = -1;
                                    else if (dx > 2) facing = 1;
                                    WakeUp();
                                    if (animations && (Math.Abs(dx) + Math.Abs(dy) > 1))
                                    {
                                        tiltTarget = Math.Max(-12.0f, Math.Min(12.0f, dx * 0.25f));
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
                                        pressKind = kind;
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
                            else if (cmd == "pos") { writer.WriteLine(mx + " " + my); }
                            else if (cmd == "syspos") { POINT p; GetCursorPos(out p); writer.WriteLine(p.X + " " + p.Y); }
                            else if (cmd == "reload") { BeginInvoke((Action)(() => { LoadConfig(); RenderLayered(); })); writer.WriteLine("OK"); }
                            else if (cmd == "hide") { BeginInvoke((Action)(() => { Hide(); })); writer.WriteLine("OK"); }
                            else if (cmd == "stop") { writer.WriteLine("OK"); BeginInvoke((Action)(() => Application.Exit())); break; }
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
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new OverlayForm());
        }
    }
}
