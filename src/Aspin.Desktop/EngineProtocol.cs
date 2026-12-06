using System.Text.Json;

namespace Aspin.Desktop;

internal sealed class EngineProtocolEvent
{
    public required string Type { get; init; }
    public string Status { get; init; } = "";
    public string Text { get; init; } = "";
    public string Raw { get; init; } = "";
    public string Title { get; init; } = "";
    public string Message { get; init; } = "";
    public string Op { get; init; } = "";
    public string ResponseStatus { get; init; } = "";
    public string Error { get; init; } = "";
    public string RequestId { get; init; } = "";
    public string CodeLabel { get; init; } = "";
    public string Hint { get; init; } = "";
    public bool Sticky { get; init; } = true;
    public bool VoiceReady { get; init; } = true;
    public bool PresentationMode { get; init; }
    public int QueueDepth { get; init; }
    public int Code { get; init; }
    public double Duration { get; init; } = 1.5;
    public bool Done { get; init; }
    public int MicIndex { get; init; }
    public string MicName { get; init; } = "";
    public string StatusHint { get; init; } = "";
    public string Url { get; init; } = "";
    public string LanIp { get; init; } = "";
    public IReadOnlyList<string> LanIps { get; init; } = Array.Empty<string>();
    public int Port { get; init; }
    public bool PhoneRemoteEnabled { get; init; }
    public IReadOnlyList<MicDeviceInfo> MicDevices { get; init; } = Array.Empty<MicDeviceInfo>();
}

internal sealed class MicDeviceInfo
{
    public int Index { get; init; }
    public string Name { get; init; } = "";
}

internal static class EngineProtocol
{
    public static bool TryParse(string line, out EngineProtocolEvent? evt, out string? parseError)
    {
        evt = null;
        parseError = null;
        if (string.IsNullOrWhiteSpace(line))
        {
            return false;
        }

        try
        {
            using var doc = JsonDocument.Parse(line);
            var root = doc.RootElement;
            if (!root.TryGetProperty("type", out var typeEl) || typeEl.ValueKind != JsonValueKind.String)
            {
                parseError = "missing type";
                return false;
            }

            var type = typeEl.GetString() ?? "";
            evt = type switch
            {
                "ready" => new EngineProtocolEvent
                {
                    Type = type,
                    VoiceReady = !root.TryGetProperty("voice_ready", out var vrEl)
                        || vrEl.ValueKind != JsonValueKind.False,
                },
                "not_ready" => new EngineProtocolEvent
                {
                    Type = type,
                    VoiceReady = false,
                    Text = GetString(root, "text"),
                },
                "status" => new EngineProtocolEvent
                {
                    Type = type,
                    Status = GetString(root, "value"),
                    PresentationMode = GetBool(root, "presentation_mode"),
                    QueueDepth = GetInt(root, "queue_depth"),
                    StatusHint = GetString(root, "hint"),
                },
                "mic" => new EngineProtocolEvent
                {
                    Type = type,
                    MicIndex = GetInt(root, "index"),
                    MicName = GetString(root, "name"),
                },
                "heard" => new EngineProtocolEvent
                {
                    Type = type,
                    Text = GetString(root, "text"),
                    Raw = root.TryGetProperty("raw", out var rawEl) ? rawEl.GetString() ?? "" : "",
                },
                "log" => new EngineProtocolEvent
                {
                    Type = type,
                    Text = GetString(root, "text"),
                },
                "will_do" => new EngineProtocolEvent
                {
                    Type = type,
                    Text = GetString(root, "text"),
                    Sticky = !root.TryGetProperty("sticky", out var stickyEl)
                        || stickyEl.ValueKind != JsonValueKind.False,
                },
                "error" => new EngineProtocolEvent
                {
                    Type = type,
                    Text = GetString(root, "text").Length > 0 ? GetString(root, "text") : GetString(root, "message"),
                    CodeLabel = GetString(root, "code"),
                    Hint = GetString(root, "hint"),
                },
                "caption" => new EngineProtocolEvent
                {
                    Type = type,
                    Text = GetString(root, "text"),
                    Duration = root.TryGetProperty("duration", out var durEl) && durEl.ValueKind == JsonValueKind.Number
                        ? durEl.GetDouble()
                        : 1.5,
                },
                "caption_delta" => new EngineProtocolEvent
                {
                    Type = type,
                    Text = GetString(root, "text"),
                    Done = GetBool(root, "done"),
                },
                "overlay" => new EngineProtocolEvent
                {
                    Type = type,
                    Title = root.TryGetProperty("title", out var titleEl) ? titleEl.GetString() ?? "CAST" : "CAST",
                    Message = root.TryGetProperty("message", out var msgEl) ? msgEl.GetString() ?? "" : "",
                },
                "done" => new EngineProtocolEvent
                {
                    Type = type,
                    Code = root.TryGetProperty("code", out var codeEl) ? codeEl.GetInt32() : 0,
                    RequestId = GetString(root, "id"),
                },
                "stop_listen" => new EngineProtocolEvent
                {
                    Type = type,
                    Code = root.TryGetProperty("code", out var stopEl) ? stopEl.GetInt32() : 120,
                    RequestId = GetString(root, "id"),
                },
                "phone_remote" => new EngineProtocolEvent
                {
                    Type = type,
                    PhoneRemoteEnabled = !root.TryGetProperty("enabled", out var enEl)
                        || enEl.ValueKind != JsonValueKind.False,
                    Url = GetString(root, "url"),
                    LanIp = GetString(root, "lan_ip"),
                    LanIps = ParseStringArray(root, "lan_ips"),
                    Port = GetInt(root, "port"),
                },
                "response" => new EngineProtocolEvent
                {
                    Type = type,
                    Op = GetString(root, "op"),
                    ResponseStatus = GetString(root, "status"),
                    Error = GetString(root, "error"),
                    RequestId = GetString(root, "id"),
                    Code = root.TryGetProperty("code", out var respCodeEl) ? respCodeEl.GetInt32() : 0,
                    Url = GetString(root, "url"),
                    MicDevices = ParseMicDevices(root),
                },
                _ => new EngineProtocolEvent { Type = type },
            };
            return true;
        }
        catch (JsonException ex)
        {
            parseError = ex.Message;
            return false;
        }
    }

