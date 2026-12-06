using System.Diagnostics;
using System.Net.Http;
using System.Text;
using System.Text.Json;

namespace Aspin.Desktop;

internal sealed class AspinEngine : IDisposable
{
    private Process? _process;
    private StreamWriter? _stdin;
    private readonly object _gate = new();
    private readonly EngineRequestTracker _requests = new();
    private readonly HudPresenter _hud = new();
    private TaskCompletionSource<bool>? _readyTcs;
    private IProgress<string>? _progress;
    private static readonly HttpClient DebugHttp = new() { Timeout = TimeSpan.FromMilliseconds(800) };
    private static readonly bool DebugEnabled = IsDebugEnabled();

    public bool IsRunning => _process is { HasExited: false };
    public bool VoiceReady { get; private set; }

    public event Action<string>? StatusChanged;
    public event Action<bool>? PresentationModeChanged;
    public event Action<string, string>? Heard;
    public event Action<string>? Error;
    public event Action<string>? WillDo;
    public event Action<string, bool>? WillDoEx;
    public event Action<string, double>? Caption;
    public event Action<string, bool>? CaptionDelta;
    public event Action<string, string>? OverlayAsk;
    public event Action<bool>? VoiceReadyChanged;
    public event Action<int, string>? MicChanged;
    public event Action<string>? StatusHintChanged;
    public event Action<string>? HeardPinned;
    public event Action<string, bool>? ActionWillDo;
    public event Action<string>? ActionError;
    public event Action<string, double>? CaptionShow;
    public event Action<string, bool>? CaptionStream;
    public event Action<string>? LatencyChanged;
    public event Action<string, string, int, IReadOnlyList<string>>? PhoneRemoteReady;

    public AspinEngine()
    {
        _hud.StatusChanged += status => StatusChanged?.Invoke(status);
        _hud.PresentationModeChanged += demo => PresentationModeChanged?.Invoke(demo);
        _hud.Heard += (text, raw) => Heard?.Invoke(text, raw);
        _hud.WillDo += text => WillDo?.Invoke(text);
        _hud.WillDoEx += (text, sticky) => WillDoEx?.Invoke(text, sticky);
        _hud.Caption += (text, seconds) => Caption?.Invoke(text, seconds);
        _hud.CaptionDelta += (text, done) => CaptionDelta?.Invoke(text, done);
        _hud.OverlayAsk += (title, message) => OverlayAsk?.Invoke(title, message);
        _hud.Error += text => Error?.Invoke(text);
        _hud.MicChanged += (index, name) => MicChanged?.Invoke(index, name);
        _hud.StatusHintChanged += hint => StatusHintChanged?.Invoke(hint);
        _hud.HeardPinned += text => HeardPinned?.Invoke(text);
        _hud.ActionWillDo += (text, sticky) => ActionWillDo?.Invoke(text, sticky);
        _hud.ActionError += text => ActionError?.Invoke(text);
        _hud.CaptionShow += (text, seconds) => CaptionShow?.Invoke(text, seconds);
        _hud.CaptionStream += (text, done) => CaptionStream?.Invoke(text, done);
        _hud.LatencyChanged += text => LatencyChanged?.Invoke(text);
        _hud.PhoneRemoteReady += (url, lanIp, port, lanIps) => PhoneRemoteReady?.Invoke(url, lanIp, port, lanIps);
    }

    public static string FindRepoRoot()
    {
        var fromEnv = Environment.GetEnvironmentVariable("ASPIN_ROOT");
        if (!string.IsNullOrWhiteSpace(fromEnv) && IsRepoRoot(fromEnv))
        {
            return Path.GetFullPath(fromEnv);
        }

        foreach (var start in new[]
                 {
                     Directory.GetCurrentDirectory(),
                     AppContext.BaseDirectory,
                     AppDomain.CurrentDomain.BaseDirectory,
                 })
        {
            var found = WalkUp(start);
            if (found is not null)
            {
                return found;
            }
        }

        throw new InvalidOperationException(
            "Hindi mahanap ang Aspin repo (aspin.yaml). Buksan ang Aspin.sln mula sa C:\\Users\\PERSONAL\\Projects\\aspin.");
    }

