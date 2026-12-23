using UnityEngine;
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;

// Analytic containment: no grain can leave the container through its wall or floor.
//
// Why: the container's surfaces are triangle meshes (cylinder) or boxes, and the physics engine only
// finds a contact when the grain is already within the contact distance at the start of a step. In 1.3
// a fine grain that crossed a face within one step (a grain of d = 0.05 falls about 0.1 per step at
// Fixed Delta Time 0.01), or one a shaken floor or wall jumped past, got no force and kept going: an
// ordinary run lost 6 to 9 % of its grains, nearly all fine grains through the cylinder's floor.
//
// How: the inside of the container is a simple shape, so after every physics step each grain is tested
// against the exact surfaces, in the container's own frame (so a moving or tilted container is handled):
//   - floor: the plane y = floor
//   - side: the circle of radius R or the four box faces, extended straight up (along the container's
//     axis) without end, so grains falling above the rim cannot be thrown out sideways. A Cylinder
//     with Container Scale x != z is refused at start, so the circle is exact.
//   - lid: the underside of the lid while the lid is closed, for grains that were below it
// A grain that has gone into a surface by more than a small tolerance is put back so it just
// touches the surface, and its velocity relative to the surface gets one contact impulse: the normal
// part is stopped (or reversed by the bounciness, as the engine does above Bounce Threshold) and the
// sliding part is reduced by Coulomb friction (static, then dynamic), using the container's friction
// and bounciness combined with the grain's as the engine combines them. Below the rim the surfaces
// are real and their velocity is the container's; above the rim the column is no real wall and gives
// no velocity: it holds grains in but never pushes them (see Impulse).
//
// The engine's own colliders stay: they still carry every ordinary contact (resting, sliding, rolling),
// solved together with the grain-grain contacts. This correction acts only on a grain the engine has
// let go deeper than the tolerance (fast grains, a moving container); a grain the engine holds within
// it is not touched, and the engine holds a resting pack well within it, so a resting pack is left to
// the engine (-wallDiag counts every correction, which lets a test check this). The tolerance is 10 %
// of the grain radius, at most 0.002.
//
// The grain is treated as a sphere about its centre. For a sphere that is the grain itself. For other
// shapes (Realistic, Cube, DeformedCube, a stretched sphere) it is a sphere that lies inside the grain:
// 0.8 times the shortest distance from the grain's centre to its collider's surface. The centre can
// therefore never leave the container, but corners and bumps can reach into a wall; the engine's
// colliders hold those, and a non-sphere resting on a flat side is never pushed by this correction.
//
// It runs right after each physics step (WaitForFixedUpdate), before the lost-grain watcher and
// before anything is saved.
public class Containment : MonoBehaviour
{
    const float TolFraction = 0.1f;       // of the grain radius
    const float TolMax = 0.002f;          // simulation units

    class Item
    {
        public GrainOperations grain;
        public Rigidbody body;
        public Collider collider;
        public float radius = -1f;        // radius used against the walls; -1 until first seen
        public bool isSphere;
        public Mesh measuredMesh;         // the collider mesh the radius was measured on (non-spheres)
        public bool belowLid = true;      // centre was below the lid underside last step
        public bool launched;             // test option -launchGrain
        public float bornAt = -1f;        // simulated time of its first step
    }

    static readonly List<Item> items = new List<Item>();
    static Containment active;

    // Container geometry, container frame = container position and rotation, lengths scaled
    bool isCylinder;
    float floorY, rimY;
    Vector2 axis;                         // cylinder axis (x, z)
    float radius;                         // cylinder inner radius
    float minX, maxX, minZ, maxZ;         // box inner faces
    ContainerOperations ops;
    Rigidbody containerBody;
    Vector3 prevPos;
    Quaternion prevRot;

    // Interventions, for the diagnostic line
    long fixFloor, fixWall, fixLid;

    // Test and diagnostic options (command line)
    float diagEvery = -1f, nextDiag;
    bool launch; Vector3 launchVelocity; float launchBelow;
    bool containmentOff;

    //===================================================================
    // Called by every grain when it is created (GrainOperations.Awake)
    public static void Register(GrainOperations grain)
    {
        Item it = new Item();
        it.grain = grain;
        it.body = grain.GetComponent<Rigidbody>();
        items.Add(it);
    }

    //===================================================================
    void Start()
    {
        active = this;
        ops = GetComponent<ContainerOperations>();
        containerBody = GetComponent<Rigidbody>();
        ContainerFrame.NoteBuiltPose(transform.position, transform.rotation);   // for the LOST lines
        if (ReadOptions() == false) return;   // a refused test option: the run is stopping
        ReadGeometry();
        prevPos = containerBody.position;
        prevRot = containerBody.rotation;
        // Test option -containmentOff: the container as before the fix, nothing added; the per-step pass
        // still runs for the other test options (-launchGrain, -wallDiag) but corrects nothing
        if (containmentOff == false) BuildWallAbove();
        StartCoroutine(AfterEachStep());
    }

