using Aspin.Desktop;
using Xunit;

namespace Aspin.Desktop.Tests;

public class EngineProtocolTests
{
    [Fact]
    public void ParsesReadyWithVoiceReadyFlag()
    {
        Assert.True(EngineProtocol.TryParse("{\"type\":\"ready\",\"voice_ready\":true}", out var evt, out _));
        Assert.NotNull(evt);
        Assert.Equal("ready", evt!.Type);
        Assert.True(evt.VoiceReady);
    }

    [Fact]
    public void ParsesNotReadyAsDegraded()
    {
        Assert.True(EngineProtocol.TryParse("{\"type\":\"not_ready\",\"text\":\"mic missing\"}", out var evt, out _));
        Assert.NotNull(evt);
        Assert.Equal("not_ready", evt!.Type);
        Assert.False(evt.VoiceReady);
        Assert.Equal("mic missing", evt.Text);
    }

    [Fact]
    public void ParsesResponseEnvelope()
    {
        Assert.True(
            EngineProtocol.TryParse(
                "{\"type\":\"response\",\"op\":\"listen\",\"status\":\"rejected\",\"error\":\"busy\",\"id\":\"1\",\"code\":1}",
                out var evt,
                out _));
        Assert.NotNull(evt);
        Assert.Equal("response", evt!.Type);
        Assert.Equal("listen", evt.Op);
        Assert.Equal("rejected", evt.ResponseStatus);
        Assert.Equal("busy", evt.Error);
        Assert.Equal("1", evt.RequestId);
        Assert.Equal(1, evt.Code);
    }

    [Fact]
    public void ParsesDoneWithRequestId()
    {
        Assert.True(
            EngineProtocol.TryParse(
                "{\"type\":\"done\",\"code\":1,\"id\":\"abc\"}",
                out var evt,
                out _));
        Assert.NotNull(evt);
        Assert.Equal("done", evt!.Type);
        Assert.Equal(1, evt.Code);
        Assert.Equal("abc", evt.RequestId);
    }

    [Fact]
    public void MissingTypeReturnsParseError()
    {
        Assert.False(EngineProtocol.TryParse("{\"text\":\"hello\"}", out _, out var error));
        Assert.Equal("missing type", error);
    }

    [Fact]
    public void InvalidJsonReturnsParseError()
    {
        Assert.False(EngineProtocol.TryParse("{not json", out _, out var error));
        Assert.NotNull(error);
    }

    [Fact]
    public void ParsesStatusWithPresentationAndQueueDepth()
    {
        Assert.True(
            EngineProtocol.TryParse(
                "{\"type\":\"status\",\"value\":\"QUEUED\",\"presentation_mode\":true,\"queue_depth\":2}",
                out var evt,
                out _));
        Assert.NotNull(evt);
        Assert.Equal("status", evt!.Type);
        Assert.Equal("QUEUED", evt.Status);
        Assert.True(evt.PresentationMode);
        Assert.Equal(2, evt.QueueDepth);
    }

    [Fact]
    public void ParsesCaptionDeltaDoneFlag()
    {
        Assert.True(
            EngineProtocol.TryParse("{\"type\":\"caption_delta\",\"text\":\"hello\",\"done\":true}", out var evt, out _));
        Assert.NotNull(evt);
        Assert.Equal("caption_delta", evt!.Type);
        Assert.Equal("hello", evt.Text);
        Assert.True(evt.Done);
    }

    [Fact]
    public void ParsesOverlayAsk()
    {
        Assert.True(
            EngineProtocol.TryParse(
                "{\"type\":\"overlay\",\"title\":\"CAST\",\"message\":\"RAM is memory.\"}",
                out var evt,
                out _));
        Assert.NotNull(evt);
        Assert.Equal("overlay", evt!.Type);
        Assert.Equal("CAST", evt.Title);
        Assert.Equal("RAM is memory.", evt.Message);
    }

    [Fact]
    public void ParsesErrorWithHint()
    {
        Assert.True(
            EngineProtocol.TryParse(
                "{\"type\":\"error\",\"text\":\"fail\",\"code\":\"focus_fail\",\"hint\":\"Focus Spotify first.\"}",
                out var evt,
                out _));
        Assert.NotNull(evt);
        Assert.Equal("error", evt!.Type);
        Assert.Equal("fail", evt.Text);
        Assert.Equal("focus_fail", evt.CodeLabel);
        Assert.Equal("Focus Spotify first.", evt.Hint);
    }

