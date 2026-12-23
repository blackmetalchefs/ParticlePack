using UnityEngine;
using System;
using System.Collections.Generic;
using System.Globalization;

// Contact physics the engine does not have (docs/FANG_LAB_SPEC.md, section 9.1): rolling resistance
// and cohesion, and the Max Angular Velocity of the grains. Added to the scene by BuildWorld only when
// one of them is asked for (Max Angular Velocity other than the grain prefabs' 7, or one of this file's
// test options), so a run without them is the run it was before, to the last bit.
//
// Once per physics step, in FixedUpdate (before the engine's step), with the grains as the last step
// and the containment pass left them:
//
// Rolling resistance (Rolling Resistance = mu_r) acts only on grains of Type Sphere with a uniform
// scale (the ones with a sphere collider); other grain types get none, their shape already resists
// rolling, and a contact between a sphere and another type gets none either. The contacts come from
// the engine itself: every such grain carries a ContactListener, and the engine reports, for each
// touching pair of the step just simulated, its contact points and the normal impulse J its solver
// applied. A cemented (kinematic) grain does not report; the moving grain on it does, with R* of
// the pair and the cemented grain moving with the container. For each such contact
// one angular impulse opposing the relative rolling is applied, of size at most mu_r x R* x J
// (R* = R1 R2 / (R1 + R2) between grains, R against the container): the torque mu_r R* N over the
// step, N = J / dt. It is applied as a "rolling" impulse: a couple K = -k e together with the small
// tangential impulse at the contact point that leaves the slip at the contact unchanged, so the
// engine's sliding friction sees nothing new. e and the cap on k come from the rolling velocity
//     g = (w_a - w_b + c n x s), its part across the normal n (twisting about n is not resisted),
//     c = (Ra / Ia - Rb / Ib) / (1 / ma + Ra^2 / Ia + 1 / mb + Rb^2 / Ib),  s = slip at the contact,
// whose change per unit k is -lambda e, lambda = (1 - c Ra) / Ia + (1 + c Rb) / Ib. Against a fixed
// wall g is the grain's angular momentum about the contact point divided by I + m R^2, so a sphere
// rolling on a floor decelerates at (5/7) mu_r g. k is capped at the impulse that stops the rolling,
// so the impulse never reverses a rolling motion and the kinetic energy falls by
// k |g| - k^2 lambda / 2 >= 0. Against the container one more thing is added: the rolling gravity will
// add in the engine's coming step, when the contact's drive over the last step agreed with it (a
// grain alone on a slope), so a sphere on a slope stays put while tan(slope) <= mu_r instead of
// creeping at (5/7) g sin(slope) dt (see ApplyRolling). Between grains there is no such term: a grain
// held on other grains by the resistance alone can creep at up to that speed.
// A contact whose rolling speed (the rolling velocity to be removed times the grain's radius) is
// below MinRollingSpeed = 0.001 units/s is left alone: 20 times below the default Settle Speed
// Threshold of 0.02, so no motion the settling rule could see goes unresisted, and a grain the engine
// has really put to sleep is never touched (writing its velocity would wake it). Sleep Threshold does
// not switch the resistance off: a grain slower than it still gets it while it is awake.
// Contacts are taken in the order the engine reported them, each with the velocities the earlier
// ones left (one Gauss-Seidel sweep).
// What it cannot do: the normal impulse is the previous step's (one step late); a contact the
// engine did not report (a sleeping pair) gets none, which needs none.
//
// Cohesion (Cohesion = C, Cohesion Range = delta). Between two grain surfaces at gap h:
//     F = C R*                  for h <= 0 (touching or overlapping)
//     F = C R* (1 - h / delta)  for 0 < h < delta,   0 beyond,
// along the line of centres, attractive. Against the floor, the wall (below the rim) and the closed
// lid, the same with R* = R. The force depends on positions only, a potential force (energy C R* delta
// / 2 at contact), applied as a velocity change over the step as the engine applies gravity. That
// step is explicit, so energy is kept only while the step is short against the attraction: the
// cohesion step ratio s = (C R* / m) dt^2 / delta of the smallest grain of each group (equal pair,
// R* = R / 2) is the share of the range such a grain is pulled across in one step from rest (the Bond
// number of an equal pair is s x Cohesion Range / (g dt^2), Bo = 20 s at the defaults, at any size).
// Measured limits (300-grain packs of d = 1 and 0.2, two grains at rest at half the range):
//   - no bounciness: pairs keep their energy up to s = 10; packs settle at s = 0.5 in 5 of 5 runs,
//     while packs of d = 1 do not in 1 of 3 at 0.75, 1 of 2 at 1 and all from 1.5; grains overlapping a neighbour by more than 5 %
//     of their diameter stay at 0 up to 0.5, 0.7 % at 1, 2 to 5 % at 1.5 to 2, 93 % at 10: MaxStepRatio
//     = 0.5.
//   - a bounciness above 0: the engine bounces back the approach speed the pull itself added in the
//     step, so a pair at bounciness 0.8 (Bounce Threshold 0.01) flies apart from s = 0.02, and the
//     widest gaps grow by more than the sampling error from 0.01: MaxStepRatioBouncy = 0.005.
// Above the limit BuildWorld refuses the run (exit 2); RunInfo.json carries the ratio (cohesion_step_ratio). Every
// grain type gets cohesion, other shapes with the radius of the sphere of equal volume (the volume
// with the whole Scale vector, GrainVolume). Grains are found with a hierarchical grid (one level per
// factor of two in size), so a fine grain checks a few cells and a wide size range costs little. A
// grain that is asleep or cemented is held still (it gets no force; its partner does).
public class ContactPhysics : MonoBehaviour
{
    public static float RollingResistance = 0f;
    public static float Cohesion = 0f;
    public static float CohesionRange = 0.02f;
    public static float MaxAngularVelocity = PrefabMaxAngularVelocity;
    public const float PrefabMaxAngularVelocity = 7f;   // the grain prefabs' Rigidbody value
    // Rolling speed (units/s at the grain's surface) below which a contact is left alone (header)
    public const float MinRollingSpeed = 0.001f;
    // Largest cohesion step ratio a run may have (header), found by test: without bounciness, and
    // with a bounciness above 0 on any grain group or the container
    public const float MaxStepRatio = 0.5f;
    public const float MaxStepRatioBouncy = 0.005f;
    // Share of the measured drive taken out in advance (ApplyRolling); test option -rollingDrive
    public static float DriveGain = 1f;