    public static string FindPython()
    {
        var fromEnv = Environment.GetEnvironmentVariable("ASPIN_PYTHON");
        if (!string.IsNullOrWhiteSpace(fromEnv) && File.Exists(fromEnv))
        {
            return fromEnv;
        }

        var local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        var cores = Directory.Exists(Path.Combine(local, "Python"))
            ? Directory.GetFiles(Path.Combine(local, "Python"), "python.exe", SearchOption.AllDirectories)
            : [];
        var preferred = cores
            .Where(path => path.Contains("pythoncore", StringComparison.OrdinalIgnoreCase))
            .OrderByDescending(path => path)
            .FirstOrDefault();
        if (preferred is not null)
        {
            return preferred;
        }

        var bin = Path.Combine(local, "Python", "bin", "python.exe");
        return File.Exists(bin) ? bin : "py";
    }

    public async Task StartAsync(IProgress<string> progress, CancellationToken cancellationToken)
    {
        if (IsRunning)
        {
            return;
        }

        VoiceReady = false;
        _progress = progress;
        var root = FindRepoRoot();
        var python = FindPython();
        KillPidFileEngine(root);
        progress.Report($"python={python}");
        progress.Report($"root={root}");
        progress.Report("Restart me after code changes so the Python engine reloads.");
        AgentLog("D", "AspinEngine.cs:StartAsync", "hud starting engine", "{\"python\":\"" + python.Replace("\\", "/") + "\",\"root\":\"" + root.Replace("\\", "/") + "\"}");

        var start = new ProcessStartInfo
        {
            FileName = python,
            WorkingDirectory = root,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            RedirectStandardInput = true,
            UseShellExecute = false,
            CreateNoWindow = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
            StandardInputEncoding = new UTF8Encoding(false),
        };
        start.ArgumentList.Add("-m");
        start.ArgumentList.Add("aspin");
        start.ArgumentList.Add("--serve");
        start.Environment["PYTHONUNBUFFERED"] = "1";
        start.Environment["PYTHONIOENCODING"] = "utf-8";
        start.Environment["HF_HUB_DISABLE_PROGRESS_BARS"] = "1";
        start.Environment["PYTHONPATH"] = root;

        _readyTcs = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        _process = new Process { StartInfo = start, EnableRaisingEvents = true };
        _process.OutputDataReceived += (_, e) =>
        {
            if (e.Data is not null)
            {
                HandleLine(e.Data);
            }
        };
        _process.ErrorDataReceived += (_, e) =>
        {
            if (!string.IsNullOrWhiteSpace(e.Data))
            {
                _progress?.Report(e.Data);
            }
        };
        _process.Exited += (_, _) =>
        {
            _readyTcs?.TrySetException(new InvalidOperationException("Aspin engine exited."));
            _requests.OnProcessExit();
        };

        if (!_process.Start())
        {
            throw new InvalidOperationException("Hindi ma-start ang Python engine.");
        }

        WriteEnginePid(root, _process.Id);
        _stdin = _process.StandardInput;
        _process.BeginOutputReadLine();
        _process.BeginErrorReadLine();

        using var registration = cancellationToken.Register(() => _readyTcs?.TrySetCanceled());
        await _readyTcs.Task.WaitAsync(cancellationToken).ConfigureAwait(false);
    }

    internal static string EnginePidPath(string root) =>
        Path.Combine(root, "logs", "engine.pid");

    internal static void WriteEnginePid(string root, int pid)
    {
        try
        {
            var dir = Path.Combine(root, "logs");
            Directory.CreateDirectory(dir);
            File.WriteAllText(EnginePidPath(root), pid.ToString());
        }
        catch (Exception ex)
        {
            Debug.WriteLine("WriteEnginePid failed: " + ex.Message);
        }
    }

