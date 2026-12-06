namespace Aspin.Desktop;

/// <summary>
/// Maps parsed engine protocol events to HUD-facing callbacks.
/// Keeps AspinEngine focused on process I/O and request tracking.
/// </summary>
internal sealed class HudPresenter
{
    public event Action<string>? StatusChanged;
    public event Action<string>? StatusHintChanged;
    public event Action<bool>? PresentationModeChanged;
    public event Action<string, string>? Heard;
    public event Action<string>? WillDo;
    public event Action<string, bool>? WillDoEx;
    public event Action<string, double>? Caption;
    public event Action<string, bool>? CaptionDelta;
    public event Action<string, string>? OverlayAsk;
    public event Action<string>? Error;
    public event Action<int, string>? MicChanged;

    public event Action<string>? HeardPinned;
    public event Action<string, bool>? ActionWillDo;
    public event Action<string>? ActionError;
    public event Action<string, double>? CaptionShow;
    public event Action<string, bool>? CaptionStream;
    public event Action<string>? LatencyChanged;
    public event Action<string, string, int, IReadOnlyList<string>>? PhoneRemoteReady;

    public bool Handle(EngineProtocolEvent evt, IProgress<string>? progress)
    {
        switch (evt.Type)
        {
            case "status":
                var statusLabel = evt.Status;
                if (string.Equals(statusLabel, "QUEUED", StringComparison.OrdinalIgnoreCase) && evt.QueueDepth > 0)
                {
                    statusLabel = "QUEUED (" + evt.QueueDepth + ")";
                }
                StatusChanged?.Invoke(statusLabel);
                if (!string.IsNullOrWhiteSpace(evt.StatusHint))
                {
                    StatusHintChanged?.Invoke(evt.StatusHint);
                }
                PresentationModeChanged?.Invoke(evt.PresentationMode);
                var statusLine = "[CAST] " + statusLabel;
                if (!IsConsoleNoise(statusLine))
                {
                    progress?.Report(statusLine);
                }
                return true;
            case "mic":
                MicChanged?.Invoke(evt.MicIndex, evt.MicName);
                progress?.Report("[CAST] Mic: " + evt.MicName + " (" + evt.MicIndex + ")");
                return true;
            case "heard":
                var heard = evt.Text;
                var heardRaw = string.IsNullOrWhiteSpace(evt.Raw) ? heard : evt.Raw;
                Heard?.Invoke(heard, heardRaw);
                var display = string.IsNullOrWhiteSpace(heardRaw) || heardRaw == heard
                    ? heard
                    : heardRaw + "  →  " + heard;
                HeardPinned?.Invoke(display);
                progress?.Report(
                    heardRaw != heard
                        ? "[CAST] Heard: " + heardRaw + " -> " + heard
                        : "[CAST] Narining: " + heard);
                return true;
            case "log":
                if (evt.Text.StartsWith("timing ", StringComparison.OrdinalIgnoreCase))
                {
                    LatencyChanged?.Invoke(evt.Text.Trim());
                    return true;
                }
                if (!IsConsoleNoise(evt.Text))
                {
                    progress?.Report(evt.Text);
                }
                return true;
            case "will_do":
                if (string.IsNullOrWhiteSpace(evt.Text))
                {
                    return true;
                }
                WillDo?.Invoke(evt.Text);
                WillDoEx?.Invoke(evt.Text, evt.Sticky);
                ActionWillDo?.Invoke(evt.Text, evt.Sticky);
                progress?.Report("[CAST] Will: " + evt.Text);
                return true;
            case "error":
                var errText = string.IsNullOrWhiteSpace(evt.Text) ? "error" : evt.Text;
                if (!string.IsNullOrWhiteSpace(evt.Hint))
                {
                    errText = errText + " — " + evt.Hint;
                }
                Error?.Invoke(errText);
                ActionError?.Invoke(errText);
                progress?.Report("[CAST] " + errText);
                return true;
            case "caption":
                Caption?.Invoke(evt.Text, evt.Duration);
                CaptionShow?.Invoke(evt.Text, evt.Duration);
                progress?.Report("CAPTION: " + evt.Text);
                return true;
            case "caption_delta":
                CaptionDelta?.Invoke(evt.Text, evt.Done);
                CaptionStream?.Invoke(evt.Text, evt.Done);
                progress?.Report("CAPTION: " + (evt.Done ? "done" : evt.Text));
                return true;
            case "overlay":
                OverlayAsk?.Invoke(evt.Title, evt.Message);
                progress?.Report(evt.Title + ": " + evt.Message);
                return true;
            case "phone_remote":
                if (evt.PhoneRemoteEnabled && !string.IsNullOrWhiteSpace(evt.Url))
                {
                    PhoneRemoteReady?.Invoke(evt.Url, evt.LanIp, evt.Port, evt.LanIps);
                    progress?.Report("[CAST] Phone remote: " + evt.Url);
                }
                return true;
            default:
                return false;
        }
    }

    public static bool IsConsoleNoise(string? line)
    {
        var text = (line ?? "").Trim();
        if (text.Length == 0)
        {
            return true;
        }

        if (text.StartsWith("timing ", StringComparison.OrdinalIgnoreCase))
        {
            return true;
        }

        if (text.StartsWith("ignored (idle)", StringComparison.OrdinalIgnoreCase)
            || text.Equals("ignored (idle)", StringComparison.OrdinalIgnoreCase))
        {
            return true;
        }

        if (text.StartsWith("done exit 0", StringComparison.OrdinalIgnoreCase))
        {
            return true;
        }

        if (text.StartsWith("[CAST] LISTENING", StringComparison.OrdinalIgnoreCase)
            || text.Equals("LISTENING", StringComparison.OrdinalIgnoreCase))
        {
            return true;
        }

        return false;
    }
}