    //===================================================================
    // The inner surfaces, read from the container's parts as they were built, in the scaled container
    // frame (the same surfaces RunInfo.json reports)
    void ReadGeometry()
    {
        Transform c = transform;
        Vector3 s = c.lossyScale;
        Transform bottom = c.Find("Bottom");
        float bottomTop = bottom.GetComponent<MeshFilter>().sharedMesh.bounds.max.y;
        floorY = c.InverseTransformPoint(bottom.TransformPoint(new Vector3(0, bottomTop, 0))).y * s.y;

        CylinderOperations cylinder = GetComponent<CylinderOperations>();
        if (cylinder != null)
        {
            isCylinder = true;
            Transform side = c.Find("Side");
            Vector3 a = c.InverseTransformPoint(side.position);
            axis = new Vector2(a.x * s.x, a.z * s.z);
            // The side mesh's inner face is at InnerDiameter/2 in the side's own frame. Container Scale
            // x and z are equal (a Cylinder with x != z is refused at start), so one radius describes it.
            float r = cylinder.InnerDiameter / 2f;
            radius = (c.InverseTransformPoint(side.TransformPoint(new Vector3(r, 0, 0))) - a).magnitude * s.x;
            rimY = c.InverseTransformPoint(side.TransformPoint(new Vector3(0, 1, 0))).y * s.y;
        }
        else
        {
            isCylinder = false;
            minX = Face(c, "Left", Vector3.right) * s.x;
            maxX = Face(c, "Right", Vector3.left) * s.x;
            minZ = Face(c, "Front", Vector3.forward) * s.z;
            maxZ = Face(c, "Back", Vector3.back) * s.z;
            Transform back = c.Find("Back");
            rimY = c.InverseTransformPoint(back.TransformPoint(new Vector3(0, 0.5f, 0))).y * s.y;
        }
    }

    //===================================================================
    // The wall carried on above the rim as real colliders, so that the physics engine itself holds
    // grains against it, in the same solve as their contacts with each other: grains falling in the
    // spawn column above a narrow container, and grains of a pack that stands higher than the rim.
    // (Held by the correction alone, a grain resting there was pushed back every few steps and never
    // came to rest.) Invisible, on the Ignore Raycast layer so that the spawn search does not see it,
    // with the container's material. A cylinder gets a ring of N thin boxes whose inner faces touch the
    // circle of radius R (their corners stand at most R (1 / cos(pi / N) - 1) outside it: 1.2e-4 R);
    // a box container gets its four walls carried up.
    // Height above the rim: twice the container's height plus 20; the correction covers anything higher.
    // Thickness: the engine pushes a grain that overlaps a box out through the nearer face, so a grain
    // that gets more than half the thickness into a box in one step is pushed out of the far side;
    // the correction, which holds the column without end, then puts it back. So the thickness decides
    // how often the correction has to act, never whether a grain stays in. At least 0.2: half of it,
    // 0.1, is what a grain moving sideways at 10 units/s crosses in a step of 0.01 s, faster than
    // grains move sideways in the spawn column. In a wide container (radius, or narrower box width,
    // above 2) 0.1 x that size, since a grain rolling off a wider heap above the rim can be faster.
    public const int WallAboveLayer = 2;     // built-in "Ignore Raycast"
    const int RingSides = 200;
    GameObject wallAbove;

    void BuildWallAbove()
    {
        Vector3 s = transform.lossyScale;
        float above = 2f * (rimY - floorY) + 20f;
        float yMid = rimY + above / 2f;
        GameObject holder = new GameObject("WallAbove");
        holder.layer = WallAboveLayer;
        holder.transform.SetParent(transform, false);
        wallAbove = holder;   // part of the container's body until the container first turns (Contain)
        PhysicMaterial material = ops.buildPhysicsMaterial(ops.containerDynamicFriction, ops.containerStaticFriction,
            ops.containerBounciness, ops.containerFrictionCombine, ops.containerBounceCombine);

        if (isCylinder)
        {
            float R = radius;
            float thick = Mathf.Max(0.1f * R, 0.2f);
            float width = 2f * R * Mathf.Tan(Mathf.PI / RingSides) * 1.1f;   // 10 % overlap between neighbours
            for (int k = 0; k < RingSides; k++)
            {
                float theta = 2f * Mathf.PI * k / RingSides;
                Vector3 centre = new Vector3(axis.x + (R + thick / 2f) * Mathf.Cos(theta), yMid,
                                             axis.y + (R + thick / 2f) * Mathf.Sin(theta));
                // Rotating about y by -theta turns the box's x axis to point outward at angle theta
                AddWallBox(holder.transform, centre, new Vector3(thick, above, width), Quaternion.Euler(0, -theta * Mathf.Rad2Deg, 0), s, material);
            }
        }
        else
        {
            float thick = Mathf.Max(0.1f * Mathf.Min(maxX - minX, maxZ - minZ), 0.2f);
            float spanX = maxX - minX + 2f * thick, spanZ = maxZ - minZ + 2f * thick;
            float cx = (minX + maxX) / 2f, cz = (minZ + maxZ) / 2f;
            AddWallBox(holder.transform, new Vector3(minX - thick / 2f, yMid, cz), new Vector3(thick, above, spanZ), Quaternion.identity, s, material);
            AddWallBox(holder.transform, new Vector3(maxX + thick / 2f, yMid, cz), new Vector3(thick, above, spanZ), Quaternion.identity, s, material);
            AddWallBox(holder.transform, new Vector3(cx, yMid, minZ - thick / 2f), new Vector3(spanX, above, thick), Quaternion.identity, s, material);
            AddWallBox(holder.transform, new Vector3(cx, yMid, maxZ + thick / 2f), new Vector3(spanX, above, thick), Quaternion.identity, s, material);
        }
    }

    // One box, given in the scaled container frame, as a child of the (scaled) container. The parent's
    // scale is the same along x and z for a round cylinder, so turning about y adds no shear.
    static void AddWallBox(Transform holder, Vector3 centre, Vector3 size, Quaternion turn, Vector3 s, PhysicMaterial material)
    {
        GameObject box = new GameObject("WallAboveBox");
        box.layer = WallAboveLayer;
        box.transform.SetParent(holder, false);
        box.transform.localPosition = new Vector3(centre.x / s.x, centre.y / s.y, centre.z / s.z);
        box.transform.localRotation = turn;
        box.transform.localScale = new Vector3(size.x / s.x, size.y / s.y, size.z / s.z);
        BoxCollider collider = box.AddComponent<BoxCollider>();
        collider.material = material;
    }