    internal static void ClearEnginePid(string root)
    {
        try
        {
            var path = EnginePidPath(root);
            if (File.Exists(path))
            {
                File.Delete(path);
            }
        }
        catch (Exception ex)
        {
            Debug.WriteLine("ClearEnginePid failed: " + ex.Message);
        }
    }

    internal static void KillPidFileEngine(string root)
    {
        var path = EnginePidPath(root);
        if (!File.Exists(path))
        {
            return;
        }

        try
        {
            var text = File.ReadAllText(path).Trim();
            if (int.TryParse(text, out var pid) && pid > 0)
            {
                try
                {
                    using var proc = Process.GetProcessById(pid);
                    proc.Kill(entireProcessTree: true);
                }
                catch (ArgumentException)
                {
                    // Already exited.
                }
                catch (Exception ex)
                {
                    Debug.WriteLine($"KillPidFileEngine pid={pid}: {ex.Message}");
                }
            }
        }
        finally
        {
            ClearEnginePid(root);
        }
    }

    public async Task<int> ListenAsync(CancellationToken cancellationToken, bool wake = false)
    {
        if (!IsRunning || _stdin is null)
        {
            throw new InvalidOperationException("Engine is not running.");
        }

        if (!VoiceReady)
        {
            throw new InvalidOperationException("Voice engine is not ready.");
        }

        var requestId = Guid.NewGuid().ToString("N");
        _requests.BeginListen(requestId);

        var payload = wake
            ? "{\"op\":\"listen\",\"wake\":true,\"id\":" + JsonSerializer.Serialize(requestId) + "}"
            : "{\"op\":\"listen\",\"id\":" + JsonSerializer.Serialize(requestId) + "}";
        await _stdin.WriteLineAsync(payload).ConfigureAwait(false);
        await _stdin.FlushAsync().ConfigureAwait(false);
        using var registration = cancellationToken.Register(_requests.CancelListen);
        return await _requests.WaitListenAsync(cancellationToken).ConfigureAwait(false);
    }

    public async Task<bool> RewarmAsync(CancellationToken cancellationToken)
    {
        if (!IsRunning || _stdin is null)
        {
            throw new InvalidOperationException("Engine is not running.");
        }

        var requestId = Guid.NewGuid().ToString("N");
        _requests.BeginRewarm(requestId);

        var payload = "{\"op\":\"rewarm\",\"id\":" + JsonSerializer.Serialize(requestId) + "}";
        await _stdin.WriteLineAsync(payload).ConfigureAwait(false);
        await _stdin.FlushAsync().ConfigureAwait(false);
        using var registration = cancellationToken.Register(_requests.CancelRewarm);
        return await _requests.WaitRewarmAsync(cancellationToken).ConfigureAwait(false);
    }

    public async Task<string> RotatePhoneTokenAsync(CancellationToken cancellationToken)
    {
        if (!IsRunning || _stdin is null)
        {
            throw new InvalidOperationException("Engine is not running.");
        }

        var requestId = Guid.NewGuid().ToString("N");
        _requests.BeginGeneric(requestId);
        var payload = "{\"op\":\"rotate_phone_token\",\"id\":" + JsonSerializer.Serialize(requestId) + "}";
        await _stdin.WriteLineAsync(payload).ConfigureAwait(false);
        await _stdin.FlushAsync().ConfigureAwait(false);
        using var registration = cancellationToken.Register(() => _requests.CancelGeneric(requestId));
        var evt = await _requests.WaitGenericAsync(requestId, cancellationToken).ConfigureAwait(false);
        if (!string.Equals(evt.ResponseStatus, "ok", StringComparison.OrdinalIgnoreCase))
        {
            throw new InvalidOperationException(
                string.IsNullOrWhiteSpace(evt.Error) ? "rotate_phone_token failed" : evt.Error);
        }

        return evt.Url;
    }

