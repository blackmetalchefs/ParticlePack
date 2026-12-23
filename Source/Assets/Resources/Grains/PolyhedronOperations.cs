using UnityEngine;

// Polyhedron grain: one convex MeshCollider. Mass from the true volume; the engine computes the centre
// of mass and the inertia of the convex hull exactly for that mass.
public class PolyhedronOperations : ShapedGrain
{
    void Start()
    {
        SetBody();      // ShapedGrain.ApplyBody: UpdateGrainProperties
    }
}
