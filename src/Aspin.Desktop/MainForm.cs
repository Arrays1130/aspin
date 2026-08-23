namespace Aspin.Desktop;

internal sealed class MainForm : Form
{
    private readonly TextBox _logBox;
    private readonly Label _statusValue;
    private readonly Label _statusLive;
    private readonly Label _livePill;
    private readonly PulseDot _pulse = new();
    private readonly StickyRow _heardRow;
    private readonly StickyRow _actionRow;
    private readonly PillButton _stopButton;
    private readonly PillButton _retryButton;
    private readonly PillButton _settingsButton;
    private readonly AspinEngine _engine = new();
    private readonly OverlayForm _caption = new();
    private CancellationTokenSource? _runCts;
    private AskPopupForm? _activeAskPopup;
    private bool _ready;
    private bool _voiceReady;
    private bool _alwaysListen;
    private const int MaxLogLines = 800;

    public MainForm()
    {
        Text = "CAST";
        AccessibleName = "CAST desktop agent";
        AccessibleDescription = "On-device Taglish voice agent. Press Escape to dismiss captions or answers. Ctrl+Shift+F9 panic stop.";
        FormBorderStyle = FormBorderStyle.None;
        Width = 428;
        Height = 520;
        MinimumSize = new Size(380, 380);
        StartPosition = FormStartPosition.Manual;
        Font = HudTheme.BodySmall;
        BackColor = HudTheme.Bg;
        ForeColor = HudTheme.Text;
        Padding = new Padding(0);
        TopMost = true;
        ShowInTaskbar = true;
        DoubleBuffered = true;
        KeyPreview = true;

        var wordmark = new Label
        {
            Text = "CAST",
            Font = HudTheme.Wordmark,
            ForeColor = HudTheme.Text,
            AutoSize = true,
            BackColor = Color.Transparent,
        };
        var subtitle = new Label
        {
            Text = "ON-DEVICE  ·  TAGLISH",
            AutoSize = true,
            Font = HudTheme.Kicker,
            ForeColor = HudTheme.Mute,
            BackColor = Color.Transparent,
            Padding = new Padding(1, 0, 0, 0),
        };
        _livePill = new Label
        {
            Text = "BOOT",
            AutoSize = true,
            Font = HudTheme.Kicker,
            ForeColor = HudTheme.Ink,
            BackColor = HudTheme.Gold,
            Padding = new Padding(8, 3, 8, 3),
            TextAlign = ContentAlignment.MiddleCenter,
        };
        _statusValue = new Label
        {
            Text = "WARMING",
            AutoSize = true,
            Font = HudTheme.Meta,
            ForeColor = HudTheme.Gold,
            BackColor = Color.Transparent,
            AccessibleName = "CAST status",
            AccessibleDescription = "Current agent state",
        };
        _statusLive = new Label
        {
            AutoSize = false,
            Size = new Size(1, 1),
            Location = new Point(-2000, -2000),
            TabStop = false,
            AccessibleRole = AccessibleRole.Alert,
            AccessibleName = "CAST status announcements",
        };

        var minBtn = new ChromeButton("–") { AccessibleName = "Minimize CAST" };
        minBtn.Click += (_, _) => WindowState = FormWindowState.Minimized;
        var closeBtn = new ChromeButton("✕") { AccessibleName = "Close CAST" };
        closeBtn.FlatAppearance.MouseOverBackColor = Color.FromArgb(160, 40, 48);
        closeBtn.Click += (_, _) => Close();
        var settingsChrome = new ChromeButton("⚙") { AccessibleName = "Open CAST settings" };
        settingsChrome.Click += async (_, _) => await OpenSettingsAsync();

        var identity = new FlowLayoutPanel
        {
            AutoSize = true,
            FlowDirection = FlowDirection.LeftToRight,
            WrapContents = false,
            BackColor = HudTheme.Surface,
            Dock = DockStyle.Left,
            Margin = new Padding(0),
            Padding = new Padding(0),
        };
        _pulse.Margin = new Padding(0, 8, 8, 0);
        _pulse.BackColor = HudTheme.Surface;
        identity.Controls.Add(_pulse);
        var names = new FlowLayoutPanel
        {
            AutoSize = true,
            FlowDirection = FlowDirection.TopDown,
            WrapContents = false,
            BackColor = HudTheme.Surface,
            Margin = new Padding(0, 2, 0, 0),
        };
        names.Controls.Add(wordmark);
        names.Controls.Add(subtitle);
        identity.Controls.Add(names);

        var chromeRight = new FlowLayoutPanel
        {
            AutoSize = true,
            FlowDirection = FlowDirection.LeftToRight,
            WrapContents = false,
            Dock = DockStyle.Right,
            BackColor = HudTheme.Surface,
            Margin = new Padding(0),
        };
        var statusStack = new FlowLayoutPanel
        {
            AutoSize = true,
            FlowDirection = FlowDirection.TopDown,
            WrapContents = false,
            BackColor = HudTheme.Surface,
            Margin = new Padding(0, 6, 8, 0),
        };
        statusStack.Controls.Add(_livePill);
        statusStack.Controls.Add(_statusValue);
        chromeRight.Controls.Add(statusStack);
        chromeRight.Controls.Add(settingsChrome);
        chromeRight.Controls.Add(minBtn);
        chromeRight.Controls.Add(closeBtn);

        var header = new Panel
        {
            Dock = DockStyle.Top,
            Height = 64,
            BackColor = HudTheme.Surface,
            Padding = new Padding(14, 10, 6, 8),
        };
        header.Controls.Add(identity);
        header.Controls.Add(chromeRight);
        AttachDrag(header);
        AttachDrag(wordmark);
        AttachDrag(subtitle);
        AttachDrag(identity);
        AttachDrag(names);

        _heardRow = new StickyRow("HEARD", "Loading voice engine…", "Listening… sabihin CAST + utos", 74, HudTheme.Body, HudTheme.Text);
        _actionRow = new StickyRow("WILL", "—", "ready", 52, HudTheme.BodySmall, HudTheme.Gold);
        _heardRow.Accent = HudTheme.Mint;
        _actionRow.Accent = HudTheme.Gold;

        _stopButton = new PillButton("STOP", Color.FromArgb(72, 28, 32))
        {
            AccessibleName = "Stop listening",
            AccessibleDescription = "Stops the always-listen loop",
        };
        _stopButton.Enabled = false;
        _stopButton.ForeColor = Color.FromArgb(255, 170, 170);
        _stopButton.Click += (_, _) =>
        {
            _alwaysListen = false;
            _engine.RequestStop();
            _runCts?.Cancel();
            SetStatus("STOPPED", HudTheme.Danger);
        };
        _retryButton = new PillButton("RETRY VOICE", Color.FromArgb(48, 40, 28))
        {
            AccessibleName = "Retry voice warmup",
            AccessibleDescription = "Retries Whisper/mic warmup when CAST is degraded",
            Visible = false,
            Margin = new Padding(8, 0, 0, 0),
        };
        _retryButton.ForeColor = HudTheme.Gold;
        _retryButton.Click += async (_, _) => await RetryVoiceAsync();
        _settingsButton = new PillButton("SETTINGS", HudTheme.Card)
        {
            AccessibleName = "Open settings",
            Margin = new Padding(8, 0, 0, 0),
        };
        _settingsButton.Click += async (_, _) => await OpenSettingsAsync();

        var actions = new FlowLayoutPanel
        {
            Dock = DockStyle.Fill,
            AutoSize = true,
            WrapContents = false,
            BackColor = Color.Transparent,
            Padding = new Padding(0, 2, 0, 2),
        };
        actions.Controls.Add(_stopButton);
        actions.Controls.Add(_retryButton);
        actions.Controls.Add(_settingsButton);

        var consoleLabel = new Label
        {
            Text = "CONSOLE",
            AutoSize = true,
            Font = HudTheme.Kicker,
            ForeColor = HudTheme.Mute,
            Padding = new Padding(2, 8, 0, 4),
        };
        _logBox = new TextBox
        {
            Multiline = true,
            ReadOnly = true,
            ScrollBars = ScrollBars.Vertical,
            Dock = DockStyle.Fill,
            BackColor = HudTheme.Ink,
            ForeColor = Color.FromArgb(168, 186, 176),
            BorderStyle = BorderStyle.None,
            Font = HudTheme.Mono,
            AccessibleName = "CAST console log",
        };

        var logCard = new HudCard { Dock = DockStyle.Fill, Padding = new Padding(10, 8, 8, 8) };
        logCard.Accent = Color.FromArgb(64, 80, 96);
        logCard.Controls.Add(_logBox);

        var hint = new Label
        {
            Text = "Sabihin CAST + utos.  ✕  dismiss  ·  Ctrl+Shift+F9 panic",
            AutoSize = true,
            Font = HudTheme.Meta,
            ForeColor = HudTheme.Mute,
            Dock = DockStyle.Fill,
            Padding = new Padding(2, 6, 2, 4),
        };

        var body = new TableLayoutPanel
        {
            Dock = DockStyle.Fill,
            ColumnCount = 1,
            RowCount = 6,
            Padding = new Padding(14, 12, 14, 10),
            BackColor = HudTheme.Bg,
        };
        body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        body.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        body.Controls.Add(_heardRow, 0, 0);
        body.Controls.Add(_actionRow, 0, 1);
        body.Controls.Add(actions, 0, 2);
        body.Controls.Add(consoleLabel, 0, 3);
        body.Controls.Add(logCard, 0, 4);
        body.Controls.Add(hint, 0, 5);

        var goldLine = new Panel { Dock = DockStyle.Top, Height = 2, BackColor = HudTheme.Gold };
        Controls.Add(body);
        Controls.Add(goldLine);
        Controls.Add(header);
        Controls.Add(_statusLive);

        _heardRow.Dismissed += () => BeginInvoke(_caption.Dismiss);
        _engine.StatusChanged += status => BeginInvoke(() => SetStatusFromEngine(status));
        _engine.VoiceReadyChanged += ready => BeginInvoke(() =>
        {
            _voiceReady = ready;
            _retryButton.Visible = !ready;
            if (!ready)
            {
                _alwaysListen = false;
                _runCts?.Cancel();
                _heardRow.SetPinned("Voice engine not ready — check mic / Whisper model.");
                SetStatus("DEGRADED", HudTheme.Danger);
            }
        });
        _engine.Heard += (text, raw) => BeginInvoke(() =>
        {
            _activeAskPopup?.Close();
            _activeAskPopup = null;
            var display = string.IsNullOrWhiteSpace(raw) || raw == text ? text : raw + "  →  " + text;
            _heardRow.SetPinned(display);
            _caption.ShowPersistent(text);
        });
        _engine.WillDoEx += (text, sticky) => BeginInvoke(() =>
        {
            if (sticky)
            {
                _actionRow.SetPinned(text);
            }
            else
            {
                _actionRow.SetTransient(text);
            }
        });
        _engine.Error += text => BeginInvoke(() =>
        {
            AppendLog(text);
            if (_alwaysListen)
            {
                _actionRow.SetPinned(text);
                return;
            }
            _heardRow.SetPinned(text);
            _actionRow.SetPinned("retry");
        });
        _engine.Caption += (text, seconds) => BeginInvoke(() =>
        {
            _actionRow.SetTransient(text);
            _caption.ShowLine(text, seconds);
        });
        _engine.OverlayAsk += (titleText, message) => BeginInvoke(() =>
        {
            _actionRow.SetPinned(string.IsNullOrWhiteSpace(titleText) ? "Sagot" : titleText);
            _activeAskPopup?.Close();
            _activeAskPopup = new AskPopupForm(titleText, message);
            _activeAskPopup.FormClosed += (_, _) => _activeAskPopup = null;
            _activeAskPopup.Show();
        });
        Load += async (_, _) =>
        {
            HudTheme.ApplySystemChrome(this);
            HudTheme.RoundControl(this, 18);
            HudTheme.RoundControl(_livePill, 10);
            PlaceOnVisibleScreen();
            await StartEngineAsync(autoListen: true);
        };
        Resize += (_, _) => HudTheme.RoundControl(this, 18);
        Paint += (_, e) =>
        {
            using var pen = new Pen(HudTheme.Line);
            e.Graphics.DrawRectangle(pen, 0, 0, Width - 1, Height - 1);
        };
        FormClosed += (_, _) =>
        {
            _activeAskPopup?.Close();
            _caption.Dispose();
            _engine.Dispose();
        };
        KeyDown += (_, e) =>
        {
            if (e.KeyCode != Keys.Escape)
            {
                return;
            }

            e.Handled = true;
            _activeAskPopup?.Close();
            _activeAskPopup = null;
            _caption.Dismiss();
            _heardRow.Clear();
            _actionRow.Clear();
        };
    }

