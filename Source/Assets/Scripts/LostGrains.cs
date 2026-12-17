using UnityEngine;
using System.Collections.Generic;
using System.Globalization;

// Lost grains (docs/FANG_LAB_SPEC.md, sections 3 and 5).
//
// The space grains can occupy is the container's inside, extended straight up above the rim (grains
// are spawned above it). A grain leaves that space when its centre crosses the side wall, the floor,
// or the line of the wall above the rim ("top"). Crossing is not yet loss: a grain that pokes into the
// wall and comes back is kept. The grain is lost once its centre has stayed past the container's outer
// surface (outside the wall below the rim, or below the underside of the bottom) for ConfirmSteps
// physics steps over at least ConfirmFrames frames, or when it reaches y < -20. Above the rim a grain is
// never lost through the side: it is lost when it falls past the outer wall below the rim, or at the
// save. Then it is logged once, with the point where it first left, taken out of the pack and
// destroyed, so a lost grain is never in Results.dat.
//
// One watcher checks every grain once per physics step, in the container's own frame, so a moving or
// shaken container is handled. Hidden grains (a bed that disappeared, a grain that disappeared at the
// bottom) are not checked: an inactive Rigidbody reports position (0, 0, 0).
//
// Just before a save, FinalPass() loses every grain whose centre is outside the space grains can occupy
// at that moment (below the floor, outside the inner wall, or on or beyond the rim), so the saved pack
// holds only grains inside the container or falling into it.
public class LostGrains : MonoBehaviour
{
    public const float DestroyBelowY = -20f;   // world y below which a grain is gone for good (1.3 rule)

    // A shaken container gets a new pose every frame, and that pose can put a grain that is really
    // inside (or one falling past the rim) outside the outer surface for one frame: 1 to 5 physics steps.
    // A grain that has really escaped falls from the floor level or higher to y = -20, which takes over
    // 2 simulated seconds (200 steps at dt 0.01), so waiting 10 steps over 3 frames (0.1 s, three
    // different container poses) delays the LOST line a little and never misses a grain.
    const int ConfirmSteps = 10;
    const int ConfirmFrames = 3;

    enum State : byte { Unseen, Inside, Out }

    class Tracked
    {
        public GrainOperations grain;
        public Rigidbody body;
        public State state;
        public Vector3 previousLocal;      // container frame, last step
        // Where and how the grain first left, kept until it comes back or is lost
        public Vector3 exitWorld;
        public string exitRoute;
        public string exitPhase;
        // Consecutive steps, and the frames they span, with the centre past the outer surface
        public int outsideSteps, outsideFrames, lastOutsideFrame;
    }

    static readonly List<Tracked> tracked = new List<Tracked>();
    static readonly Dictionary<GrainOperations, Tracked> byGrain = new Dictionary<GrainOperations, Tracked>();
    static LostGrains watcher;

    // Counts for RunInfo.json
    public static int Count { get { return wall + floor + top + unknown; } }
    static int wall, floor, top, unknown;

    // Container geometry in the container's local frame (before its scale)
    Transform container;
    bool isCylinder;
    float innerRadius, outerRadius;        // cylinder
    Vector2 innerHalf, outerHalf;          // box, x and z
    float rimY, underFloorY;               // floor is local y = 0

    //===================================================================
    // Called by every grain when it is created
    public static void Register(GrainOperations grain)
    {
        if (watcher == null)
        {
            GameObject go = new GameObject("LostGrainWatcher");
            watcher = go.AddComponent<LostGrains>();
        }
        if (byGrain.ContainsKey(grain)) return;
        Tracked t = new Tracked();
        t.grain = grain;
        t.body = grain.GetComponent<Rigidbody>();
        t.state = State.Unseen;
        tracked.Add(t);
        byGrain.Add(grain, t);
    }

    //===================================================================
    // Called by a grain that is about to be destroyed below y = -20
    public static void DestroyedBelow(GrainOperations grain)
    {
        Tracked t;
        if (byGrain.TryGetValue(grain, out t) == false) return;
        if (t.state != State.Out)
        {
            // Never seen leaving (it was below the floor before its first check): route unknown
            t.exitWorld = grain.transform.position;
            t.exitRoute = "unknown";
            t.exitPhase = RunState.Phase;
        }
        Lose(t);
    }

