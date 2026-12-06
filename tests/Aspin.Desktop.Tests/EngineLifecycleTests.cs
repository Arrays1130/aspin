using Aspin.Desktop;
using Xunit;

namespace Aspin.Desktop.Tests;

public class EngineLifecycleTests
{
    [Fact]
    public async Task ListenCompletesOnMatchingDone()
    {
        var tracker = new EngineRequestTracker();
        tracker.BeginListen("listen-1");
        var wait = tracker.WaitListenAsync(CancellationToken.None);

        Assert.True(EngineProtocol.TryParse("{\"type\":\"done\",\"code\":0,\"id\":\"listen-1\"}", out var evt, out _));
        Assert.True(tracker.HandleProtocolEvent(evt!));

        Assert.Equal(0, await wait);
    }

    [Fact]
    public async Task ListenIgnoresDoneWithWrongId()
    {
        var tracker = new EngineRequestTracker();
        tracker.BeginListen("listen-1");
        var wait = tracker.WaitListenAsync(CancellationToken.None);

        Assert.True(EngineProtocol.TryParse("{\"type\":\"done\",\"code\":0,\"id\":\"other\"}", out var evt, out _));
        Assert.False(tracker.HandleProtocolEvent(evt!));

        Assert.True(EngineProtocol.TryParse("{\"type\":\"done\",\"code\":2,\"id\":\"listen-1\"}", out evt, out _));
        Assert.True(tracker.HandleProtocolEvent(evt!));

        Assert.Equal(2, await wait);
    }

    [Fact]
    public async Task ListenCompletesOnRejectedResponse()
    {
        var tracker = new EngineRequestTracker();
        tracker.BeginListen("busy-1");
        var wait = tracker.WaitListenAsync(CancellationToken.None);

        Assert.True(
            EngineProtocol.TryParse(
                "{\"type\":\"response\",\"op\":\"listen\",\"status\":\"rejected\",\"error\":\"busy\",\"id\":\"busy-1\",\"code\":1}",
                out var evt,
                out _));
        Assert.True(tracker.HandleProtocolEvent(evt!));

        Assert.Equal(1, await wait);
    }

    [Fact]
    public async Task RewarmCompletesOnOkResponse()
    {
        var tracker = new EngineRequestTracker();
        tracker.BeginRewarm("rewarm-1");
        var wait = tracker.WaitRewarmAsync(CancellationToken.None);

        Assert.True(
            EngineProtocol.TryParse(
                "{\"type\":\"response\",\"op\":\"rewarm\",\"status\":\"ok\",\"id\":\"rewarm-1\"}",
                out var evt,
                out _));
        Assert.True(tracker.HandleProtocolEvent(evt!));

        Assert.True(await wait);
    }

    [Fact]
    public async Task RewarmCompletesOnReadyEvent()
    {
        var tracker = new EngineRequestTracker();
        tracker.BeginRewarm("rewarm-2");
        var wait = tracker.WaitRewarmAsync(CancellationToken.None);

        Assert.True(EngineProtocol.TryParse("{\"type\":\"ready\",\"voice_ready\":true}", out var evt, out _));
        Assert.True(tracker.HandleProtocolEvent(evt!));

        Assert.True(await wait);
    }

    [Fact]
    public async Task RewarmFailsOnNotReady()
    {
        var tracker = new EngineRequestTracker();
        tracker.BeginRewarm("rewarm-3");
        var wait = tracker.WaitRewarmAsync(CancellationToken.None);

        Assert.True(EngineProtocol.TryParse("{\"type\":\"not_ready\",\"text\":\"mic missing\"}", out var evt, out _));
        Assert.True(tracker.HandleProtocolEvent(evt!));

        Assert.False(await wait);
    }

    [Fact]
    public async Task RewarmIgnoresResponseWithWrongId()
    {
        var tracker = new EngineRequestTracker();
        tracker.BeginRewarm("rewarm-4");
        var wait = tracker.WaitRewarmAsync(CancellationToken.None);

        Assert.True(
            EngineProtocol.TryParse(
                "{\"type\":\"response\",\"op\":\"rewarm\",\"status\":\"ok\",\"id\":\"other\"}",
                out var evt,
                out _));
        Assert.False(tracker.HandleProtocolEvent(evt!));

        Assert.True(
            EngineProtocol.TryParse(
                "{\"type\":\"response\",\"op\":\"rewarm\",\"status\":\"ok\",\"id\":\"rewarm-4\"}",
                out evt,
                out _));
        Assert.True(tracker.HandleProtocolEvent(evt!));

        Assert.True(await wait);
    }

    [Fact]
    public void OnProcessExitCancelsRewarm()
    {
        var tracker = new EngineRequestTracker();
        tracker.BeginRewarm("rewarm-exit");
        var wait = tracker.WaitRewarmAsync(CancellationToken.None);
        tracker.OnProcessExit();
        Assert.True(wait.IsCanceled);
    }
}
