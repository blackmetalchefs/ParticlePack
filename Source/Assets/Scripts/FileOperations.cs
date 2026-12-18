using UnityEngine;
using System.Collections;
using System.IO;

public static class FileOperations  {

    //===================================================================
    public static bool IsDirectoryEmpty(DirectoryInfo directoryInfo)
    {
        FileInfo[] files = directoryInfo.GetFiles();
        DirectoryInfo[] directories = directoryInfo.GetDirectories();

        if (files.Length == 0 && directories.Length == 0)
        {
            return true;
        }

        return false;
    }
    //===================================================================

    //===================================================================
    // Deletes everything in the folder. A linked folder (symbolic link or junction) inside it is
    // removed as a link: what it points to is never entered.
    public static void EmptyDirectory(DirectoryInfo directoryInfo)
    {
        foreach (FileInfo file in directoryInfo.GetFiles())
        {
            file.Delete();
        }
        foreach (DirectoryInfo dir in directoryInfo.GetDirectories())
        {
            if ((dir.Attributes & FileAttributes.ReparsePoint) != 0)
            {
                dir.Delete(false);
                continue;
            }
            EmptyDirectory(dir);
            dir.Delete(false);
        }
    }
    //===================================================================

    //===================================================================
    public static string GetApplicationDirectory()
    {
        return Application.dataPath + "/";
    }
    //===================================================================

    //===================================================================
    // Paths inside the project (docs/FANG_LAB_SPEC.md, section 1). Checks are made on full,
    // normalised paths (after "." and ".." are resolved), never on the text the user wrote.

    // The full path without a trailing separator (a drive root such as C:\ keeps its separator)
    public static string FullPath(string path)
    {
        string full = Path.GetFullPath(path);
        string root = Path.GetPathRoot(full);
        while (full.Length > root.Length && (full.EndsWith("\\") || full.EndsWith("/")))
        {
            full = full.Substring(0, full.Length - 1);
        }
        return full;
    }

    static bool IsWindows()
    {
        return Path.DirectorySeparatorChar == '\\';
    }

    public static bool SamePath(string a, string b)
    {
        return string.Equals(FullPath(a), FullPath(b), IsWindows() ? System.StringComparison.OrdinalIgnoreCase : System.StringComparison.Ordinal);
    }

    // True when child is below parent (not parent itself)
    public static bool IsStrictlyInside(string child, string parent)
    {
        string c = FullPath(child);
        string p = FullPath(parent);
        string prefix = (p.EndsWith("\\") || p.EndsWith("/")) ? p : p + Path.DirectorySeparatorChar;
        System.StringComparison comparison = IsWindows() ? System.StringComparison.OrdinalIgnoreCase : System.StringComparison.Ordinal;
        if (string.Equals(c, p, comparison)) { return false; }
        return c.StartsWith(prefix, comparison);
    }

    // The first folder from below parent down to child (both full paths, child inside parent) that
    // exists and is a symbolic link or junction, or null. A linked folder can lead outside the project.
    public static string FirstLinkBetween(string child, string parent)
    {
        string c = FullPath(child);
        string p = FullPath(parent);
        string current = c;
        System.Collections.Generic.List<string> chain = new System.Collections.Generic.List<string>();
        while (current != null && IsStrictlyInside(current, p))
        {
            chain.Add(current);
            current = Path.GetDirectoryName(current);
        }
        for (int i = chain.Count - 1; i >= 0; i--)
        {
            if (Directory.Exists(chain[i]) && (new DirectoryInfo(chain[i]).Attributes & FileAttributes.ReparsePoint) != 0) { return chain[i]; }
            if (File.Exists(chain[i]) && (new FileInfo(chain[i]).Attributes & FileAttributes.ReparsePoint) != 0) { return chain[i]; }
        }
        return null;
    }
    //===================================================================


}
