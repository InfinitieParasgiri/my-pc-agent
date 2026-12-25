using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Windows.Automation;
using System.Windows.Forms;

namespace WinCuaHelper;

internal static class Program
{
    // --- Win32 Window APIs ---
    [DllImport("user32.dll")]
    private static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);
    private delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);

    [DllImport("user32.dll")]
    private static extern bool IsWindowVisible(IntPtr hWnd);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);

    [DllImport("user32.dll")]
    private static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);

    [DllImport("user32.dll")]
    private static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);

    [DllImport("user32.dll")]
    private static extern IntPtr GetForegroundWindow();

    [DllImport("user32.dll")]
    private static extern bool SetForegroundWindow(IntPtr hWnd);

    [DllImport("user32.dll")]
    private static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

    [DllImport("user32.dll")]
    private static extern bool PrintWindow(IntPtr hWnd, IntPtr hdcBlt, uint nFlags);

    [DllImport("user32.dll")]
    private static extern bool SetCursorPos(int X, int Y);

    [DllImport("user32.dll")]
    private static extern void mouse_event(uint dwFlags, int dx, int dy, int dwData, UIntPtr dwExtraInfo);

    [DllImport("user32.dll")]
    private static extern uint SendInput(uint nInputs, INPUT[] pInputs, int cbSize);

    [StructLayout(LayoutKind.Sequential)]
    private struct RECT
    {
        public int Left, Top, Right, Bottom;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct INPUT
    {
        public uint type;
        public InputUnion U;
    }

    [StructLayout(LayoutKind.Explicit)]
    private struct InputUnion
    {
        [FieldOffset(0)] public KEYBDINPUT ki;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct KEYBDINPUT
    {
        public ushort wVk;
        public ushort wScan;
        public uint dwFlags;
        public uint time;
        public IntPtr dwExtraInfo;
    }

    private const uint INPUT_KEYBOARD = 1;
    private const uint KEYEVENTF_KEYUP = 0x0002;
    private const uint KEYEVENTF_UNICODE = 0x0004;
    private const uint MOUSEEVENTF_LEFTDOWN = 0x0002;
    private const uint MOUSEEVENTF_LEFTUP = 0x0004;
    private const uint MOUSEEVENTF_WHEEL = 0x0800;

    private static void WriteJson(object obj)
    {
        Console.WriteLine(JsonSerializer.Serialize(obj));
        Console.Out.Flush();
    }

    [STAThread]
    private static int Main(string[] args)
    {
        if (args.Length == 0)
        {
            WriteJson(new { error = "missing_command" });
            return 1;
        }
        try { Application.SetHighDpiMode(HighDpiMode.PerMonitorV2); } catch { }

        return args[0] switch
        {
            "list-windows" => ListWindows(),
            "focus-window" when args.Length >= 2 => FocusWindow(args[1]),
            "capture-window" when args.Length >= 3 => CaptureWindow(args[1], args[2]),
            "ax-tree" when args.Length >= 2 => AxTree(args),
            "ax-press" when args.Length >= 3 => AxPress(args[1], args[2]),
            "ax-set-value" when args.Length >= 4 => AxSetValue(args[1], args[2], args[3]),
            "click" when args.Length >= 3 => CmdClick(args),
            "scroll" when args.Length >= 4 => CmdScroll(args),
            "type" when args.Length >= 2 => CmdType(args[1]),
            "daemon" => RunDaemon(),
            "overlay" when args.Length >= 5 => ShowOverlay(args),
            "overlay-daemon" when args.Length >= 2 => RunOverlayDaemon(args[1]),
            _ => Unknown(args[0])
        };
    }

    private static int Unknown(string cmd)
    {
        WriteJson(new { error = $"unknown_command: {cmd}" });
        return 1;
    }

    // --- Native Input Helpers ---
    private static bool NativeClick(int x, int y, bool isDouble)
    {
        SetCursorPos(x, y);
        int count = isDouble ? 2 : 1;
        for (int i = 0; i < count; i++)
        {
            mouse_event(MOUSEEVENTF_LEFTDOWN, x, y, 0, UIntPtr.Zero);
            Thread.Sleep(25);
            mouse_event(MOUSEEVENTF_LEFTUP, x, y, 0, UIntPtr.Zero);
            if (i + 1 < count) Thread.Sleep(45);
        }
        return true;
    }

    private static bool NativeScroll(int x, int y, int notches)
    {
        SetCursorPos(x, y);
        int delta = notches * 120;
        mouse_event(MOUSEEVENTF_WHEEL, 0, 0, delta, UIntPtr.Zero);
        return true;
    }

    private static bool NativeTypeUnicode(string text)
    {
        var inputs = new List<INPUT>(text.Length * 2);
        foreach (char ch in text)
        {
            inputs.Add(new INPUT
            {
                type = INPUT_KEYBOARD,
                U = new InputUnion { ki = new KEYBDINPUT { wVk = 0, wScan = ch, dwFlags = KEYEVENTF_UNICODE } }
            });
            inputs.Add(new INPUT
            {
                type = INPUT_KEYBOARD,
                U = new InputUnion { ki = new KEYBDINPUT { wVk = 0, wScan = ch, dwFlags = KEYEVENTF_UNICODE | KEYEVENTF_KEYUP } }
            });
        }
        if (inputs.Count == 0) return true;
        uint sent = SendInput((uint)inputs.Count, inputs.ToArray(), Marshal.SizeOf<INPUT>());
        return sent == inputs.Count;
    }

    private static int CmdClick(string[] args)
    {
        if (!int.TryParse(args[1], out var x) || !int.TryParse(args[2], out var y)) { WriteJson(new { ok = false }); return 1; }
        bool dbl = args.Length >= 4 && (args[3] == "1" || args[3].Equals("true", StringComparison.OrdinalIgnoreCase));
        WriteJson(new { ok = NativeClick(x, y, dbl) });
        return 0;
    }

    private static int CmdScroll(string[] args)
    {
        if (!int.TryParse(args[1], out var x) || !int.TryParse(args[2], out var y) || !int.TryParse(args[3], out var n))
        {
            WriteJson(new { ok = false });
            return 1;
        }
        WriteJson(new { ok = NativeScroll(x, y, n) });
        return 0;
    }

    private static int CmdType(string text)
    {
        WriteJson(new { ok = NativeTypeUnicode(text) });
        return 0;
    }

    // --- Core Window & UIA Methods ---
    private static List<object> GetWindowsList()
    {
        var active = GetForegroundWindow();
        var list = new List<object>();
        EnumWindows((hwnd, _) =>
        {
            if (!IsWindowVisible(hwnd)) return true;
            var sb = new StringBuilder(512);
            GetWindowText(hwnd, sb, sb.Capacity);
            var title = sb.ToString().Trim();
            if (string.IsNullOrEmpty(title)) return true;
            if (!GetWindowRect(hwnd, out var r)) return true;
            var w = r.Right - r.Left;
            var h = r.Bottom - r.Top;
            if (w < 20 || h < 20) return true;
            GetWindowThreadProcessId(hwnd, out var pid);
            string app = "";
            try { app = Process.GetProcessById((int)pid).ProcessName; } catch { }
            list.Add(new
            {
                window_id = hwnd.ToInt64().ToString(),
                app_name = app,
                title,
                pid = (int)pid,
                bounds = new[] { r.Left, r.Top, w, h },
                is_active = hwnd == active
            });
            return true;
        }, IntPtr.Zero);
        return list;
    }

    private static int ListWindows()
    {
        WriteJson(GetWindowsList());
        return 0;
    }

    private static bool DoFocusWindow(string hwndStr)
    {
        if (!long.TryParse(hwndStr, out var hwndVal)) return false;
        var hwnd = new IntPtr(hwndVal);
        ShowWindow(hwnd, 9);
        return SetForegroundWindow(hwnd);
    }

    private static int FocusWindow(string hwndStr)
    {
        var ok = DoFocusWindow(hwndStr);
        WriteJson(new { ok });
        return ok ? 0 : 1;
    }

    private static Bitmap? CaptureWindowBitmap(IntPtr hwnd)
    {
        if (!GetWindowRect(hwnd, out var r)) return null;
        var w = Math.Max(1, r.Right - r.Left);
        var h = Math.Max(1, r.Bottom - r.Top);
        var bmp = new Bitmap(w, h, PixelFormat.Format32bppArgb);
        using var g = Graphics.FromImage(bmp);
        var hdc = g.GetHdc();
        var ok = PrintWindow(hwnd, hdc, 2); // PW_RENDERFULLCONTENT
        g.ReleaseHdc(hdc);
        if (!ok) { bmp.Dispose(); return null; }
        return bmp;
    }

    private static int CaptureWindow(string hwndStr, string outputPath)
    {
        if (!long.TryParse(hwndStr, out var hwndVal)) { WriteJson(new { ok = false }); return 1; }
        using var bmp = CaptureWindowBitmap(new IntPtr(hwndVal));
        if (bmp == null) { WriteJson(new { ok = false }); return 1; }
        bmp.Save(outputPath, ImageFormat.Png);
        WriteJson(new { ok = true });
        return 0;
    }

    private static List<object> GetAxTreeList(long hwndVal, int maxDepth, int maxNodes)
    {
        var root = AutomationElement.FromHandle(new IntPtr(hwndVal));
        var nodes = new List<object>();

        void Walk(AutomationElement el, int depth)
        {
            if (nodes.Count >= maxNodes || depth > maxDepth) return;
            try
            {
                var c = el.Current;
                var rect = c.BoundingRectangle;
                int w = rect.IsEmpty ? 0 : (int)Math.Round(rect.Width);
                int h = rect.IsEmpty ? 0 : (int)Math.Round(rect.Height);
                string val = "";
                if (el.TryGetCurrentPattern(ValuePattern.Pattern, out var vpObj) && vpObj is ValuePattern vp)
                    val = vp.Current.Value ?? "";
                if (w > 0 && h > 0 && (!string.IsNullOrEmpty(c.Name) || !string.IsNullOrEmpty(val)))
                {
                    nodes.Add(new
                    {
                        role = c.ControlType.ProgrammaticName.Replace("ControlType.", ""),
                        title = c.Name ?? "",
                        value = val,
                        bounds = new[] { (int)Math.Round(rect.X), (int)Math.Round(rect.Y), w, h },
                        enabled = c.IsEnabled,
                        focused = c.HasKeyboardFocus,
                        depth,
                        actions = el.GetSupportedPatterns().Select(p => p.ProgrammaticName).ToArray()
                    });
                }
                var walker = TreeWalker.ControlViewWalker;
                var child = walker.GetFirstChild(el);
                while (child != null && nodes.Count < maxNodes)
                {
                    Walk(child, depth + 1);
                    child = walker.GetNextSibling(child);
                }
            }
            catch { }
        }

        Walk(root, 0);
        return nodes;
    }

    private static int AxTree(string[] args)
    {
        if (!long.TryParse(args[1], out var hwndVal)) { WriteJson(Array.Empty<object>()); return 1; }
        int maxDepth = args.Length >= 3 && int.TryParse(args[2], out var d) ? d : 5;
        int maxNodes = args.Length >= 4 && int.TryParse(args[3], out var n) ? n : 120;
        WriteJson(GetAxTreeList(hwndVal, maxDepth, maxNodes));
        return 0;
    }

    private static bool DoAxPress(double x, double y)
    {
        var el = AutomationElement.FromPoint(new System.Windows.Point(x, y));
        if (el != null && el.TryGetCurrentPattern(InvokePattern.Pattern, out var pObj) && pObj is InvokePattern inv)
        {
            inv.Invoke();
            return true;
        }
        return false;
    }

    private static int AxPress(string xStr, string yStr)
    {
        if (!double.TryParse(xStr, out var x) || !double.TryParse(yStr, out var y)) { WriteJson(new { ok = false }); return 1; }
        var ok = DoAxPress(x, y);
        WriteJson(ok ? new { ok = true, method = "uia_invoke" } : new { ok = false });
        return 0;
    }

    private static bool DoAxSetValue(double x, double y, string text)
    {
        var el = AutomationElement.FromPoint(new System.Windows.Point(x, y));
        if (el != null && el.TryGetCurrentPattern(ValuePattern.Pattern, out var pObj) && pObj is ValuePattern vp)
        {
            vp.SetValue(text);
            return true;
        }
        return false;
    }

    private static int AxSetValue(string xStr, string yStr, string text)
    {
        if (!double.TryParse(xStr, out var x) || !double.TryParse(yStr, out var y)) { WriteJson(new { ok = false }); return 1; }
        var ok = DoAxSetValue(x, y, text);
        WriteJson(ok ? new { ok = true, method = "uia_set_value" } : new { ok = false });
        return 0;
    }

    // --- Persistent JSON-RPC Daemon ---
    private static int RunDaemon()
    {
        string? line;
        while ((line = Console.ReadLine()) != null)
        {
            try
            {
                using var doc = JsonDocument.Parse(line);
                var root = doc.RootElement;
                var cmd = root.TryGetProperty("cmd", out var cmdEl) ? cmdEl.GetString() ?? "" : "";
                switch (cmd)
                {
                    case "list-windows":
                        WriteJson(GetWindowsList());
                        break;
                    case "focus-window":
                        var wid = root.TryGetProperty("window_id", out var wEl) ? wEl.GetString() ?? "" : "";
                        WriteJson(new { ok = DoFocusWindow(wid) });
                        break;
                    case "ax-tree":
                        long hwndVal = root.TryGetProperty("window_id", out var hw) && long.TryParse(hw.GetString(), out var pv) ? pv : 0;
                        int maxDepth = root.TryGetProperty("max_depth", out var dEl) ? dEl.GetInt32() : 5;
                        int maxNodes = root.TryGetProperty("max_nodes", out var nEl) ? nEl.GetInt32() : 120;
                        WriteJson(hwndVal > 0 ? GetAxTreeList(hwndVal, maxDepth, maxNodes) : new List<object>());
                        break;
                    case "ax-press":
                        double px = root.TryGetProperty("x", out var pxEl) ? pxEl.GetDouble() : 0;
                        double py = root.TryGetProperty("y", out var pyEl) ? pyEl.GetDouble() : 0;
                        WriteJson(new { ok = DoAxPress(px, py) });
                        break;
                    case "ax-set-value":
                        double sx = root.TryGetProperty("x", out var sxEl) ? sxEl.GetDouble() : 0;
                        double sy = root.TryGetProperty("y", out var syEl) ? syEl.GetDouble() : 0;
                        string st = root.TryGetProperty("text", out var stEl) ? stEl.GetString() ?? "" : "";
                        WriteJson(new { ok = DoAxSetValue(sx, sy, st) });
                        break;
                    case "click":
                        int cx = root.TryGetProperty("x", out var cxEl) ? (int)Math.Round(cxEl.GetDouble()) : 0;
                        int cy = root.TryGetProperty("y", out var cyEl) ? (int)Math.Round(cyEl.GetDouble()) : 0;
                        bool dbl = root.TryGetProperty("double", out var dbEl) && dbEl.GetBoolean();
                        WriteJson(new { ok = NativeClick(cx, cy, dbl) });
                        break;
                    case "scroll":
                        int scx = root.TryGetProperty("x", out var scxEl) ? (int)Math.Round(scxEl.GetDouble()) : 0;
                        int scy = root.TryGetProperty("y", out var scyEl) ? (int)Math.Round(scyEl.GetDouble()) : 0;
                        int scn = root.TryGetProperty("notches", out var scnEl) ? scnEl.GetInt32() : 0;
                        WriteJson(new { ok = NativeScroll(scx, scy, scn) });
                        break;
                    case "type":
                        string tt = root.TryGetProperty("text", out var ttEl) ? ttEl.GetString() ?? "" : "";
                        WriteJson(new { ok = NativeTypeUnicode(tt) });
                        break;
                    case "quit":
                        WriteJson(new { ok = true });
                        return 0;
                    default:
                        WriteJson(new { error = $"unknown_command: {cmd}" });
                        break;
                }
            }
            catch (Exception ex)
            {
                WriteJson(new { error = ex.Message });
            }
        }
        return 0;
    }

    // --- Click-Through 4-Edge White Glow Overlay + AI Arrow + Mini PiP Preview ---
    // --- Per-pixel alpha layered window APIs (eliminates Magenta fringe) ---
    [DllImport("user32.dll", ExactSpelling = true, SetLastError = true)]
    private static extern bool UpdateLayeredWindow(
        IntPtr hwnd, IntPtr hdcDst, ref POINT pptDst, ref SIZE psize,
        IntPtr hdcSrc, ref POINT pptSrc, int crKey, ref BLENDFUNCTION pblend, int dwFlags);

    [DllImport("user32.dll", ExactSpelling = true, SetLastError = true)]
    private static extern IntPtr GetDC(IntPtr hWnd);

    [DllImport("user32.dll", ExactSpelling = true)]
    private static extern int ReleaseDC(IntPtr hWnd, IntPtr hDC);

    [DllImport("gdi32.dll", ExactSpelling = true, SetLastError = true)]
    private static extern IntPtr CreateCompatibleDC(IntPtr hDC);

    [DllImport("gdi32.dll", ExactSpelling = true, SetLastError = true)]
    private static extern bool DeleteDC(IntPtr hdc);

    [DllImport("gdi32.dll", ExactSpelling = true)]
    private static extern IntPtr SelectObject(IntPtr hDC, IntPtr hObject);

    [DllImport("gdi32.dll", ExactSpelling = true, SetLastError = true)]
    private static extern bool DeleteObject(IntPtr hObject);

    [StructLayout(LayoutKind.Sequential)]
    private struct POINT { public int x, y; }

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

    private sealed class ClickThroughForm : Form
    {
        protected override bool ShowWithoutActivation => true;

        protected override CreateParams CreateParams
        {
            get
            {
                var cp = base.CreateParams;
                cp.ExStyle |= 0x80000 | 0x20 | 0x80 | 0x08000000; // LAYERED | TRANSPARENT | TOOLWINDOW | NOACTIVATE
                return cp;
            }
        }

        public ClickThroughForm()
        {
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            TopMost = true;
            StartPosition = FormStartPosition.Manual;
        }

        public void RenderBitmap(Bitmap bmp, byte masterAlpha = 255)
        {
            if (!IsHandleCreated) return;
            IntPtr screenDc = GetDC(IntPtr.Zero);
            IntPtr memDc = CreateCompatibleDC(screenDc);
            IntPtr hBitmap = IntPtr.Zero;
            IntPtr oldBitmap = IntPtr.Zero;
            try
            {
                hBitmap = bmp.GetHbitmap(Color.FromArgb(0));
                oldBitmap = SelectObject(memDc, hBitmap);
                var size = new SIZE { cx = bmp.Width, cy = bmp.Height };
                var pointSource = new POINT { x = 0, y = 0 };
                var topPos = new POINT { x = Left, y = Top };
                var blend = new BLENDFUNCTION
                {
                    BlendOp = 0x00, // AC_SRC_OVER
                    BlendFlags = 0,
                    SourceConstantAlpha = masterAlpha,
                    AlphaFormat = 0x01 // AC_SRC_ALPHA
                };
                UpdateLayeredWindow(Handle, screenDc, ref topPos, ref size, memDc, ref pointSource, 0, ref blend, 2);
            }
            finally
            {
                ReleaseDC(IntPtr.Zero, screenDc);
                if (hBitmap != IntPtr.Zero)
                {
                    SelectObject(memDc, oldBitmap);
                    DeleteObject(hBitmap);
                }
                DeleteDC(memDc);
            }
        }
    }

    private static void DrawGlowBorder(Graphics g, int w, int h, string label, double breathPhase)
    {
        double pulse = 0.94 + 0.12 * Math.Sin(breathPhase);
        int edgeA = Math.Min(200, (int)Math.Round(135 * pulse));
        int grad = 32;

        using (var tb = new LinearGradientBrush(new Rectangle(0, 0, w, grad), Color.FromArgb(edgeA, 255, 255, 255), Color.FromArgb(0, 255, 255, 255), 90f))
            g.FillRectangle(tb, 0, 0, w, grad);
        using (var bb = new LinearGradientBrush(new Rectangle(0, h - grad, w, grad), Color.FromArgb(0, 255, 255, 255), Color.FromArgb(edgeA, 255, 255, 255), 90f))
            g.FillRectangle(bb, 0, h - grad, w, grad);
        using (var lb = new LinearGradientBrush(new Rectangle(0, 0, grad, h), Color.FromArgb(edgeA, 255, 255, 255), Color.FromArgb(0, 255, 255, 255), 0f))
            g.FillRectangle(lb, 0, 0, grad, h);
        using (var rb = new LinearGradientBrush(new Rectangle(w - grad, 0, grad, h), Color.FromArgb(0, 255, 255, 255), Color.FromArgb(edgeA, 255, 255, 255), 0f))
            g.FillRectangle(rb, w - grad, 0, grad, h);

        using var rim = new Pen(Color.FromArgb(Math.Min(245, (int)Math.Round(205 * pulse)), 255, 255, 255), 2f);
        g.DrawRectangle(rim, 0, 0, w - 1, h - 1);

        if (!string.IsNullOrEmpty(label))
        {
            string text = $"✦  {label}  ·  Esc to stop";
            using var font = new Font("Segoe UI", 9.5f, FontStyle.Bold);
            g.TextRenderingHint = System.Drawing.Text.TextRenderingHint.AntiAliasGridFit;
            var sz = g.MeasureString(text, font);
            int pillW = Math.Min(w - 32, (int)Math.Ceiling(sz.Width) + 28);
            int pillH = (int)Math.Ceiling(sz.Height) + 12;
            int pillX = Math.Max(16, (w - pillW) / 2);
            using var bg = new SolidBrush(Color.FromArgb(238, 248, 248, 252));
            using var border = new Pen(Color.FromArgb(255, 255, 255, 255), 1.4f);
            using var textBrush = new SolidBrush(Color.FromArgb(255, 24, 24, 30));
            using var pillPath = RoundedRect(new Rectangle(pillX, 14, pillW, pillH), pillH / 2);
            g.FillPath(bg, pillPath);
            g.DrawPath(border, pillPath);
            g.DrawString(text, font, textBrush, pillX + 14, 20);
        }
    }

    private static GraphicsPath RoundedRect(Rectangle bounds, int radius)
    {
        int d = Math.Max(2, radius * 2);
        var path = new GraphicsPath();
        path.AddArc(bounds.X, bounds.Y, d, d, 180, 90);
        path.AddArc(bounds.Right - d, bounds.Y, d, d, 270, 90);
        path.AddArc(bounds.Right - d, bounds.Bottom - d, d, d, 0, 90);
        path.AddArc(bounds.X, bounds.Bottom - d, d, d, 90, 90);
        path.CloseFigure();
        return path;
    }

    private static int ShowOverlay(string[] args)
    {
        int x = int.Parse(args[1]);
        int y = int.Parse(args[2]);
        int w = Math.Max(160, int.Parse(args[3]));
        int h = Math.Max(80, int.Parse(args[4]));
        string label = args.Length >= 6 ? args[5] : "my-pc-agent";
        int seconds = args.Length >= 7 && int.TryParse(args[6], out var s) ? Math.Clamp(s, 1, 60) : 3;

        using var form = new ClickThroughForm { Bounds = new Rectangle(x, y, w, h) };
        using var bmp = new Bitmap(w, h, PixelFormat.Format32bppPArgb);
        using (var g = Graphics.FromImage(bmp))
        {
            g.Clear(Color.Transparent);
            g.SmoothingMode = SmoothingMode.AntiAlias;
            DrawGlowBorder(g, w, h, label, 0);
        }
        var timer = new System.Windows.Forms.Timer { Interval = seconds * 1000 };
        timer.Tick += (_, _) => form.Close();
        form.Shown += (_, _) =>
        {
            form.RenderBitmap(bmp);
            timer.Start();
        };
        Application.Run(form);
        return 0;
    }

    private static int RunOverlayDaemon(string stateFile)
    {
        var screen = Screen.PrimaryScreen?.Bounds ?? new Rectangle(0, 0, 1920, 1080);
        var cancelFile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".my-pc-agent.cancel");

        string label = "my-pc-agent";
        string appName = "AI Working";
        bool visible = false;
        bool wasVisible = false;
        bool showCursor = false;
        double curX = 0, curY = 0, targetX = 0, targetY = 0;
        double ripple = 1.0, clickScale = 1.0, breathPhase = 0.0, highlightAlpha = 0.0;
        Rectangle? highlightRect = null;
        int lastClickSeq = 0;
        long targetHwnd = 0;
        DateTime lastStateMod = DateTime.MinValue;
        DateTime lastCancelMod = DateTime.MinValue;
        DateTime lastPreviewAt = DateTime.MinValue;
        Bitmap? pipBitmap = null;
        bool pipDirty = false;
        int pipTick = 0;
        object pipLock = new();

        using var overlay = new ClickThroughForm { Bounds = screen };
        using var pip = new ClickThroughForm
        {
            Bounds = new Rectangle(screen.Width - 314, screen.Height - 214, 290, 190)
        };
        using var overlayCanvas = new Bitmap(Math.Max(1, screen.Width), Math.Max(1, screen.Height), PixelFormat.Format32bppPArgb);
        using var pipCanvas = new Bitmap(290, 190, PixelFormat.Format32bppPArgb);

        void RenderOverlayFrame()
        {
            if (!visible)
            {
                using (var g = Graphics.FromImage(overlayCanvas)) g.Clear(Color.Transparent);
                overlay.RenderBitmap(overlayCanvas, 0);
                return;
            }
            using (var g = Graphics.FromImage(overlayCanvas))
            {
                g.Clear(Color.Transparent);
                g.SmoothingMode = SmoothingMode.AntiAlias;
                DrawGlowBorder(g, overlayCanvas.Width, overlayCanvas.Height, label, breathPhase);

                if (highlightRect.HasValue && highlightAlpha > 0.02)
                {
                    var r = highlightRect.Value;
                    using var hb = new SolidBrush(Color.FromArgb((int)(42 * highlightAlpha), 255, 255, 255));
                    using var hp = new Pen(Color.FromArgb((int)(230 * highlightAlpha), 255, 255, 255), 2f);
                    g.FillRectangle(hb, r);
                    g.DrawRectangle(hp, r);
                }

                if (showCursor)
                {
                    float tx = (float)curX;
                    float ty = (float)curY;
                    if (ripple < 1.0)
                    {
                        float rad = (float)(8 + ripple * 30);
                        int ra = (int)((1.0 - ripple) * 215);
                        using var rp = new Pen(Color.FromArgb(ra, 255, 255, 255), 2.5f);
                        g.DrawEllipse(rp, tx - rad, ty - rad, rad * 2, rad * 2);
                    }

                    float s = (float)clickScale;
                    var pts = new[]
                    {
                        new PointF(tx, ty),
                        new PointF(tx + 2 * s, ty + 22 * s),
                        new PointF(tx + 8 * s, ty + 16 * s),
                        new PointF(tx + 12.5f * s, ty + 24.5f * s),
                        new PointF(tx + 16 * s, ty + 22.8f * s),
                        new PointF(tx + 11.5f * s, ty + 14.5f * s),
                        new PointF(tx + 19 * s, ty + 14.2f * s)
                    };
                    using var fill = new SolidBrush(Color.FromArgb(245, 22, 22, 26));
                    using var stroke = new Pen(Color.White, 1.8f);
                    g.FillPolygon(fill, pts);
                    g.DrawPolygon(stroke, pts);
                }
            }
            overlay.RenderBitmap(overlayCanvas, 255);
        }

        void RenderPipFrame()
        {
            if (!visible || targetHwnd <= 0)
            {
                using (var g = Graphics.FromImage(pipCanvas)) g.Clear(Color.Transparent);
                pip.RenderBitmap(pipCanvas, 0);
                return;
            }
            using (var g = Graphics.FromImage(pipCanvas))
            {
                g.Clear(Color.Transparent);
                g.SmoothingMode = SmoothingMode.AntiAlias;
                g.TextRenderingHint = System.Drawing.Text.TextRenderingHint.AntiAliasGridFit;
                using var cardPath = RoundedRect(new Rectangle(1, 1, pipCanvas.Width - 2, pipCanvas.Height - 2), 12);
                using var bg = new SolidBrush(Color.FromArgb(242, 248, 248, 252));
                using var border = new Pen(Color.FromArgb(255, 255, 255, 255), 1.5f);
                g.FillPath(bg, cardPath);
                g.DrawPath(border, cardPath);

                int dotAlpha = (int)((0.55 + 0.45 * Math.Sin(breathPhase * 1.5)) * 255);
                using var dot = new SolidBrush(Color.FromArgb(dotAlpha, 40, 185, 108));
                g.FillEllipse(dot, 12, 11, 9, 9);

                using var titleFont = new Font("Segoe UI", 8.5f, FontStyle.Bold);
                using var subFont = new Font("Segoe UI", 7.8f, FontStyle.Regular);
                using var titleBrush = new SolidBrush(Color.FromArgb(255, 24, 24, 30));
                using var subBrush = new SolidBrush(Color.FromArgb(255, 88, 88, 98));
                var shortApp = appName.Length > 24 ? appName[..24] : appName;
                g.DrawString(shortApp, titleFont, titleBrush, 26, 8);
                var st = label.Length > 18 ? label[..18] : label;
                var sz = g.MeasureString(st, subFont);
                g.DrawString(st, subFont, subBrush, pipCanvas.Width - sz.Width - 10, 9);

                var thumbRect = new Rectangle(8, 32, pipCanvas.Width - 16, pipCanvas.Height - 40);
                using var dark = new SolidBrush(Color.FromArgb(240, 26, 26, 30));
                g.FillRectangle(dark, thumbRect);
                lock (pipLock)
                {
                    if (pipBitmap != null) g.DrawImage(pipBitmap, thumbRect);
                }
            }
            pip.RenderBitmap(pipCanvas, 255);
        }

        var timer = new System.Windows.Forms.Timer { Interval = 33 }; // ~30 FPS (smooth + low CPU)
        timer.Tick += (_, _) =>
        {
            if (File.Exists(cancelFile))
            {
                var cm = File.GetLastWriteTimeUtc(cancelFile);
                if (cm > lastCancelMod)
                {
                    lastCancelMod = cm;
                    visible = false;
                }
            }

            if (File.Exists(stateFile))
            {
                var sm = File.GetLastWriteTimeUtc(stateFile);
                if (sm > lastStateMod)
                {
                    lastStateMod = sm;
                    try
                    {
                        using var doc = JsonDocument.Parse(File.ReadAllText(stateFile));
                        var root = doc.RootElement;
                        if (root.TryGetProperty("stop", out var stopEl) && stopEl.GetBoolean())
                        {
                            visible = false;
                            RenderOverlayFrame();
                            RenderPipFrame();
                            overlay.Close();
                            pip.Close();
                            return;
                        }
                        if (root.TryGetProperty("visible", out var vEl)) visible = vEl.GetBoolean();
                        if (root.TryGetProperty("label", out var lEl)) { label = lEl.GetString() ?? label; pipDirty = true; }
                        if (root.TryGetProperty("app_name", out var aEl) && !string.IsNullOrEmpty(aEl.GetString()))
                        {
                            appName = aEl.GetString()!;
                            pipDirty = true;
                        }
                        if (root.TryGetProperty("window_id", out var wEl))
                        {
                            if (wEl.ValueKind == JsonValueKind.String && long.TryParse(wEl.GetString(), out var wid)) targetHwnd = wid;
                            else if (wEl.ValueKind == JsonValueKind.Number) targetHwnd = wEl.GetInt64();
                            pipDirty = true;
                        }
                        if (root.TryGetProperty("highlight_rect", out var hr) && hr.GetArrayLength() == 4)
                        {
                            highlightRect = new Rectangle(
                                (int)hr[0].GetDouble(), (int)hr[1].GetDouble(),
                                (int)hr[2].GetDouble(), (int)hr[3].GetDouble());
                            highlightAlpha = 1.0;
                        }
                        if (root.TryGetProperty("cursor_x", out var cxEl) && root.TryGetProperty("cursor_y", out var cyEl))
                        {
                            targetX = cxEl.GetDouble();
                            targetY = cyEl.GetDouble();
                            if (!showCursor) { curX = targetX; curY = targetY; showCursor = true; }
                        }
                        if (root.TryGetProperty("click_seq", out var sqEl) && sqEl.GetInt32() > lastClickSeq)
                        {
                            lastClickSeq = sqEl.GetInt32();
                            ripple = 0.0;
                            clickScale = 0.84;
                        }
                    }
                    catch { }
                }
            }

            // No auto-hide: stays visible continuously until visible=false or double-Esc.
            if (visible)
            {
                wasVisible = true;
                breathPhase += 0.11;
                if (showCursor)
                {
                    curX += (targetX - curX) * 0.34;
                    curY += (targetY - curY) * 0.34;
                }
                if (ripple < 1.0) ripple = Math.Min(1.0, ripple + 0.085);
                if (clickScale < 1.0) clickScale = Math.Min(1.0, clickScale + 0.06);
                if (highlightAlpha > 0.0) highlightAlpha = Math.Max(0.0, highlightAlpha - 0.05);
                RenderOverlayFrame();

                if (targetHwnd > 0 && (DateTime.UtcNow - lastPreviewAt).TotalMilliseconds > 550)
                {
                    lastPreviewAt = DateTime.UtcNow;
                    long captureTarget = targetHwnd;
                    _ = Task.Run(() =>
                    {
                        var bmp = CaptureWindowBitmap(new IntPtr(captureTarget));
                        if (bmp != null)
                        {
                            lock (pipLock)
                            {
                                pipBitmap?.Dispose();
                                pipBitmap = bmp;
                            }
                            pipDirty = true;
                        }
                    });
                }
                pipTick++;
                if (pipDirty || pipTick % 4 == 0)
                {
                    pipDirty = false;
                    RenderPipFrame();
                }
            }
            else if (wasVisible)
            {
                // Clear both layered windows ONCE when hiding — 0% CPU while idle.
                wasVisible = false;
                RenderOverlayFrame();
                RenderPipFrame();
            }
        };

        overlay.Show();
        pip.Show();
        timer.Start();
        Application.Run(overlay);
        return 0;
    }
}