    public class GrainRec
    {
        public int serial;
        public GrainOperations grain;
        public Rigidbody body;
        public Transform tr;
        public bool isSphere;          // a sphere collider: Type Sphere with a uniform scale; the only rolling resistance grains
        public float sphereRadius;     // collider radius x scale, spheres
        public bool placed;
        // This step
        public float radius, mass, inertia;
        public Vector3 pos, v, w;
        public bool dynamic;           // awake, active, not kinematic
        public bool kinematic;         // cemented
        public bool active;            // in the scene (hidden beds are not)
        public bool dirty;
        public int level;
    }

    struct Contact
    {
        public GrainRec a, b;          // b null: the container or anything that is not a moving grain
        public Rigidbody other;
        public Vector3 point, normal;
        public float impulse;
        public long key;               // the same contact in the next step has the same key
    }

    // Per contact, from the last step (see ApplyRolling): the rolling velocity this script's sweep left,
    // and the drive measured then
    struct RollMemo { public Vector3 after, drive; }
    Dictionary<long, RollMemo> rollingAfter = new Dictionary<long, RollMemo>();
    Dictionary<long, RollMemo> rollingAfterNext = new Dictionary<long, RollMemo>();

    static ContactPhysics instance;
    static readonly List<Contact> contacts = new List<Contact>();
    static readonly List<Contact> contactsNext = new List<Contact>();
    static long callbackTicks;

    Rock rock;
    GameObject container;
    Rigidbody containerBody;
    Vector3 containerPrevPos;
    Quaternion containerPrevRot;
    bool havePrev;

    readonly List<GrainRec> recs = new List<GrainRec>();
    readonly Dictionary<int, GrainRec> byBody = new Dictionary<int, GrainRec>();
    readonly List<Transform> groups = new List<Transform>();
    readonly List<int> groupCounts = new List<int>();
    int bedCount = -1;
    int nextSerial = 0;

    // Test options
    readonly List<float[]> placements = new List<float[]>();
    float diagEvery = -1f;
    double nextDiag = 0;

    // Cost
    long rollingTicks, cohesionTicks, steps, contactSum, pairSum;

    //===================================================================
    public static void Attach(GameObject host, Rock rock, GameObject container)
    {
        ContactPhysics c = host.AddComponent<ContactPhysics>();
        c.rock = rock;
        c.container = container;
        instance = c;
        c.ReadTestOptions();
        if (RollingResistance > 0f) Physics.reuseCollisionCallbacks = true;
        Debug.Log("CONTACT settings rolling_resistance=" + Num(RollingResistance) + " cohesion=" + Num(Cohesion) + " cohesion_range=" + Num(CohesionRange)
                  + " max_angular_velocity=" + Num(MaxAngularVelocity));
    }

    //===================================================================
    // Cohesion step ratio (header): (C R* / m) dt^2 / delta for an equal pair of the smallest grain of
    // each grain group that makes grains, R* = R / 2, with the mass and radius the run will give that
    // grain: mass = Density x the prefab mesh's volume x size^3 (GrainOperations sets the Rigidbody's
    // mass so, without the Scale vector), radius = the sphere collider's radius x size for a Sphere of
    // uniform scale, else the radius of the sphere of equal volume (mesh volume x size^3 x the Scale
    // vector's product). A Realistic grain reshapes its mesh when made; its prefab mesh stands in.
    // The largest over the groups, with where it is; NaN when Cohesion is 0 or no group makes grains.
    public static double StepRatio(Bed[] beds, float cohesion, float range, float dt, out string where, out float size)
    {
        where = null; size = float.NaN;
        double worst = double.NaN;
        if (!(cohesion > 0f) || beds == null) return worst;
        for (int b = 0; b < beds.Length; b++)
        {
            if (beds[b] == null || beds[b].grains == null) continue;
            for (int g = 0; g < beds[b].grains.Length; g++)
            {
                Grain grain = beds[b].grains[g];
                if (grain == null || grain.grainCountGoal < 1 || grain.distribution == null) continue;
                float[,] rows = grain.distribution.pdfData;
                float d = float.PositiveInfinity;
                for (int i = 0; i < rows.GetLength(0); i++) if (rows[i, 1] > 0 && rows[i, 0] < d) d = rows[i, 0];
                if (!(d > 0) || float.IsInfinity(d)) continue;
                GameObject prefab = Resources.Load<GameObject>("Grains/" + grain.Type.ToString());
                if (prefab == null) continue;
                MeshFilter mf = prefab.GetComponent<MeshFilter>();
                if (mf == null || mf.sharedMesh == null) continue;
                double unitVolume = MeshOperations.VolumeOfMesh(mf.sharedMesh, 1f);
                double mass = grain.density * unitVolume * d * d * d;
                Vector3 sv = grain.scale;
                bool uniform = grain.Type == Grain.GrainType.Sphere && sv == new Vector3(1, 1, 1);
                SphereCollider sc = prefab.GetComponent<SphereCollider>();
                double radius;
                if (uniform && sc != null) radius = sc.radius * d;
                else
                {
                    double vol = unitVolume * d * d * d * Math.Abs((double)sv.x * sv.y * sv.z);
                    radius = Math.Pow(3.0 * vol / (4.0 * Math.PI), 1.0 / 3.0);
                }
                if (!(mass > 0) || !(radius > 0)) continue;
                double s = cohesion * (radius / 2.0) / mass * dt * (double)dt / range;
                if (double.IsNaN(worst) || s > worst)
                {
                    worst = s;
                    size = d;
                    where = "Bed " + (b + 1) + " Grain " + (g + 1) + " ('" + grain.grainName + "')";
                }
            }
        }
        return worst;
    }

    // The limit the run is held to: MaxStepRatio, MaxStepRatioBouncy when anything can bounce, or the
    // test option -maxStepRatio (measurements)
    public static float StepRatioLimit(bool bouncy)
    {
        string v = OptionValue("-maxStepRatio");
        if (v != null) return float.Parse(v, NumberStyles.Float, CultureInfo.InvariantCulture);
        return bouncy ? MaxStepRatioBouncy : MaxStepRatio;
    }

    public static bool Active { get { return instance != null; } }