    protected override CreateParams CreateParams
    {
        get
        {
            var cp = base.CreateParams;
            cp.ClassStyle |= 0x00020000; // CS_DROPSHADOW
            return cp;
        }
    }

    protected override void WndProc(ref Message m)
    {
        const int wmNcHitTest = 0x84;
        const int htBottomRight = 17;
        const int grip = 16;
        if (m.Msg == wmNcHitTest)
        {
            base.WndProc(ref m);
            var lParam = unchecked((uint)(long)m.LParam);
            var screenPt = new Point((short)(lParam & 0xFFFF), (short)((lParam >> 16) & 0xFFFF));
            var pt = PointToClient(screenPt);
            if (pt.X >= Width - grip && pt.Y >= Height - grip)
            {
                m.Result = htBottomRight;
            }

            return;
        }

        base.WndProc(ref m);
    }

    private void AttachDrag(Control control)
    {
        control.MouseDown += (_, e) =>
        {
            if (e.Button != MouseButtons.Left)
            {
                return;
            }

            HudTheme.ReleaseCapture();
            HudTheme.SendMessage(Handle, 0xA1, 2, 0);
        };
    }

    private void PlaceOnVisibleScreen()
    {
        var screen = Screen.FromPoint(Cursor.Position);
        var area = screen.WorkingArea;
        Left = area.Left + Math.Max(24, area.Width - Width - 32);
        Top = area.Top + Math.Max(24, (area.Height - Height) / 3);
        if (Left + Width > area.Right)
        {
            Left = area.Right - Width - 16;
        }
        if (Top + Height > area.Bottom)
        {
            Top = area.Bottom - Height - 16;
        }
    }