    //===================================================================
    bool FindContainer()
    {
        if (container != null) return true;
        GameObject c = GameObject.FindWithTag("Container");
        if (c == null) return false;
        CylinderOperations cylinder = c.GetComponent<CylinderOperations>();
        BoxOperations box = c.GetComponent<BoxOperations>();
        if (cylinder != null)
        {
            isCylinder = true;
            innerRadius = cylinder.InnerDiameter / 2f;
            outerRadius = innerRadius + cylinder.WallWidth;
            rimY = cylinder.height;
            underFloorY = -cylinder.WallWidth;
        }
        else if (box != null)
        {
            isCylinder = false;
            innerHalf = new Vector2(box.InnerSize.x / 2f, box.InnerSize.z / 2f);
            outerHalf = innerHalf + new Vector2(box.WallWidth.x, box.WallWidth.z);
            rimY = box.InnerSize.y;
            underFloorY = -box.WallWidth.y;
        }
        else return false;
        container = c.transform;
        return true;
    }

    // Outside the side wall's inner face (cylinder: ellipse in the local frame)
    bool PastInnerSide(Vector3 p)
    {
        if (isCylinder) return p.x * p.x + p.z * p.z > innerRadius * innerRadius;
        return Mathf.Abs(p.x) > innerHalf.x || Mathf.Abs(p.z) > innerHalf.y;
    }

    // Outside the container's outer surface: the grain is clear of the container. Above the rim the
    // side does not count (a grain there may still fall in).
    bool PastOuterSurface(Vector3 p)
    {
        if (p.y < underFloorY) return true;
        if (p.y > rimY) return false;
        if (isCylinder) return p.x * p.x + p.z * p.z > outerRadius * outerRadius;
        return Mathf.Abs(p.x) > outerHalf.x || Mathf.Abs(p.z) > outerHalf.y;
    }

    //===================================================================
    void FixedUpdate()
    {
        if (FindContainer() == false) return;
        Matrix4x4 toLocal = container.worldToLocalMatrix;

        for (int i = tracked.Count - 1; i >= 0; i--)
        {
            Tracked t = tracked[i];
            if (t.grain == null) { Forget(i); continue; }      // destroyed by something else
            if (t.grain.gameObject.activeInHierarchy == false)
            {
                // Hidden: its body reports (0, 0, 0). Seen afresh if it ever shows again.
                if (t.state == State.Inside) t.state = State.Unseen;
                t.outsideSteps = 0;
                continue;
            }
            if (t.body.isKinematic) { continue; }               // cemented beds move with their bed

            Vector3 world = t.body.position;
            Vector3 local = toLocal.MultiplyPoint3x4(world);
            bool outside = local.y < 0f || PastInnerSide(local);

            switch (t.state)
            {
                case State.Unseen:
                    if (outside)
                    {
                        // Created outside the space grains can occupy
                        t.exitWorld = world; t.exitRoute = "unknown"; t.exitPhase = RunState.Phase;
                        t.state = State.Out;
                    }
                    else t.state = State.Inside;
                    break;
                case State.Inside:
                    if (outside)
                    {
                        RecordExit(t, t.previousLocal, local);
                        t.state = State.Out;
                    }
                    break;
                case State.Out:
                    if (outside == false) t.state = State.Inside;   // came back: not lost
                    break;
            }

            if (t.state == State.Out && PastOuterSurface(local) && PastOuterSurface(Untilted(world)))
            {
                if (t.outsideSteps == 0 || t.lastOutsideFrame != Time.frameCount) t.outsideFrames++;
                t.outsideSteps++;
                t.lastOutsideFrame = Time.frameCount;
                if (t.outsideSteps >= ConfirmSteps && t.outsideFrames >= ConfirmFrames) { Lose(t); Forget(i); continue; }
            }
            else { t.outsideSteps = 0; t.outsideFrames = 0; }
            t.previousLocal = local;
        }
    }

    //===================================================================
    // The point where the centre crossed the boundary, and which boundary it was
    void RecordExit(Tracked t, Vector3 from, Vector3 to)
    {
        float tWall = 2f, tFloor = 2f;
        if (to.y < 0f && from.y >= 0f) tFloor = from.y / (from.y - to.y);
        if (PastInnerSide(to) && PastInnerSide(from) == false)
        {
            // Bisection along the step: cheap, and only done once per exit
            float lo = 0f, hi = 1f;
            for (int k = 0; k < 20; k++)
            {
                float mid = 0.5f * (lo + hi);
                if (PastInnerSide(Vector3.Lerp(from, to, mid))) hi = mid; else lo = mid;
            }
            tWall = hi;
        }

        Vector3 crossing;
        if (tWall <= 1f && tWall <= tFloor)
        {
            crossing = Vector3.Lerp(from, to, tWall);
            t.exitRoute = crossing.y > rimY ? "top" : "wall";
        }
        else if (tFloor <= 1f)
        {
            crossing = Vector3.Lerp(from, to, tFloor);
            t.exitRoute = "floor";
        }
        else
        {
            crossing = to;
            t.exitRoute = "unknown";
        }
        t.exitWorld = container.TransformPoint(crossing);
        t.exitPhase = RunState.Phase;
    }