    //===================================================================
    // Test options (refused without -testOptions, checked in BuildWorld.CheckTestOptions):
    //   -gravity gx,gy,gz            gravity in the container's rest frame (y up), set at the start: a
    //                                tilted gravity is a tilted floor, a sideways gravity pulls grains
    //                                straight off a side wall, 0,0,0 leaves only the contact forces
    //   -placeGrains "p1;p2;..."     the k-th grain made is put, in the first step this script sees it, at
    //                                pk = x,y,z,vx,vy,vz[,wx,wy,wz]: centre at x, z from the container's
    //                                axis and y above the floor (container frame, y up), with that velocity
    //                                and spin (rad/s). Grains made after the list are left alone.
    //   -contactDiag <s>             every s simulated seconds one CONTACT line: kinetic energy (linear,
    //                                rotational), the cohesion energy, the gravitational energy, contacts;
    //                                and with 20 grains or fewer one CONTACTGRAIN line per grain
    //   -rollingDrive <f>            share (0 to 1, default 1) of gravity's rolling drive the rolling
    //                                resistance takes out in advance at a contact with the container (see
    //                                ApplyRolling); 0 shows the creep it prevents. For measurements
    //   -maxStepRatio <s>            the cohesion step ratio a run may have instead of MaxStepRatio
    //                                (a number above 0), to measure what happens above the limit
    public static readonly string[] OptionNames = { "-gravity", "-placeGrains", "-contactDiag", "-rollingDrive", "-maxStepRatio" };

    // Exit 2 text for a malformed value of one of these options, or null
    public static string CheckOption(string option, string value)
    {
        if (option == "-gravity")
        {
            float[] g;
            if (!Numbers(value, out g) || g.Length != 3) return "command line -gravity '" + value + "': give three numbers gx,gy,gz";
        }
        else if (option == "-placeGrains")
        {
            string[] parts = value.Split(';');
            foreach (string part in parts)
            {
                float[] p;
                if (!Numbers(part, out p) || (p.Length != 6 && p.Length != 9))
                    return "command line -placeGrains '" + value + "': give x,y,z,vx,vy,vz or x,y,z,vx,vy,vz,wx,wy,wz for each grain, separated by ';'";
            }
        }
        else if (option == "-contactDiag")
        {
            float s;
            if (!float.TryParse(value, NumberStyles.Float, CultureInfo.InvariantCulture, out s) || !(s > 0) || float.IsInfinity(s))
                return "command line -contactDiag '" + value + "': give the interval in simulated seconds, a number above 0";
        }
        else if (option == "-rollingDrive")
        {
            float s;
            if (!float.TryParse(value, NumberStyles.Float, CultureInfo.InvariantCulture, out s) || !(s >= 0) || !(s <= 1))
                return "command line -rollingDrive '" + value + "': give a number from 0 to 1";
        }
        else if (option == "-maxStepRatio")
        {
            float s;
            if (!float.TryParse(value, NumberStyles.Float, CultureInfo.InvariantCulture, out s) || !(s > 0) || float.IsInfinity(s))
                return "command line -maxStepRatio '" + value + "': give a number above 0";
        }
        return null;
    }

    static bool Numbers(string text, out float[] values)
    {
        string[] parts = text.Split(',');
        values = new float[parts.Length];
        for (int i = 0; i < parts.Length; i++)
        {
            if (!float.TryParse(parts[i].Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out values[i])
                || float.IsNaN(values[i]) || float.IsInfinity(values[i])) return false;
        }
        return true;
    }

    // True when any of this file's test options is on the command line (with -testOptions)
    public static bool TestOptionsGiven()
    {
        string[] args = Environment.GetCommandLineArgs();
        if (Array.IndexOf(args, "-testOptions") < 0) return false;
        foreach (string o in OptionNames) if (Array.IndexOf(args, o) >= 0) return true;
        return false;
    }

    // -gravity, applied by BuildWorld before the first step
    public static void ApplyGravityOption()
    {
        string v = OptionValue("-gravity");
        if (v == null) return;
        float[] g;
        Numbers(v, out g);
        Physics.gravity = new Vector3(g[0], g[1], g[2]);
        Debug.Log("CONTACT test option -gravity " + v);
    }

    static string OptionValue(string option)
    {
        string[] args = Environment.GetCommandLineArgs();
        if (Array.IndexOf(args, "-testOptions") < 0) return null;
        int i = Array.IndexOf(args, option);
        return i >= 0 && i + 1 < args.Length ? args[i + 1] : null;
    }

    void ReadTestOptions()
    {
        string place = OptionValue("-placeGrains");
        if (place != null)
        {
            foreach (string part in place.Split(';'))
            {
                float[] p;
                Numbers(part, out p);
                placements.Add(p);
            }
            Debug.Log("CONTACT test option -placeGrains " + place);
        }
        string diag = OptionValue("-contactDiag");
        if (diag != null)
        {
            diagEvery = float.Parse(diag, NumberStyles.Float, CultureInfo.InvariantCulture);
            Debug.Log("CONTACT test option -contactDiag " + diag);
        }
        string drive = OptionValue("-rollingDrive");
        if (drive != null)
        {
            DriveGain = float.Parse(drive, NumberStyles.Float, CultureInfo.InvariantCulture);
            Debug.Log("CONTACT test option -rollingDrive " + drive);
        }
    }

    //===================================================================
    // Called by a grain's ContactListener for each pair it touches, after the engine's step. A
    // cemented (kinematic) grain's own reports are dropped: the moving grain on it reports the contact.
    // A pair of two awake rolling-resistance grains is reported by both; it is kept once (from the
    // grain made first). A contact with a grain of another type is dropped (header).
    public static void Report(GrainRec rec, Collision collision)
    {
        if (instance == null || rec == null) return;
        long t0 = System.Diagnostics.Stopwatch.GetTimestamp();
        // cemented or asleep: the awake grain on it reports the contact
        if (rec.body.isKinematic || rec.body.IsSleeping()) { callbackTicks += System.Diagnostics.Stopwatch.GetTimestamp() - t0; return; }
        Rigidbody other = collision.rigidbody;
        GrainRec partner = null;
        if (other != null && instance.byBody.TryGetValue(other.GetInstanceID(), out partner))
        {
            // (an asleep partner gets no callback from the engine, so the awake grain keeps the contact)
            if (!partner.isSphere || (!other.isKinematic && !other.IsSleeping() && partner.serial < rec.serial))
            {
                callbackTicks += System.Diagnostics.Stopwatch.GetTimestamp() - t0;
                return;
            }
        }
        else if (other != null && other.CompareTag("Grain"))
        {
            // a grain not registered yet (made in this step): not a wall; its contacts count from the next step
            callbackTicks += System.Diagnostics.Stopwatch.GetTimestamp() - t0;
            return;
        }
        int count = collision.contactCount;
        float j = collision.impulse.magnitude;
        if (count > 0 && j > 0f)
        {
            Vector3 point = Vector3.zero, normal = Vector3.zero;
            for (int i = 0; i < count; i++)
            {
                ContactPoint cp = collision.GetContact(i);
                point += cp.point;
                normal += cp.normal;
            }
            Contact c = new Contact();
            c.a = rec; c.b = partner; c.other = other;
            c.key = ((long)rec.serial << 33) | (partner != null ? (long)(uint)partner.serial : (1L << 32) | (long)(uint)collision.collider.GetInstanceID());
            c.point = point / count; c.normal = normal; c.impulse = j;
            contactsNext.Add(c);
        }
        callbackTicks += System.Diagnostics.Stopwatch.GetTimestamp() - t0;
    }

