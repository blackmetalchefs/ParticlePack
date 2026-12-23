using System;
using UnityEngine;
using Unity.Jobs.LowLevel.Unsafe;

// Job worker threads in batch mode (docs/FANG_LAB_SPEC.md, section 2). The player starts one worker per
// logical core; several batch runs at once then fight over the cores, and one run with 1000 grains was
// ten times slower than with one worker each (same results). So without a window, and unless the
// command line gives -job-worker-count <n>, the run limits itself to BatchWorkers workers, before the
// scene loads. With the option the count is the player's; a window keeps the player's default.
public static class JobWorkers
{
    public const int BatchWorkers = 1;

    [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
    static void Limit()
    {
        if (!Application.isBatchMode) return;
        foreach (string a in Environment.GetCommandLineArgs())
        {
            if (string.Equals(a, "-job-worker-count", StringComparison.OrdinalIgnoreCase))
            {
                Debug.Log("Batch mode: job worker threads " + JobsUtility.JobWorkerCount + " (set by -job-worker-count)");
                return;
            }
        }
        int before = JobsUtility.JobWorkerCount;
        JobsUtility.JobWorkerCount = BatchWorkers;
        Debug.Log("Batch mode: job worker threads limited to " + JobsUtility.JobWorkerCount + " (the player started " + before
                  + "); give -job-worker-count <n> on the command line for another count");
    }
}
