namespace Aspin.Desktop;

/// <summary>
/// Tracks listen/rewarm request IDs and completes pending TaskCompletionSources from protocol events.
/// </summary>
internal sealed class EngineRequestTracker
{
    private readonly object _gate = new();
    private TaskCompletionSource<int>? _listenTcs;
    private string? _listenRequestId;
    private TaskCompletionSource<bool>? _rewarmTcs;
    private string? _rewarmRequestId;
    private readonly Dictionary<string, TaskCompletionSource<EngineProtocolEvent>> _generic = new();

    public void BeginGeneric(string requestId)
    {
        lock (_gate)
        {
            _generic[requestId] = new TaskCompletionSource<EngineProtocolEvent>(
                TaskCreationOptions.RunContinuationsAsynchronously);
        }
    }

    public Task<EngineProtocolEvent> WaitGenericAsync(string requestId, CancellationToken cancellationToken)
    {
        TaskCompletionSource<EngineProtocolEvent>? tcs;
        lock (_gate)
        {
            tcs = _generic.GetValueOrDefault(requestId);
        }

        if (tcs is null)
        {
            throw new InvalidOperationException("No pending generic request for " + requestId);
        }

        return tcs.Task.WaitAsync(cancellationToken);
    }

    public void CancelGeneric(string requestId)
    {
        TaskCompletionSource<EngineProtocolEvent>? tcs;
        lock (_gate)
        {
            if (_generic.Remove(requestId, out tcs))
            {
                tcs.TrySetCanceled();
            }
        }
    }

    public void BeginListen(string requestId)
    {
        lock (_gate)
        {
            _listenRequestId = requestId;
            _listenTcs = new TaskCompletionSource<int>(TaskCreationOptions.RunContinuationsAsynchronously);
        }
    }

    public Task<int> WaitListenAsync(CancellationToken cancellationToken)
    {
        TaskCompletionSource<int>? tcs;
        lock (_gate)
        {
            tcs = _listenTcs;
        }

        return tcs!.Task.WaitAsync(cancellationToken);
    }

    public void BeginRewarm(string requestId)
    {
        lock (_gate)
        {
            _rewarmRequestId = requestId;
            _rewarmTcs = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        }
    }

    public Task<bool> WaitRewarmAsync(CancellationToken cancellationToken)
    {
        TaskCompletionSource<bool>? tcs;
        lock (_gate)
        {
            tcs = _rewarmTcs;
        }

        return tcs!.Task.WaitAsync(cancellationToken);
    }

    public void CancelListen()
    {
        TaskCompletionSource<int>? tcs;
        lock (_gate)
        {
            tcs = _listenTcs;
            _listenTcs = null;
            _listenRequestId = null;
        }

        tcs?.TrySetCanceled();
    }

    public void CancelRewarm()
    {
        TaskCompletionSource<bool>? tcs;
        lock (_gate)
        {
            tcs = _rewarmTcs;
            _rewarmTcs = null;
            _rewarmRequestId = null;
        }

        tcs?.TrySetCanceled();
    }

    public void OnProcessExit()
    {
        CancelListen();
        CancelRewarm();
        lock (_gate)
        {
            foreach (var tcs in _generic.Values)
            {
                tcs.TrySetCanceled();
            }

            _generic.Clear();
        }
    }

    public bool HandleProtocolEvent(EngineProtocolEvent evt)
    {
        switch (evt.Type)
        {
            case "ready":
                return CompleteRewarm(true, "");
            case "not_ready":
                return CompleteRewarm(false, "");
            case "stop_listen":
                if (MatchesListenRequest(evt.RequestId))
                {
                    CompleteListen(evt.Code);
                    return true;
                }

                return false;
            case "done":
                if (MatchesListenRequest(evt.RequestId))
                {
                    CompleteListen(evt.Code);
                    return true;
                }

                return false;
            case "response":
                if (CompleteGeneric(evt))
                {
                    return true;
                }

                if (evt.Op == "listen"
                    && evt.ResponseStatus is "rejected" or "error"
                    && MatchesListenRequest(evt.RequestId))
                {
                    CompleteListen(evt.Code == 0 ? 1 : evt.Code);
                    return true;
                }

                if (evt.Op == "rewarm")
                {
                    return CompleteRewarm(evt.ResponseStatus == "ok", evt.RequestId);
                }

                return false;
            default:
                return false;
        }
    }

    private void CompleteListen(int code)
    {
        TaskCompletionSource<int>? tcs;
        lock (_gate)
        {
            tcs = _listenTcs;
            _listenTcs = null;
            _listenRequestId = null;
        }

        tcs?.TrySetResult(code);
    }

    private bool MatchesListenRequest(string requestId)
    {
        lock (_gate)
        {
            if (_listenTcs is null)
            {
                return false;
            }

            if (string.IsNullOrWhiteSpace(_listenRequestId))
            {
                return true;
            }

            if (string.IsNullOrWhiteSpace(requestId))
            {
                return true;
            }

            return string.Equals(_listenRequestId, requestId, StringComparison.Ordinal);
        }
    }

    private bool CompleteRewarm(bool ok, string requestId)
    {
        TaskCompletionSource<bool>? tcs;
        lock (_gate)
        {
            if (_rewarmTcs is null)
            {
                return false;
            }

            if (!string.IsNullOrWhiteSpace(_rewarmRequestId)
                && !string.IsNullOrWhiteSpace(requestId)
                && !string.Equals(_rewarmRequestId, requestId, StringComparison.Ordinal))
            {
                return false;
            }

            tcs = _rewarmTcs;
            _rewarmTcs = null;
            _rewarmRequestId = null;
        }

        tcs.TrySetResult(ok);
        return true;
    }

    private bool CompleteGeneric(EngineProtocolEvent evt)
    {
        if (string.IsNullOrWhiteSpace(evt.RequestId))
        {
            return false;
        }

        TaskCompletionSource<EngineProtocolEvent>? tcs;
        lock (_gate)
        {
            if (!_generic.Remove(evt.RequestId, out tcs))
            {
                return false;
            }
        }

        tcs.TrySetResult(evt);
        return true;
    }
}
