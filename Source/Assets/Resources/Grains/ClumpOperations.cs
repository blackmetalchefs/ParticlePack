using UnityEngine;

// Clump grain: overlapping SphereColliders on one Rigidbody. The engine would take mass, centre of mass
// and inertia from the spheres one by one, counting every overlap twice; they are set here from the
// union instead (computed once per shape in ShapeLibrary.cs): mass = density x true volume, centre of
// mass at the shape's centroid (the transform's origin), inertia of the union. A clump's scale is
// uniform (a stretched one is refused at start, ShapeLibrary.Build: the engine scales each sphere by
// the largest axis), so the inertia is the unit shape's times m d^2.
public class ClumpOperations : ShapedGrain
{
    public Vector3 unitInertia;            // principal moments per unit mass at scale 1
    public Quaternion inertiaRotation = Quaternion.identity;

    void Start()
    {
        SetBody();
    }

    protected override void ApplyBody()
    {
        UpdateGrainProperties();
        Rigidbody rb = GetComponent<Rigidbody>();
        rb.centerOfMass = Vector3.zero;
        float s = MadeScale().x;
        rb.inertiaTensor = unitInertia * (rb.mass * s * s);
        rb.inertiaTensorRotation = inertiaRotation;
    }
}
