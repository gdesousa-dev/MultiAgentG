// MultiAgentG.cs — lanzador nativo (un solo exe visible en la carpeta).
// Abre la app: ejecuta mag.exe server --app del checkout instalado.
// Sin consola propia (compilar /target:winexe). Si falta mag.exe, avisa
// con ventana en vez de fallar en silencio.
using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

static class Lanzador
{
    [STAThread]
    static int Main()
    {
        try
        {
            string home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            string repo = Path.Combine(home, "MultiAgentG");
            string mag = Path.Combine(repo, ".venv", "Scripts", "mag.exe");
            if (!File.Exists(mag))
            {
                MessageBox.Show(
                    "MultiAgentG no terminó de instalarse (falta mag.exe en " + repo + "). Reinstala y deja que F0-F7 complete.",
                    "MultiAgentG",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error);
                return 1;
            }
            ProcessStartInfo psi = new ProcessStartInfo(mag, "server --app");
            psi.WorkingDirectory = repo;
            psi.UseShellExecute = false;
            using (Process p = Process.Start(psi))
            {
                p.WaitForExit();
                return p.ExitCode;
            }
        }
        catch (Exception ex)
        {
            MessageBox.Show("No se pudo abrir MultiAgentG: " + ex.Message,
                "MultiAgentG", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
