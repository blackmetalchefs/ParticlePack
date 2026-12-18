using System.IO;
using UnityEditor;
using UnityEditor.Build.Reporting;
using UnityEngine;

// Command-line builds: Unity -batchmode -quit -projectPath Source -executeMethod BuildScript.BuildWindows -buildOut <folder>
public static class BuildScript
{
    const string CompanyName = "ParticlePack fork";
    const string ProductName = "Particula";
    const string Version = "1.4-fl";       // BuildWorld.Version

    static string OutFolder()
    {
        string[] args = System.Environment.GetCommandLineArgs();
        for (int i = 0; i < args.Length - 1; i++)
            if (args[i] == "-buildOut") return args[i + 1];
        return "Build";
    }

    static void Build(BuildTarget target, string exeName)
    {
        // Mono, not IL2CPP: Mono needs no extra C++ toolchain and builds for Windows and Linux.
        PlayerSettings.SetScriptingBackend(BuildTargetGroup.Standalone, ScriptingImplementation.Mono2x);
        // Names in the build's app.info and file properties (set here so no settings file needs a hand edit)
        PlayerSettings.companyName = CompanyName;
        PlayerSettings.productName = ProductName;
        PlayerSettings.bundleVersion = Version;
        string outFolder = OutFolder();
        var options = new BuildPlayerOptions
        {
            scenes = new[] { "Assets/Scenes/Main3D.unity" },
            locationPathName = Path.Combine(outFolder, exeName),
            target = target,
            options = BuildOptions.None
        };
        BuildReport report = BuildPipeline.BuildPlayer(options);
        bool succeeded = report.summary.result == BuildResult.Succeeded;
        if (succeeded)
        {
            try { CopyReleaseFiles(outFolder, exeName); }
            catch (System.Exception e)
            {
                Debug.LogError("BUILD copying release files failed: " + e);
                succeeded = false;
            }
        }
        Debug.Log("BUILD RESULT " + (succeeded ? report.summary.result.ToString() : "Failed") + " errors=" + report.summary.totalErrors);
        if (succeeded == false) EditorApplication.Exit(1);
    }

    // Next to the program: the PSD folder, the licences, the README, NOTICE.md, Getting Started.txt and Changelog.txt; in <exe>_Data the default
    // Parameters.txt that a start without -params reads (docs/FANG_LAB_SPEC.md, section 1).
    static void CopyReleaseFiles(string outFolder, string exeName)
    {
        string source = Path.GetFullPath(Path.Combine(Application.dataPath, ".."));       // Source/
        string repository = Path.GetFullPath(Path.Combine(source, ".."));
        string dataFolder = Path.Combine(outFolder, Path.GetFileNameWithoutExtension(exeName) + "_Data");

        File.Copy(Path.Combine(Application.dataPath, "Parameters.txt"), Path.Combine(dataFolder, "Parameters.txt"), true);
        CopyFolder(Path.Combine(source, "PDFs"), Path.Combine(outFolder, "PDFs"));
        CopyFolder(Path.Combine(repository, "External Libraries Licenses"), Path.Combine(outFolder, "External Libraries Licenses"));
        File.Copy(Path.Combine(repository, "LICENSE"), Path.Combine(outFolder, "LICENSE"), true);
        File.Copy(Path.Combine(repository, "README.md"), Path.Combine(outFolder, "README.md"), true);
        foreach (string name in new[] { "NOTICE.md", "Getting Started.txt", "Changelog.txt" })
            File.Copy(Path.Combine(repository, name), Path.Combine(outFolder, name), true);
    }

    static void CopyFolder(string from, string to)
    {
        if (Directory.Exists(from) == false) throw new DirectoryNotFoundException(from);
        Directory.CreateDirectory(to);
        foreach (string file in Directory.GetFiles(from))
        {
            if (file.EndsWith(".meta")) continue;
            File.Copy(file, Path.Combine(to, Path.GetFileName(file)), true);
        }
        foreach (string folder in Directory.GetDirectories(from))
        {
            CopyFolder(folder, Path.Combine(to, Path.GetFileName(folder)));
        }
    }

    public static void BuildWindows() { Build(BuildTarget.StandaloneWindows64, "Particula.exe"); }
    public static void BuildLinux() { Build(BuildTarget.StandaloneLinux64, "Particula.x86_64"); }
}
