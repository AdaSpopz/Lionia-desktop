using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

namespace LioniaLauncher;

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        string? rootDir = FindProjectRoot(AppContext.BaseDirectory);
        if (rootDir is null)
        {
            MessageBox.Show(
                "Não foi possível localizar main.py e .venv na pasta do Lionia.",
                "Lionia",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
            return 1;
        }

        string pythonw = Path.Combine(rootDir, ".venv", "Scripts", "pythonw.exe");
        string mainPy = Path.Combine(rootDir, "main.py");

        if (!File.Exists(pythonw))
        {
            pythonw = Path.Combine(rootDir, ".venv", "Scripts", "python.exe");
        }

        if (!File.Exists(pythonw))
        {
            MessageBox.Show(
                $"Ambiente Python não encontrado em:\n{Path.Combine(rootDir, ".venv")}",
                "Lionia",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
            return 1;
        }

        var psi = new ProcessStartInfo
        {
            FileName = pythonw,
            Arguments = BuildArguments(mainPy, args),
            WorkingDirectory = rootDir,
            UseShellExecute = false,
            CreateNoWindow = true,
        };

        try
        {
            Process.Start(psi);
            return 0;
        }
        catch (Exception ex)
        {
            MessageBox.Show(
                $"Erro ao iniciar o Lionia:\n{ex.Message}",
                "Lionia",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
            return 1;
        }
    }

    private static string? FindProjectRoot(string startDir)
    {
        var dir = new DirectoryInfo(startDir);
        while (dir is not null)
        {
            if (File.Exists(Path.Combine(dir.FullName, "main.py")) &&
                Directory.Exists(Path.Combine(dir.FullName, ".venv")))
            {
                return dir.FullName;
            }
            dir = dir.Parent;
        }
        return null;
    }

    private static string BuildArguments(string mainPy, string[] args)
    {
        string quotedMain = $"\"{mainPy}\"";
        if (args.Length == 0)
        {
            return quotedMain;
        }
        var escaped = Array.ConvertAll(args, a => $"\"{a.Replace("\"", "\\\"")}\"");
        return $"{quotedMain} {string.Join(" ", escaped)}";
    }
}
