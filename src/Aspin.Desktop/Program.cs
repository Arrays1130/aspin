using System.Diagnostics;

namespace Aspin.Desktop;

static class Program
{
    [STAThread]
    static void Main()
    {
        KillStaleAspin();
        ApplicationConfiguration.Initialize();
        Application.Run(new MainForm());
    }

    private static void KillStaleAspin()
    {
        var self = Environment.ProcessId;
        foreach (var proc in Process.GetProcessesByName("Aspin"))
        {
            if (proc.Id == self)
            {
                continue;
            }

            try
            {
                proc.Kill(entireProcessTree: true);
            }
            catch (Exception ex)
            {
                Debug.WriteLine($"KillStaleAspin skipped pid={proc.Id}: {ex.Message}");
            }

            proc.Dispose();
        }
    }
}