    //===================================================================
    static void Lose(Tracked t)
    {
        switch (t.exitRoute)
        {
            case "wall": wall++; break;
            case "floor": floor++; break;
            case "top": top++; break;
            default: unknown++; break;
        }
        GameObject g = t.grain.gameObject;
        Vector3 p = t.exitWorld;
        Debug.Log("PARTICULA LOST name=" + g.name
                  + " d=" + Num(g.transform.localScale.x)
                  + " x=" + Num(p.x) + " y=" + Num(p.z) + " z=" + Num(p.y)
                  + " exit=" + t.exitRoute + " phase=" + t.exitPhase);
        // Out of the pack now (Results.dat is written from the grain groups' children), destroyed later
        g.transform.SetParent(null);
        g.SetActive(false);
        Destroy(g);
        byGrain.Remove(t.grain);
    }

    //===================================================================
    // Called just before a save: every grain whose centre is outside the space grains can occupy now is
    // lost (below the floor: floor; outside the inner wall below the rim: wall; outside the inner wall
    // above the rim, which includes grains resting on top of the wall: top). Grains inside the container,
    // or above it and inside the line of the wall, stay; so do hidden grains.
    public static void FinalPass()
    {
        if (watcher == null || watcher.FindContainer() == false) return;
        Matrix4x4 toLocal = watcher.container.worldToLocalMatrix;
        for (int i = tracked.Count - 1; i >= 0; i--)
        {
            Tracked t = tracked[i];
            if (t.grain == null) { watcher.Forget(i); continue; }
            if (t.grain.gameObject.activeInHierarchy == false) continue;
            Vector3 world = t.grain.transform.position;          // what Results.dat would hold
            Vector3 local = toLocal.MultiplyPoint3x4(world);
            string route;
            if (local.y < 0f) route = "floor";
            else if (local.y <= watcher.rimY) { if (watcher.PastInnerSide(local)) route = "wall"; else continue; }
            else if (watcher.PastRimLine(world)) route = "top";
            else continue;
            if (t.state == State.Inside && t.body.isKinematic == false)
            {
                // Left after the last check (in the physics steps since): where it crossed, on that step
                watcher.RecordExit(t, t.previousLocal, local);
                t.exitRoute = route;
            }
            else if (t.state != State.Out)
            {
                // Never checked (cemented, or new): where it is now
                t.exitWorld = world; t.exitRoute = route; t.exitPhase = RunState.Phase;
            }
            Lose(t);
            watcher.Forget(i);
        }
    }

    // The container frame without its tilt: its position and scale only. Rotational shaking sets a new
    // random tilt (about the upright pose) every frame, so a grain beside a tilted wall can be outside it
    // in one pose and inside it in the next. A grain is lost only when it is past the outer surface both
    // in the current pose and in the upright one.
    Vector3 Untilted(Vector3 world)
    {
        Vector3 offset = world - container.position;
        Vector3 scale = container.localScale;
        return new Vector3(offset.x / scale.x, offset.y / scale.y, offset.z / scale.z);
    }

    // Above the rim: outside the line of the wall, taken straight up (world vertical) from the rim. In a
    // tilted container the tilted column would put grains falling well above the rim outside it.
    bool PastRimLine(Vector3 world)
    {
        Vector3 offset = world - container.TransformPoint(new Vector3(0f, rimY, 0f));
        offset.y = 0f;
        Vector3 local = container.InverseTransformVector(offset);
        local.y = 0f;
        return PastInnerSide(local);
    }

    void Forget(int i)
    {
        Tracked t = tracked[i];
        if (t.grain != null) byGrain.Remove(t.grain);
        int last = tracked.Count - 1;
        tracked[i] = tracked[last];
        tracked.RemoveAt(last);
    }

    static string Num(float v)
    {
        return v.ToString("R", CultureInfo.InvariantCulture);
    }

    //===================================================================
    // RunInfo.json "lost" object
    public static string CountsJson()
    {
        return "{\"wall\": " + wall + ", \"floor\": " + floor + ", \"top\": " + top + ", \"unknown\": " + unknown + "}";
    }
}