    //===================================================================
    void FixedUpdate()
    {
        if (containerBody == null && container != null) containerBody = container.GetComponent<Rigidbody>();   // made in the container's Start
        if (rock == null || rock.rockObject == null || containerBody == null) return;
        float dt = Time.fixedDeltaTime;
        Refresh();
        LoadState();
        Place();

        // The contacts of the step just simulated
        contacts.Clear();
        contacts.AddRange(contactsNext);
        contactsNext.Clear();

        long t0 = System.Diagnostics.Stopwatch.GetTimestamp();
        if (RollingResistance > 0f) ApplyRolling(dt);
        long t1 = System.Diagnostics.Stopwatch.GetTimestamp();
        int pairs = 0;
        if (Cohesion > 0f) pairs = ApplyCohesion(dt);
        long t2 = System.Diagnostics.Stopwatch.GetTimestamp();
        rollingTicks += t1 - t0; cohesionTicks += t2 - t1; steps++; contactSum += contacts.Count; pairSum += pairs;

        foreach (GrainRec r in recs)
        {
            if (!r.dirty) continue;
            r.body.velocity = r.v;
            r.body.angularVelocity = r.w;
            r.dirty = false;
        }

        if (diagEvery > 0f && RunState.SimTime >= nextDiag - 1e-9)
        {
            Diagnostic();
            nextDiag = RunState.SimTime + diagEvery;
        }
        containerPrevPos = containerBody.position;
        containerPrevRot = containerBody.rotation;
        havePrev = true;
    }

    //===================================================================
    // The grains, in the order they were made: new ones appended as they are made, the list rebuilt
    // when one has gone (lost grains are taken out of their group). A group is unchanged only when it
    // has as many children as before and the same last child: a grain made is appended as the last
    // child, so a grain lost and another made in the same step changes the last child even though the
    // count stays the same.
    void Refresh()
    {
        Transform rockT = rock.rockObject.transform;
        if (rockT.childCount != bedCount)
        {
            groups.Clear(); groupCounts.Clear(); groupLast.Clear();
            for (int b = 0; b < rockT.childCount; b++)
            {
                Transform bed = rockT.GetChild(b);
                for (int g = 0; g < bed.childCount; g++) { groups.Add(bed.GetChild(g)); groupCounts.Add(0); groupLast.Add(0); }
            }
            bedCount = rockT.childCount;
            Rebuild();
            return;
        }
        // Unchanged: same count, same last child. Grown only: more children, and the old last child
        // still where it was. Anything else (a grain gone, with or without new ones): rebuilt.
        bool shrunk = false, grew = false;
        for (int g = 0; g < groups.Count; g++)
        {
            int n = groups[g].childCount, was = groupCounts[g];
            int last = n > 0 ? groups[g].GetChild(n - 1).GetInstanceID() : 0;
            if (n == was) { if (last != groupLast[g]) shrunk = true; }
            else if (n > was && (was == 0 || groups[g].GetChild(was - 1).GetInstanceID() == groupLast[g])) grew = true;
            else shrunk = true;
        }
        if (shrunk) { Rebuild(); return; }
        if (!grew) return;
        for (int g = 0; g < groups.Count; g++)
        {
            int n = groups[g].childCount;
            for (int k = groupCounts[g]; k < n; k++) AddGrain(groups[g].GetChild(k));
            groupCounts[g] = n;
            groupLast[g] = n > 0 ? groups[g].GetChild(n - 1).GetInstanceID() : 0;
        }
    }
    readonly List<int> groupLast = new List<int>();

    void Rebuild()
    {
        Dictionary<int, GrainRec> old = new Dictionary<int, GrainRec>(byBody);
        // A grain that has gone stays out of this step's contacts (LoadState marks the kept ones again)
        foreach (GrainRec r in recs) { r.active = false; r.dynamic = false; }
        recs.Clear(); byBody.Clear();
        for (int g = 0; g < groups.Count; g++)
        {
            Transform group = groups[g];
            for (int k = 0; k < group.childCount; k++)
            {
                Transform t = group.GetChild(k);
                Rigidbody body = t.GetComponent<Rigidbody>();
                GrainRec r;
                if (body != null && old.TryGetValue(body.GetInstanceID(), out r)) { recs.Add(r); byBody[body.GetInstanceID()] = r; }
                else AddGrain(t);
            }
            groupCounts[g] = group.childCount;
            groupLast[g] = group.childCount > 0 ? group.GetChild(group.childCount - 1).GetInstanceID() : 0;
        }
        RebuildOrder();
    }

    // Grains are handled in the order they were made (serial), whatever group they are in
    void RebuildOrder()
    {
        recs.Sort((x, y) => x.serial.CompareTo(y.serial));
    }

    void AddGrain(Transform t)
    {
        GrainOperations grain = t.GetComponent<GrainOperations>();
        Rigidbody body = t.GetComponent<Rigidbody>();
        if (grain == null || body == null) return;
        GrainRec r = new GrainRec();
        r.serial = nextSerial++;
        r.grain = grain; r.body = body; r.tr = t;
        SphereCollider sphere = t.GetComponent<SphereCollider>();
        if (sphere != null && sphere.enabled)
        {
            Vector3 s = t.lossyScale;
            r.isSphere = true;
            r.sphereRadius = sphere.radius * Mathf.Max(Mathf.Abs(s.x), Mathf.Max(Mathf.Abs(s.y), Mathf.Abs(s.z)));
        }
        recs.Add(r);
        byBody[body.GetInstanceID()] = r;
        body.maxAngularVelocity = MaxAngularVelocity;
        if (RollingResistance > 0f && r.isSphere)
        {
            ContactListener listener = t.gameObject.AddComponent<ContactListener>();
            listener.rec = r;
        }
    }

    // Radius of the sphere of equal volume (non-spheres: their volume can change in their first step)
    static float EqualVolumeRadius(float volume)
    {
        return volume > 0f ? (float)Math.Pow(3.0 * volume / (4.0 * Math.PI), 1.0 / 3.0) : 0f;
    }

