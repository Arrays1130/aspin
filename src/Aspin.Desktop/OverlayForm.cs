using System.Drawing.Drawing2D;

namespace Aspin.Desktop;

/// <summary>Cinematic gold caption — stays readable on any wallpaper.</summary>
internal class OverlayForm : Form
{
    private readonly Label _kicker;
    private readonly Label _label;
    private readonly Button _closeButton;
    private readonly System.Windows.Forms.Timer _timer = new();
    private bool _persistent;

    public OverlayForm()
    {
        FormBorderStyle = FormBorderStyle.None;
        ShowInTaskbar = false;
        TopMost = true;
        StartPosition = FormStartPosition.Manual;
        BackColor = HudTheme.Ink;
        Opacity = 0.94;
        Width = Math.Min(Screen.FromPoint(Cursor.Position).WorkingArea.Width - 80, 860);
        Height = 132;
        KeyPreview = true;
        AccessibleName = "CAST caption";
        AccessibleDescription = "On-screen caption. Press Escape to dismiss.";

        _kicker = new Label
        {
            Text = "CAST",
            AutoSize = false,
            Height = 22,
            Dock = DockStyle.Top,
            TextAlign = ContentAlignment.MiddleCenter,
            Font = HudTheme.Kicker,
            ForeColor = HudTheme.Gold,
            BackColor = Color.Transparent,
            Padding = new Padding(0, 8, 0, 0),
        };
        _label = new Label
        {
            AutoSize = false,
            Dock = DockStyle.Fill,
            TextAlign = ContentAlignment.MiddleCenter,
            ForeColor = HudTheme.Gold,
            Font = HudTheme.Caption,
            BackColor = Color.Transparent,
            Padding = new Padding(28, 4, 48, 16),
        };
        _closeButton = new ChromeButton("✕")
        {
            Size = new Size(34, 34),
            Visible = false,
            Anchor = AnchorStyles.Top | AnchorStyles.Right,
            BackColor = Color.FromArgb(36, 40, 48),
            ForeColor = HudTheme.Text,
            AccessibleName = "Dismiss caption",
        };
        _closeButton.Click += (_, _) => Dismiss();

        Controls.Add(_label);
        Controls.Add(_kicker);
        Controls.Add(_closeButton);
        _closeButton.BringToFront();

        Paint += (_, e) =>
        {
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            using var border = new Pen(Color.FromArgb(200, HudTheme.Gold), 1.6f);
            using var path = HudTheme.RoundRect(new Rectangle(1, 1, Width - 3, Height - 3), 18);
            e.Graphics.DrawPath(border, path);
            using var accent = new SolidBrush(HudTheme.Gold);
            e.Graphics.FillRectangle(accent, 18, 0, Math.Max(40, Width - 36), 3);
        };

        _timer.Tick += (_, _) =>
        {
            _timer.Stop();
            if (!_persistent)
            {
                Hide();
            }
        };
        KeyDown += (_, e) =>
        {
            if (e.KeyCode == Keys.Escape)
            {
                e.Handled = true;
                Dismiss();
            }
        };
    }

    protected override bool ShowWithoutActivation => true;

    protected override CreateParams CreateParams
    {
        get
        {
            var cp = base.CreateParams;
            cp.ExStyle |= 0x00000008;
            cp.ExStyle |= 0x00000080;
            cp.ExStyle |= 0x08000000;
            // Let clicks pass through to CAST (MIC / STOP). Dismiss with Esc.
            cp.ExStyle |= 0x00000020;
            cp.ClassStyle |= 0x00020000;
            return cp;
        }
    }

    internal static bool ShouldPersist(string text)
    {
        if (string.IsNullOrWhiteSpace(text))
        {
            return false;
        }

        return !text.Contains("Walang audio", StringComparison.OrdinalIgnoreCase)
            && !text.Contains("click MIC", StringComparison.OrdinalIgnoreCase)
            && !text.Contains("Narinig ko lang ingay", StringComparison.OrdinalIgnoreCase);
    }

    public void ShowLine(string text, double seconds)
    {
        _persistent = false;
        _closeButton.Visible = false;
        LayoutText(text, persistent: false);
        _timer.Stop();
        _timer.Interval = (int)Math.Clamp(seconds * 1000, 800, 2500);
        if (!Visible)
        {
            Show();
        }

        BringToFront();
        _timer.Start();
    }

    public void ShowPersistent(string text)
    {
        _persistent = true;
        _timer.Stop();
        LayoutText(text, persistent: true);
        // Overlay is click-through so CAST MIC/STOP stay usable. Esc dismisses.
        _closeButton.Visible = false;
        if (!Visible)
        {
            Show();
        }

        BringToFront();
    }

    public void UpdateStreaming(string text)
    {
        _persistent = true;
        _timer.Stop();
        LayoutText(text, persistent: true);
        _closeButton.Visible = false;
        if (!Visible)
        {
            Show();
        }

        BringToFront();
    }

    public void FinalizeStreaming(string text, double seconds = 2.5)
    {
        _persistent = false;
        LayoutText(text, persistent: false);
        _closeButton.Visible = false;
        if (!Visible)
        {
            Show();
        }

        BringToFront();
        _timer.Stop();
        _timer.Interval = (int)Math.Clamp(seconds * 1000, 1200, 4000);
        _timer.Start();
    }

    public void Dismiss()
    {
        _persistent = false;
        _timer.Stop();
        _closeButton.Visible = false;
        Hide();
    }

    private void PlaceClose()
    {
        _closeButton.Location = new Point(Width - _closeButton.Width - 10, 8);
        HudTheme.RoundControl(_closeButton, 10);
    }

    private void LayoutText(string text, bool persistent)
    {
        _label.Text = text;
        var area = Screen.FromPoint(Cursor.Position).WorkingArea;
        var maxWidth = Math.Min(area.Width - 80, persistent ? 880 : 1080);
        var fontSize = persistent && text.Length > 80 ? 18F : persistent ? 22F : 30F;
        _label.Font = new Font("Segoe UI", fontSize, FontStyle.Bold);

        using var g = CreateGraphics();
        var layout = new SizeF(maxWidth - 76, 600);
        var measured = g.MeasureString(text, _label.Font, layout);
        Width = Math.Clamp((int)measured.Width + 76, 300, maxWidth);
        Height = Math.Clamp((int)measured.Height + 58, 88, Math.Min(360, area.Height / 2));
        Left = area.Left + (area.Width - Width) / 2;
        Top = area.Top + (int)(area.Height * 0.20);
        HudTheme.RoundControl(this, 20);
        PlaceClose();
        Invalidate();
    }
}