    public async Task<IReadOnlyList<MicDeviceInfo>> ListMicsAsync(CancellationToken cancellationToken)
    {
        if (!IsRunning || _stdin is null)
        {
            throw new InvalidOperationException("Engine is not running.");
        }

        var requestId = Guid.NewGuid().ToString("N");
        _requests.BeginGeneric(requestId);
        var payload = "{\"op\":\"list_mics\",\"id\":" + JsonSerializer.Serialize(requestId) + "}";
        await _stdin.WriteLineAsync(payload).ConfigureAwait(false);
        await _stdin.FlushAsync().ConfigureAwait(false);
        using var registration = cancellationToken.Register(() => _requests.CancelGeneric(requestId));
        var evt = await _requests.WaitGenericAsync(requestId, cancellationToken).ConfigureAwait(false);
        if (!string.Equals(evt.ResponseStatus, "ok", StringComparison.OrdinalIgnoreCase))
        {
            throw new InvalidOperationException(
                string.IsNullOrWhiteSpace(evt.Error) ? "list_mics failed" : evt.Error);
        }

        return evt.MicDevices;
    }

    public async Task<bool> SetMicAsync(int micDevice, CancellationToken cancellationToken)
    {
        if (!IsRunning || _stdin is null)
        {
            throw new InvalidOperationException("Engine is not running.");
        }

        var requestId = Guid.NewGuid().ToString("N");
        _requests.BeginRewarm(requestId);
        var payload =
            "{\"op\":\"set_mic\",\"mic_device\":" + micDevice + ",\"id\":" + JsonSerializer.Serialize(requestId) + "}";
        await _stdin.WriteLineAsync(payload).ConfigureAwait(false);
        await _stdin.FlushAsync().ConfigureAwait(false);
        using var registration = cancellationToken.Register(_requests.CancelRewarm);
        return await _requests.WaitRewarmAsync(cancellationToken).ConfigureAwait(false);
    }

    public void RequestStop()
    {
        try
        {
            if (_stdin is null || !IsRunning)
            {
                return;
            }

            lock (_gate)
            {
                _stdin.WriteLine("{\"op\":\"stop\"}");
                _stdin.Flush();
            }
        }
        catch (Exception ex)
        {
            _progress?.Report("Stop request failed: " + ex.Message);
        }
    }

    public void Stop()
    {
        try
        {
            if (_process is { HasExited: false })
            {
                _process.Kill(entireProcessTree: true);
            }
        }
        catch (InvalidOperationException)
        {
        }
    }

    public void Dispose()
    {
        try
        {
            _stdin?.WriteLine("{\"op\":\"shutdown\"}");
            _stdin?.Flush();
        }
        catch (Exception ex)
        {
            _progress?.Report("Shutdown request failed: " + ex.Message);
        }

        try
        {
            if (_process is { HasExited: false } && !_process.WaitForExit(1500))
            {
                _process.Kill(entireProcessTree: true);
            }
        }
        catch (Exception ex)
        {
            _progress?.Report("Engine dispose failed: " + ex.Message);
        }

        try
        {
            ClearEnginePid(FindRepoRoot());
        }
        catch (Exception ex)
        {
            Debug.WriteLine("ClearEnginePid on dispose: " + ex.Message);
        }

        _process?.Dispose();
    }