    private async Task StartEngineAsync(bool autoListen = false)
    {
        var progress = new Progress<string>(AppendLog);
        try
        {
            using var cts = new CancellationTokenSource(TimeSpan.FromMinutes(5));
            await _engine.StartAsync(progress, cts.Token);
            _ready = true;
            _voiceReady = _engine.VoiceReady;
            if (_voiceReady)
            {
                _heardRow.SetIdle();
                _actionRow.SetIdle();
                SetStatus("LISTENING", HudTheme.Mint);
                if (autoListen)
                {
                    _alwaysListen = true;
                    await ListenLoopAsync();
                }
            }
            else
            {
                _heardRow.SetPinned("Voice engine not ready — check mic / Whisper model.");
                _actionRow.SetPinned("fix voice setup");
                _retryButton.Visible = true;
                SetStatus("DEGRADED", HudTheme.Danger);
            }
        }
        catch (Exception ex)
        {
            AppendLog("Engine start failed: " + ex.Message);
            _heardRow.SetPinned("Voice engine didn't start / hindi nag-start.");
            _retryButton.Visible = true;
            SetStatus("STOPPED", HudTheme.Danger);
        }
    }

    private async Task OpenSettingsAsync()
    {
        using var form = new SettingsForm();
        form.ShowDialog(this);
        if (!form.SaveSucceeded || !form.VoiceSettingsChanged)
        {
            return;
        }

        if (!_engine.IsRunning)
        {
            await StartEngineAsync(autoListen: true);
            return;
        }

        await RetryVoiceAsync();
    }

