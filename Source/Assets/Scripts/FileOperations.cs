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
    // Deletes everything in the folder. Call FirstLinkedFolderInside first: a linked folder
    // (symbolic link or junction) inside it is never entered or deleted here; meeting one is an
    // error before anything more is deleted. A file that is a symbolic link is deleted as a link
    // (deleting it never touches what it points to).
    public static void EmptyDirectory(DirectoryInfo directoryInfo)
    {
        string link = FirstLinkedFolderInside(directoryInfo);
        if (link != null)
        {
            throw new IOException("the save folder holds " + link + ", a symbolic link or junction; it is never followed or deleted by this program: remove it by hand");
        }
        EmptyWithoutLinks(directoryInfo);
    }

    static void EmptyWithoutLinks(DirectoryInfo directoryInfo)
    {
        foreach (FileInfo file in directoryInfo.GetFiles())
        {
            file.Delete();
        }
        foreach (DirectoryInfo dir in directoryInfo.GetDirectories())
        {
            if ((dir.Attributes & FileAttributes.ReparsePoint) != 0)
            {
                throw new IOException(dir.FullName + " is a symbolic link or junction; it is never followed or deleted by this program: remove it by hand");
            }
            EmptyWithoutLinks(dir);
            dir.Delete(false);
        }
    }

    // The first folder below directoryInfo that is a symbolic link or junction, or null. Linked
    // folders are not entered, so the search never leaves directoryInfo.
    public static string FirstLinkedFolderInside(DirectoryInfo directoryInfo)
    {
        foreach (DirectoryInfo dir in directoryInfo.GetDirectories())
        {
            if ((dir.Attributes & FileAttributes.ReparsePoint) != 0) { return dir.FullName; }
            string inner = FirstLinkedFolderInside(dir);
            if (inner != null) { return inner; }
        }
        return null;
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

    public static bool IsWindows()
    {
        return Path.DirectorySeparatorChar == '\\';
    }

    // A name part Windows would not take at face value, or null when every part is plain.
    // Windows drops a trailing dot or space from a name ("Out." opens "Out") and expands 8.3 short
    // names ("PDFSFO~1" opens "PDFsFolderLongName"), while the full path the program checks keeps
    // the text as written, so such a name could pass the checks and reach another folder. Refused
    // on every system, so a parameter file behaves the same everywhere: a part (other than "." and
    // "..") that ends in a dot or a space or holds '~' followed by a digit. On Windows also a ':'
    // anywhere but after a drive letter at the start (it names an NTFS stream: "PDFs::$INDEX_ALLOCATION"
    // is the folder PDFs).
    public static string AmbiguousPart(string path, out string why)
    {
        why = null;
        if (path == null) { return null; }
        string[] parts = path.Split('/', '\\');
        for (int i = 0; i < parts.Length; i++)
        {
            string part = parts[i];
            if (part.Length == 0 || part == "." || part == "..") { continue; }
            if (part.EndsWith(".")) { why = "ends in a dot, which Windows drops"; return part; }
            if (part.EndsWith(" ")) { why = "ends in a space, which Windows drops"; return part; }
            for (int k = 0; k + 1 < part.Length; k++)
            {
                if (part[k] == '~' && char.IsDigit(part[k + 1])) { why = "holds '~' and a digit, which Windows can read as the 8.3 short name of another folder or file"; return part; }
            }
        }
        if (IsWindows())
        {
            for (int k = 0; k < path.Length; k++)
            {
                if (path[k] != ':') { continue; }
                bool driveLetter = k == 1 && ((path[0] >= 'A' && path[0] <= 'Z') || (path[0] >= 'a' && path[0] <= 'z'));
                if (driveLetter == false) { why = "holds a ':' that does not follow a drive letter, which Windows reads as an NTFS stream of another name"; return path; }
            }
        }
        return null;
    }

    // What a path names on disk, so two paths can be compared by what they open rather than by
    // their text. Windows: the volume serial number and file index of the folder or file the path
    // opens (CreateFileW with backup semantics, no access asked, the same name resolution every
    // file operation of the program goes through, so trailing dots, short names and case are
    // resolved as Windows resolves them). Other systems: the canonical path from libc realpath()
    // (every symbolic link above or in the path resolved; names are case-sensitive and taken as
    // written, so that is what the path opens; a case-insensitive file system there, such as a
    // FAT or casefolded folder, is not covered). null when the path does not exist or cannot be read.
    public static string DiskIdentity(string path)
    {
        if (IsWindows() == false) { return RealPath(path); }
        try
        {
            using (Microsoft.Win32.SafeHandles.SafeFileHandle handle = CreateFileW(path, 0, 7, System.IntPtr.Zero, 3, 0x02000000, System.IntPtr.Zero))
            {
                if (handle.IsInvalid) { return null; }
                ByHandleFileInformation info;
                if (GetFileInformationByHandle(handle, out info) == false) { return null; }
                return info.VolumeSerialNumber.ToString("x8") + ":" + info.FileIndexHigh.ToString("x8") + info.FileIndexLow.ToString("x8");
            }
        }
        catch (System.Exception e) when (e is System.DllNotFoundException || e is System.EntryPointNotFoundException)
        {
            return null;
        }
    }

    static string RealPath(string path)
    {
        try
        {
            System.IntPtr resolved = realpath(path, System.IntPtr.Zero);
            if (resolved == System.IntPtr.Zero) { return null; }
            try { return "realpath:" + System.Runtime.InteropServices.Marshal.PtrToStringAnsi(resolved); }
            finally { free(resolved); }
        }
        catch (System.Exception e) when (e is System.DllNotFoundException || e is System.EntryPointNotFoundException)
        {
            return null;
        }
    }

    [System.Runtime.InteropServices.DllImport("libc", SetLastError = true)]
    static extern System.IntPtr realpath(string path, System.IntPtr resolved);

    [System.Runtime.InteropServices.DllImport("libc")]
    static extern void free(System.IntPtr pointer);

    // True when a and b are the same path, or open the same folder or file on disk
    public static bool IsSame(string a, string b)
    {
        if (SamePath(a, b)) { return true; }
        string id = DiskIdentity(a);
        return id != null && id == DiskIdentity(b);
    }

    // True when folder is target or holds it: compared as full paths, and also by what each opens
    // on disk (folder against target and every folder above target)
    public static bool IsOrHolds(string folder, string target)
    {
        if (SamePath(folder, target) || IsStrictlyInside(target, folder)) { return true; }
        string id = DiskIdentity(folder);
        if (id == null) { return false; }
        for (string up = FullPath(target); up != null; up = Path.GetDirectoryName(up))
        {
            if (DiskIdentity(up) == id) { return true; }
        }
        return false;
    }

    [System.Runtime.InteropServices.StructLayout(System.Runtime.InteropServices.LayoutKind.Sequential)]
    struct ByHandleFileInformation
    {
        public uint FileAttributes;
        public uint CreationTimeLow, CreationTimeHigh;
        public uint LastAccessTimeLow, LastAccessTimeHigh;
        public uint LastWriteTimeLow, LastWriteTimeHigh;
        public uint VolumeSerialNumber;
        public uint FileSizeHigh, FileSizeLow;
        public uint NumberOfLinks;
        public uint FileIndexHigh, FileIndexLow;
    }

    [System.Runtime.InteropServices.DllImport("kernel32.dll", CharSet = System.Runtime.InteropServices.CharSet.Unicode, SetLastError = true)]
    static extern Microsoft.Win32.SafeHandles.SafeFileHandle CreateFileW(string name, uint access, uint share, System.IntPtr security, uint disposition, uint flags, System.IntPtr template);

    [System.Runtime.InteropServices.DllImport("kernel32.dll", SetLastError = true)]
    static extern bool GetFileInformationByHandle(Microsoft.Win32.SafeHandles.SafeFileHandle handle, out ByHandleFileInformation info);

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
