using System.Diagnostics;
using System.Management;

namespace Aspin.Desktop;

static class Program
{
    [STAThread]
    static void Main()
    {
        KillStaleAspin();
        KillOrphanPythonEngine();
        ApplicationConfiguration.Initialize();
        Application.Run(new MainForm());
    }

    private static void KillStaleAspin()
    {
        var self = Environment.ProcessId;
        var selfPath = Environment.ProcessPath;
        foreach (var proc in Process.GetProcessesByName("Aspin"))
        {
            if (proc.Id == self)
            {
                continue;
            }

            try
            {
                // Only kill other HUD instances of this same build/path — not unrelated Aspin.exe copies.
                if (!string.IsNullOrWhiteSpace(selfPath))
                {
                    string? otherPath = null;
                    try
                    {
                        otherPath = proc.MainModule?.FileName;
                    }
                    catch (Exception ex)
                    {
                        Debug.WriteLine($"KillStaleAspin path check skipped pid={proc.Id}: {ex.Message}");
                    }

                    if (!string.IsNullOrWhiteSpace(otherPath)
                        && !string.Equals(otherPath, selfPath, StringComparison.OrdinalIgnoreCase))
                    {
                        continue;
                    }
                }

                proc.Kill(entireProcessTree: true);
            }
            catch (Exception ex)
            {
                Debug.WriteLine($"KillStaleAspin skipped pid={proc.Id}: {ex.Message}");
            }

            proc.Dispose();
        }
    }

    private static void KillOrphanPythonEngine()
    {
        // Prefer the pid file written by AspinEngine (scoped to this repo).
        try
        {
            var root = AspinEngine.FindRepoRoot();
            AspinEngine.KillPidFileEngine(root);
            KillMatchingServeProcesses(root);
        }
        catch (Exception ex)
        {
            Debug.WriteLine("KillOrphanPythonEngine skipped: " + ex.Message);
        }
    }

    private static void KillMatchingServeProcesses(string repoRoot)
    {
        var rootNorm = Path.GetFullPath(repoRoot).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        try
        {
            using var searcher = new ManagementObjectSearcher(
                "SELECT ProcessId, CommandLine FROM Win32_Process WHERE Name = 'python.exe' OR Name = 'pythonw.exe'");
            foreach (ManagementObject obj in searcher.Get())
            {
                var cmd = obj["CommandLine"]?.ToString() ?? "";
                if (cmd.IndexOf("-m", StringComparison.OrdinalIgnoreCase) < 0)
                {
                    continue;
                }

                if (cmd.IndexOf("aspin", StringComparison.OrdinalIgnoreCase) < 0)
                {
                    continue;
                }

                if (cmd.IndexOf("--serve", StringComparison.OrdinalIgnoreCase) < 0)
                {
                    continue;
                }

                // Scope: command line must mention this repo path (PYTHONPATH / script path).
                if (cmd.IndexOf(rootNorm, StringComparison.OrdinalIgnoreCase) < 0
                    && cmd.IndexOf(rootNorm.Replace('\\', '/'), StringComparison.OrdinalIgnoreCase) < 0)
                {
                    // Also accept when working dir is only implied — pid file already handled primary case.
                    // Without repo path in CommandLine, skip to avoid killing other aspin projects.
                    continue;
                }

                if (!int.TryParse(obj["ProcessId"]?.ToString(), out var pid) || pid <= 0)
                {
                    continue;
                }

                try
                {
                    using var proc = Process.GetProcessById(pid);
                    proc.Kill(entireProcessTree: true);
                }
                catch (Exception ex)
                {
                    Debug.WriteLine($"Kill orphan python pid={pid}: {ex.Message}");
                }
            }
        }
        catch (Exception ex)
        {
            Debug.WriteLine("WMI orphan scan skipped: " + ex.Message);
        }
    }
}