    private async Task RetryVoiceAsync()
    {
        if (!_engine.IsRunning)
        {
            await StartEngineAsync(autoListen: true);
            return;
        }

        _retryButton.Enabled = false;
        SetStatus("WARMING", HudTheme.Gold);
        _actionRow.SetTransient("retrying voice…");
        try
        {
            using var cts = new CancellationTokenSource(TimeSpan.FromMinutes(3));
            var ok = await _engine.RewarmAsync(cts.Token);
            _voiceReady = ok && _engine.VoiceReady;
            _retryButton.Visible = !_voiceReady;
            if (_voiceReady)
            {
                _heardRow.SetIdle();
                _actionRow.SetIdle();
                SetStatus("LISTENING", HudTheme.Mint);
                _alwaysListen = true;
                await ListenLoopAsync();
            }
            else
            {
                _heardRow.SetPinned("Voice still not ready — check mic / Whisper model.");
                SetStatus("DEGRADED", HudTheme.Danger);
            }
        }
        catch (Exception ex)
        {
            AppendLog("Retry failed: " + ex.Message);
            _retryButton.Visible = true;
            SetStatus("DEGRADED", HudTheme.Danger);
        }
        finally
        {
            _retryButton.Enabled = true;
        }
    }

    private async Task ListenLoopAsync()
    {
        if (!_ready || !_voiceReady)
        {
            return;
        }

        _runCts?.Cancel();
        _runCts = new CancellationTokenSource();
        SetBusy(true);
        SetStatus("LISTENING", HudTheme.Mint);
        _actionRow.SetTransient("listening");

        try
        {
            if (!_engine.IsRunning)
            {
                await StartEngineAsync();
            }

            do
            {
                try
                {
                    SetStatus("LISTENING", HudTheme.Mint);
                    if (!_actionRow.Pinned)
                    {
                        _actionRow.SetTransient("listening");
                    }
                    var code = await _engine.ListenAsync(_runCts.Token, wake: true);
                    AppendLog($"done exit {code}");
                    if (code == 120)
                    {
                        break;
                    }
                }
                catch (OperationCanceledException)
                {
                    throw;
                }
                catch (Exception ex)
                {
                    AppendLog("Listen error: " + ex.Message);
                    _actionRow.SetPinned(ex.Message);
                    await Task.Delay(150, _runCts.Token);
                }
            }
            while (_alwaysListen && _runCts is { IsCancellationRequested: false });
        }
        catch (OperationCanceledException)
        {
            AppendLog("stopped");
            SetStatus("STOPPED", HudTheme.Danger);
        }
        catch (Exception ex)
        {
            AppendLog("Error: " + ex.Message);
            SetStatus("LISTENING", HudTheme.Danger);
        }
        finally
        {
            SetBusy(false);
        }
    }