    private void HandleLine(string line)
    {
        if (!EngineProtocol.TryParse(line, out var evt, out var parseError))
        {
            if (parseError is not null)
            {
                Error?.Invoke("Malformed engine message: " + parseError);
                _progress?.Report("[CAST] Malformed engine message: " + parseError);
            }
            else
            {
                _progress?.Report(line);
            }

            return;
        }

        if (evt is null)
        {
            return;
        }

        if (_hud.Handle(evt, _progress))
        {
            return;
        }

        switch (evt.Type)
        {
            case "ready":
                VoiceReady = evt.VoiceReady;
                VoiceReadyChanged?.Invoke(VoiceReady);
                _progress?.Report(VoiceReady ? "Voice engine ready." : "Voice engine degraded.");
                AgentLog("D", "AspinEngine.cs:HandleLine", "python ready", "{\"voiceReady\":" + (VoiceReady ? "true" : "false") + "}");
                _readyTcs?.TrySetResult(VoiceReady);
                _requests.HandleProtocolEvent(evt);
                break;
            case "not_ready":
                VoiceReady = false;
                VoiceReadyChanged?.Invoke(false);
                if (!string.IsNullOrWhiteSpace(evt.Text))
                {
                    Error?.Invoke(evt.Text);
                }
                _progress?.Report("Voice engine not ready.");
                _readyTcs?.TrySetResult(false);
                _requests.HandleProtocolEvent(evt);
                break;
            case "stop_listen":
            case "done":
                AgentLog("D", "AspinEngine.cs:HandleLine", "listen done", "{\"code\":" + evt.Code + "}");
                _requests.HandleProtocolEvent(evt);
                break;
            case "response":
                _progress?.Report(
                    "[CAST] " + evt.Op + " -> " + evt.ResponseStatus
                    + (string.IsNullOrWhiteSpace(evt.Error) ? "" : " (" + evt.Error + ")"));
                _requests.HandleProtocolEvent(evt);
                break;
            default:
                _progress?.Report(line);
                break;
        }
    }

    private static bool IsDebugEnabled()
    {
        var value = Environment.GetEnvironmentVariable("ASPIN_DEBUG");
        return string.Equals(value, "1", StringComparison.OrdinalIgnoreCase)
            || string.Equals(value, "true", StringComparison.OrdinalIgnoreCase)
            || string.Equals(value, "yes", StringComparison.OrdinalIgnoreCase)
            || string.Equals(value, "on", StringComparison.OrdinalIgnoreCase);
    }

    private static bool IsLoopbackIngest(string url)
    {
        if (!Uri.TryCreate(url, UriKind.Absolute, out var uri))
        {
            return false;
        }

        if (uri.Scheme is not "http" and not "https")
        {
            return false;
        }

        var host = uri.Host;
        return host.Equals("localhost", StringComparison.OrdinalIgnoreCase)
            || host.Equals("127.0.0.1", StringComparison.OrdinalIgnoreCase)
            || host.Equals("::1", StringComparison.OrdinalIgnoreCase);
    }

    private static void AgentLog(string hypothesisId, string location, string message, string dataJson)
    {
        if (!DebugEnabled)
        {
            return;
        }

        try
        {
            var session = Environment.GetEnvironmentVariable("ASPIN_DEBUG_SESSION") ?? "local";
            var runId = Environment.GetEnvironmentVariable("ASPIN_DEBUG_RUN") ?? "debug";
            var payload =
                "{\"sessionId\":" + JsonSerializer.Serialize(session) +
                ",\"runId\":" + JsonSerializer.Serialize(runId) +
                ",\"hypothesisId\":" + JsonSerializer.Serialize(hypothesisId) +
                ",\"location\":" + JsonSerializer.Serialize(location) +
                ",\"message\":" + JsonSerializer.Serialize(message) +
                ",\"data\":" + dataJson +
                ",\"timestamp\":" + DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() + "}";
            var root = FindRepoRoot();
            File.AppendAllText(Path.Combine(root, "debug-aspin.log"), payload + Environment.NewLine);
            var ingest = Environment.GetEnvironmentVariable("ASPIN_DEBUG_INGEST");
            if (!string.IsNullOrWhiteSpace(ingest) && IsLoopbackIngest(ingest))
            {
                _ = DebugHttp.PostAsync(ingest, new StringContent(payload, Encoding.UTF8, "application/json"));
            }
        }
        catch (Exception ex)
        {
            Debug.WriteLine("AgentLog failed: " + ex.Message);
        }
    }

    private static string? WalkUp(string start)
    {
        var dir = new DirectoryInfo(Path.GetFullPath(start));
        while (dir is not null)
        {
            if (IsRepoRoot(dir.FullName))
            {
                return dir.FullName;
            }

            dir = dir.Parent;
        }

        return null;
    }

    private static bool IsRepoRoot(string path) =>
        File.Exists(Path.Combine(path, "aspin.yaml"))
        && File.Exists(Path.Combine(path, "aspin", "__main__.py"));
}