    // A grain's volume with the whole Scale vector. GrainOperations.grainVolume is the mesh's volume
    // times the grain's size cubed (GrainOperations.scale), without Bed x Grain y Scale; the true
    // volume is the mesh's volume times the product of the three scale factors. A stretched Sphere
    // (mesh collider) is the ellipsoid of its sphere collider's radius, as the Python tools take it.
    public static float GrainVolume(GrainOperations g)
    {
        if (g == null) return 0f;
        Vector3 s = g.transform.lossyScale;
        double product = Math.Abs((double)s.x * s.y * s.z);
        SphereCollider sphere = g.GetComponent<SphereCollider>();
        if (g is SphereOperations && sphere != null)
        {
            double r0 = sphere.radius;
            return (float)(4.0 / 3.0 * Math.PI * r0 * r0 * r0 * product);
        }
        double size = g.scale;
        if (!(size > 0)) return g.grainVolume;
        return (float)(g.grainVolume / (size * size * size) * product);
    }

    void LoadState()
    {
        foreach (GrainRec r in recs)
        {
            Rigidbody b = r.body;
            r.active = r.grain != null && r.grain.gameObject.activeInHierarchy;
            r.dirty = false;
            if (!r.active) { r.dynamic = false; continue; }
            r.radius = r.isSphere ? r.sphereRadius : EqualVolumeRadius(GrainVolume(r.grain));
            r.mass = b.mass;
            Vector3 it = b.inertiaTensor;
            r.inertia = (it.x + it.y + it.z) / 3f;     // a sphere's three moments are equal
            r.pos = b.position;
            r.kinematic = b.isKinematic;
            r.dynamic = !b.isKinematic && !b.IsSleeping() && r.mass > 0f && r.inertia > 0f;
            if (r.dynamic) { r.v = b.velocity; r.w = b.angularVelocity; }
            else { r.v = Vector3.zero; r.w = Vector3.zero; }
        }
    }

    // -placeGrains
    void Place()
    {
        if (placements.Count == 0) return;
        bool cyl; float floor, rim, wallR, lidUnder; Vector2 axis; Vector4 box; bool lid;
        if (!Containment.Surfaces(out cyl, out floor, out rim, out axis, out wallR, out box, out lid, out lidUnder)) return;
        Vector3 cpos = containerBody.position; Quaternion crot = containerBody.rotation;
        float cx = cyl ? axis.x : (box.x + box.y) / 2f, cz = cyl ? axis.y : (box.z + box.w) / 2f;   // a box: from its centre
        foreach (GrainRec r in recs)
        {
            if (r.placed || r.serial >= placements.Count || !r.active) continue;
            float[] p = placements[r.serial];
            Vector3 world = cpos + crot * new Vector3(cx + p[0], floor + p[1], cz + p[2]);
            r.body.position = world;
            r.tr.position = world;
            r.v = crot * new Vector3(p[3], p[4], p[5]);
            r.w = p.Length >= 9 ? crot * new Vector3(p[6], p[7], p[8]) : Vector3.zero;
            r.pos = world;
            r.dirty = true;
            r.dynamic = !r.body.isKinematic && r.mass > 0f;
            r.placed = true;
            Debug.Log("CONTACT placed " + r.grain.name + " serial=" + r.serial + " mass=" + Num(r.mass) + " radius=" + Num(r.radius)
                      + " inertia=" + Num(r.inertia) + " drag=" + Num(r.body.drag) + " angular_drag=" + Num(r.body.angularDrag)
                      + " max_angular_velocity=" + Num(r.body.maxAngularVelocity)
                      + (cyl ? " wall_radius=" + Num(wallR) : " half_x=" + Num((box.y - box.x) / 2f) + " half_z=" + Num((box.w - box.z) / 2f))
                      + " rim=" + Num(rim - floor));
        }
    }

    //===================================================================
    void WallMotion(Vector3 point, float dt, out Vector3 velocity, out Vector3 spin)
    {
        velocity = Vector3.zero; spin = Vector3.zero;
        if (!havePrev || dt <= 0f) return;
        Vector3 pos = containerBody.position; Quaternion rot = containerBody.rotation;
        Vector3 q = Quaternion.Inverse(rot) * (point - pos);
        Vector3 before = containerPrevPos + containerPrevRot * q;
        velocity = (point - before) / dt;
        Quaternion turn = rot * Quaternion.Inverse(containerPrevRot);
        float angle; Vector3 axis;
        turn.ToAngleAxis(out angle, out axis);
        if (angle > 180f) angle -= 360f;
        if (Mathf.Abs(angle) > 1e-6f && !float.IsNaN(axis.x)) spin = axis * (angle * Mathf.Deg2Rad / dt);
    }

