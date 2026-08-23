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
    public bool Sticky { get; init; } = true;
    public bool VoiceReady { get; init; } = true;
    public int Code { get; init; }
    public double Duration { get; init; } = 1.5;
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
                    Text = GetString(root, "text"),
                },
                "caption" => new EngineProtocolEvent
                {
                    Type = type,
                    Text = GetString(root, "text"),
                    Duration = root.TryGetProperty("duration", out var durEl) && durEl.ValueKind == JsonValueKind.Number
                        ? durEl.GetDouble()
                        : 1.5,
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
                "response" => new EngineProtocolEvent
                {
                    Type = type,
                    Op = GetString(root, "op"),
                    ResponseStatus = GetString(root, "status"),
                    Error = GetString(root, "error"),
                    RequestId = GetString(root, "id"),
                    Code = root.TryGetProperty("code", out var respCodeEl) ? respCodeEl.GetInt32() : 0,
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
}