    private void SetBusy(bool busy)
    {
        _stopButton.Enabled = busy;
    }

    private void SetStatusFromEngine(string status)
    {
        SetStatus(status, HudTheme.StatusColor(status));
        if (status is "ACTING" or "PLANNING" && !_actionRow.Pinned)
        {
            _actionRow.SetTransient(status.ToLowerInvariant());
        }
    }

    private void SetStatus(string text, Color color)
    {
        _statusValue.Text = text;
        _statusValue.ForeColor = color;
        _statusValue.AccessibleDescription = "CAST is " + text;
        if (text is "DEGRADED" or "LISTENING")
        {
            var announcement = text switch
            {
                "LISTENING" => "CAST is listening for voice commands.",
                "DEGRADED" => "CAST voice engine is degraded. Use retry voice to recover.",
                _ => "CAST is " + text,
            };
            _statusLive.Text = announcement;
            _statusLive.AccessibleName = announcement;
        }
        _livePill.Text = text switch
        {
            "LISTENING" => "LIVE",
            "ACTING" => "ACT",
            "PLANNING" => "THINK",
            "WARMING" => "BOOT",
            "STOPPED" => "STOP",
            "DEGRADED" => "WARN",
            _ => text,
        };
        _livePill.BackColor = color;
        _livePill.ForeColor = text is "LISTENING" or "STOPPED" ? HudTheme.Ink : HudTheme.Ink;
        HudTheme.RoundControl(_livePill, 10);
        _pulse.SetState(text is "LISTENING" or "PLANNING" or "ACTING" or "WARMING", color);
        _heardRow.Accent = text == "LISTENING" ? HudTheme.Mint : color;
        _retryButton.Visible = !_voiceReady && (text is "DEGRADED" or "STOPPED");
    }

