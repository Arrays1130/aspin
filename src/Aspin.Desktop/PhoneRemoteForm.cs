using System.Drawing.Drawing2D;
using QRCoder;

namespace Aspin.Desktop;

internal sealed class PhoneRemoteForm : Form
{
    private readonly string _url;

    public PhoneRemoteForm(
        string url,
        string lanIp,
        int port,
        IReadOnlyList<string>? lanIps = null,
        Action? onRotateToken = null)
    {
        _url = url ?? "";
        FormBorderStyle = FormBorderStyle.None;
        ShowInTaskbar = false;
        TopMost = true;
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = HudTheme.Card;
        ForeColor = HudTheme.Text;
        Width = 440;
        Height = 580;
        Opacity = 0.98;
        KeyPreview = true;
        AccessibleName = "CAST phone remote";
        AccessibleDescription = "Scan the QR code on the same Wi-Fi to control CAST from your phone.";

        var ips = (lanIps ?? Array.Empty<string>())
            .Where(ip => !string.IsNullOrWhiteSpace(ip))
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .ToList();
        if (!string.IsNullOrWhiteSpace(lanIp) && !ips.Contains(lanIp, StringComparer.OrdinalIgnoreCase))
        {
            ips.Insert(0, lanIp);
        }

        var loopbackOnly = ips.Count == 0
            || ips.All(ip => ip.StartsWith("127.", StringComparison.Ordinal));

        var kicker = new Label
        {
            Text = "CAST  ·  PHONE",
            AutoSize = true,
            Font = HudTheme.Kicker,
            ForeColor = HudTheme.Gold,
        };
        var heading = new Label
        {
            Text = "Scan to open CAST",
            AutoSize = true,
            Font = HudTheme.PopupTitle,
            ForeColor = HudTheme.Text,
            Padding = new Padding(0, 4, 0, 0),
        };
        var hint = new Label
        {
            Text = loopbackOnly
                ? "WARN: only loopback IP detected (VPN/Wi‑Fi?). Phone may not connect. Prefer a 192.168.x.x address."
                : "Same Wi‑Fi + HTTPS. Token persists across CAST restarts. Hold Dictate to talk. No internet needed.",
            AutoSize = true,
            MaximumSize = new Size(360, 0),
            Font = HudTheme.BodySmall,
            ForeColor = loopbackOnly ? Color.FromArgb(255, 180, 120) : HudTheme.Mute,
            Padding = new Padding(0, 8, 0, 8),
        };

        var qrBox = new PictureBox
        {
            Size = new Size(240, 240),
            SizeMode = PictureBoxSizeMode.Zoom,
            BackColor = Color.White,
            Margin = new Padding(0, 8, 0, 8),
        };
        try
        {
            using var generator = new QRCodeGenerator();
            using var data = generator.CreateQrCode(_url, QRCodeGenerator.ECCLevel.Q);
            using var qr = new QRCode(data);
            qrBox.Image = qr.GetGraphic(8);
        }
        catch (Exception ex)
        {
            hint.Text = "QR failed: " + ex.Message + " — use the URL below.";
        }

        var urlLabel = new TextBox
        {
            Text = string.IsNullOrWhiteSpace(_url)
                ? (string.IsNullOrWhiteSpace(lanIp) ? "" : $"https://{lanIp}:{port}/")
                : _url,
            ReadOnly = true,
            BorderStyle = BorderStyle.None,
            BackColor = HudTheme.CardHot,
            ForeColor = HudTheme.Text,
            Font = HudTheme.Meta,
            Multiline = true,
            Width = 360,
            Height = 52,
            Padding = new Padding(8),
        };

        var altIps = ips.Count > 1
            ? "Also try: " + string.Join(", ", ips.Skip(1).Take(4))
            : (ips.Count == 1 ? "LAN IP: " + ips[0] : "");
        var altLabel = new Label
        {
            Text = altIps,
            AutoSize = true,
            MaximumSize = new Size(360, 0),
            Font = HudTheme.BodySmall,
            ForeColor = HudTheme.Mute,
            Padding = new Padding(0, 4, 0, 4),
            Visible = !string.IsNullOrWhiteSpace(altIps),
        };

        var copyBtn = new PillButton("COPY URL", HudTheme.Gold)
        {
            ForeColor = HudTheme.Ink,
            Margin = new Padding(0, 10, 8, 0),
        };
        copyBtn.Click += (_, _) =>
        {
            try
            {
                Clipboard.SetText(urlLabel.Text);
                copyBtn.Text = "COPIED";
            }
            catch
            {
                copyBtn.Text = "COPY FAILED";
            }
        };
        var rotateBtn = new PillButton("ROTATE TOKEN", HudTheme.CardHot)
        {
            ForeColor = HudTheme.Text,
            Margin = new Padding(0, 10, 8, 0),
            Visible = onRotateToken is not null,
        };
        rotateBtn.Click += (_, _) =>
        {
            onRotateToken?.Invoke();
        };
        var closeBtn = new PillButton("CLOSE", HudTheme.CardHot)
        {
            ForeColor = HudTheme.Text,
            Margin = new Padding(0, 10, 0, 0),
        };
        closeBtn.Click += (_, _) => Close();

        var buttons = new FlowLayoutPanel
        {
            AutoSize = true,
            FlowDirection = FlowDirection.LeftToRight,
            WrapContents = true,
            BackColor = Color.Transparent,
            MaximumSize = new Size(380, 0),
        };
        buttons.Controls.Add(copyBtn);
        if (onRotateToken is not null)
        {
            buttons.Controls.Add(rotateBtn);
        }
        buttons.Controls.Add(closeBtn);

        var root = new FlowLayoutPanel
        {
            Dock = DockStyle.Fill,
            FlowDirection = FlowDirection.TopDown,
            WrapContents = false,
            AutoScroll = true,
            Padding = new Padding(24, 20, 20, 20),
            BackColor = Color.Transparent,
        };
        root.Controls.Add(kicker);
        root.Controls.Add(heading);
        root.Controls.Add(hint);
        root.Controls.Add(qrBox);
        root.Controls.Add(urlLabel);
        root.Controls.Add(altLabel);
        root.Controls.Add(buttons);
        Controls.Add(root);

        KeyDown += (_, e) =>
        {
            if (e.KeyCode is Keys.Escape or Keys.Enter)
            {
                Close();
            }
        };
        Load += (_, _) => HudTheme.RoundControl(this, 18);
        Paint += (_, e) =>
        {
            using var pen = new Pen(Color.FromArgb(40, HudTheme.Gold), 1);
            var rect = ClientRectangle;
            rect.Width -= 1;
            rect.Height -= 1;
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            e.Graphics.DrawRectangle(pen, rect);
        };
    }
}
