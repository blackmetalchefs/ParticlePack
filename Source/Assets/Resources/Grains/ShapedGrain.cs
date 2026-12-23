using UnityEngine;
using System.Collections.Generic;
using System.Globalization;

// A grain made from a library shape (ShapeLibrary.cs): Polyhedron or Clump. The shape is stored at unit
// size (volume pi / 6), so the grain's volume is unitVolume times the product of its scale's axes, and
// with a uniform scale d its equal-volume diameter is d (docs/FANG_LAB_SPEC.md, section 9.3).
public class ShapedGrain : GrainOperations
{
    public int shapeId = -1;          // index in Shapes.json
    public float unitVolume;          // shape volume at scale 1
    public float innerRadius;         // sphere about the centroid inside the shape, at scale 1
    public float outerRadius;         // farthest point of the shape from the centroid, at scale 1
    public Vector4[] surfacePoints;   // for the containment pass: corners (w = 0) or spheres (w = radius), at scale 1

    // The Rigidbody's mass, centre of mass and inertia, set once: in Start, or earlier by
    // ContactPhysics when it meets the grain in the physics step that made it (before its Start), so the
    // cohesion of that step uses the grain's true mass and inertia, not the template's
    public bool bodySet = false;
    public void SetBody()
    {
        if (bodySet) return;
        bodySet = true;
        ApplyBody();
        ReportBody();
    }
    protected virtual void ApplyBody() { UpdateGrainProperties(); }

    public override float TrueVolume()
    {
        Vector3 s = MadeScale();
        return unitVolume * Mathf.Abs(s.x * s.y * s.z);
    }

    public override float InnerRadiusForWalls()
    {
        Vector3 s = transform.lossyScale;
        return innerRadius * Mathf.Min(Mathf.Abs(s.x), Mathf.Min(Mathf.Abs(s.y), Mathf.Abs(s.z)));
    }

    // With -testOptions on the command line: one SHAPEBODY line for the first grain of each shape, with
    // the Rigidbody as the engine holds it (mass, centre of mass, principal inertia and its rotation, in
    // the grain's own axes), so a test can compare it with an independent integration of the shape
    static readonly HashSet<int> reported = new HashSet<int>();
    static readonly bool reportBodies = System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-testOptions") >= 0;

    protected void ReportBody()
    {
        if (reportBodies == false || reported.Add(shapeId) == false) return;
        Rigidbody rb = GetComponent<Rigidbody>();
        Vector3 c = rb.centerOfMass, i = rb.inertiaTensor, s = MadeScale();
        Quaternion q = rb.inertiaTensorRotation;
        Debug.Log("SHAPEBODY shape=" + shapeId + " grain=" + grainIdentifier + " scale=" + F(s.x) + "," + F(s.y) + "," + F(s.z)
                  + " density=" + F(grainDensity) + " mass=" + F(rb.mass) + " com=" + F(c.x) + "," + F(c.y) + "," + F(c.z)
                  + " inertia=" + F(i.x) + "," + F(i.y) + "," + F(i.z) + " rotation=" + F(q.x) + "," + F(q.y) + "," + F(q.z) + "," + F(q.w));
    }

    static string F(float x) { return x.ToString("R", CultureInfo.InvariantCulture); }
}