    void ApplyRolling(float dt)
    {
        float mu = RollingResistance;
        rollingAfterNext.Clear();
        for (int k = 0; k < contacts.Count; k++)
        {
            Contact c = contacts[k];
            GrainRec a = c.a, b = c.b;
            if (a == null || !a.active) continue;
            bool bMoving = b != null && b.active && b.dynamic;
            float sign = 1f;                                   // -1: a and b swapped, rolling seen from the other side
            if (!a.dynamic)
            {
                if (!bMoving) continue;
                GrainRec t = a; a = b; b = t;                  // the moving one is a
                bMoving = false;
                sign = -1f;
            }
            bool wall = !bMoving;
            if (!a.isSphere || (b != null && !b.isSphere)) continue;   // rolling resistance: spheres only (header)
            Vector3 p = c.point;
            Vector3 toA = a.pos - p;
            float ra = toA.magnitude;
            Vector3 n;
            if (a.isSphere && ra > 1e-6f) n = toA / ra;
            else
            {
                n = c.normal.sqrMagnitude > 0f ? c.normal.normalized : (ra > 1e-6f ? toA / ra : Vector3.up);
                if (Vector3.Dot(n, toA) < 0f) n = -n;
            }
            float invMa = 1f / a.mass, invIa = 1f / a.inertia;
            float rb = 0f, invMb = 0f, invIb = 0f;
            Vector3 vb, wb;
            float rStar;
            if (wall)
            {
                // A cemented grain moves with the container (Shaker.FollowCementedBeds); an asleep one is still
                if (b != null && b.active && !b.kinematic) { vb = Vector3.zero; wb = Vector3.zero; }
                else if (c.other == containerBody || c.other == null || c.other.isKinematic) WallMotion(p, dt, out vb, out wb);
                else { vb = Vector3.zero; wb = Vector3.zero; }
                rStar = b != null && b.active ? a.radius * b.radius / Mathf.Max(a.radius + b.radius, 1e-12f) : a.radius;
            }
            else
            {
                rb = (b.pos - p).magnitude;
                invMb = 1f / b.mass; invIb = 1f / b.inertia;
                vb = b.v; wb = b.w;
                rStar = a.radius * b.radius / Mathf.Max(a.radius + b.radius, 1e-12f);
            }
            Vector3 rA = -ra * n, rB = rb * n;
            float coupling = (ra * invIa - rb * invIb) / (invMa + ra * ra * invIa + invMb + rb * rb * invIb);
            Solved sv = new Solved();
            sv.key = c.key; sv.a = a; sv.b = wall ? null : b; sv.n = n; sv.rA = rA; sv.rB = rB; sv.coupling = coupling;
            sv.vb = vb; sv.wb = wb; sv.sign = sign;
            Vector3 g = RollingVelocity(sv);
            // The engine's step that follows drives the rolling too: a grain held at rest on a slope
            // gains (5/7) g sin(slope) dt / R of rolling in each step from gravity, which this impulse,
            // applied before that step, cannot see, so the grain would creep at that speed. Against
            // the container (or a still grain) gravity's share of the drive is known:
            // c n x (gravity dt), the grain alone on this contact. It is taken out in advance as well
            // (DriveGain of it) when the drive this contact really had over the engine's last step (from
            // what this script's sweep left, rollingAfter, to now) agrees with it, within a factor 2 and
            // in direction: then a grain the resistance can hold ends each step at rest. In a pack the
            // drive comes mostly from the neighbours, does not agree, and is not anticipated (taking a
            // drive out in advance that the engine then redistributes feeds jostling); between two
            // moving grains gravity drives no relative rolling, so nothing is anticipated there.
            // Still at most mu_r R* J, and along the rolling it opposes.
            RollMemo memo;
            Vector3 drive = Vector3.zero, steady = Vector3.zero;
            if (wall && DriveGain > 0f && rollingAfter.TryGetValue(c.key, out memo))
            {
                drive = g - sign * memo.after;
                drive -= Vector3.Dot(drive, n) * n;
                Vector3 gravityDrive = coupling * Vector3.Cross(n, Physics.gravity * dt);
                gravityDrive -= Vector3.Dot(gravityDrive, n) * n;
                float dm = drive.magnitude, gmag = gravityDrive.magnitude;
                if (dm > 0f && gmag > 0f && dm <= 2f * gmag && gmag <= 2f * dm && Vector3.Dot(drive, gravityDrive) > 0.9f * dm * gmag) steady = gravityDrive;
            }
            sv.drive = drive;
            solved.Add(sv);
            Vector3 target = g + DriveGain * steady;
            float gm = target.magnitude;
            float lambda = (1f - coupling * ra) * invIa + (1f + coupling * rb) * invIb;
            if (gm * a.radius < MinRollingSpeed || !(lambda > 0f)) continue;   // negligible rolling: left alone (header)
            float kImpulse = Mathf.Min(mu * rStar * c.impulse, gm / lambda);
            if (!(kImpulse > 0f)) continue;
            Vector3 e = target / gm;
            Vector3 K = -kImpulse * e;
            Vector3 P = coupling * Vector3.Cross(K, n);
            a.v += P * invMa;
            a.w += (K + Vector3.Cross(rA, P)) * invIa;
            a.dirty = true;
            if (!wall)
            {
                b.v -= P * invMb;
                b.w += (-K - Vector3.Cross(rB, P)) * invIb;
                b.dirty = true;
            }
        }
        // What the whole sweep left at each contact: the next step's drive is measured from here, so it
        // holds only what the engine did, not this script's own impulses at the grain's other contacts
        foreach (Solved sv in solved)
        {
            RollMemo memo = new RollMemo();
            memo.after = sv.sign * RollingVelocity(sv);
            memo.drive = sv.sign * sv.drive;
            rollingAfterNext[sv.key] = memo;
        }
        solved.Clear();
        Dictionary<long, RollMemo> swap = rollingAfter; rollingAfter = rollingAfterNext; rollingAfterNext = swap;
    }

    struct Solved
    {
        public long key;
        public GrainRec a, b;          // b null: a wall, moving at vb, wb
        public Vector3 n, rA, rB, vb, wb, drive;
        public float coupling, sign;
    }
    readonly List<Solved> solved = new List<Solved>();

    // g of ApplyRolling, from the velocities as they are now
    static Vector3 RollingVelocity(Solved sv)
    {
        GrainRec a = sv.a;
        Vector3 vb = sv.b != null ? sv.b.v : sv.vb, wb = sv.b != null ? sv.b.w : sv.wb;
        Vector3 slip = (a.v + Vector3.Cross(a.w, sv.rA)) - (vb + Vector3.Cross(wb, sv.rB));
        Vector3 g = a.w - wb + sv.coupling * Vector3.Cross(sv.n, slip);
        return g - Vector3.Dot(g, sv.n) * sv.n;
    }

    //===================================================================
    // Cohesion: hierarchical grid. Level L has cells of side cell0 x 2^L, cell0 = 2 r_min + delta; a
    // grain sits at the lowest level whose cell is at least 2 r + delta, so every grain within reach of
    // a grain of level L at level L or above lies in the cells its box of half-width r + (cell - delta)/2
    // + delta touches (at most 3 per axis). Each grain looks at its own level and the coarser ones; a pair
    // on the same level is taken once.
    GrainRec[] gr = new GrainRec[0];
    int[] cellX = new int[0], cellY = new int[0], cellZ = new int[0], bucketOf = new int[0], order = new int[0], bucketStart = new int[0];
    int[] fill = new int[0];
    int buckets = 0;

    static int Hash(int level, int x, int y, int z)
    {
        unchecked { return (x * 73856093) ^ (y * 19349663) ^ (z * 83492791) ^ (level * 1000003); }
    }