    // Container-frame coordinate (unscaled) of a box wall's inner face; inward = direction into the box
    static float Face(Transform c, string name, Vector3 inward)
    {
        Transform w = c.Find(name);
        Vector3 p = c.InverseTransformPoint(w.TransformPoint(inward * 0.5f));
        return Vector3.Dot(p, inward) * (inward.x + inward.z);   // x or z with its sign
    }

    //===================================================================
    // Test options. They exist for the tests in Tools/tests and for measurements; a lab run never
    // needs them. Each is refused (exit 2) unless -testOptions is also on the command line, so one
    // cannot slip into a production run by accident.
    //   -wallDiag <s>               every s simulated seconds, one WALLDIAG log line: kinetic energy of
    //                               the pack, grains asleep, and how often this script has corrected a
    //                               grain at the floor, wall and lid (shows that a resting pack is left alone)
    //   -launchGrain vx,vy,vz,h     when a grain's centre first drops below height h above the floor, set its
    //                               velocity to (vx, vy, vz) in the container frame (y up): fires grains at
    //                               the wall or the floor at a known speed, which a parameter file cannot do
    //   -containmentOff             none of this script's additions: no correction, no wall above the rim,
    //                               and the side wall keeps the engine's default material (CylinderOperations
    //                               asks ContainmentOffRequested), so the container behaves as before this fix
    //                               and the lost-grain watcher can still be tested on grains that really leave
    bool ReadOptions()
    {
        string[] args = Environment.GetCommandLineArgs();
        bool allowed = Array.IndexOf(args, "-testOptions") >= 0;
        string refused = null;
        for (int i = 0; i < args.Length && refused == null; i++)
        {
            string a = args[i];
            if (a != "-wallDiag" && a != "-launchGrain" && a != "-containmentOff") continue;
            if (allowed == false) { refused = "command line " + a + " is a test option: add -testOptions to use it"; break; }
            Debug.Log("WALL test option " + a + (i + 1 < args.Length && a != "-containmentOff" ? " " + args[i + 1] : ""));
            if (a == "-containmentOff") { containmentOff = true; continue; }
            string value = i + 1 < args.Length ? args[i + 1] : "";
            if (a == "-wallDiag")
            {
                if (TryNumber(value, out diagEvery) == false || diagEvery <= 0f)
                    refused = "command line -wallDiag '" + value + "': give the interval in simulated seconds, a number above 0";
            }
            if (a == "-launchGrain")
            {
                string[] v = value.Split(',');
                float vx = 0, vy = 0, vz = 0;
                if (v.Length != 4 || !TryNumber(v[0], out vx) || !TryNumber(v[1], out vy) || !TryNumber(v[2], out vz) || !TryNumber(v[3], out launchBelow))
                    refused = "command line -launchGrain '" + value + "': give four numbers vx,vy,vz,h";
                launchVelocity = new Vector3(vx, vy, vz);
                launch = true;
            }
        }
        if (refused != null)
        {
            // Same line and exit code as a parameter error (BuildWorld.Fail)
            Debug.Log("PARTICULA ERROR code=2 msg=\"" + refused.Replace("\"", "'") + "\"");
            Application.Quit(2);
            return false;
        }
        return true;
    }

