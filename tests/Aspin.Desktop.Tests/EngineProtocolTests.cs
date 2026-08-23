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
}
