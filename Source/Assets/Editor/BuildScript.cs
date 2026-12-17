using UnityEditor;
using UnityEditor.Build.Reporting;
using UnityEngine;

// Command-line builds: Unity -batchmode -quit -projectPath Source -executeMethod BuildScript.BuildWindows -buildOut <folder>
public static class BuildScript
{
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
        var options = new BuildPlayerOptions
        {
            scenes = new[] { "Assets/Scenes/Main3D.unity" },
            locationPathName = System.IO.Path.Combine(OutFolder(), exeName),
            target = target,
            options = BuildOptions.None
        };
        BuildReport report = BuildPipeline.BuildPlayer(options);
        Debug.Log("BUILD RESULT " + report.summary.result + " errors=" + report.summary.totalErrors);
        if (report.summary.result != BuildResult.Succeeded) EditorApplication.Exit(1);
    }

    public static void BuildWindows() { Build(BuildTarget.StandaloneWindows64, "Particula.exe"); }
    public static void BuildLinux() { Build(BuildTarget.StandaloneLinux64, "Particula.x86_64"); }
}