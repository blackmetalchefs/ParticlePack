using UnityEngine;
using System.Collections;

public class GrainOperations : MonoBehaviour {

    [Header("Main Parameters")]
    public int bedNumber = 0;
    public int grainNumber = 0;
    public int grainIdentifier = 0;
    public Color color;
    public bool exactVerticalCreation;
    public bool disappearAtBottom;
    public float scale;

    public float grainMass;
    public float grainVolume;       // true volume of the grain's collider (Results.dat Volume)
    // The scale the grain was made with (Grain.createGrain). Parenting the grain under the container
    // re-derives transform.localScale through a turned matrix and can move it by a float step, which
    // would give grains of one size volumes that differ in the 7th digit; volumes use this instead.
    public Vector3 axisScale;
    public float grainDensity;
    public float grainSurfaceArea;


    // Every grain is watched for leaving the container (LostGrains.cs). Awake, not Start: the grain
    // types override Start.
    // The saved mass and volume are computed here too, when the grain is made: Start runs only before
    // the grain's first update, and a save in the same physics step (Settle Max Time = 0 saves in the
    // step that makes the last grain) would write that grain with Mass 0 and Volume 0. Scale and
    // density are set on the prefab before it is copied, so they are known here. The Rigidbody's mass
    // is still set in Start (UpdateGrainProperties), as before; a Realistic grain reshapes its mesh in
    // Start and computes both again there.
    void Awake () {
        LostGrains.Register(this);
        Containment.Register(this);     // kept inside the container's walls (Containment.cs)
        float v = TrueVolume();
        if (v > 0)
        {
            grainVolume = v;
            grainMass = grainDensity * grainVolume;
        }
    }

    // The grain's true volume in simulation units: the volume of what the engine collides with, at the
    // grain's scale (each axis of the transform's scale, so a stretched grain is right too). The base
    // rule is the drawn mesh's volume, which is the collider's for a mesh collider (the engine's convex
    // hull of a convex mesh is the mesh) and a box. The types override it where the collider is not the
    // drawn mesh: an exact sphere (SphereOperations), a shape whose volume is known (ShapedGrain).
    public virtual float TrueVolume()
    {
        MeshFilter meshFilter = GetComponent<MeshFilter>();
        if (meshFilter == null || meshFilter.sharedMesh == null) return 0f;
        Vector3 s = MadeScale();
        return MeshOperations.VolumeOfMesh(meshFilter.sharedMesh, 1f) * Mathf.Abs(s.x * s.y * s.z);
    }

    // The scale the grain was made with, or the transform's if it was not set (a grain not made by
    // Grain.createGrain).
    public Vector3 MadeScale()
    {
        return axisScale != Vector3.zero ? axisScale : transform.localScale;
    }

    // Radius of a sphere about the grain's centre that lies inside the grain, at the grain's scale, for
    // the containment pass (Containment.MeasureRadius); below 0: measure it from the collider there.
    public virtual float InnerRadiusForWalls() { return -1f; }

	// Update is called once per frame
	void Update () {
        long c0 = FrameCost.On ? FrameCost.Now() : 0;
        if (transform.position.y < LostGrains.DestroyBelowY)
        {
            LostGrains.DestroyedBelow(this);
            Destroy(gameObject);
        }
        if (FrameCost.On) { FrameCost.grainUpdate += FrameCost.Now() - c0; FrameCost.grainUpdates++; }

        //if (gameObject.GetComponent<Rigidbody>().velocity.magnitude < .00001)
        //{
            //Debug.Log(gameObject.GetComponent<Transform>().localPosition);
            //Destroy(gameObject);
        //}
    }

    public void UpdateGrainProperties()
    {
        grainVolume = TrueVolume();
        //grainSurfaceArea = MeshOperations.GetMeshSurfaceArea(mesh, scale);
        grainMass = grainDensity * grainVolume;
        gameObject.GetComponent<Rigidbody>().mass = grainMass;

        //Debug.Log("Mass " + grainMass);
        //Debug.Log("Volume " + grainVolume);
        //Debug.Log("Density " + grainDensity);
        //Debug.Log("SA " + grainSurfaceArea);

    }

    public virtual void ProcessParametersString(string parametersString) { }

}
