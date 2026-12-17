using UnityEngine;
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;

// Analytic containment: no grain can leave the container through its wall or floor.
//
// Why: the container's surfaces are triangle meshes (cylinder) or boxes, and the physics engine only
// finds a contact when the grain is already within the contact distance at the start of a step. A fine
// grain that crosses a face within one step, or a floor that jumps into buried grains while shaking,
// gets no force and keeps going (validation/lost-grains.md).
//
// How: the inside of the container is a simple shape, so after every physics step each grain is tested
// against the exact surfaces, in the container's own frame (so a moving or tilted container is handled):
//   - floor: the plane y = floor
//   - side: the circle of radius R (an ellipse if Container Scale x != z) or the four box faces,
//     extended straight up without end, so grains falling above the rim cannot be thrown out sideways
//   - lid: the underside of the lid while the lid is closed, for grains that were below it
// A grain whose sphere has gone into a surface by more than a small tolerance is put back so it just
// touches the surface, and its velocity relative to the surface gets one contact impulse: the normal
// part is stopped (or reversed by the bounciness, as the engine does above Bounce Threshold) and the
// sliding part is reduced by Coulomb friction (static, then dynamic), using the container's friction
// and bounciness combined with the grain's as the engine combines them.
//
// The engine's own colliders stay: they still carry every ordinary contact (resting, sliding, rolling),
// solved together with the grain-grain contacts. This correction only acts when the engine has let a
// grain go deeper than the tolerance (fast grains, a moving container), so a resting pack is never
// touched by it. The tolerance is 10 % of the grain radius, at most 0.002.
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
    float radiusX, radiusZ;               // cylinder semi-axes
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
        ReadGeometry();
        BuildWallAbove();
        prevPos = containerBody.position;
        prevRot = containerBody.rotation;
        if (ReadOptions() == false) return;   // a refused test option: the run is stopping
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
            // The side mesh's inner face is at InnerDiameter/2 in the side's own frame
            float r = cylinder.InnerDiameter / 2f;
            radiusX = (c.InverseTransformPoint(side.TransformPoint(new Vector3(r, 0, 0))) - a).magnitude * s.x;
            radiusZ = (c.InverseTransformPoint(side.TransformPoint(new Vector3(0, 0, r))) - a).magnitude * s.z;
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
    public const int WallAboveLayer = 2;     // built-in "Ignore Raycast"
    const int RingSides = 200;

    void BuildWallAbove()
    {
        Vector3 s = transform.lossyScale;
        float above = 2f * (rimY - floorY) + 20f;
        float yMid = rimY + above / 2f;
        GameObject holder = new GameObject("WallAbove");
        holder.layer = WallAboveLayer;
        holder.transform.SetParent(transform, false);
        PhysicMaterial material = ops.buildPhysicsMaterial(ops.containerDynamicFriction, ops.containerStaticFriction,
            ops.containerBounciness, ops.containerFrictionCombine, ops.containerBounceCombine);

        if (isCylinder)
        {
            float R = Mathf.Min(radiusX, radiusZ);
            float thick = Mathf.Max(0.1f * R, 0.2f);
            float width = 2f * R * Mathf.Tan(Mathf.PI / RingSides) * 1.1f;   // 10 % overlap between neighbours
            for (int k = 0; k < RingSides; k++)
            {
                float theta = 2f * Mathf.PI * k / RingSides;
                Vector3 centre = new Vector3(axis.x + (radiusX + thick / 2f) * Mathf.Cos(theta), yMid,
                                             axis.y + (radiusZ + thick / 2f) * Mathf.Sin(theta));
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
    //   -containmentOff             do not correct anything (the 1.3 behaviour), so the lost-grain watcher
    //                               can still be tested on grains that really leave
    bool ReadOptions()
    {
        string[] args = Environment.GetCommandLineArgs();
        bool allowed = Array.IndexOf(args, "-testOptions") >= 0;
        string refused = null;
        for (int i = 0; i < args.Length; i++)
        {
            string a = args[i];
            if (a != "-wallDiag" && a != "-launchGrain" && a != "-containmentOff") continue;
            if (allowed == false) { refused = a; break; }
            Debug.Log("WALL test option " + a + (i + 1 < args.Length && a != "-containmentOff" ? " " + args[i + 1] : ""));
            if (a == "-containmentOff") { containmentOff = true; continue; }
            if (i + 1 >= args.Length) { refused = a + " (no value)"; break; }
            if (a == "-wallDiag")
            {
                diagEvery = float.Parse(args[i + 1], CultureInfo.InvariantCulture);
            }
            if (a == "-launchGrain")
            {
                string[] v = args[i + 1].Split(',');
                launchVelocity = new Vector3(float.Parse(v[0], CultureInfo.InvariantCulture),
                                             float.Parse(v[1], CultureInfo.InvariantCulture),
                                             float.Parse(v[2], CultureInfo.InvariantCulture));
                launchBelow = float.Parse(v[3], CultureInfo.InvariantCulture);
                launch = true;
            }
        }
        if (refused != null)
        {
            // Same line and exit code as a parameter error (BuildWorld.Fail)
            Debug.Log("PARTICULA ERROR code=2 msg=\"command line " + refused + " is a test option: add -testOptions to use it\"");
            Application.Quit(2);
            return false;
        }
        return true;
    }

    //===================================================================
    IEnumerator AfterEachStep()
    {
        WaitForFixedUpdate wait = new WaitForFixedUpdate();
        while (true)
        {
            yield return wait;
            Contain();
        }
    }

    //===================================================================
    void Contain()
    {
        Vector3 pos = containerBody.position;
        Quaternion rot = containerBody.rotation;
        Quaternion inv = Quaternion.Inverse(rot);
        float dt = Time.fixedDeltaTime;

        // Lid: closed or not, and where its underside is now (read also while open, so that a grain
        // above the lid when it closes stays above it)
        bool lidClosed = ops.Lid != null && ops.Lid.activeInHierarchy;
        float lidY = float.PositiveInfinity;
        if (ops.Lid != null)
        {
            Transform lid = ops.Lid.transform;
            float under = lid.GetComponent<MeshFilter>().sharedMesh.bounds.min.y;
            lidY = transform.InverseTransformPoint(lid.TransformPoint(new Vector3(0, under, 0))).y * transform.lossyScale.y;
        }

        for (int i = items.Count - 1; i >= 0; i--)
        {
            Item it = items[i];
            if (it.grain == null) { items[i] = items[items.Count - 1]; items.RemoveAt(items.Count - 1); continue; }
            Rigidbody b = it.body;
            if (b.isKinematic || it.grain.gameObject.activeInHierarchy == false) continue;
            if (it.radius < 0f) { MeasureRadius(it); it.bornAt = Time.time; }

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
                float a = Mathf.Max(radiusX - r, 0f), c = Mathf.Max(radiusZ - r, 0f);
                float dx = q.x - axis.x, dz = q.z - axis.y;
                if (a <= 0f || c <= 0f) { qc.x = axis.x; qc.z = axis.y; hitWall = true; wallNormal = new Vector3(dx, 0, dz).normalized; }
                else
                {
                    // Centre must stay inside the ellipse (a, c): the wall moved in by r. Exact for a circle.
                    float s = Mathf.Sqrt(dx * dx / (a * a) + dz * dz / (c * c));
                    if (s > 1f && (s - 1f) * Mathf.Min(a, c) > tol)
                    {
                        qc.x = axis.x + dx / s;
                        qc.z = axis.y + dz / s;
                        wallNormal = new Vector3(dx / (a * a), 0, dz / (c * c)).normalized;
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
    // at qc (container frame). The surface moves with the container: its velocity at the contact point
    // comes from the container's pose now and one step ago.
    void Impulse(Item it, Vector3 n, Vector3 qc, Vector3 pos, Quaternion rot, float dt, ref Vector3 v, ref Vector3 w)
    {
        float r = it.radius;
        Vector3 contactNow = pos + rot * qc;                       // the contact moves with the container;
        Vector3 contactBefore = prevPos + prevRot * qc;            // centre is used, offset is the same
        Vector3 u = dt > 0f ? (contactNow - contactBefore) / dt : Vector3.zero;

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
    // Radius against the walls. Sphere: its collider radius. Other shapes (or a stretched sphere, which
    // uses a mesh collider): half the smallest extent, so the centre can never reach a wall; the corners
    // are left to the engine.
    static void MeasureRadius(Item it)
    {
        Transform t = it.grain.transform;
        Vector3 s = t.lossyScale;
        SphereCollider sphere = it.grain.GetComponent<SphereCollider>();
        if (sphere != null && sphere.enabled)
        {
            it.isSphere = true;
            it.collider = sphere;
            it.radius = sphere.radius * Mathf.Max(Mathf.Abs(s.x), Mathf.Max(Mathf.Abs(s.y), Mathf.Abs(s.z)));
            return;
        }
        it.isSphere = false;
        it.collider = it.grain.GetComponent<Collider>();
        foreach (Collider col in it.grain.GetComponents<Collider>()) if (col.enabled) { it.collider = col; break; }
        Vector3 size = it.grain.GetComponent<MeshFilter>().sharedMesh.bounds.size;
        it.radius = 0.5f * Mathf.Min(Mathf.Abs(size.x * s.x), Mathf.Min(Mathf.Abs(size.y * s.y), Mathf.Abs(size.z * s.z)));
    }

    //===================================================================
    // RunInfo.json "overfilled": the pack stands higher than the container, that is some grain at rest
    // (slower than 0.5 units/s, and not one just spawned and not yet falling) has its centre above the
    // rim. Grains above the rim are kept, not lost.
    public static bool Overfilled()
    {
        if (active == null) return false;
        return active.CountAboveRim() > 0;
    }

    int CountAboveRim()
    {
        Vector3 pos = containerBody.position;
        Quaternion inv = Quaternion.Inverse(containerBody.rotation);
        int n = 0;
        foreach (Item it in items)
        {
            if (it.grain == null || it.grain.gameObject.activeInHierarchy == false) continue;
            Vector3 q = inv * (it.body.position - pos);
            bool justSpawned = it.bornAt < 0f || Time.time - it.bornAt < 0.5f;
            if (q.y > rimY && !justSpawned && it.body.velocity.magnitude < 0.5f) n++;
        }
        return n;
    }

    //===================================================================
    // -wallDiag <seconds>: one line every so many simulated seconds with the pack's kinetic energy
    void Diagnostic()
    {
        double ke = 0, keRot = 0; float vmax = 0; int n = 0, sleeping = 0;
        foreach (Item it in items)
        {
            if (it.grain == null || it.body.isKinematic || it.grain.gameObject.activeInHierarchy == false) continue;
            Rigidbody b = it.body;
            Vector3 v = b.velocity;
            ke += 0.5 * b.mass * v.sqrMagnitude;
            Vector3 wl = Quaternion.Inverse(b.rotation * b.inertiaTensorRotation) * b.angularVelocity;
            Vector3 I = b.inertiaTensor;
            keRot += 0.5 * (I.x * wl.x * wl.x + I.y * wl.y * wl.y + I.z * wl.z * wl.z);
            vmax = Mathf.Max(vmax, v.magnitude);
            if (b.IsSleeping()) sleeping++;
            n++;
        }
        Debug.Log("WALLDIAG t=" + Num(Time.time) + " phase=" + RunState.Phase + " grains=" + n + " sleeping=" + sleeping
                  + " ke=" + ke.ToString("R", CultureInfo.InvariantCulture) + " ke_rot=" + keRot.ToString("R", CultureInfo.InvariantCulture)
                  + " vmax=" + Num(vmax) + " above_rim=" + CountAboveRim()
                  + " fix_floor=" + fixFloor + " fix_wall=" + fixWall + " fix_lid=" + fixLid);
    }

    static string Num(float v) { return v.ToString("R", CultureInfo.InvariantCulture); }
}
