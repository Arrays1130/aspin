using System.Drawing.Drawing2D;

namespace Aspin.Desktop;

internal sealed class AskPopupForm : Form
{
    public AskPopupForm(string title, string message)
    {
        FormBorderStyle = FormBorderStyle.None;
        ShowInTaskbar = false;
        TopMost = true;
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = HudTheme.Card;
        ForeColor = HudTheme.Text;
        Padding = new Padding(0);
        Width = 500;
        Opacity = 0.97;
        KeyPreview = true;
        AccessibleRole = AccessibleRole.Alert;
        AccessibleName = string.IsNullOrWhiteSpace(title) ? "CAST answer" : title;
        AccessibleDescription = message;

        var kicker = new Label
        {
            Text = "CAST  ·  SAGOT",
            AutoSize = true,
            Font = HudTheme.Kicker,
            ForeColor = HudTheme.Gold,
            MaximumSize = new Size(400, 0),
        };
        var heading = new Label
        {
            Text = string.IsNullOrWhiteSpace(title) ? "CAST" : title,
            AutoSize = true,
            Font = HudTheme.PopupTitle,
            ForeColor = HudTheme.Text,
            MaximumSize = new Size(400, 0),
            Padding = new Padding(0, 4, 0, 0),
        };
        var body = new Label
        {
            Text = message,
            AutoSize = true,
            MaximumSize = new Size(430, 0),
            Font = HudTheme.PopupBody,
            ForeColor = Color.FromArgb(220, 226, 236),
            Padding = new Padding(0, 10, 0, 4),
            AccessibleRole = AccessibleRole.Alert,
            AccessibleName = message,
        };

        var closeButton = new ChromeButton("✕")
        {
            Size = new Size(32, 32),
            BackColor = HudTheme.CardHot,
            ForeColor = HudTheme.Text,
            AccessibleName = "Close answer popup",
        };
        closeButton.Click += (_, _) => Close();

        var headerRow = new Panel
        {
            Dock = DockStyle.Top,
            AutoSize = true,
            MinimumSize = new Size(440, 44),
            Padding = new Padding(0, 0, 40, 0),
            BackColor = Color.Transparent,
        };
        var titles = new FlowLayoutPanel
        {
            AutoSize = true,
            FlowDirection = FlowDirection.TopDown,
            WrapContents = false,
            BackColor = Color.Transparent,
            Location = new Point(0, 0),
        };
        titles.Controls.Add(kicker);
        titles.Controls.Add(heading);
        headerRow.Controls.Add(titles);
        headerRow.Controls.Add(closeButton);
        headerRow.Resize += (_, _) =>
        {
            closeButton.Location = new Point(Math.Max(0, headerRow.ClientSize.Width - closeButton.Width), 0);
            HudTheme.RoundControl(closeButton, 10);
        };

        var root = new FlowLayoutPanel
        {
            Dock = DockStyle.Fill,
            FlowDirection = FlowDirection.TopDown,
            WrapContents = false,
            AutoSize = true,
            AutoSizeMode = AutoSizeMode.GrowAndShrink,
            Padding = new Padding(22, 18, 18, 18),
            BackColor = Color.Transparent,
        };
        root.Controls.Add(headerRow);
        root.Controls.Add(body);
        Controls.Add(root);

        AutoSize = true;
        AutoSizeMode = AutoSizeMode.GrowAndShrink;

        Paint += (_, e) =>
        {
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            using var border = new Pen(HudTheme.Gold, 1.5f);
            using var path = HudTheme.RoundRect(new Rectangle(1, 1, Width - 3, Height - 3), 18);
            e.Graphics.DrawPath(border, path);
            using var accent = new SolidBrush(HudTheme.Gold);
            e.Graphics.FillRectangle(accent, 0, 16, 4, Math.Max(24, Height - 32));
        };

        Shown += (_, _) =>
        {
            closeButton.Location = new Point(Math.Max(0, headerRow.ClientSize.Width - closeButton.Width), 0);
            HudTheme.RoundControl(this, 20);
            HudTheme.RoundControl(closeButton, 10);
            closeButton.Focus();
        };
        KeyDown += (_, e) =>
        {
            if (e.KeyCode == Keys.Escape)
            {
                e.Handled = true;
                Close();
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
            cp.ExStyle |= 0x08000000;
            cp.ClassStyle |= 0x00020000;
            return cp;
        }
    }
}