    int ApplyCohesion(float dt)
    {
        float delta = CohesionRange;
        // Grains in the scene
        int n = 0;
        foreach (GrainRec r in recs) if (r.active && r.radius > 0f) n++;
        if (gr.Length < n)
        {
            int size = Mathf.Max(n, 2 * gr.Length);
            gr = new GrainRec[size]; cellX = new int[size]; cellY = new int[size]; cellZ = new int[size]; bucketOf = new int[size]; order = new int[size];
        }
        n = 0;
        float rMin = float.PositiveInfinity;
        foreach (GrainRec r in recs)
        {
            if (!r.active || r.radius <= 0f) continue;
            gr[n++] = r;
            if (r.radius < rMin) rMin = r.radius;
        }
        int pairs = 0;
        if (n > 1)
        {
            float cell0 = 2f * rMin + delta;
            int maxLevel = 0;
            bool[] present = new bool[32];
            for (int i = 0; i < n; i++)
            {
                int level = 0;
                float need = 2f * gr[i].radius + delta;
                while (cell0 * (1 << level) < need && level < 30) level++;
                gr[i].level = level;
                present[level] = true;
                if (level > maxLevel) maxLevel = level;
                float cs = cell0 * (1 << level);
                cellX[i] = Mathf.FloorToInt(gr[i].pos.x / cs);
                cellY[i] = Mathf.FloorToInt(gr[i].pos.y / cs);
                cellZ[i] = Mathf.FloorToInt(gr[i].pos.z / cs);
            }
            int want = 1;
            while (want < 2 * n) want <<= 1;
            if (buckets != want) { buckets = want; bucketStart = new int[want + 1]; }
            Array.Clear(bucketStart, 0, buckets + 1);
            for (int i = 0; i < n; i++)
            {
                bucketOf[i] = Hash(gr[i].level, cellX[i], cellY[i], cellZ[i]) & (buckets - 1);
                bucketStart[bucketOf[i] + 1]++;
            }
            for (int bkt = 0; bkt < buckets; bkt++) bucketStart[bkt + 1] += bucketStart[bkt];
            if (fill.Length != bucketStart.Length) fill = new int[bucketStart.Length];
            Array.Copy(bucketStart, fill, bucketStart.Length);
            for (int i = 0; i < n; i++) order[fill[bucketOf[i]]++] = i;

            for (int i = 0; i < n; i++)
            {
                GrainRec a = gr[i];
                for (int level = a.level; level <= maxLevel; level++)
                {
                    if (!present[level]) continue;
                    float cs = cell0 * (1 << level);
                    float reach = a.radius + (cs - delta) / 2f + delta;
                    int x0 = Mathf.FloorToInt((a.pos.x - reach) / cs), x1 = Mathf.FloorToInt((a.pos.x + reach) / cs);
                    int y0 = Mathf.FloorToInt((a.pos.y - reach) / cs), y1 = Mathf.FloorToInt((a.pos.y + reach) / cs);
                    int z0 = Mathf.FloorToInt((a.pos.z - reach) / cs), z1 = Mathf.FloorToInt((a.pos.z + reach) / cs);
                    for (int cx = x0; cx <= x1; cx++)
                        for (int cy = y0; cy <= y1; cy++)
                            for (int cz = z0; cz <= z1; cz++)
                            {
                                int bkt = Hash(level, cx, cy, cz) & (buckets - 1);
                                for (int e = bucketStart[bkt]; e < bucketStart[bkt + 1]; e++)
                                {
                                    int j = order[e];
                                    if (j == i) continue;
                                    GrainRec b = gr[j];
                                    if (b.level != level || cellX[j] != cx || cellY[j] != cy || cellZ[j] != cz) continue;
                                    if (level == a.level && j < i) continue;
                                    if (PairForce(a, b, delta, dt)) pairs++;
                                }
                            }
                }
            }
        }
        WallForces(n, delta, dt);
        return pairs;
    }

    // Cohesive force over the gap h, divided by the reduced radius: C for h <= 0, falling linearly to 0 at h = delta
    static float ForcePerRadius(float h, float delta)
    {
        if (h >= delta) return 0f;
        if (h <= 0f) return Cohesion;
        return Cohesion * (1f - h / delta);
    }

    // Potential energy of that force (0 at h >= delta), per reduced radius
    static double EnergyPerRadius(float h, float delta)
    {
        if (h >= delta) return 0.0;
        if (h >= 0f) return -Cohesion * (double)(delta - h) * (delta - h) / (2.0 * delta);
        return -Cohesion * (delta / 2.0 - (double)h);
    }

    bool PairForce(GrainRec a, GrainRec b, float delta, float dt)
    {
        if (!a.dynamic && !b.dynamic) return false;
        Vector3 d = b.pos - a.pos;
        float reach = a.radius + b.radius + delta;
        float d2 = d.sqrMagnitude;
        if (d2 >= reach * reach) return false;
        float dist = Mathf.Sqrt(d2);
        if (dist <= 1e-9f) return false;
        float h = dist - a.radius - b.radius;
        float rStar = a.radius * b.radius / (a.radius + b.radius);
        float f = ForcePerRadius(h, delta) * rStar;
        if (f <= 0f) return false;
        Vector3 dir = d / dist;                  // from a to b
        if (a.dynamic) { a.v += dir * (f * dt / a.mass); a.dirty = true; }
        if (b.dynamic) { b.v -= dir * (f * dt / b.mass); b.dirty = true; }
        return true;
    }

    // Floor, wall below the rim, and the closed lid: R* = R
    void WallForces(int n, float delta, float dt)
    {
        bool cyl; float floor, rim, wallR, lidUnder; Vector2 axis; Vector4 box; bool lid;
        if (!Containment.Surfaces(out cyl, out floor, out rim, out axis, out wallR, out box, out lid, out lidUnder)) return;
        Vector3 cpos = containerBody.position; Quaternion crot = containerBody.rotation; Quaternion inv = Quaternion.Inverse(crot);
        for (int i = 0; i < n; i++)
        {
            GrainRec a = gr[i];
            if (!a.dynamic) continue;
            Vector3 q = inv * (a.pos - cpos);
            float r = a.radius;
            Vector3 pull = Vector3.zero;          // container frame, force / dt-free
            pull += Vector3.down * ForcePerRadius(q.y - floor - r, delta);
            if (lid && q.y < lidUnder) pull += Vector3.up * ForcePerRadius(lidUnder - q.y - r, delta);
            if (q.y <= rim)
            {
                if (cyl)
                {
                    float dx = q.x - axis.x, dz = q.z - axis.y;
                    float rho = Mathf.Sqrt(dx * dx + dz * dz);
                    if (rho > 1e-9f) pull += new Vector3(dx / rho, 0, dz / rho) * ForcePerRadius(wallR - rho - r, delta);
                }
                else
                {
                    pull += Vector3.left * ForcePerRadius(q.x - box.x - r, delta);
                    pull += Vector3.right * ForcePerRadius(box.y - q.x - r, delta);
                    pull += Vector3.back * ForcePerRadius(q.z - box.z - r, delta);
                    pull += Vector3.forward * ForcePerRadius(box.w - q.z - r, delta);
                }
            }
            if (pull == Vector3.zero) continue;
            a.v += crot * pull * (r * dt / a.mass);
            a.dirty = true;
        }
    }

