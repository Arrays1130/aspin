using System.Diagnostics;
using System.Text;
using System.Text.Json;

namespace Aspin.Desktop;

internal sealed class SettingsForm : Form
{
    private readonly ComboBox _whisperModel = new();
    private readonly ComboBox _whisperDevice = new();
    private readonly TextBox _ollamaModel = new();
    private readonly CheckBox _alwaysListen = new();
    private readonly CheckBox _confirmAmbiguous = new();
    private readonly NumericUpDown _confirmTtl = new();
    private readonly CheckBox _presentationMode = new();
    private readonly CheckBox _keySounds = new();
    private readonly CheckBox _saveAudio = new();
    private readonly CheckBox _saveFrames = new();
    private readonly Label _status = new();
    private string _loadedWhisperModel = "small";
    private string _loadedWhisperDevice = "auto";

    public bool VoiceSettingsChanged { get; private set; }
    public bool SaveSucceeded { get; private set; }

    public SettingsForm()
    {
        Text = "CAST Settings";
        FormBorderStyle = FormBorderStyle.FixedDialog;
        StartPosition = FormStartPosition.CenterParent;
        MaximizeBox = false;
        MinimizeBox = false;
        ShowInTaskbar = false;
        BackColor = HudTheme.Bg;
        ForeColor = HudTheme.Text;
        Width = 420;
        Height = 500;
        Font = HudTheme.BodySmall;
        AccessibleName = "CAST settings";

        var body = new TableLayoutPanel
        {
            Dock = DockStyle.Fill,
            ColumnCount = 2,
            Padding = new Padding(16),
            AutoSize = true,
        };
        body.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 48));
        body.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 52));

        void AddRow(string label, Control control)
        {
            var row = body.RowCount++;
            body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            body.Controls.Add(new Label
            {
                Text = label,
                AutoSize = true,
                ForeColor = HudTheme.Mute,
                Margin = new Padding(0, 8, 8, 4),
            }, 0, row);
            control.Dock = DockStyle.Fill;
            control.Margin = new Padding(0, 4, 0, 4);
            body.Controls.Add(control, 1, row);
        }

        _whisperModel.DropDownStyle = ComboBoxStyle.DropDownList;
        _whisperModel.Items.AddRange(["base", "small", "medium"]);
        _whisperDevice.DropDownStyle = ComboBoxStyle.DropDownList;
        _whisperDevice.Items.AddRange(["auto", "cpu", "cuda"]);
        _ollamaModel.BorderStyle = BorderStyle.FixedSingle;
        _ollamaModel.BackColor = HudTheme.Card;
        _ollamaModel.ForeColor = HudTheme.Text;
        _confirmTtl.Minimum = 5;
        _confirmTtl.Maximum = 300;
        _confirmTtl.Value = 45;
        StyleCheck(_alwaysListen, "Always listen (wake word)");
        StyleCheck(_confirmAmbiguous, "Confirm ambiguous / risky actions");
        StyleCheck(_presentationMode, "Presentation mode");
        StyleCheck(_keySounds, "Key sounds");
        StyleCheck(_saveAudio, "Save audio artifacts");
        StyleCheck(_saveFrames, "Save screenshot frames");

        AddRow("Whisper model", _whisperModel);
        AddRow("Whisper device", _whisperDevice);
        AddRow("Ollama model", _ollamaModel);
        AddRow("Confirm TTL (s)", _confirmTtl);
        AddRow("", _alwaysListen);
        AddRow("", _confirmAmbiguous);
        AddRow("", _presentationMode);
        AddRow("", _keySounds);
        AddRow("", _saveAudio);
        AddRow("", _saveFrames);

        _status.AutoSize = true;
        _status.ForeColor = HudTheme.Mute;
        _status.Margin = new Padding(0, 12, 0, 0);

        var save = new PillButton("SAVE", HudTheme.Gold) { ForeColor = HudTheme.Ink };
        save.AccessibleName = "Save settings";
        save.Click += async (_, _) => await SaveAsync();
        var cancel = new PillButton("CLOSE", HudTheme.Card);
        cancel.Click += (_, _) => Close();

        var buttons = new FlowLayoutPanel
        {
            Dock = DockStyle.Bottom,
            Height = 56,
            Padding = new Padding(16, 8, 16, 12),
            FlowDirection = FlowDirection.RightToLeft,
            BackColor = HudTheme.Bg,
        };
        buttons.Controls.Add(save);
        buttons.Controls.Add(cancel);

        Controls.Add(body);
        Controls.Add(_status);
        Controls.Add(buttons);
        _status.Dock = DockStyle.Bottom;
        Load += async (_, _) => await LoadAsync();
    }

    private static void StyleCheck(CheckBox box, string text)
    {
        box.Text = text;
        box.AutoSize = true;
        box.ForeColor = HudTheme.Text;
        box.BackColor = Color.Transparent;
    }

    private async Task LoadAsync()
    {
        try
        {
            var json = await RunPythonAsync(
                "from aspin.config_io import editable_snapshot; import json; print(json.dumps(editable_snapshot()))");
            using var doc = JsonDocument.Parse(json);
            var root = doc.RootElement;
            var whisperModel = GetString(root, "whisper_model", "small");
            var whisperDevice = GetString(root, "whisper_device", "auto");
            _loadedWhisperModel = whisperModel;
            _loadedWhisperDevice = whisperDevice;
            SelectCombo(_whisperModel, whisperModel);
            SelectCombo(_whisperDevice, whisperDevice);
            _ollamaModel.Text = GetString(root, "model", "llama3.2");
            _alwaysListen.Checked = GetBool(root, "always_listen", true);
            _confirmAmbiguous.Checked = GetBool(root, "confirm_ambiguous", true);
            _confirmTtl.Value = Math.Clamp(GetInt(root, "confirm_ttl_seconds", 45), 5, 300);
            _presentationMode.Checked = GetBool(root, "presentation_mode", false);
            _keySounds.Checked = GetBool(root, "key_sounds", true);
            _saveAudio.Checked = GetBool(root, "save_audio_artifacts", true);
            _saveFrames.Checked = GetBool(root, "save_frame_artifacts", true);
            _status.Text = "Loaded from aspin.yaml";
        }
        catch (Exception ex)
        {
            _status.Text = "Load failed: " + ex.Message;
            _status.ForeColor = HudTheme.Danger;
        }
    }

    private async Task SaveAsync()
    {
        try
        {
            VoiceSettingsChanged = false;
            SaveSucceeded = false;
            var whisperModel = _whisperModel.SelectedItem?.ToString() ?? "small";
            var whisperDevice = _whisperDevice.SelectedItem?.ToString() ?? "auto";
            var payload = new Dictionary<string, object?>
            {
                ["model"] = string.IsNullOrWhiteSpace(_ollamaModel.Text) ? "llama3.2" : _ollamaModel.Text.Trim(),
                ["whisper_model"] = whisperModel,
                ["whisper_device"] = whisperDevice,
                ["always_listen"] = _alwaysListen.Checked,
                ["confirm_ambiguous"] = _confirmAmbiguous.Checked,
                ["confirm_ttl_seconds"] = (int)_confirmTtl.Value,
                ["presentation_mode"] = _presentationMode.Checked,
                ["key_sounds"] = _keySounds.Checked,
                ["save_audio_artifacts"] = _saveAudio.Checked,
                ["save_frame_artifacts"] = _saveFrames.Checked,
            };
            var encoded = JsonSerializer.Serialize(payload);
            var literal = JsonSerializer.Serialize(encoded);
            var script =
                "import json; from aspin.config_io import apply_config_updates; "
                + "apply_config_updates(json.loads(" + literal + ")); print('ok')";
            await RunPythonAsync(script);
            VoiceSettingsChanged = whisperModel != _loadedWhisperModel || whisperDevice != _loadedWhisperDevice;
            _loadedWhisperModel = whisperModel;
            _loadedWhisperDevice = whisperDevice;
            SaveSucceeded = true;
            _status.ForeColor = HudTheme.Mint;
            _status.Text = VoiceSettingsChanged
                ? "Saved. Rewarming voice engine…"
                : "Saved.";
        }
        catch (Exception ex)
        {
            _status.ForeColor = HudTheme.Danger;
            _status.Text = "Save failed: " + ex.Message;
        }
    }

    private static async Task<string> RunPythonAsync(string code)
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
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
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

    private static void SelectCombo(ComboBox box, string value)
    {
        var index = box.Items.IndexOf(value);
        box.SelectedIndex = index >= 0 ? index : 0;
    }

    private static string GetString(JsonElement root, string name, string fallback) =>
        root.TryGetProperty(name, out var el) && el.ValueKind == JsonValueKind.String
            ? el.GetString() ?? fallback
            : fallback;

    private static bool GetBool(JsonElement root, string name, bool fallback) =>
        root.TryGetProperty(name, out var el) && el.ValueKind is JsonValueKind.True or JsonValueKind.False
            ? el.GetBoolean()
            : fallback;

    private static int GetInt(JsonElement root, string name, int fallback) =>
        root.TryGetProperty(name, out var el) && el.ValueKind == JsonValueKind.Number
            ? el.GetInt32()
            : fallback;
}
