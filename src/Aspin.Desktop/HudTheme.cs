using System.Drawing.Drawing2D;
using System.Reflection;
using System.Runtime.InteropServices;

namespace Aspin.Desktop;

internal static class HudTheme
{
    public static readonly Color Bg = Color.FromArgb(9, 11, 15);
    public static readonly Color Surface = Color.FromArgb(14, 17, 23);
    public static readonly Color Card = Color.FromArgb(20, 24, 32);
    public static readonly Color CardHot = Color.FromArgb(26, 32, 42);
    public static readonly Color Line = Color.FromArgb(48, 56, 72);
    public static readonly Color Gold = Color.FromArgb(255, 214, 10);
    public static readonly Color GoldDim = Color.FromArgb(180, 150, 20);
    public static readonly Color Mint = Color.FromArgb(72, 228, 176);
    public static readonly Color Ember = Color.FromArgb(255, 148, 48);
    public static readonly Color Danger = Color.FromArgb(255, 92, 96);
    public static readonly Color Text = Color.FromArgb(238, 241, 248);
    public static readonly Color Mute = Color.FromArgb(128, 138, 156);
    public static readonly Color Ink = Color.FromArgb(8, 10, 14);

    public static readonly Font Wordmark = new("Segoe UI Semibold", 17F);
    public static readonly Font Kicker = new("Segoe UI", 7.5F, FontStyle.Bold);
    public static readonly Font Body = new("Segoe UI Semibold", 10.5F);
    public static readonly Font BodySmall = new("Segoe UI Semibold", 9.5F);
    public static readonly Font Meta = new("Segoe UI", 8F);
    public static readonly Font Mono = new("Consolas", 8.25F);
    public static readonly Font Caption = new("Segoe UI", 26F, FontStyle.Bold);
    public static readonly Font PopupTitle = new("Segoe UI Semibold", 13F);
    public static readonly Font PopupBody = new("Segoe UI", 11.25F);

    public static Color StatusColor(string status) =>
        status switch
        {
            "LISTENING" => Mint,
            "TRANSCRIBING" => Gold,
            "QUEUED" => Ember,
            "ACTING" => Ember,
            "PLANNING" => Gold,
            "WARMING" => Gold,
            "STOPPED" => Danger,
            "DEGRADED" => Danger,
            _ => Mute,
        };

    public static void EnableDoubleBuffer(Control control)
    {
        typeof(Control)
            .GetProperty("DoubleBuffered", BindingFlags.Instance | BindingFlags.NonPublic)
            ?.SetValue(control, true, null);
    }

    public static GraphicsPath RoundRect(Rectangle bounds, int radius)
    {
        var path = new GraphicsPath();
        var d = Math.Max(2, radius * 2);
        var arc = new Rectangle(bounds.Location, new Size(d, d));
        path.AddArc(arc, 180, 90);
        arc.X = bounds.Right - d;
        path.AddArc(arc, 270, 90);
        arc.Y = bounds.Bottom - d;
        path.AddArc(arc, 0, 90);
        arc.X = bounds.Left;
        path.AddArc(arc, 90, 90);
        path.CloseFigure();
        return path;
    }

    public static void RoundControl(Control control, int radius)
    {
        if (control.Width < 4 || control.Height < 4)
        {
            return;
        }

        try
        {
            control.Region = Region.FromHrgn(CreateRoundRectRgn(0, 0, control.Width, control.Height, radius, radius));
        }
        catch
        {
        }
    }

    public static void ApplySystemChrome(Form form)
    {
        try
        {
            var dark = 1;
            DwmSetWindowAttribute(form.Handle, 20, ref dark, sizeof(int));
            var round = 2;
            DwmSetWindowAttribute(form.Handle, 33, ref round, sizeof(int));
        }
        catch
        {
        }
    }

    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);

    [DllImport("gdi32.dll")]
    private static extern IntPtr CreateRoundRectRgn(int nLeftRect, int nTopRect, int nRightRect, int nBottomRect, int nWidthEllipse, int nHeightEllipse);

    [DllImport("user32.dll")]
    public static extern bool ReleaseCapture();

    [DllImport("user32.dll")]
    public static extern IntPtr SendMessage(IntPtr hWnd, int msg, int wParam, int lParam);
}