    private void AppendLog(string line)
    {
        if (InvokeRequired)
        {
            BeginInvoke(() => AppendLog(line));
            return;
        }

        if (_logBox.TextLength > 0)
        {
            _logBox.AppendText(Environment.NewLine);
        }

        _logBox.AppendText(line);
        TrimLogBox();
    }

    private void TrimLogBox()
    {
        var lines = _logBox.Lines;
        if (lines.Length <= MaxLogLines)
        {
            return;
        }

        _logBox.Lines = lines.Skip(lines.Length - MaxLogLines).ToArray();
    }

    private sealed class StickyRow : HudCard
    {
        private readonly Label _kicker;
        private readonly Label _value;
        private readonly Button _dismiss;
        private readonly string _idleText;

        public bool Pinned { get; private set; }
        public event Action? Dismissed;

        public StickyRow(string kicker, string placeholder, string idleText, int minHeight, Font font, Color valueColor)
        {
            _idleText = idleText;
            Dock = DockStyle.Fill;
            Height = minHeight;
            MinimumSize = new Size(0, minHeight);
            Margin = new Padding(0, 0, 0, 8);

            _kicker = new Label
            {
                Text = kicker,
                AutoSize = true,
                Font = HudTheme.Kicker,
                ForeColor = HudTheme.Mute,
                Dock = DockStyle.Top,
                Padding = new Padding(6, 0, 0, 2),
            };
            _value = new Label
            {
                Text = placeholder,
                AutoSize = false,
                Dock = DockStyle.Fill,
                Font = font,
                ForeColor = valueColor,
                TextAlign = ContentAlignment.TopLeft,
                Padding = new Padding(6, 0, 4, 0),
                AccessibleRole = AccessibleRole.StaticText,
            };
            _dismiss = new ChromeButton("✕")
            {
                Size = new Size(28, 26),
                Dock = DockStyle.Right,
                Visible = false,
                AccessibleName = $"Dismiss {kicker}",
            };
            _dismiss.Click += (_, _) => Clear();

            Controls.Add(_value);
            Controls.Add(_kicker);
            Controls.Add(_dismiss);
        }

        public void SetPinned(string text)
        {
            _value.Text = text;
            _value.AccessibleName = _kicker.Text + " value";
            _value.AccessibleDescription = text;
            Pinned = true;
            _dismiss.Visible = true;
        }

        public void SetTransient(string text)
        {
            if (Pinned)
            {
                return;
            }

            _value.Text = text;
            _dismiss.Visible = false;
        }

        public void SetIdle()
        {
            if (Pinned)
            {
                return;
            }

            _value.Text = _idleText;
            _dismiss.Visible = false;
        }

        public void Clear()
        {
            Pinned = false;
            _dismiss.Visible = false;
            _value.Text = _idleText;
            Dismissed?.Invoke();
        }
    }
}