    static bool TryNumber(string text, out float value)
    {
        return float.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out value)
               && !float.IsNaN(value) && !float.IsInfinity(value);
    }

    // RunInfo.json "test_options" is written by TestOptions.Json (ContactPhysics.cs), which lists this
    // file's test options too.

    // For the container scripts, which build the walls before this component exists
    public static bool ContainmentOffRequested()
    {
        string[] args = Environment.GetCommandLineArgs();
        return Array.IndexOf(args, "-testOptions") >= 0 && Array.IndexOf(args, "-containmentOff") >= 0;
    }

    // The lid mesh's lowest point in the lid's own frame (the mesh never changes: read once)
    float lidMeshUnder = float.NaN;
    float LidMeshUnder()
    {
        if (float.IsNaN(lidMeshUnder)) lidMeshUnder = ops.Lid.GetComponent<MeshFilter>().sharedMesh.bounds.min.y;
        return lidMeshUnder;
    }

    //===================================================================
    IEnumerator AfterEachStep()
    {
        WaitForFixedUpdate wait = new WaitForFixedUpdate();
        while (true)
        {
            yield return wait;
            if (FrameCost.On)
            {
                long c0 = FrameCost.Now();
                if (FrameCost.lastFixedEnd != 0) { FrameCost.physics += c0 - FrameCost.lastFixedEnd; }
                Contain();
                FrameCost.contain += FrameCost.Now() - c0;
            }
            else { Contain(); }
        }
    }

    //===================================================================
    // Read-only view of the inner surfaces for ContactPhysics.cs (cohesion with the container) and
    // PackMeasure.cs (pack height and fraction), in the scaled container frame, as ReadGeometry found
    // them. False before Start has read them. box = (minX, maxX, minZ, maxZ). lidUnder is the lid's
    // underside (+infinity without a lid); lidClosed whether the lid is in the scene now.
    public static bool Surfaces(out bool cylinder, out float floor, out float rim, out Vector2 axisXZ, out float wallRadius,
                                out Vector4 box, out bool lidClosed, out float lidUnder)
    {
        Containment c = active;
        cylinder = false; floor = 0f; rim = 0f; axisXZ = Vector2.zero; wallRadius = 0f; box = Vector4.zero; lidClosed = false; lidUnder = float.PositiveInfinity;
        if (c == null || c.ops == null) return false;
        cylinder = c.isCylinder; floor = c.floorY; rim = c.rimY; axisXZ = c.axis; wallRadius = c.radius;
        box = new Vector4(c.minX, c.maxX, c.minZ, c.maxZ);
        lidClosed = c.ops.Lid != null && c.ops.Lid.activeInHierarchy;
        if (c.ops.Lid != null)
        {
            Transform lid = c.ops.Lid.transform;
            float under = c.LidMeshUnder();
            lidUnder = c.transform.InverseTransformPoint(lid.TransformPoint(new Vector3(0, under, 0))).y * c.transform.lossyScale.y;
        }
        return true;
    }

    //===================================================================
    // Called by LostGrains.FinalPass just before a save. The pass after each physics step has already
    // held every grain that went through a step; this puts in the grains made since the last step
    // (the last grain, when Settle Max Time = 0 saves in the step that makes it), which the spawn
    // search places above the rim along the world vertical, outside the column of a tilted container.
    // The container has not moved since the last pass, so the walls' velocity is zero here.
    public static void ContainNow()
    {
        if (active != null && active.containmentOff == false && active.containerBody != null) active.Contain();
    }

    //===================================================================
    void Contain()
    {
        Vector3 pos = containerBody.position;
        Quaternion rot = containerBody.rotation;
        Quaternion inv = Quaternion.Inverse(rot);
        float dt = Time.fixedDeltaTime;
        bool turned = SameRotation(rot, prevRot) == false;

        // The first time the container turns (Shake Rotationally, or M in a window), the boxes above the
        // rim become a kinematic body of their own, carried along by the container's transform. The
        // engine then moves them by setting their pose each step, so they hold grains in but give them
        // no velocity (see Impulse); as part of the container's body they would sweep grains at the
        // container's angular speed times their height, up to 3 x height + 20 above the floor. While the
        // container only moves without turning (taps, the sideways shake, Shake Transversely) every point
        // of it moves alike, at a real wall's speed, and the boxes stay on the container's body, so those
        // runs are as they were before this rule, to the last bit.
        if (turned && wallAbove != null && wallAbove.GetComponent<Rigidbody>() == null)
        {
            Rigidbody body = wallAbove.AddComponent<Rigidbody>();
            body.isKinematic = true;
        }

        // Lid: closed or not, and where its underside is now (read also while open, so that a grain
        // above the lid when it closes stays above it)
        bool lidClosed = ops.Lid != null && ops.Lid.activeInHierarchy;
        float lidY = float.PositiveInfinity;
        if (ops.Lid != null)
        {
            Transform lid = ops.Lid.transform;
            float under = LidMeshUnder();
            lidY = transform.InverseTransformPoint(lid.TransformPoint(new Vector3(0, under, 0))).y * transform.lossyScale.y;
        }

        for (int i = items.Count - 1; i >= 0; i--)
        {
            Item it = items[i];
            if (it.grain == null) { items[i] = items[items.Count - 1]; items.RemoveAt(items.Count - 1); continue; }
            Rigidbody b = it.body;
            if (b.isKinematic || it.grain.gameObject.activeInHierarchy == false) continue;
            if (it.radius < 0f) { MeasureRadius(it); it.bornAt = Time.time; }
            else if (it.measuredMesh != null && ((MeshCollider)it.collider).sharedMesh != it.measuredMesh) MeasureRadius(it);

            float r = it.radius;
            float tol = Mathf.Min(TolFraction * r, TolMax);
            Vector3 q = inv * (b.position - pos);

            if (launch && !it.launched && q.y - floorY < launchBelow)
            {
                b.velocity = rot * launchVelocity;
                it.launched = true;
                Debug.Log("WALL launched " + it.grain.name + " v=" + Num(launchVelocity.magnitude));
            }

            // Corrected position: just touching every surface it went into by more than the tolerance
            Vector3 qc = q;
            bool hitFloor = false, hitLid = false, hitWall = false;
            Vector3 wallNormal = Vector3.zero;   // outward, container frame

            if (q.y < floorY + r - tol) { qc.y = floorY + r; hitFloor = true; }
            if (lidClosed && it.belowLid && q.y > lidY - r + tol) { qc.y = Mathf.Max(lidY - r, floorY + r); hitLid = true; }

            if (isCylinder)
            {
                // Centre must stay inside the circle of radius R - r: the wall moved in by r
                // (written as s = distance / (R - r), as before the circle was the only case, so that
                // results stay the same to the last bit)
                float a = Mathf.Max(radius - r, 0f);
                float dx = q.x - axis.x, dz = q.z - axis.y;
                if (a <= 0f) { qc.x = axis.x; qc.z = axis.y; hitWall = true; wallNormal = new Vector3(dx, 0, dz).normalized; }
                else
                {
                    float s = Mathf.Sqrt(dx * dx / (a * a) + dz * dz / (a * a));
                    if (s > 1f && (s - 1f) * a > tol)
                    {
                        qc.x = axis.x + dx / s;
                        qc.z = axis.y + dz / s;
                        wallNormal = new Vector3(dx / (a * a), 0, dz / (a * a)).normalized;
                        hitWall = true;
                    }
                }
            }
            else
            {
                Vector3 n = Vector3.zero;
                if (q.x < minX + r - tol) { qc.x = minX + r; n.x = -1; }
                else if (q.x > maxX - r + tol) { qc.x = maxX - r; n.x = 1; }
                if (q.z < minZ + r - tol) { qc.z = minZ + r; n.z = -1; }
                else if (q.z > maxZ - r + tol) { qc.z = maxZ - r; n.z = 1; }
                if (n != Vector3.zero) { hitWall = true; wallNormal = n.normalized; }
            }

            // Polyhedron and Clump: their corners and outer spheres too (ShapedGrain.surfacePoints)
            ShapedGrain shaped = it.grain as ShapedGrain;
            if (shaped != null && shaped.surfacePoints != null)
                ShapeSurfaces(shaped, q, pos, inv, lidClosed && it.belowLid, lidY, ref qc, ref hitFloor, ref hitLid, ref hitWall, ref wallNormal);

            it.belowLid = qc.y < lidY;
            if (!hitFloor && !hitLid && !hitWall) continue;
            if (containmentOff) continue;   // test option: count nothing, correct nothing

            // Put the grain back and give it the contact impulse of each surface it hit
            Vector3 worldPoint = pos + rot * qc;
            Vector3 v = b.velocity, w = b.angularVelocity;
            if (hitFloor) { fixFloor++; Impulse(it, rot * Vector3.down, qc, pos, rot, dt, ref v, ref w); }
            if (hitLid) { fixLid++; Impulse(it, rot * Vector3.up, qc, pos, rot, dt, ref v, ref w); }
            if (hitWall) { fixWall++; Impulse(it, rot * wallNormal, qc, pos, rot, dt, ref v, ref w); }
            b.position = worldPoint;
            b.transform.position = worldPoint;   // the transform follows the body only at the next step; saving reads it
            b.velocity = v;
            b.angularVelocity = w;
        }

        prevPos = pos;
        prevRot = rot;

        if (diagEvery > 0f && Time.time >= nextDiag) { Diagnostic(); nextDiag = Time.time + diagEvery; }
    }

    //===================================================================
    // One contact impulse against a surface with outward normal n (world), for a grain whose centre is
    // at qc (container frame). Below the rim the surface is real and moves with the container: its
    // velocity comes from the container's pose now and one step ago, taken at the grain's centre (the
    // offset to the contact point moves with the container too, so it changes nothing). Above the rim
    // the column is not a real wall: in a step where the container turns it has no velocity, so the
    // grain is held in, never pushed (in a step where it only moves, see below).
    //
    // Why: a container that turns moves a point of its frame at (angular speed) x (distance from the
    // turning point), so a column turning with it would "move" faster the higher one looks. Shake
    // Rotationally sets a new random tilt in a single step, a large angular speed (at Shaking Rotation
    // Fraction 0.05, up to 9 degrees about each axis in 0.01 s), and a grain above the rim given the
    // column's velocity went up, was given more the next time, and ended up to 1e11 units high
    // (Cylinder [3 3 3], 400 grains of d = 0.3, seed 12). A real container has nothing above the rim
    // that could push a grain. So the fastest a grain can be sent is by the real wall, at the rim:
    // with this rule that run's fastest grain moves at 94 units/s at fraction 0.05 and 199 at 0.1,
    // where the same run without any containment (-containmentOff) reaches 90 and 201. The engine's
    // boxes above the rim follow the same rule from the container's first turn on (Contain; in that
    // one step they still move with the container). Taps, the sideways shake and Shake Transversely do
    // not turn the container, so the rule does not touch them.
    void Impulse(Item it, Vector3 n, Vector3 qc, Vector3 pos, Quaternion rot, float dt, ref Vector3 v, ref Vector3 w)
    {
        float r = it.radius;
        Vector3 u = Vector3.zero;
        if (dt > 0f && (qc.y <= rimY || SameRotation(rot, prevRot)))
        {
            Vector3 contactNow = pos + rot * qc;
            Vector3 contactBefore = prevPos + prevRot * qc;
            u = (contactNow - contactBefore) / dt;
        }
        // (In a step where the container does not turn, every point of it, the column above the rim
        // too, moves at the same velocity, a real wall's; the column keeps it, as before this rule.)

        Vector3 rel = v - u;
        float vn = Vector3.Dot(rel, n);
        if (vn <= 0f) return;                                      // already moving away from the surface

        PhysicMaterial g = it.collider != null ? it.collider.sharedMaterial : null;
        float e = vn > Physics.bounceThreshold ? Combine(ops.containerBounciness, g != null ? g.bounciness : 0f, ops.containerBounceCombine, g != null ? g.bounceCombine : PhysicMaterialCombine.Average) : 0f;
        float muS = Combine(ops.containerStaticFriction, g != null ? g.staticFriction : 0.6f, ops.containerFrictionCombine, g != null ? g.frictionCombine : PhysicMaterialCombine.Average);
        float muD = Combine(ops.containerDynamicFriction, g != null ? g.dynamicFriction : 0.6f, ops.containerFrictionCombine, g != null ? g.frictionCombine : PhysicMaterialCombine.Average);

        // Normal: stop the approach, plus the rebound
        float dvn = (1f + e) * vn;
        rel -= dvn * n;

        // Tangential: slip of the contact point (sliding plus rolling). For a solid sphere an impulse j
        // (per unit mass) against the slip changes it by 3.5 j: 1 from the centre, 2.5 from the spin.
        Vector3 slip = rel - Vector3.Dot(rel, n) * n;
        if (it.isSphere) slip += Vector3.Cross(w, r * n);
        float slipSpeed = slip.magnitude;
        if (slipSpeed > 1e-9f)
        {
            float k = it.isSphere ? 3.5f : 1f;
            float jStop = slipSpeed / k;
            float j = jStop <= muS * dvn ? jStop : Mathf.Min(jStop, muD * dvn);
            Vector3 dir = slip / slipSpeed;
            rel -= j * dir;
            if (it.isSphere) w -= 2.5f * j / r * Vector3.Cross(n, dir);
        }
        v = u + rel;
    }

    // A Polyhedron's corners or a Clump's spheres that have gone into the floor, the wall or the closed
    // lid by more than CornerTol (5 % of the equal-volume diameter): the grain is moved back by the
    // deepest one. The sphere about the centre (above) holds the centre; this catches a corner or an
    // outer sphere that a fast grain drives through the thin wall or floor meshes in one step.
    // Why so loose: under a tapped pack the engine lets corners rest up to 3 % of a diameter inside its
    // meshes (measured, 1500 grains, 40 taps). Holding them to 0.002 instead (tried) fought the engine
    // every step: the pack never settled and tapped 0.027 denser than the same run without it. At 5 %
    // the pass leaves a resting pack to the engine and acts only on real overshoots. The engine's resting
    // depth does not shrink with the grain (it is about the contact offset, 0.01 by default, 17 % of a
    // grain of 0.06): at 5 % of such a diameter the pass kept fine irregular grains from ever settling,
    // so the tolerance is never below 3 contact offsets.
    // Only grains whose outer radius reaches a surface are looked at.
    const float CornerTol = 0.05f;        // of the equal-volume diameter (ShapeSurfaces)
    const float CornerRest = 3f;          // times the contact offset, at least (ShapeSurfaces)

    void ShapeSurfaces(ShapedGrain g, Vector3 q, Vector3 pos, Quaternion inv, bool lidActive, float lidY,
                       ref Vector3 qc, ref bool hitFloor, ref bool hitLid, ref bool hitWall, ref Vector3 wallNormal)
    {
        Transform t = g.transform;
        Vector3 sc = t.lossyScale;
        float maxScale = Mathf.Max(Mathf.Abs(sc.x), Mathf.Max(Mathf.Abs(sc.y), Mathf.Abs(sc.z)));
        float reach = g.outerRadius * maxScale;
        float tol = Mathf.Max(CornerTol * Mathf.Abs(sc.x), CornerRest * Physics.defaultContactOffset);
        Vector3 shift = qc - q;
        Vector3 c = q + shift;
        bool nearFloor = c.y - reach < floorY + tol;
        bool nearLid = lidActive && c.y + reach > lidY - tol;
        bool nearWall;
        if (isCylinder) nearWall = new Vector2(c.x - axis.x, c.z - axis.y).magnitude + reach > radius - tol;
        else nearWall = c.x - reach < minX + tol || c.x + reach > maxX - tol || c.z - reach < minZ + tol || c.z + reach > maxZ - tol;
        if (!nearFloor && !nearLid && !nearWall) return;

        float floorDepth = 0f, lidDepth = 0f, wallDepth = 0f;
        Vector3 wallDir = Vector3.zero;
        foreach (Vector4 p in g.surfacePoints)
        {
            Vector3 w = t.TransformPoint(new Vector3(p.x, p.y, p.z));
            Vector3 qp = inv * (w - pos) + shift;
            float rr = p.w * maxScale;
            if (nearFloor) floorDepth = Mathf.Max(floorDepth, floorY - (qp.y - rr));
            if (nearLid) lidDepth = Mathf.Max(lidDepth, qp.y + rr - lidY);
            if (nearWall && isCylinder)
            {
                Vector2 d = new Vector2(qp.x - axis.x, qp.z - axis.y);
                float depth = d.magnitude + rr - radius;
                if (depth > wallDepth) { wallDepth = depth; wallDir = new Vector3(d.x, 0, d.y).normalized; }
            }
        }
        if (!isCylinder && nearWall)
        {
            // box: deepest point past each face, pushed straight back
            float left = 0, right = 0, front = 0, back = 0;
            foreach (Vector4 p in g.surfacePoints)
            {
                Vector3 qp = inv * (t.TransformPoint(new Vector3(p.x, p.y, p.z)) - pos) + shift;
                float rr = p.w * maxScale;
                left = Mathf.Max(left, minX - (qp.x - rr)); right = Mathf.Max(right, qp.x + rr - maxX);
                front = Mathf.Max(front, minZ - (qp.z - rr)); back = Mathf.Max(back, qp.z + rr - maxZ);
            }
            // Each axis on its own, both faces alike. A grain that fits (CheckFit at start: its length is
            // below the width) cannot be past both faces of one axis, as left + right = its extent along
            // the axis - the width < 0, so the push off one face never drives it into the other; if
            // rounding ever puts it past both, it is centred between them rather than pushed off one.
            Vector3 n = Vector3.zero;
            float dx = BackFromFaces(left, right, tol, ref n.x), dz = BackFromFaces(front, back, tol, ref n.z);
            qc.x += dx; qc.z += dz;
            if (n != Vector3.zero) { hitWall = true; wallNormal = n.normalized; }
        }
        if (floorDepth > tol) { qc.y += floorDepth; hitFloor = true; }
        else if (lidDepth > tol) { qc.y -= lidDepth; hitLid = true; }
        if (isCylinder && wallDepth > tol)
        {
            qc -= wallDir * wallDepth;
            hitWall = true;
            wallNormal = wallDir;
        }
    }

    // Box, one axis: depth past the low face and past the high face; the move along the axis (+ away from
    // the low face) and the outward normal's component (-1 low, +1 high, the deeper one if both, left
    // as it was if neither is past tol)
    static float BackFromFaces(float low, float high, float tol, ref float normal)
    {
        bool l = low > tol, h = high > tol;
        if (l && h) { normal = low > high ? -1f : 1f; return (low - high) / 2f; }
        if (l) { normal = -1f; return low; }
        if (h) { normal = 1f; return -high; }
        return 0f;
    }

    static bool SameRotation(Quaternion a, Quaternion b)
    {
        return a.x == b.x && a.y == b.y && a.z == b.z && a.w == b.w;   // exact: Quaternion == is approximate
    }

    // PhysX rule: when the two materials ask for different combine modes, the higher of
    // Average < Minimum < Multiply < Maximum is used
    static float Combine(float a, float b, PhysicMaterialCombine ma, PhysicMaterialCombine mb)
    {
        PhysicMaterialCombine m = Rank(ma) >= Rank(mb) ? ma : mb;
        switch (m)
        {
            case PhysicMaterialCombine.Minimum: return Mathf.Min(a, b);
            case PhysicMaterialCombine.Multiply: return a * b;
            case PhysicMaterialCombine.Maximum: return Mathf.Max(a, b);
            default: return 0.5f * (a + b);
        }
    }
    static int Rank(PhysicMaterialCombine m)
    {
        switch (m)
        {
            case PhysicMaterialCombine.Minimum: return 1;
            case PhysicMaterialCombine.Multiply: return 2;
            case PhysicMaterialCombine.Maximum: return 3;
            default: return 0;
        }
    }

    //===================================================================
    // Radius against the walls: the radius of a sphere about the grain's centre that lies inside the grain.
    // Sphere: its collider radius. Box collider: half its smallest side. Mesh collider (Realistic,
    // DeformedCube, a stretched sphere): 0.8 x the shortest distance from the centre to the mesh surface,
    // scaled. That distance is a true lower bound of the centre-to-surface distance in every direction
    // (the engine uses the convex hull of the mesh, which contains the mesh); the factor 0.8 leaves room
    // for the engine simplifying a hull of more than 255 vertices, which can cut slightly into it.
    static void MeasureRadius(Item it)
    {
        Transform t = it.grain.transform;
        Vector3 s = t.lossyScale;
        it.measuredMesh = null;
        // A grain that knows its own inner radius (a Clump: its spheres are offset from the centre, so
        // its first SphereCollider is not a sphere about the centre)
        float own = it.grain.InnerRadiusForWalls();
        if (own >= 0f)
        {
            it.isSphere = false;
            it.collider = it.grain.GetComponent<Collider>();
            it.radius = own;
            return;
        }
        SphereCollider sphere = it.grain.GetComponent<SphereCollider>();
        if (sphere != null && sphere.enabled)
        {
            it.isSphere = true;
            it.collider = sphere;
            it.radius = sphere.radius * Mathf.Max(Mathf.Abs(s.x), Mathf.Max(Mathf.Abs(s.y), Mathf.Abs(s.z)));
            return;
        }
        it.isSphere = false;
        it.collider = null;
        foreach (Collider col in it.grain.GetComponents<Collider>()) if (col.enabled) { it.collider = col; break; }
        it.radius = 0f;   // unknown shape: only the centre is kept in
        BoxCollider box = it.collider as BoxCollider;
        MeshCollider meshCollider = it.collider as MeshCollider;
        if (box != null)
        {
            Vector3 half = Vector3.Scale(box.size, s) * 0.5f;
            it.radius = Mathf.Max(0f, Mathf.Min(Mathf.Abs(half.x), Mathf.Min(Mathf.Abs(half.y), Mathf.Abs(half.z))) - box.center.magnitude);
        }
        else if (meshCollider != null && meshCollider.sharedMesh != null)
        {
            it.measuredMesh = meshCollider.sharedMesh;
            it.radius = 0.8f * DistanceToSurface(it.measuredMesh, s);
        }
    }

    // Shortest distance from the mesh's origin to its surface (to any point of any triangle), with the
    // mesh scaled by s. Done once per grain.
    static float DistanceToSurface(Mesh mesh, Vector3 s)
    {
        Vector3[] v = mesh.vertices;
        int[] tri = mesh.triangles;
        for (int k = 0; k < v.Length; k++) v[k] = Vector3.Scale(v[k], s);
        float best = float.PositiveInfinity;
        for (int k = 0; k + 2 < tri.Length; k += 3)
        {
            float d = ClosestPointOnTriangle(Vector3.zero, v[tri[k]], v[tri[k + 1]], v[tri[k + 2]]).sqrMagnitude;
            if (d < best) best = d;
        }
        return float.IsInfinity(best) ? 0f : Mathf.Sqrt(best);
    }

    // Closest point to p on triangle abc (Ericson, Real-Time Collision Detection, 5.1.5)
    static Vector3 ClosestPointOnTriangle(Vector3 p, Vector3 a, Vector3 b, Vector3 c)
    {
        Vector3 ab = b - a, ac = c - a, ap = p - a;
        float d1 = Vector3.Dot(ab, ap), d2 = Vector3.Dot(ac, ap);
        if (d1 <= 0f && d2 <= 0f) return a;
        Vector3 bp = p - b;
        float d3 = Vector3.Dot(ab, bp), d4 = Vector3.Dot(ac, bp);
        if (d3 >= 0f && d4 <= d3) return b;
        float vc = d1 * d4 - d3 * d2;
        if (vc <= 0f && d1 >= 0f && d3 <= 0f) return a + ab * (d1 / (d1 - d3));
        Vector3 cp = p - c;
        float d5 = Vector3.Dot(ab, cp), d6 = Vector3.Dot(ac, cp);
        if (d6 >= 0f && d5 <= d6) return c;
        float vb = d5 * d2 - d1 * d6;
        if (vb <= 0f && d2 >= 0f && d6 <= 0f) return a + ac * (d2 / (d2 - d6));
        float va = d3 * d6 - d5 * d4;
        if (va <= 0f && (d4 - d3) >= 0f && (d5 - d6) >= 0f) return b + (c - b) * ((d4 - d3) / ((d4 - d3) + (d5 - d6)));
        float denom = 1f / (va + vb + vc);
        return a + ab * (vb * denom) + ac * (vc * denom);
    }

    //===================================================================
    // RunInfo.json "overfilled": the pack stands higher than the container, that is some grain at rest
    // has its centre above the rim. Grains above the rim are kept, not lost.
    // At rest: slower than 0.5 units/s. A settled pack moves far slower (Settle Speed Threshold, 0.02 by
    // default), while a falling grain passes 0.5 units/s after 0.05 s of free fall (g = 9.81), so only
    // a grain at rest, or one at the top of a bounce, counts. Not one younger than 0.5 s: grains are made
    // at rest 2 to 5 units above the rim, and a grain made in the last steps before a save with
    // Settle Max Time = 0 has not started to fall; 0.5 s is ten times the 0.05 s it needs to pass
    // 0.5 units/s, so a grain whose first fall a grain below it slowed for a moment is not counted either.
    const float AtRestSpeed = 0.5f;
    const float JustMadeAge = 0.5f;
    public static bool Overfilled()
    {
        if (active == null) return false;
        return active.CountAboveRim() > 0;
    }

    // The top of the pack for the spawn search (CylinderOperations, BoxOperations): the highest point of
    // a grain on the pack, its centre's height plus its extent (a Polyhedron's or Clump's outer radius
    // x its largest scale axis, which holds it at any turn; else the larger of its wall radius and its
    // collider's half height), above the container's position,
    // vertical in the world. On the pack: cemented, or not just made (JustMadeAge) and slower than
    // PackSpeed. A grain falling freely passes 2 units/s 0.2 s after it starts, so after 0.5 s only a
    // grain that something below has stopped is that slow; a pack that is still being rained on moves
    // faster than AtRestSpeed but stays below this. Negative infinity when no grain is on the pack.
    // Only called when the spawn search has failed 500 times.
    const float PackSpeed = 2f;

    // True when the collider belongs to a grain on the pack (as RestingTop counts it)
    public static bool OnPack(Collider c)
    {
        if (c == null) return false;
        GrainOperations g = c.GetComponentInParent<GrainOperations>();
        if (g == null) return false;
        foreach (Item it in items)
        {
            if (it.grain != g) continue;
            bool justSpawned = it.bornAt < 0f || Time.time - it.bornAt < JustMadeAge;
            return it.body.isKinematic || (!justSpawned && it.body.velocity.magnitude < PackSpeed);
        }
        return false;
    }
    public static float RestingTop()
    {
        if (active == null) return float.NegativeInfinity;
        float pos = active.containerBody.position.y;
        float top = float.NegativeInfinity;
        foreach (Item it in items)
        {
            if (it.grain == null || it.grain.gameObject.activeInHierarchy == false) continue;
            bool justSpawned = it.bornAt < 0f || Time.time - it.bornAt < JustMadeAge;
            if (!it.body.isKinematic && (justSpawned || it.body.velocity.magnitude >= PackSpeed)) continue;
            ShapedGrain sg = it.grain as ShapedGrain;
            float extent;
            if (sg != null)
            {
                Vector3 s = sg.transform.lossyScale;
                extent = sg.outerRadius * Mathf.Max(Mathf.Abs(s.x), Mathf.Max(Mathf.Abs(s.y), Mathf.Abs(s.z)));
            }
            else extent = Mathf.Max(it.radius, it.collider != null ? it.collider.bounds.extents.y : 0f);
            top = Mathf.Max(top, it.body.position.y - pos + extent);
        }
        return top;
    }

    int CountAboveRim()
    {
        Vector3 pos = containerBody.position;
        Quaternion inv = Quaternion.Inverse(containerBody.rotation);
        int n = 0;
        foreach (Item it in items)
        {
            // Hidden grains and cemented (kinematic) grains are not standing on the pack
            if (it.grain == null || it.grain.gameObject.activeInHierarchy == false || it.body.isKinematic) continue;
            Vector3 q = inv * (it.body.position - pos);
            bool justSpawned = it.bornAt < 0f || Time.time - it.bornAt < JustMadeAge;
            if (q.y > rimY && !justSpawned && it.body.velocity.magnitude < AtRestSpeed) n++;
        }
        return n;
    }

    //===================================================================
    // -wallDiag <seconds>: one line every so many simulated seconds with the pack's kinetic energy
    void Diagnostic()
    {
        double ke = 0, keRot = 0; float vmax = 0, vmaxY = 0; int n = 0, sleeping = 0;
        foreach (Item it in items)
        {
            if (it.grain == null || it.body.isKinematic || it.grain.gameObject.activeInHierarchy == false) continue;
            Rigidbody b = it.body;
            Vector3 v = b.velocity;
            ke += 0.5 * b.mass * v.sqrMagnitude;
            Vector3 wl = Quaternion.Inverse(b.rotation * b.inertiaTensorRotation) * b.angularVelocity;
            Vector3 I = b.inertiaTensor;
            keRot += 0.5 * (I.x * wl.x * wl.x + I.y * wl.y * wl.y + I.z * wl.z * wl.z);
            if (v.magnitude > vmax) { vmaxY = (Quaternion.Inverse(containerBody.rotation) * (b.position - containerBody.position)).y; }
            vmax = Mathf.Max(vmax, v.magnitude);
            if (b.IsSleeping()) sleeping++;
            n++;
        }
        Debug.Log("WALLDIAG t=" + Num(Time.time) + " phase=" + RunState.Phase + " grains=" + n + " sleeping=" + sleeping
                  + " ke=" + ke.ToString("R", CultureInfo.InvariantCulture) + " ke_rot=" + keRot.ToString("R", CultureInfo.InvariantCulture)
                  + " vmax=" + Num(vmax) + " vmax_y=" + Num(vmaxY) + " above_rim=" + CountAboveRim()
                  + " fix_floor=" + fixFloor + " fix_wall=" + fixWall + " fix_lid=" + fixLid);
    }

    static string Num(float v) { return v.ToString("R", CultureInfo.InvariantCulture); }
}