    //===================================================================
    // -contactDiag
    void Diagnostic()
    {
        double ke = 0, keRot = 0, peGrav = 0, peCoh = 0;
        int n = 0;
        Vector3 gvec = Physics.gravity;
        float delta = CohesionRange;
        foreach (GrainRec r in recs)
        {
            if (!r.active) continue;
            n++;
            Rigidbody b = r.body;
            Vector3 v = b.velocity, w = b.angularVelocity;
            ke += 0.5 * b.mass * v.sqrMagnitude;
            Vector3 wl = Quaternion.Inverse(b.rotation * b.inertiaTensorRotation) * w;
            Vector3 I = b.inertiaTensor;
            keRot += 0.5 * (I.x * wl.x * wl.x + I.y * wl.y * wl.y + I.z * wl.z * wl.z);
            peGrav -= b.mass * (double)Vector3.Dot(gvec, b.position);
        }
        if (Cohesion > 0f)
        {
            // All pairs for a small pack, else skipped (the energy line is for few-grain tests)
            if (n <= 200)
            {
                for (int i = 0; i < recs.Count; i++)
                {
                    GrainRec a = recs[i];
                    if (!a.active) continue;
                    for (int j = i + 1; j < recs.Count; j++)
                    {
                        GrainRec b = recs[j];
                        if (!b.active) continue;
                        float h = (b.body.position - a.body.position).magnitude - a.radius - b.radius;
                        peCoh += EnergyPerRadius(h, delta) * (a.radius * b.radius / (a.radius + b.radius));
                    }
                }
            }
            bool cyl; float floor, rim, wallR, lidUnder; Vector2 axis; Vector4 box; bool lid;
            if (Containment.Surfaces(out cyl, out floor, out rim, out axis, out wallR, out box, out lid, out lidUnder))
            {
                Quaternion inv = Quaternion.Inverse(containerBody.rotation);
                foreach (GrainRec a in recs)
                {
                    if (!a.active) continue;
                    Vector3 q = inv * (a.body.position - containerBody.position);
                    float r = a.radius;
                    double e = EnergyPerRadius(q.y - floor - r, delta);
                    if (lid && q.y < lidUnder) e += EnergyPerRadius(lidUnder - q.y - r, delta);
                    if (q.y <= rim)
                    {
                        if (cyl) e += EnergyPerRadius(wallR - Mathf.Sqrt((q.x - axis.x) * (q.x - axis.x) + (q.z - axis.y) * (q.z - axis.y)) - r, delta);
                        else e += EnergyPerRadius(q.x - box.x - r, delta) + EnergyPerRadius(box.y - q.x - r, delta)
                                  + EnergyPerRadius(q.z - box.z - r, delta) + EnergyPerRadius(box.w - q.z - r, delta);
                    }
                    peCoh += e * r;
                }
            }
        }
        Debug.Log("CONTACT t=" + RunState.Seconds(RunState.SimTime) + " phase=" + RunState.Phase + " grains=" + n
                  + " ke=" + ke.ToString("R", CultureInfo.InvariantCulture) + " ke_rot=" + keRot.ToString("R", CultureInfo.InvariantCulture)
                  + " pe_cohesion=" + peCoh.ToString("R", CultureInfo.InvariantCulture) + " pe_gravity=" + peGrav.ToString("R", CultureInfo.InvariantCulture)
                  + " contacts=" + contacts.Count);
        if (n <= 20)
        {
            Vector3 cpos = containerBody.position; Quaternion inv = Quaternion.Inverse(containerBody.rotation);
            bool cyl; float floor, rim, wallR, lidUnder; Vector2 axis; Vector4 box; bool lid;
            Containment.Surfaces(out cyl, out floor, out rim, out axis, out wallR, out box, out lid, out lidUnder);
            float cx = cyl ? axis.x : (box.x + box.y) / 2f, cz = cyl ? axis.y : (box.z + box.w) / 2f;
            foreach (GrainRec r in recs)
            {
                if (!r.active) continue;
                Vector3 q = inv * (r.body.position - cpos);
                Vector3 v = inv * r.body.velocity, w = inv * r.body.angularVelocity;
                Debug.Log("CONTACTGRAIN t=" + RunState.Seconds(RunState.SimTime) + " name=" + r.grain.name
                          + " x=" + Num(q.x - cx) + " y=" + Num(q.y - floor) + " z=" + Num(q.z - cz)
                          + " vx=" + Num(v.x) + " vy=" + Num(v.y) + " vz=" + Num(v.z)
                          + " wx=" + Num(w.x) + " wy=" + Num(w.y) + " wz=" + Num(w.z) + " sleeping=" + (r.body.IsSleeping() ? 1 : 0));
            }
        }
    }

    //===================================================================
    // One line with what this script cost, at each save
    public static void LogCost()
    {
        if (instance == null) return;
        ContactPhysics c = instance;
        double f = 1000.0 / System.Diagnostics.Stopwatch.Frequency;
        Debug.Log("CONTACT cost steps=" + c.steps + " rolling_ms=" + (c.rollingTicks * f).ToString("0.#", CultureInfo.InvariantCulture)
                  + " cohesion_ms=" + (c.cohesionTicks * f).ToString("0.#", CultureInfo.InvariantCulture)
                  + " callbacks_ms=" + (callbackTicks * f).ToString("0.#", CultureInfo.InvariantCulture)
                  + " contacts_per_step=" + (c.steps > 0 ? (c.contactSum / (double)c.steps).ToString("0.#", CultureInfo.InvariantCulture) : "0")
                  + " cohesion_pairs_per_step=" + (c.steps > 0 ? (c.pairSum / (double)c.steps).ToString("0.#", CultureInfo.InvariantCulture) : "0"));
    }

    static string Num(float v) { return v.ToString("R", CultureInfo.InvariantCulture); }
}

// The test options of every script, for RunInfo.json's "test_options" (docs/FANG_LAB_SPEC.md,
// section 5): each one in force, with its value, in command-line order; [] in a normal run.
public static class TestOptions
{
    static readonly string[] WithValue = { "-wallDiag", "-launchGrain", "-gravity", "-placeGrains", "-contactDiag", "-rollingDrive", "-maxStepRatio" };
    static readonly string[] WithoutValue = { "-containmentOff" };

    public static string Json()
    {
        string[] args = Environment.GetCommandLineArgs();
        if (Array.IndexOf(args, "-testOptions") < 0) return "[]";
        List<string> active = new List<string>();
        for (int i = 0; i < args.Length; i++)
        {
            string a = args[i];
            if (Array.IndexOf(WithoutValue, a) >= 0) active.Add(a);
            else if (Array.IndexOf(WithValue, a) >= 0 && i + 1 < args.Length) active.Add(a + " " + args[i + 1]);
        }
        System.Text.StringBuilder json = new System.Text.StringBuilder("[");
        for (int i = 0; i < active.Count; i++)
        {
            if (i > 0) json.Append(", ");
            json.Append('"');
            foreach (char ch in active[i])
            {
                if (ch == '"' || ch == '\\') json.Append('\\').Append(ch);
                else if (ch < ' ') json.Append("\\u").Append(((int)ch).ToString("x4"));
                else json.Append(ch);
            }
            json.Append('"');
        }
        return json.Append(']').ToString();
    }
}
