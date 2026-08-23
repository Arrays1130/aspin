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
    private TaskCompletionSource<bool>? _readyTcs;
    private IProgress<string>? _progress;
    private static readonly HttpClient DebugHttp = new() { Timeout = TimeSpan.FromMilliseconds(800) };
    private static readonly bool DebugEnabled = IsDebugEnabled();

    public bool IsRunning => _process is { HasExited: false };
    public bool VoiceReady { get; private set; }

    public event Action<string>? StatusChanged;
    public event Action<string, string>? Heard;
    public event Action<string>? Error;
    public event Action<string>? WillDo;
    public event Action<string, bool>? WillDoEx;
    public event Action<string, double>? Caption;
    public event Action<string, string>? OverlayAsk;
    public event Action<bool>? VoiceReadyChanged;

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

        _stdin = _process.StandardInput;
        _process.BeginOutputReadLine();
        _process.BeginErrorReadLine();

        using var registration = cancellationToken.Register(() => _readyTcs?.TrySetCanceled());
        await _readyTcs.Task.WaitAsync(cancellationToken).ConfigureAwait(false);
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
        using var registration = cancellationToken.Register(() =>
        {
            RequestStop();
            _requests.CancelListen();
        });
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
            case "status":
                StatusChanged?.Invoke(evt.Status);
                _progress?.Report("[CAST] " + evt.Status);
                break;
            case "heard":
                var heard = evt.Text;
                var heardRaw = string.IsNullOrWhiteSpace(evt.Raw) ? heard : evt.Raw;
                Heard?.Invoke(heard, heardRaw);
                _progress?.Report(
                    heardRaw != heard
                        ? "[CAST] Heard: " + heardRaw + " -> " + heard
                        : "[CAST] Narining: " + heard);
                AgentLog("C", "AspinEngine.cs:HandleLine", "heard", "{\"text\":" + JsonSerializer.Serialize(heard) + "}");
                break;
            case "log":
                _progress?.Report(evt.Text);
                break;
            case "will_do":
                WillDo?.Invoke(evt.Text);
                WillDoEx?.Invoke(evt.Text, evt.Sticky);
                _progress?.Report("[CAST] Will: " + evt.Text);
                break;
            case "error":
                Error?.Invoke(string.IsNullOrWhiteSpace(evt.Text) ? "error" : evt.Text);
                _progress?.Report("[CAST] " + evt.Text);
                AgentLog("E", "AspinEngine.cs:HandleLine", "engine error", "{\"text\":" + JsonSerializer.Serialize(evt.Text) + "}");
                break;
            case "caption":
                Caption?.Invoke(evt.Text, evt.Duration);
                _progress?.Report("CAPTION: " + evt.Text);
                break;
            case "overlay":
                OverlayAsk?.Invoke(evt.Title, evt.Message);
                _progress?.Report(evt.Title + ": " + evt.Message);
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
