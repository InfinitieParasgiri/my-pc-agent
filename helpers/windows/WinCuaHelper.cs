using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Windows.Automation;
using System.Windows.Forms;

namespace WinCuaHelper;

internal static class Program
{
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

    [StructLayout(LayoutKind.Sequential)]
    private struct RECT
    {
        public int Left, Top, Right, Bottom;
    }

    private static void WriteJson(object obj)
    {
        Console.WriteLine(JsonSerializer.Serialize(obj));
    }

    [STAThread]
    private static int Main(string[] args)
    {
        if (args.Length == 0)
        {
            WriteJson(new { error = "missing_command" });
            return 1;
        }

        return args[0] switch
        {
            "list-windows" => ListWindows(),
            "focus-window" when args.Length >= 2 => FocusWindow(args[1]),
            "capture-window" when args.Length >= 3 => CaptureWindow(args[1], args[2]),
            "ax-tree" when args.Length >= 2 => AxTree(args),
            "ax-press" when args.Length >= 3 => AxPress(args[1], args[2]),
            "ax-set-value" when args.Length >= 4 => AxSetValue(args[1], args[2], args[3]),
            "overlay" when args.Length >= 5 => ShowOverlay(args),
            _ => Unknown(args[0])
        };
    }

    private static int Unknown(string cmd)
    {
        WriteJson(new { error = $"unknown_command: {cmd}" });
        return 1;
    }

    private static int ListWindows()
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
        WriteJson(list);
        return 0;
    }

    private static int FocusWindow(string hwndStr)
    {
        if (!long.TryParse(hwndStr, out var hwndVal)) { WriteJson(new { ok = false }); return 1; }
        var hwnd = new IntPtr(hwndVal);
        ShowWindow(hwnd, 9);
        WriteJson(new { ok = SetForegroundWindow(hwnd) });
        return 0;
    }

    private static int CaptureWindow(string hwndStr, string outputPath)
    {
        if (!long.TryParse(hwndStr, out var hwndVal)) { WriteJson(new { ok = false }); return 1; }
        var hwnd = new IntPtr(hwndVal);
        if (!GetWindowRect(hwnd, out var r)) { WriteJson(new { ok = false }); return 1; }
        var w = Math.Max(1, r.Right - r.Left);
        var h = Math.Max(1, r.Bottom - r.Top);
        using var bmp = new Bitmap(w, h, PixelFormat.Format32bppArgb);
        using var g = Graphics.FromImage(bmp);
        var hdc = g.GetHdc();
        var ok = PrintWindow(hwnd, hdc, 2); // PW_RENDERFULLCONTENT
        g.ReleaseHdc(hdc);
        if (ok) bmp.Save(outputPath, ImageFormat.Png);
        WriteJson(new { ok });
        return ok ? 0 : 1;
    }

    private static int AxTree(string[] args)
    {
        if (!long.TryParse(args[1], out var hwndVal)) { WriteJson(Array.Empty<object>()); return 1; }
        int maxDepth = args.Length >= 3 && int.TryParse(args[2], out var d) ? d : 5;
        int maxNodes = args.Length >= 4 && int.TryParse(args[3], out var n) ? n : 120;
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
        WriteJson(nodes);
        return 0;
    }

    private static int AxPress(string xStr, string yStr)
    {
        if (!double.TryParse(xStr, out var x) || !double.TryParse(yStr, out var y))
        {
            WriteJson(new { ok = false });
            return 1;
        }
        var el = AutomationElement.FromPoint(new System.Windows.Point(x, y));
        if (el != null && el.TryGetCurrentPattern(InvokePattern.Pattern, out var pObj) && pObj is InvokePattern inv)
        {
            inv.Invoke();
            WriteJson(new { ok = true, method = "uia_invoke" });
            return 0;
        }
        WriteJson(new { ok = false });
        return 0;
    }

    private static int AxSetValue(string xStr, string yStr, string text)
    {
        if (!double.TryParse(xStr, out var x) || !double.TryParse(yStr, out var y))
        {
            WriteJson(new { ok = false });
            return 1;
        }
        var el = AutomationElement.FromPoint(new System.Windows.Point(x, y));
        if (el != null && el.TryGetCurrentPattern(ValuePattern.Pattern, out var pObj) && pObj is ValuePattern vp)
        {
            vp.SetValue(text);
            WriteJson(new { ok = true, method = "uia_set_value" });
            return 0;
        }
        WriteJson(new { ok = false });
        return 0;
    }

    private static int ShowOverlay(string[] args)
    {
        int x = int.Parse(args[1]);
        int y = int.Parse(args[2]);
        int w = Math.Max(120, int.Parse(args[3]));
        int h = Math.Max(48, int.Parse(args[4]));
        string label = args.Length >= 6 ? args[5] : "my-pc-agent";
        int seconds = args.Length >= 7 && int.TryParse(args[6], out var s) ? Math.Clamp(s, 1, 30) : 3;

        using var form = new Form
        {
            FormBorderStyle = FormBorderStyle.None,
            ShowInTaskbar = false,
            TopMost = true,
            StartPosition = FormStartPosition.Manual,
            Bounds = new Rectangle(x, y, w, h),
            BackColor = Color.Magenta,
            TransparencyKey = Color.Magenta
        };
        form.Paint += (_, e) =>
        {
            using var outerPen = new Pen(Color.FromArgb(140, 22, 22, 26), 18);
            e.Graphics.DrawRectangle(outerPen, 9, 9, w - 18, h - 18);
            using var innerPen = new Pen(Color.FromArgb(200, 195, 195, 205), 2);
            e.Graphics.DrawRectangle(innerPen, 12, 12, w - 24, h - 24);
            string text = $"*  {label}  -  Esc to stop";
            int pillW = Math.Min(w - 32, text.Length * 7 + 28);
            int pillX = Math.Max(16, (w - pillW) / 2);
            using var brush = new SolidBrush(Color.FromArgb(220, 28, 28, 32));
            e.Graphics.FillRectangle(brush, pillX, 18, pillW, 26);
            TextRenderer.DrawText(e.Graphics, text, SystemFonts.DefaultFont, new Point(pillX + 12, 24), Color.WhiteSmoke);
        };
        var timer = new System.Windows.Forms.Timer { Interval = seconds * 1000 };
        timer.Tick += (_, _) => form.Close();
        form.Shown += (_, _) => timer.Start();
        Application.Run(form);
        return 0;
    }
}