    private static string GetString(JsonElement root, string name)
    {
        if (!root.TryGetProperty(name, out var el))
        {
            return "";
        }

        return el.ValueKind switch
        {
            JsonValueKind.String => el.GetString() ?? "",
            JsonValueKind.Number => el.GetRawText(),
            JsonValueKind.True => "true",
            JsonValueKind.False => "false",
            _ => "",
        };
    }

    private static bool GetBool(JsonElement root, string name)
    {
        if (!root.TryGetProperty(name, out var el))
        {
            return false;
        }

        return el.ValueKind switch
        {
            JsonValueKind.True => true,
            JsonValueKind.False => false,
            JsonValueKind.String => bool.TryParse(el.GetString(), out var b) && b,
            _ => false,
        };
    }

    private static int GetInt(JsonElement root, string name)
    {
        if (!root.TryGetProperty(name, out var el))
        {
            return 0;
        }

        return el.ValueKind switch
        {
            JsonValueKind.Number => el.TryGetInt32(out var n) ? n : 0,
            JsonValueKind.String => int.TryParse(el.GetString(), out var n) ? n : 0,
            _ => 0,
        };
    }

    private static IReadOnlyList<string> ParseStringArray(JsonElement root, string name)
    {
        if (!root.TryGetProperty(name, out var el) || el.ValueKind != JsonValueKind.Array)
        {
            return Array.Empty<string>();
        }

        var list = new List<string>();
        foreach (var item in el.EnumerateArray())
        {
            if (item.ValueKind == JsonValueKind.String)
            {
                var s = item.GetString();
                if (!string.IsNullOrWhiteSpace(s))
                {
                    list.Add(s);
                }
            }
        }

        return list;
    }

    private static IReadOnlyList<MicDeviceInfo> ParseMicDevices(JsonElement root)
    {
        if (!root.TryGetProperty("devices", out var devicesEl) || devicesEl.ValueKind != JsonValueKind.Array)
        {
            return Array.Empty<MicDeviceInfo>();
        }

        var list = new List<MicDeviceInfo>();
        foreach (var item in devicesEl.EnumerateArray())
        {
            if (item.ValueKind != JsonValueKind.Object)
            {
                continue;
            }

            list.Add(new MicDeviceInfo
            {
                Index = GetInt(item, "index"),
                Name = GetString(item, "name"),
            });
        }

        return list;
    }
}
