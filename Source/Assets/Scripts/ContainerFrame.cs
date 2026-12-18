using UnityEngine;

// Saved grain positions and rotations are in the container's rest frame: they are written as if
// the container stood at its rest pose (where it was built), even when the save happens while it is
// moved or tilted (the 1.3 Shake Transversely / Shake Rotationally keys, or F5 during a shake).
// A grain touching the wall is then at the wall radius in Results.dat whatever the container's pose.
// BuildWorld calls Set just before each save; until then the frame is the world frame.
public static class ContainerFrame
{
    static Vector3 poseNowPosition = Vector3.zero;
    static Quaternion poseNowRotation = Quaternion.identity;
    static Vector3 restPosition = Vector3.zero;
    static Quaternion restRotation = Quaternion.identity;

    public static void Set(Transform container, Vector3 containerRestPosition, Quaternion containerRestRotation)
    {
        poseNowPosition = container.position;
        poseNowRotation = container.rotation;
        restPosition = containerRestPosition;
        restRotation = containerRestRotation;
        Vector3 moved = poseNowPosition - restPosition;
        float tilt = Quaternion.Angle(poseNowRotation, restRotation);
        if (moved.sqrMagnitude > 0 || tilt > 0)
        {
            Debug.Log("Container at the save: moved (" + moved.x.ToString("0.####", System.Globalization.CultureInfo.InvariantCulture) + ", "
                      + moved.y.ToString("0.####", System.Globalization.CultureInfo.InvariantCulture) + ", "
                      + moved.z.ToString("0.####", System.Globalization.CultureInfo.InvariantCulture) + ") and turned "
                      + tilt.ToString("0.###", System.Globalization.CultureInfo.InvariantCulture) + " degrees from rest; grains saved in its rest frame");
        }
    }

    // The rest pose as the container was built, noted before its first physics step (Containment.Start),
    // for points written during the run (LOST lines) in the same frame as Results.dat
    static bool builtNoted = false;
    static Vector3 builtPosition = Vector3.zero;
    static Quaternion builtRotation = Quaternion.identity;

    public static void NoteBuiltPose(Vector3 position, Quaternion rotation)
    {
        if (builtNoted) return;
        builtPosition = position;
        builtRotation = rotation;
        builtNoted = true;
    }

    // A point given in the container's own frame (before its scale), written where it is when the
    // container stands at rest
    public static Vector3 RestPoint(Vector3 containerLocal, Vector3 containerScale)
    {
        return builtRotation * Vector3.Scale(containerLocal, containerScale) + builtPosition;
    }

    // Where the grain would be if the container were moved back to rest, carrying the grain with it
    public static Vector3 Position(Transform grain)
    {
        return restRotation * (Quaternion.Inverse(poseNowRotation) * (grain.position - poseNowPosition)) + restPosition;
    }

    public static Quaternion Rotation(Transform grain)
    {
        return restRotation * Quaternion.Inverse(poseNowRotation) * grain.rotation;
    }
}
