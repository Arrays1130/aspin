using System.Diagnostics;
using System.Text.Json;

namespace Aspin.Desktop;

internal sealed class MainForm : Form
{
    private readonly TextBox _logBox;
    private readonly Label _statusValue;
    private readonly Label _statusLive;
    private readonly Label _livePill;
    private readonly Label _llmPill;
    private readonly Label _demoPill;
    private readonly Label _phonePill;
    private readonly ToolTip _toolTips = new();
    private readonly PulseDot _pulse = new();
    private readonly StickyRow _heardRow;
    private readonly StickyRow _actionRow;
    private readonly PillButton _stopButton;
    private readonly PillButton _retryButton;
    private readonly PillButton _micPill;
    private readonly Label _latencyPill;
    private readonly AspinEngine _engine = new();
    private readonly OverlayForm _caption = new();
    private CancellationTokenSource? _runCts;
    private AskPopupForm? _activeAskPopup;
    private PhoneRemoteForm? _phoneRemoteForm;
    private string _phoneRemoteUrl = "";
    private string _phoneRemoteLanIp = "";
    private IReadOnlyList<string> _phoneRemoteLanIps = Array.Empty<string>();
    private int _phoneRemotePort;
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
        Width = 445;
        Height = 560;
        MinimumSize = new Size(400, 420);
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
            Margin = new Padding(0, 2, 6, 0),
            TextAlign = ContentAlignment.MiddleCenter,
        };
        _llmPill = new Label
        {
            Text = "LLM…",
            AutoSize = true,
            Font = HudTheme.Kicker,
            ForeColor = HudTheme.Ink,
            BackColor = HudTheme.Card,
            Padding = new Padding(8, 3, 8, 3),
            Margin = new Padding(0, 2, 6, 0),
            TextAlign = ContentAlignment.MiddleCenter,
            AccessibleName = "Ollama status",
            AccessibleDescription = "Local LLM connection status",
        };
        _demoPill = new Label
        {
            Text = "DEMO",
            AutoSize = true,
            Font = HudTheme.Kicker,
            ForeColor = HudTheme.Ink,
            BackColor = HudTheme.Ember,
            Padding = new Padding(8, 3, 8, 3),
            Margin = new Padding(0, 2, 6, 0),
            TextAlign = ContentAlignment.MiddleCenter,
            Visible = false,
            AccessibleName = "Demo mode",
            AccessibleDescription = "Presentation mode is on",
        };
        _phonePill = new Label
        {
            Text = "PHONE",
            AutoSize = true,
            Font = HudTheme.Kicker,
            ForeColor = HudTheme.Ink,
            BackColor = HudTheme.Mint,
            Padding = new Padding(8, 3, 8, 3),
            Margin = new Padding(0, 2, 6, 0),
            TextAlign = ContentAlignment.MiddleCenter,
            Visible = false,
            Cursor = Cursors.Hand,
            AccessibleName = "Phone remote",
            AccessibleDescription = "Click to show QR code for phone control",
        };
        _phonePill.Click += (_, _) => ShowPhoneRemoteQr();
        _toolTips.SetToolTip(_phonePill, "Show phone QR (LAN / offline)");
        _statusValue = new Label
        {
            Text = "WARMING",
            AutoSize = true,
            Font = HudTheme.Meta,
            ForeColor = HudTheme.Gold,
            BackColor = Color.Transparent,
            Margin = new Padding(0, 3, 4, 0),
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
            FlowDirection = FlowDirection.LeftToRight,
            WrapContents = false,
            BackColor = HudTheme.Surface,
            Margin = new Padding(0, 6, 8, 0),
        };
        statusStack.Controls.Add(_livePill);
        statusStack.Controls.Add(_llmPill);
        statusStack.Controls.Add(_demoPill);
        statusStack.Controls.Add(_phonePill);
        statusStack.Controls.Add(_statusValue);
        chromeRight.Controls.Add(statusStack);
        chromeRight.Controls.Add(minBtn);
        chromeRight.Controls.Add(closeBtn);

        var header = new Panel
        {
            Dock = DockStyle.Top,
            Height = 60,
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

        _heardRow = new StickyRow("HEARD", "Loading voice engine…", "Listening… sabihin CAST + utos", 70, HudTheme.Body, HudTheme.Text);
        _actionRow = new StickyRow("WILL", "—", "ready", 72, HudTheme.BodySmall, HudTheme.Gold);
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

        _micPill = new PillButton("MIC", HudTheme.Gold)
        {
            ForeColor = HudTheme.Ink,
            Margin = new Padding(0, 0, 8, 0),
            AccessibleName = "Microphone picker",
            AccessibleDescription = "Click to choose the input microphone",
        };
        _toolTips.SetToolTip(_micPill, "Choose microphone");
        _micPill.Click += async (_, _) => await ShowMicPickerAsync();

        var actions = new FlowLayoutPanel
        {
            Dock = DockStyle.Fill,
            AutoSize = true,
            WrapContents = false,
            BackColor = Color.Transparent,
            Padding = new Padding(0, 2, 0, 2),
        };
        actions.Controls.Add(_micPill);
        actions.Controls.Add(_stopButton);
        actions.Controls.Add(_retryButton);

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
            Text = "✕ dismiss  ·  Ctrl+Shift+F9 panic",
            AutoSize = true,
            Font = HudTheme.Meta,
            ForeColor = HudTheme.Mute,
            Margin = new Padding(0, 8, 0, 4),
        };
        _latencyPill = new Label
        {
            Text = "",
            AutoSize = true,
            Font = HudTheme.Kicker,
            ForeColor = HudTheme.Mute,
            BackColor = Color.Transparent,
            Padding = new Padding(4, 6, 4, 0),
            AccessibleName = "Last command latency",
        };
        var footer = new FlowLayoutPanel
        {
            Dock = DockStyle.Fill,
            AutoSize = true,
            WrapContents = false,
            FlowDirection = FlowDirection.LeftToRight,
            BackColor = HudTheme.Bg,
        };
        footer.Controls.Add(_latencyPill);
        footer.Controls.Add(hint);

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
        body.Controls.Add(footer, 0, 5);

        var goldLine = new Panel { Dock = DockStyle.Top, Height = 2, BackColor = HudTheme.Gold };
        Controls.Add(body);
        Controls.Add(goldLine);
        Controls.Add(header);
        Controls.Add(_statusLive);

        _heardRow.Dismissed += () => BeginInvoke(_caption.Dismiss);
        _engine.StatusChanged += status => BeginInvoke(() => SetStatusFromEngine(status));
        _engine.PresentationModeChanged += demo => BeginInvoke(() => SetDemoMode(demo));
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
        _engine.HeardPinned += text => BeginInvoke(() =>
        {
            // Do not close the Q&A (SAGOT) card here — always-listen emits Heard on
            // ambient / next wake and was wiping answers before the user could read them.
            _heardRow.SetPinned(text);
            var plain = text.Contains("  →  ") ? text.Split("  →  ", 2)[1] : text;
            if (_activeAskPopup is { IsDisposed: false })
            {
                // Keep the answer card; skip replacing it with a transient heard caption.
                return;
            }

            if (!OverlayForm.ShouldPersist(plain))
            {
                _caption.Dismiss();
                return;
            }

            _caption.ShowPersistent(plain);
            BringToFront();
        });
        _engine.StatusHintChanged += hint => BeginInvoke(() => _heardRow.SetIdleText(hint));
        _engine.MicChanged += (index, name) => BeginInvoke(() => SetMicLabel(index, name));
        _engine.LatencyChanged += text => BeginInvoke(() => SetLatency(text));
        _engine.PhoneRemoteReady += (url, lanIp, port, lanIps) => BeginInvoke(() =>
        {
            _phoneRemoteUrl = url;
            _phoneRemoteLanIp = lanIp;
            _phoneRemoteLanIps = lanIps ?? Array.Empty<string>();
            _phoneRemotePort = port;
            _phonePill.Visible = true;
            HudTheme.RoundControl(_phonePill, 10);
            AppendLog("Phone remote ready (LAN): " + url);
            ShowPhoneRemoteQr();
        });
        _engine.ActionWillDo += (text, sticky) => BeginInvoke(() =>
        {
            if (sticky)
            {
                // A new desktop command replaces a lingering answer; Q&A will_do keeps it.
                if (!LooksLikeQaWillDo(text))
                {
                    _activeAskPopup?.Close();
                    _activeAskPopup = null;
                }

                _actionRow.SetPinned(text);
            }
            else
            {
                _actionRow.SetTransient(text);
            }
        });
        _engine.ActionError += text => BeginInvoke(() =>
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
        _engine.CaptionShow += (text, seconds) => BeginInvoke(() =>
        {
            // While SAGOT is up, ignore short captions so the answer does not flicker away.
            if (_activeAskPopup is { IsDisposed: false })
            {
                return;
            }

            _actionRow.SetTransient(text);
            _caption.ShowLine(text, seconds);
        });
        _engine.CaptionStream += (text, done) => BeginInvoke(() =>
        {
            // New streamed answer replaces a lingering SAGOT card.
            if (!done && _activeAskPopup is { IsDisposed: false })
            {
                _activeAskPopup.Close();
                _activeAskPopup = null;
            }

            _actionRow.SetTransient(done ? "Sagot" : "Nag-iisip…");
            if (done)
            {
                // Keep streaming answer on screen until Ask popup replaces it (or Esc).
                _caption.ShowPersistent(text);
                return;
            }
            _caption.UpdateStreaming(text);
        });
        _engine.Error += text => BeginInvoke(() => AppendLog(text));
        _engine.OverlayAsk += (titleText, message) => BeginInvoke(() =>
        {
            _caption.Dismiss();
            _actionRow.SetPinned("Sagot");
            _activeAskPopup?.Close();
            _activeAskPopup = new AskPopupForm(titleText, message);
            _activeAskPopup.FormClosed += (_, _) => _activeAskPopup = null;
            _activeAskPopup.Show();
            _activeAskPopup.BringToFront();
        });
        Load += async (_, _) =>
        {
            HudTheme.ApplySystemChrome(this);
            HudTheme.RoundControl(this, 18);
            HudTheme.RoundControl(_livePill, 10);
            HudTheme.RoundControl(_llmPill, 10);
            HudTheme.RoundControl(_demoPill, 10);
            PlaceOnVisibleScreen();
            _ = RefreshOllamaStatusAsync();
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

    private async Task RefreshOllamaStatusAsync()
    {
        try
        {
            var json = await RunPythonSnippetAsync(
                "from aspin.config import load_config; from aspin.llm import ollama_status; "
                + "import json; ok, msg = ollama_status(load_config()); "
                + "print(json.dumps({'ok': ok, 'message': msg}))");
            using var doc = JsonDocument.Parse(json);
            var ok = doc.RootElement.TryGetProperty("ok", out var okEl) && okEl.ValueKind == JsonValueKind.True;
            var message = doc.RootElement.TryGetProperty("message", out var msgEl)
                && msgEl.ValueKind == JsonValueKind.String
                ? msgEl.GetString() ?? ""
                : "";
            SetOllamaStatus(ok, message);
        }
        catch (Exception ex)
        {
            SetOllamaStatus(false, "Ollama check failed: " + ex.Message);
        }
    }

    private void SetOllamaStatus(bool ok, string message)
    {
        _llmPill.Text = ok ? "LLM OK" : "NO LLM";
        _llmPill.BackColor = ok ? HudTheme.Mint : HudTheme.Danger;
        _llmPill.ForeColor = HudTheme.Ink;
        var tip = string.IsNullOrWhiteSpace(message)
            ? (ok ? "Ollama model ready" : "Ollama not ready — heuristics still work. Run: ollama pull qwen2.5:7b")
            : (ok ? message : message + " — heuristics still work. Edit model in aspin.yaml then: ollama pull <model>");
        _llmPill.AccessibleDescription = tip;
        _toolTips.SetToolTip(_llmPill, tip);
        HudTheme.RoundControl(_llmPill, 10);
        if (!string.IsNullOrWhiteSpace(message))
        {
            AppendLog(message);
        }
    }

    private static async Task<string> RunPythonSnippetAsync(string code)
    {
        var root = AspinEngine.FindRepoRoot();
        var python = AspinEngine.FindPython();
        var start = new ProcessStartInfo
        {
            FileName = python,
            WorkingDirectory = root,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            UseShellExecute = false,
            CreateNoWindow = true,
            StandardOutputEncoding = System.Text.Encoding.UTF8,
            StandardErrorEncoding = System.Text.Encoding.UTF8,
        };
        start.ArgumentList.Add("-c");
        start.ArgumentList.Add(code);
        start.Environment["PYTHONPATH"] = root;
        using var process = Process.Start(start) ?? throw new InvalidOperationException("Failed to start Python.");
        var stdout = await process.StandardOutput.ReadToEndAsync();
        var stderr = await process.StandardError.ReadToEndAsync();
        await process.WaitForExitAsync();
        if (process.ExitCode != 0)
        {
            throw new InvalidOperationException(string.IsNullOrWhiteSpace(stderr) ? stdout : stderr);
        }

        return stdout.Trim();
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
                    var code = await _engine.ListenAsync(_runCts.Token, wake: true);
                    if (code == 120)
                    {
                        break;
                    }

                    if (code != 0)
                    {
                        AppendLog($"done exit {code}");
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

    /// <summary>
    /// True when WillDo is the Q&amp;A answer itself (keep SAGOT open) vs a new desktop action.
    /// </summary>
    private static bool LooksLikeQaWillDo(string text)
    {
        if (string.IsNullOrWhiteSpace(text))
        {
            return true;
        }

        var t = text.Trim();
        if (t.Equals("Sagot", StringComparison.OrdinalIgnoreCase)
            || t.Equals("CAST", StringComparison.OrdinalIgnoreCase)
            || t.Contains("SAGOT", StringComparison.OrdinalIgnoreCase))
        {
            return true;
        }

        // Heuristic: desktop will_do lines are short action labels ("open notepad", "play …").
        // Full Q&A answers are multi-sentence / longer than a command.
        if (t.Length >= 80 || t.Contains(". ") || t.Contains("? "))
        {
            return true;
        }

        return false;
    }

    private void SetStatusFromEngine(string status)
    {
        var colorKey = status.StartsWith("QUEUED", StringComparison.OrdinalIgnoreCase) ? "QUEUED" : status;
        SetStatus(status, HudTheme.StatusColor(colorKey));
        if ((status is "ACTING" or "PLANNING" or "TRANSCRIBING") && !_actionRow.Pinned)
        {
            _actionRow.SetTransient(status.ToLowerInvariant());
        }
        if (status.StartsWith("QUEUED", StringComparison.OrdinalIgnoreCase))
        {
            _actionRow.SetTransient("Queued — next after current command");
        }
    }

    private void SetMicLabel(int index, string name)
    {
        var label = string.IsNullOrWhiteSpace(name) ? "unknown" : name.Trim();
        _micPill.Text = "MIC";
        var detail = index < 0 ? label : label + " (" + index + ")";
        _micPill.AccessibleDescription = "Active microphone " + detail + ". Click to choose another.";
        _toolTips.SetToolTip(_micPill, "Mic: " + detail + " — click to switch");
    }

    private void SetLatency(string timingLine)
    {
        // timing plan=12ms → PLAN 12ms
        var body = timingLine.StartsWith("timing ", StringComparison.OrdinalIgnoreCase)
            ? timingLine[7..]
            : timingLine;
        _latencyPill.Text = body.Replace('=', ' ').ToUpperInvariant();
        _latencyPill.AccessibleDescription = "Last stage " + body;
    }

    private async Task ShowMicPickerAsync()
    {
        _caption.Dismiss();
        if (!_voiceReady)
        {
            AppendLog("Voice engine not ready — cannot list microphones.");
            return;
        }

        try
        {
            var devices = await _engine.ListMicsAsync(CancellationToken.None).ConfigureAwait(true);
            if (devices.Count == 0)
            {
                AppendLog("No microphones reported by the engine.");
                return;
            }

            using var picker = new Form
            {
                Text = "Choose microphone",
                FormBorderStyle = FormBorderStyle.FixedDialog,
                StartPosition = FormStartPosition.CenterParent,
                MinimizeBox = false,
                MaximizeBox = false,
                ShowInTaskbar = false,
                TopMost = true,
                Width = 460,
                Height = 360,
                BackColor = HudTheme.Bg,
                ForeColor = HudTheme.Text,
                Font = HudTheme.BodySmall,
            };
            var list = new ListBox
            {
                Dock = DockStyle.Fill,
                BackColor = HudTheme.Card,
                ForeColor = HudTheme.Text,
                BorderStyle = BorderStyle.None,
                Font = HudTheme.BodySmall,
                IntegralHeight = false,
            };
            foreach (var device in devices)
            {
                list.Items.Add(device.Name + " (" + device.Index + ")");
            }

            if (list.Items.Count > 0)
            {
                list.SelectedIndex = 0;
            }

            var useButton = new Button
            {
                Text = "Use this mic",
                DialogResult = DialogResult.OK,
                Dock = DockStyle.Bottom,
                Height = 36,
                FlatStyle = FlatStyle.Flat,
                BackColor = HudTheme.Gold,
                ForeColor = HudTheme.Ink,
            };
            var cancel = new Button
            {
                DialogResult = DialogResult.Cancel,
                TabStop = false,
                Size = new Size(0, 0),
            };
            list.DoubleClick += (_, _) => picker.DialogResult = DialogResult.OK;
            picker.Controls.Add(list);
            picker.Controls.Add(useButton);
            picker.Controls.Add(cancel);
            picker.AcceptButton = useButton;
            picker.CancelButton = cancel;

            if (picker.ShowDialog(this) != DialogResult.OK || list.SelectedIndex < 0)
            {
                return;
            }

            var chosen = devices[list.SelectedIndex];
            AppendLog("Switching mic to " + chosen.Name + " (" + chosen.Index + ")…");
            var ok = await _engine.SetMicAsync(chosen.Index, CancellationToken.None).ConfigureAwait(true);
            AppendLog(ok ? "Mic switched." : "Mic switch failed.");
        }
        catch (Exception ex)
        {
            AppendLog("Mic list failed: " + ex.Message);
        }
    }

    private void SetDemoMode(bool on)
    {
        _demoPill.Visible = on;
        HudTheme.RoundControl(_demoPill, 10);
    }

    private void ShowPhoneRemoteQr()
    {
        if (string.IsNullOrWhiteSpace(_phoneRemoteUrl) && _phoneRemotePort <= 0)
        {
            AppendLog("Phone remote not ready yet.");
            return;
        }

        try
        {
            _phoneRemoteForm?.Close();
            _phoneRemoteForm = new PhoneRemoteForm(
                _phoneRemoteUrl,
                _phoneRemoteLanIp,
                _phoneRemotePort,
                _phoneRemoteLanIps,
                onRotateToken: () => _ = RotatePhoneTokenAsync());
            _phoneRemoteForm.FormClosed += (_, _) => _phoneRemoteForm = null;
            _phoneRemoteForm.Show(this);
        }
        catch (Exception ex)
        {
            AppendLog("Phone QR failed: " + ex.Message);
        }
    }

    private async Task RotatePhoneTokenAsync()
    {
        try
        {
            AppendLog("Rotating phone pairing token…");
            var url = await _engine.RotatePhoneTokenAsync(CancellationToken.None);
            if (!string.IsNullOrWhiteSpace(url))
            {
                _phoneRemoteUrl = url;
            }

            AppendLog("Phone token rotated — scan QR again on phone.");
            ShowPhoneRemoteQr();
        }
        catch (Exception ex)
        {
            AppendLog("Rotate phone token failed: " + ex.Message);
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
                "LISTENING" => "CAST nakikinig. Sabihin CAST + utos, o follow-up kung naka-engage.",
                "DEGRADED" => "Voice engine degraded. Gamitin ang Retry voice.",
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
        // Stay on top while idle; drop it while acting so Notepad/Chrome can take focus.
        TopMost = text is not "ACTING" && text is not "PLANNING";
    }

    [DebuggerHidden]
    [DebuggerNonUserCode]
    [DebuggerStepThrough]
    private void AppendLog(string line)
    {
        if (string.IsNullOrWhiteSpace(line) || HudPresenter.IsConsoleNoise(line))
        {
            return;
        }

        // F5 + leftover breakpoint on the log box used to freeze CAST mid-listen.
        // While a debugger is attached, keep the UI thread off AppendText.
        if (Debugger.IsAttached)
        {
            Debug.WriteLine(line);
            return;
        }

        if (InvokeRequired)
        {
            BeginInvoke(() => AppendLog(line));
            return;
        }

        WriteLogBox(line);
    }

    [DebuggerHidden]
    [DebuggerNonUserCode]
    [DebuggerStepThrough]
    private void WriteLogBox(string line)
    {
        try
        {
            if (_logBox.IsDisposed)
            {
                return;
            }

            if (_logBox.TextLength > 0)
            {
                _logBox.AppendText(Environment.NewLine);
            }

            _logBox.AppendText(line);
            TrimLogBox();
        }
        catch (ObjectDisposedException)
        {
        }
    }

    [DebuggerHidden]
    [DebuggerNonUserCode]
    [DebuggerStepThrough]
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
        private string _idleText;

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
                Padding = new Padding(6, 2, 4, 2),
                AutoEllipsis = true,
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

        public void SetIdleText(string text)
        {
            _idleText = text;
            if (!Pinned)
            {
                _value.Text = text;
            }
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
