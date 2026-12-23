using UnityEngine;
using System.Collections;

public class SphereOperations : GrainOperations {

	// Use this for initialization
	void Start () {

        UpdateGrainProperties();

    }

    // The engine collides an exact sphere (the drawn mesh is a faceted sphere about 2 % smaller in
    // volume): its volume is 4/3 pi r^3. A stretched sphere (Grain Scale not 1 1 1) collides its mesh.
    public override float TrueVolume()
    {
        SphereCollider sphere = GetComponent<SphereCollider>();
        if (sphere == null || sphere.enabled == false) return base.TrueVolume();
        Vector3 s = MadeScale();
        float r = sphere.radius * Mathf.Max(Mathf.Abs(s.x), Mathf.Max(Mathf.Abs(s.y), Mathf.Abs(s.z)));
        return 4f / 3f * Mathf.PI * r * r * r;
    }

}