    [Fact]
    public void ParsesMicEvent()
    {
        Assert.True(
            EngineProtocol.TryParse(
                "{\"type\":\"mic\",\"index\":2,\"name\":\"Microphone Array (Realtek)\"}",
                out var evt,
                out _));
        Assert.NotNull(evt);
        Assert.Equal("mic", evt!.Type);
        Assert.Equal(2, evt.MicIndex);
        Assert.Equal("Microphone Array (Realtek)", evt.MicName);
    }

    [Fact]
    public void ParsesStatusHint()
    {
        Assert.True(
            EngineProtocol.TryParse(
                "{\"type\":\"status\",\"value\":\"LISTENING\",\"hint\":\"Say CAST + command\"}",
                out var evt,
                out _));
        Assert.NotNull(evt);
        Assert.Equal("LISTENING", evt!.Status);
        Assert.Equal("Say CAST + command", evt.StatusHint);
    }

    [Fact]
    public void ParsesListMicsResponseDevices()
    {
        Assert.True(
            EngineProtocol.TryParse(
                "{\"type\":\"response\",\"op\":\"list_mics\",\"status\":\"ok\",\"id\":\"x\","
                + "\"devices\":[{\"index\":0,\"name\":\"Mic A\"},{\"index\":1,\"name\":\"Mic B\"}]}",
                out var evt,
                out _));
        Assert.NotNull(evt);
        Assert.Equal(2, evt!.MicDevices.Count);
        Assert.Equal(1, evt.MicDevices[1].Index);
        Assert.Equal("Mic B", evt.MicDevices[1].Name);
    }

    [Fact]
    public void ListeningStatusDoesNotSpamConsole()
    {
        var hud = new HudPresenter();
        var lines = new List<string>();
        var progress = new Progress<string>(lines.Add);
        Assert.True(EngineProtocol.TryParse("{\"type\":\"status\",\"value\":\"LISTENING\"}", out var evt, out _));
        hud.Handle(evt!, progress);
        Assert.Empty(lines);
    }

    [Fact]
    public void ActingStatusStillLogs()
    {
        var hud = new HudPresenter();
        var lines = new List<string>();
        var progress = new Progress<string>(lines.Add);
        Assert.True(EngineProtocol.TryParse("{\"type\":\"status\",\"value\":\"ACTING\"}", out var evt, out _));
        hud.Handle(evt!, progress);
        Assert.Contains(lines, line => line.Contains("ACTING", StringComparison.Ordinal));
    }

    [Fact]
    public void DiagnosticMicHelpDoesNotPersistOnCaption()
    {
        Assert.False(OverlayForm.ShouldPersist("Walang audio mula sa mic — click MIC sa tabi ng STOP, piliin ang Microphone Array."));
        Assert.False(OverlayForm.ShouldPersist("Narinig ko lang ingay — sabihin: CAST open Spotify"));
        Assert.True(OverlayForm.ShouldPersist("open Spotify"));
    }

    [Fact]
    public void ParsesPhoneRemoteEvent()
    {
        Assert.True(
            EngineProtocol.TryParse(
                "{\"type\":\"phone_remote\",\"enabled\":true,\"url\":\"https://192.168.1.10:8765/t/abc/\",\"lan_ip\":\"192.168.1.10\",\"lan_ips\":[\"192.168.1.10\",\"10.0.0.5\"],\"port\":8765}",
                out var evt,
                out _));
        Assert.NotNull(evt);
        Assert.Equal("phone_remote", evt!.Type);
        Assert.True(evt.PhoneRemoteEnabled);
        Assert.Equal("https://192.168.1.10:8765/t/abc/", evt.Url);
        Assert.Equal("192.168.1.10", evt.LanIp);
        Assert.Equal(2, evt.LanIps.Count);
        Assert.Equal(8765, evt.Port);
    }

    [Fact]
    public void IdleLogLinesAreConsoleNoise()
    {
        Assert.True(HudPresenter.IsConsoleNoise("[CAST] LISTENING"));
        Assert.True(HudPresenter.IsConsoleNoise("ignored (idle)"));
        Assert.True(HudPresenter.IsConsoleNoise("done exit 0"));
        Assert.False(HudPresenter.IsConsoleNoise("Voice engine ready."));
        Assert.False(HudPresenter.IsConsoleNoise("[CAST] ACTING"));
    }
}
