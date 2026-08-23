using System.Drawing.Drawing2D;

namespace Aspin.Desktop;

internal sealed class PulseDot : Control
{
    private readonly System.Windows.Forms.Timer _timer;
    private float _phase;
    private bool _live = true;
    private Color _color = HudTheme.Mint;

    public PulseDot()
    {
        SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.UserPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.SupportsTransparentBackColor, true);
        BackColor = Color.Transparent;
        Size = new Size(18, 18);
        _timer = new System.Windows.Forms.Timer { Interval = 40 };
        _timer.Tick += (_, _) =>
        {
            if (!_live)
            {
                return;
            }

            _phase += 0.11f;
            if (_phase > MathF.PI * 2)
            {
                _phase = 0;
            }

            Invalidate();
        };
        _timer.Start();
    }

    public void SetState(bool live, Color color)
    {
        _live = live;
        _color = color;
        Invalidate();
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
        var cx = Width / 2f;
        var cy = Height / 2f;
        var pulse = _live ? 0.45f + 0.55f * (0.5f + 0.5f * MathF.Sin(_phase)) : 0.25f;
        var halo = Math.Max(6f, Math.Min(Width, Height) * 0.42f * (0.7f + pulse));
        using var glow = new SolidBrush(Color.FromArgb((int)(70 * pulse), _color));
        e.Graphics.FillEllipse(glow, cx - halo, cy - halo, halo * 2, halo * 2);
        var core = 5.2f;
        using var fill = new SolidBrush(_color);
        e.Graphics.FillEllipse(fill, cx - core, cy - core, core * 2, core * 2);
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            _timer.Stop();
            _timer.Dispose();
        }

        base.Dispose(disposing);
    }
}

internal sealed class ChromeButton : Button
{
    public ChromeButton(string text)
    {
        Text = text;
        Size = new Size(32, 28);
        FlatStyle = FlatStyle.Flat;
        FlatAppearance.BorderSize = 0;
        FlatAppearance.MouseOverBackColor = Color.FromArgb(40, 48, 62);
        FlatAppearance.MouseDownBackColor = Color.FromArgb(56, 64, 80);
        BackColor = Color.Transparent;
        ForeColor = HudTheme.Mute;
        Font = new Font("Segoe UI", 10F, FontStyle.Bold);
        TabStop = true;
        Cursor = Cursors.Hand;
        Margin = new Padding(0);
    }
}

internal sealed class PillButton : Button
{
    public PillButton(string text, Color fill)
    {
        Text = text;
        AutoSize = true;
        FlatStyle = FlatStyle.Flat;
        FlatAppearance.BorderSize = 0;
        BackColor = fill;
        ForeColor = HudTheme.Text;
        Font = HudTheme.BodySmall;
        Padding = new Padding(16, 7, 16, 7);
        Cursor = Cursors.Hand;
        TabStop = true;
        Margin = new Padding(0);
        HudTheme.EnableDoubleBuffer(this);
    }

    protected override void OnResize(EventArgs e)
    {
        base.OnResize(e);
        HudTheme.RoundControl(this, Height);
    }
}

internal class HudCard : Panel
{
    private Color _accent = HudTheme.Gold;

    public HudCard()
    {
        BackColor = HudTheme.Card;
        Padding = new Padding(12, 10, 10, 10);
        HudTheme.EnableDoubleBuffer(this);
        Resize += (_, _) => HudTheme.RoundControl(this, 14);
    }

    public Color Accent
    {
        get => _accent;
        set
        {
            _accent = value;
            Invalidate();
        }
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        base.OnPaint(e);
        e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
        using var border = new Pen(HudTheme.Line, 1f);
        using var path = HudTheme.RoundRect(new Rectangle(0, 0, Width - 1, Height - 1), 14);
        e.Graphics.DrawPath(border, path);
        using var accent = new SolidBrush(_accent);
        e.Graphics.FillRectangle(accent, 0, 10, 3, Math.Max(8, Height - 20));
    }
}
