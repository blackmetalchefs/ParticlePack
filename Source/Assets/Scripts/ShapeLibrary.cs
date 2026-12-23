using UnityEngine;
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using MIConvexHull;

// Irregular grains: the Polyhedron and Clump types (docs/FANG_LAB_SPEC.md, section 9.3).
//
// Each grain group of these types gets a library of distinct shapes, made once at the start from the
// group's Parameters string and the run's seed (so the same seed gives the same shapes), and each grain
// picks one of them. A shape is stored at unit size: its volume is pi / 6, the volume of a sphere of
// diameter 1, with its centroid at the origin. A grain is the shape scaled by the PSD diameter, so the
// PSD diameter is the diameter of the sphere of equal volume and the grain's volume is pi d^3 / 6.
//
// No prefab is needed (the project's prefabs are binary and cannot be edited outside the editor): each
// library shape is a GameObject built in code (MeshFilter, MeshRenderer, Rigidbody and colliders, with
// the Sphere prefab's material, layer and Rigidbody settings) under one inactive holder, so it never
// takes part in the simulation; Instantiate copies it into the scene like a prefab.
//
//   Polyhedron: the convex hull of points on an ellipsoid, one convex MeshCollider. Few points make a
//               sharp, angular grain, many a nearly round one. Or the convex hull of the points of a file.
//   Clump:      overlapping spheres as one rigid body, one SphereCollider each. A core sphere with
//               satellites from the settings, or the spheres of a file (x,y,z,r per line, as the CLUMP
//               and multisphere tools write them). Mass and inertia are those of the union of the spheres
//               (the engine would count overlaps twice), computed once per shape.
//
// Shapes.json (written beside Results.dat) describes every shape and which shape each grain uses.
public class ShapeLibrary
{
    public const float UnitVolume = Mathf.PI / 6f;

    // ---------------------------------------------------------------- one shape
    public class Shape
    {
        public int id;                       // index in Shapes.json
        public string type;                  // Sphere, Polyhedron, Clump, or another type name (not described)
        public string group;                 // B<bed>-G<group>
        public string source;                // "settings" or the file it was read from
        public Vector3[] vertices;           // Polyhedron: hull vertices (unit size, centroid at 0)
        public int[] triangles;              // Polyhedron: outward triangles (Unity winding)
        public Vector4[] spheres;            // Clump: x, y, z, r (unit size, centroid at 0)
        public double volumeRelError;        // Clump: estimated relative error of the union volume
        public Vector3 inertia;              // Clump: principal moments per unit mass at unit size
        public Quaternion inertiaRotation = Quaternion.identity;
        public double[,] second;             // Clump: central second moments per unit volume (int x_i x_j dV / V)
        public float innerRadius;            // largest sphere about the centroid inside the shape (lower bound)
        public float outerRadius;            // farthest point of the shape from the centroid
        public double sphericity = 1;        // Polyhedron: pi^(1/3) (6 V)^(2/3) / area
        public double hullVolume;            // Polyhedron: volume of the hull of the points as given (before scaling to unit volume)
        public Vector2 aspect = Vector2.one; // L/I and I/S of the ellipsoid with the same second moments
        public GameObject template;
    }

    static readonly List<Shape> shapes = new List<Shape>();
    static readonly Dictionary<string, int> groupShape = new Dictionary<string, int>();   // plain types
    static readonly List<KeyValuePair<string, int>> grainShape = new List<KeyValuePair<string, int>>();
    static bool anyIrregular = false;
    static GameObject holder;

    public List<Shape> library = new List<Shape>();
    System.Random pick;

    // ---------------------------------------------------------------- parameters
    // PhysX takes a convex collider of at most 255 polygons; a hull of n corners in general position
    // has 2 n - 4 triangles, so 129 corners is the most that always fits (above it Unity silently uses a
    // partial hull that differs from Shapes.json)
    public const int MaxCorners = 129;
    public const int MaxFaces = 255;
    public const int MaxShapes = 200;
    static readonly string[] PolyhedronNames = { "Corners", "Elongation", "Flatness", "Variation", "Shapes", "File" };
    static readonly string[] ClumpNames = { "Spheres", "Spread", "SizeRatio", "Variation", "Shapes", "File" };

    // "Name = value, Name = value": every name must be one of the type's, each at most once
    static Dictionary<string, string> ParseSettings(string text, string[] allowed, string where)
    {
        Dictionary<string, string> values = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        if (text == null) return values;
        foreach (string raw in text.Split(','))
        {
            string part = raw.Trim();
            if (part.Length == 0) continue;
            int eq = part.IndexOf('=');
            if (eq <= 0) throw new ParameterException(where + ": '" + part + "' is not 'Name = value'");
            string name = part.Substring(0, eq).Trim();
            string value = part.Substring(eq + 1).Trim();
            string known = allowed.FirstOrDefault(a => string.Equals(a, name, StringComparison.OrdinalIgnoreCase));
            if (known == null)
                throw new ParameterException(where + ": unknown setting '" + name + "'; this type takes " + string.Join(", ", allowed));
            if (values.ContainsKey(known)) throw new ParameterException(where + ": setting '" + known + "' is given twice");
            values[known] = value;
        }
        return values;
    }

    static float Number(Dictionary<string, string> v, string name, float fallback, float min, float max, string where)
    {
        string text;
        if (v.TryGetValue(name, out text) == false) return fallback;
        float x;
        if (float.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out x) == false || float.IsNaN(x) || float.IsInfinity(x))
            throw new ParameterException(where + ": " + name + " = '" + text + "' is not a number");
        if (x < min || x > max)
            throw new ParameterException(where + ": " + name + " = " + text + " is outside [" + Num(min) + ", " + Num(max) + "]");
        return x;
    }

    static int Whole(Dictionary<string, string> v, string name, int fallback, int min, int max, string where)
    {
        string text;
        if (v.TryGetValue(name, out text) == false) return fallback;
        int x;
        if (int.TryParse(text, NumberStyles.Integer, CultureInfo.InvariantCulture, out x) == false)
            throw new ParameterException(where + ": " + name + " = '" + text + "' is not a whole number");
        if (x < min || x > max)
            throw new ParameterException(where + ": " + name + " = " + text + " is outside [" + min + ", " + max + "]");
        return x;
    }

    // ---------------------------------------------------------------- building a group's library
    public static ShapeLibrary Build(Grain grain, string projectFolder)
    {
        string where = "Bed " + (grain.bedNumber + 1) + " Grain " + (grain.grainGroupNumber + 1) + " Parameters";
        string group = "B" + (grain.bedNumber + 1) + "-G" + (grain.grainGroupNumber + 1);
        bool poly = grain.Type == Grain.GrainType.Polyhedron;
        Dictionary<string, string> v = ParseSettings(grain.parameters, poly ? PolyhedronNames : ClumpNames, where);

        // A SphereCollider is scaled by the largest axis of its transform, so a stretched clump would
        // collide as a clump scaled by that axis while its volume and mass follow all three: refused
        Vector3 gs = grain.scale;
        if (!poly && (Mathf.Abs(gs.x - gs.y) > 1e-6f * Mathf.Abs(gs.x) || Mathf.Abs(gs.x - gs.z) > 1e-6f * Mathf.Abs(gs.x)))
            throw new ParameterException("Bed " + (grain.bedNumber + 1) + " Grain " + (grain.grainGroupNumber + 1) + " Scale = [" + Num(gs.x) + " " + Num(gs.y) + " " + Num(gs.z)
                + "]: a Clump takes only a uniform scale (the physics engine scales each sphere by the largest axis); use Spread and SizeRatio or a clump file for an elongated clump, or a Polyhedron");
        Debug.Log("SHAPES building group=" + group + " type=" + grain.Type + " ...");
        System.Diagnostics.Stopwatch clock = System.Diagnostics.Stopwatch.StartNew();

        // One stream per group, from the run's seed: the same seed gives the same library, and the grain
        // sizes (UnityEngine.Random, Rock.cs) are not touched, so a run of spheres with the same seed
        // gets the same sizes in the same order.
        System.Random rng = new System.Random(Mix(Rock.seed, grain.bedNumber, grain.grainGroupNumber, 1));
        ShapeLibrary lib = new ShapeLibrary();
        lib.pick = new System.Random(Mix(Rock.seed, grain.bedNumber, grain.grainGroupNumber, 2));

        if (v.ContainsKey("File"))
        {
            foreach (string other in v.Keys)
                if (other != "File" && other != "Shapes" && other != "Variation")
                    throw new ParameterException(where + ": File = ... gives the shapes; leave out " + other);
            if (v.ContainsKey("Shapes")) throw new ParameterException(where + ": File = ... gives the shapes; leave out Shapes (one shape per file, files separated by ';')");
            if (v.ContainsKey("Variation")) throw new ParameterException(where + ": File = ... gives the shapes; leave out Variation");
            string[] names = v["File"].Split(';');
            if (names.Length > MaxShapes)
                throw new ParameterException(where + ": File = ... names " + names.Length + " files; at most " + MaxShapes + " shapes per group");
            foreach (string name in names)
            {
                CheckClock(where);
                string file = CheckedFile(name.Trim(), projectFolder, where);
                Shape s = poly ? PolyhedronFromPoints(ReadPoints(file, where), where + " (" + name.Trim() + ")")
                               : ClumpFromSpheres(ReadSpheres(file, where), where + " (" + name.Trim() + ")");
                s.source = name.Trim();
                lib.Add(s, group);
            }
        }
        else if (poly)
        {
            int corners = Whole(v, "Corners", 20, 4, MaxCorners, where);
            float elong = Number(v, "Elongation", 1f, 1f, 10f, where);
            float flat = Number(v, "Flatness", 1f, 1f, 10f, where);
            float variation = Number(v, "Variation", 0f, 0f, 1f, where);
            int count = Whole(v, "Shapes", 50, 1, MaxShapes, where);
            // Bounded draws (see Gauss2): each Variation factor from a Gauss clamped to +-2,
            // and a point set whose hull is a sliver (below MinHullShare of its ellipsoid) drawn again
            for (int k = 0; k < count; k++)
            {
                CheckClock(where);
                int c = Mathf.Clamp(Mathf.RoundToInt(corners * Mathf.Exp(0.5f * variation * Gauss2(rng))), 4, MaxCorners);
                float e = Mathf.Max(1f, elong * Mathf.Exp(variation * 0.5f * Gauss2(rng)));
                float f = Mathf.Max(1f, flat * Mathf.Exp(variation * 0.5f * Gauss2(rng)));
                double ellipsoid = 4.0 / 3.0 * Math.PI * e * f * f;
                Shape s = null;
                for (int attempt = 0; ; attempt++)
                {
                    if (attempt > MaxRedraws)
                        throw new ParameterException(where + ": " + MaxRedraws + " point sets in a row for shape " + (k + 1) + " (Corners " + c + ") gave a hull below "
                            + Num((float)MinHullShare) + " of its ellipsoid's volume; this should not happen: change Corners or Variation, or give the shapes in a file (File = ...)");
                    Vector3[] pts = SpreadOnSphere(c, rng);
                    for (int i = 0; i < pts.Length; i++) pts[i] = Vector3.Scale(pts[i], new Vector3(e * f, f, 1f));
                    s = PolyhedronFromPoints(pts, where);
                    if (s.hullVolume >= MinHullShare * ellipsoid) break;
                }
                s.source = "settings";
                lib.Add(s, group);
            }
        }
        else
        {
            int n = Whole(v, "Spheres", 2, 1, 64, where);
            float ratio = Number(v, "SizeRatio", 1f, 0.05f, 1f, where);
            float spread = Number(v, "Spread", 1f, 0f, 2f, where);
            float variation = Number(v, "Variation", 0f, 0f, 1f, where);
            int count = Whole(v, "Shapes", n == 1 ? 1 : 20, 1, MaxShapes, where);
            if (n > 1 && spread >= 1f + ratio)
                throw new ParameterException(where + ": Spread = " + Num(spread) + " puts the satellites clear of the core sphere (they touch it below 1 + SizeRatio = " + Num(1f + ratio) + ")");
            for (int k = 0; k < count; k++)
            {
                CheckClock(where);
                Vector4[] sp = new Vector4[n];
                sp[0] = new Vector4(0, 0, 0, 1f);
                Vector3[] dirs = SpreadOnSphere(n - 1, rng);
                for (int i = 1; i < n; i++)
                {
                    float r = ratio * Mathf.Exp(variation * 0.5f * Gauss2(rng));
                    r = Mathf.Clamp(r, 0.05f, 1f);
                    float dist = spread * Mathf.Exp(variation * 0.5f * Gauss2(rng));
                    dist = Mathf.Min(dist, 0.98f * (1f + r));         // keep it touching the core
                    Vector3 c = dirs[i - 1] * dist;
                    sp[i] = new Vector4(c.x, c.y, c.z, r);
                }
                Shape s = ClumpFromSpheres(sp, where);
                s.source = "settings";
                lib.Add(s, group);
            }
        }
        anyIrregular = true;
        Debug.Log("SHAPES group=" + group + " type=" + grain.Type + " shapes=" + lib.library.Count + " outer_radius_max=" + Num(lib.library.Max(s => s.outerRadius))
                  + " source=" + lib.library[0].source
                  + " seconds=" + Num((float)clock.Elapsed.TotalSeconds)
                  + (grain.Type == Grain.GrainType.Polyhedron ? " mean_sphericity=" + Num((float)lib.library.Average(s => s.sphericity)) : "")   // not computed for a clump
                  + " mean_aspect=" + Num(lib.library.Average(s => s.aspect.x)) + "," + Num(lib.library.Average(s => s.aspect.y))
                  + " max_volume_error=" + Num((float)lib.library.Max(s => s.volumeRelError)));
        return lib;
    }

    // Max Run Time (BuildWorld sets it; 0 is no cap): building a library can take minutes (a clump of 64
    // spheres takes about 0.6 s), so the clock is read before each shape, as the run's own check does
    // (Time.realtimeSinceStartup), and a library still being built when it runs out is exit 5.
    public static float MaxRunTime = 0f;

    static void CheckClock(string where)
    {
        if (MaxRunTime > 0 && Time.realtimeSinceStartup > MaxRunTime)
            throw new RunStopException(5, "Max Run Time of " + MaxRunTime.ToString(CultureInfo.InvariantCulture) + " s reached before the run finished (while building the shapes of " + where.Replace(" Parameters", "") + ")");
    }

    // Start-up check, before the save folder is touched (BuildWorld.StartRun): the longest grain of
    // every Polyhedron and Clump group, 2 x outer radius of its longest shape x largest PSD diameter x
    // largest axis of the group's Scale, must fit across the container's inner width (the narrower one
    // for a box), else exit 2. A grain longer than the width cannot fall in: it lies across the wall
    // above the rim, which the containment pass then corrects hundreds of times a second for ever.
    // Above half the width a warning: such grains bridge the container and pack far looser than in bulk.
    public static void CheckFit(Bed[] beds, ContainerOperations container, Vector3 containerScale)
    {
        float width;
        string what;
        CylinderOperations cylinder = container as CylinderOperations;
        BoxOperations box = container as BoxOperations;
        if (cylinder != null) { width = cylinder.InnerDiameter * Mathf.Abs(containerScale.x); what = "inner diameter"; }
        else if (box != null) { width = Mathf.Min(box.InnerSize.x * Mathf.Abs(containerScale.x), box.InnerSize.z * Mathf.Abs(containerScale.z)); what = "narrower inner width"; }
        else return;
        foreach (Bed bed in beds)
            foreach (Grain g in bed.grains)
            {
                if (g.shapeLibrary == null) continue;
                float outer = g.shapeLibrary.library.Max(s => s.outerRadius);
                float axis = Mathf.Max(Mathf.Abs(g.scale.x), Mathf.Max(Mathf.Abs(g.scale.y), Mathf.Abs(g.scale.z)));
                float longest = 2f * outer * g.distribution.maximumValue * axis;
                string group = "Bed " + (g.bedNumber + 1) + " Grain " + (g.grainGroupNumber + 1);
                string numbers = "the longest grain is " + Num(longest) + " (2 x outer radius " + Num(outer) + " x largest diameter " + Num(g.distribution.maximumValue)
                                 + (axis != 1f ? " x Scale " + Num(axis) : "") + ") and the container's " + what + " is " + Num(width);
                if (longest > width)
                    throw new ParameterException(group + " (" + g.Type + "): " + numbers + ": the grain does not fit in the container; make the container wider (Container Scale or Modify Scale Automatically with more grains) or the grains smaller or less elongated");
                if (longest > width / 2f)
                    Debug.Log("SHAPES WARNING " + group + " (" + g.Type + "): " + numbers + ": grains longer than half the width bridge the container and pack looser than in a wide one");
            }
    }

    void Add(Shape s, string group)
    {
        s.group = group;
        s.id = shapes.Count;
        shapes.Add(s);
        library.Add(s);
        s.template = BuildTemplate(s);
    }

    // The library shape for the next grain (its own stream, see Build)
    public GameObject Pick()
    {
        return library[pick.Next(library.Count)].template;
    }

    // A plain type (Sphere, Realistic, Cube, DeformedCube) is listed in Shapes.json as one entry per group
    public static int PlainShape(string group, string type)
    {
        int id;
        if (groupShape.TryGetValue(group, out id)) return id;
        Shape s = new Shape();
        s.type = type; s.group = group; s.id = shapes.Count; s.innerRadius = 0.5f; s.outerRadius = 0.5f;
        shapes.Add(s);
        groupShape[group] = s.id;
        return s.id;
    }

    // Rock.instantiateGrain: which shape this grain uses (for Shapes.json)
    public static void NoteGrain(GameObject grain)
    {
        ShapedGrain shaped = grain.GetComponent<ShapedGrain>();
        GrainOperations ops = grain.GetComponent<GrainOperations>();
        int id;
        if (shaped != null) id = shaped.shapeId;
        else
        {
            string group = "B" + (ops.bedNumber + 1) + "-G" + (ops.grainNumber + 1);
            string type = ops is SphereOperations ? "Sphere" : ops is RealisticOperations ? "Realistic" : ops is CubeOperations ? "Cube" : ops.GetType().Name;
            if (type == "Cube" && grain.GetComponent<MeshCollider>() != null && grain.GetComponent<MeshCollider>().enabled) type = "DeformedCube";
            if (type == "Sphere" && grain.GetComponent<SphereCollider>() != null && grain.GetComponent<SphereCollider>().enabled == false) type = "StretchedSphere";
            id = PlainShape(group, type);
        }
        grainShape.Add(new KeyValuePair<string, int>(grain.name, id));
    }

    public static Shape Get(int id) { return shapes[id]; }

    // ---------------------------------------------------------------- polyhedra
    // n points spread over the unit sphere: each is the best of 12 random candidates (the one farthest
    // from the points so far), which avoids near-coincident corners and sliver faces
    static Vector3[] SpreadOnSphere(int n, System.Random rng)
    {
        Vector3[] pts = new Vector3[n];
        for (int i = 0; i < n; i++)
        {
            Vector3 best = Vector3.up; float bestDist = -1f;
            for (int c = 0; c < 12; c++)
            {
                Vector3 p = new Vector3(Gauss(rng), Gauss(rng), Gauss(rng));
                if (p.sqrMagnitude < 1e-12f) { c--; continue; }
                p.Normalize();
                float dmin = float.PositiveInfinity;
                for (int j = 0; j < i; j++) dmin = Mathf.Min(dmin, (pts[j] - p).sqrMagnitude);
                if (dmin > bestDist) { bestDist = dmin; best = p; }
                if (i == 0) break;
            }
            pts[i] = best;
        }
        return pts;
    }

    public static Shape PolyhedronFromPoints(Vector3[] points, string where)
    {
        if (points.Length < 4) throw new ParameterException(where + ": a polyhedron needs at least 4 points, got " + points.Length);
        // Centred on the points' mean and divided by their largest distance from it, so the limits below
        // do not depend on the file's units (a cube given in metres) or on where it sits (the shape is
        // re-centred and scaled to unit volume afterwards anyway)
        double mx = 0, my = 0, mz = 0;
        foreach (Vector3 p in points) { mx += p.x; my += p.y; mz += p.z; }
        mx /= points.Length; my /= points.Length; mz /= points.Length;
        double extent = 0;
        foreach (Vector3 p in points) extent = Math.Max(extent, Math.Sqrt((p.x - mx) * (p.x - mx) + (p.y - my) * (p.y - my) + (p.z - mz) * (p.z - mz)));
        string flat = where + ": the points lie in a plane or on a line, or fewer than 4 of them are distinct: they enclose no volume";
        if (!(extent > 0)) throw new ParameterException(flat);
        List<Vertex> input = points.Select(p => new Vertex((p.x - mx) / extent, (p.y - my) / extent, (p.z - mz) / extent)).ToList();
        ConvexHull<Vertex, DefaultConvexFace<Vertex>> hull;
        List<Vertex> hv;
        List<int> tri = new List<int>();
        try
        {
            hull = ConvexHull.Create(input, 1e-10);
            hv = hull.Points.ToList();
            Dictionary<Vertex, int> index = new Dictionary<Vertex, int>();
            for (int i = 0; i < hv.Count; i++) index[hv[i]] = i;
            foreach (DefaultConvexFace<Vertex> f in hull.Faces)
            {
                tri.Add(index[f.Vertices[0]]); tri.Add(index[f.Vertices[1]]); tri.Add(index[f.Vertices[2]]);
            }
        }
        catch (Exception) { throw new ParameterException(flat); }   // the hull library fails on flat or repeated points
        if (hv.Count < 4 || tri.Count < 12) throw new ParameterException(flat);
        if (tri.Count / 3 > MaxFaces)
            throw new ParameterException(where + ": the convex hull of these points has " + (tri.Count / 3) + " faces (" + hv.Count + " corners); the physics engine takes at most "
                + MaxFaces + " (about " + MaxCorners + " corners): thin the points");
        Vector3d[] v = hv.Select(p => new Vector3d(p.Position[0], p.Position[1], p.Position[2])).ToArray();
        int[] t = tri.ToArray();
        // Centroid and volume (tetrahedra from an inside point), then orient every face outward
        Vector3d inside = new Vector3d(0, 0, 0);
        foreach (Vector3d p in v) inside += p;
        inside = inside * (1.0 / v.Length);
        double vol = 0; Vector3d cen = new Vector3d(0, 0, 0);
        for (int k = 0; k < t.Length; k += 3)
        {
            Vector3d a = v[t[k]] - inside, b = v[t[k + 1]] - inside, c = v[t[k + 2]] - inside;
            double det = Vector3d.Dot(a, Vector3d.Cross(b, c));
            if (det < 0) { int tmp = t[k + 1]; t[k + 1] = t[k + 2]; t[k + 2] = tmp; det = -det; }
            vol += det / 6.0;
            cen += (a + b + c) * (det / 24.0);
        }
        if (!(vol > 1e-9)) throw new ParameterException(flat);   // of the points' extent cubed (normalised above)
        cen = cen * (1.0 / vol) + inside;
        double k3 = Math.Pow(UnitVolume / vol, 1.0 / 3.0);
        Shape s = new Shape();
        s.type = "Polyhedron";
        s.hullVolume = vol * extent * extent * extent;
        s.vertices = v.Select(p => ((p - cen) * k3).ToVector3()).ToArray();
        s.triangles = t;
        // inner radius (distance to the nearest face plane), outer radius, area, second moments
        double area = 0; double inner = double.PositiveInfinity, outer = 0;
        double[,] m = new double[3, 3];
        Vector3d[] u = s.vertices.Select(p => new Vector3d(p.x, p.y, p.z)).ToArray();
        foreach (Vector3d p in u) outer = Math.Max(outer, p.Length());
        double vol2 = 0;
        for (int k = 0; k < t.Length; k += 3)
        {
            Vector3d a = u[t[k]], b = u[t[k + 1]], c = u[t[k + 2]];
            Vector3d n = Vector3d.Cross(b - a, c - a);
            double len = n.Length();
            area += len / 2;
            // A face of negligible area or a sliver (twice its area below 1e-4 x its longest edge squared,
            // the same whichever corner is first; the hull of points on a common plane, or of near
            // duplicate points, gives such faces) has no usable normal: its plane is skipped. It lies on
            // the plane of the faces around it, so the nearest plane is still found.
            double ab = Vector3d.Dot(b - a, b - a), bc = Vector3d.Dot(c - b, c - b), ca = Vector3d.Dot(a - c, a - c);
            if (len > 1e-4 * Math.Max(ab, Math.Max(bc, ca)) && len > 1e-12 * outer * outer)
                inner = Math.Min(inner, Vector3d.Dot(a, n) / len);
            double det = Vector3d.Dot(a, Vector3d.Cross(b, c));
            vol2 += det / 6;
            // int over tetra (0, a, b, c) of x_i x_j = det/120 (sum over pairs incl. repeats)
            double[] A = { a.x, a.y, a.z }, B = { b.x, b.y, b.z }, C = { c.x, c.y, c.z };
            for (int i = 0; i < 3; i++)
                for (int j = 0; j < 3; j++)
                    m[i, j] += det / 120.0 * (2 * (A[i] * A[j] + B[i] * B[j] + C[i] * C[j])
                                              + A[i] * B[j] + A[j] * B[i] + A[i] * C[j] + A[j] * C[i] + B[i] * C[j] + B[j] * C[i]);
        }
        for (int i = 0; i < 3; i++) for (int j = 0; j < 3; j++) m[i, j] /= vol2;
        s.second = m;
        s.innerRadius = (float)inner;
        s.outerRadius = (float)outer;
        s.sphericity = Math.Pow(Math.PI, 1.0 / 3.0) * Math.Pow(6 * vol2, 2.0 / 3.0) / area;
        SetInertia(s, m);
        return s;
    }

    // ---------------------------------------------------------------- clumps
    public static Shape ClumpFromSpheres(Vector4[] input, string where)
    {
        if (input.Length < 1) throw new ParameterException(where + ": a clump needs at least one sphere");
        if (input.Length > 64) throw new ParameterException(where + ": a clump of " + input.Length + " spheres; at most 64 are taken");
        foreach (Vector4 q in input)
            if (!(q.w > 0)) throw new ParameterException(where + ": a sphere radius must be above 0, got " + Num(q.w));
        CheckConnected(input, where);
        double[] fine = UnionMoments(input, 1);
        double[] coarse = UnionMoments(input, 2);
        double V = fine[0];
        Vector3d c = new Vector3d(fine[1] / V, fine[2] / V, fine[3] / V);
        double[,] m = new double[3, 3];
        int[,] idx = { { 4, 7, 8 }, { 7, 5, 9 }, { 8, 9, 6 } };
        double[] cc = { c.x, c.y, c.z };
        for (int i = 0; i < 3; i++) for (int j = 0; j < 3; j++) m[i, j] = fine[idx[i, j]] / V - cc[i] * cc[j];
        double k3 = Math.Pow(UnitVolume / V, 1.0 / 3.0);
        Shape s = new Shape();
        s.type = "Clump";
        s.volumeRelError = Math.Abs(fine[0] - coarse[0]) / V;
        s.spheres = input.Select(q => new Vector4((float)((q.x - c.x) * k3), (float)((q.y - c.y) * k3), (float)((q.z - c.z) * k3), (float)(q.w * k3))).ToArray();
        for (int i = 0; i < 3; i++) for (int j = 0; j < 3; j++) m[i, j] *= k3 * k3;
        s.second = m;
        float inner = 0f, outer = 0f;
        foreach (Vector4 q in s.spheres)
        {
            float dc = new Vector3(q.x, q.y, q.z).magnitude;
            inner = Mathf.Max(inner, q.w - dc);
            outer = Mathf.Max(outer, q.w + dc);
        }
        s.innerRadius = inner;
        s.outerRadius = outer;
        SetInertia(s, m);
        return s;
    }

    // Every sphere must overlap another so the clump is one piece (a rigid body of separate spheres
    // would not be a grain)
    static void CheckConnected(Vector4[] sp, string where)
    {
        int n = sp.Length;
        bool[] seen = new bool[n];
        Stack<int> todo = new Stack<int>(); todo.Push(0); seen[0] = true; int count = 1;
        while (todo.Count > 0)
        {
            int i = todo.Pop();
            for (int j = 0; j < n; j++)
            {
                if (seen[j]) continue;
                Vector3 d = new Vector3(sp[i].x - sp[j].x, sp[i].y - sp[j].y, sp[i].z - sp[j].z);
                if (d.magnitude < sp[i].w + sp[j].w) { seen[j] = true; count++; todo.Push(j); }
            }
        }
        if (count < n) throw new ParameterException(where + ": " + (n - count) + " of the " + n + " spheres do not overlap the others; a clump must be one piece");
    }

    // Volume and moments of the union of spheres, integrated column by column: on a square grid in x, y
    // each column meets the union in a set of z intervals (merged exactly), whose length, first and
    // second moments in z are exact; the grid in x, y is a midpoint rule. coarsen = 2 halves the grid,
    // and the difference between the two is the error stated in Shapes.json.
    // Returns V, Sx, Sy, Sz, Sxx, Syy, Szz, Sxy, Sxz, Syz (integrals of 1, x, ..., x z, y z).
    static double[] UnionMoments(Vector4[] sp, int coarsen)
    {
        double xmin = double.MaxValue, xmax = double.MinValue, ymin = double.MaxValue, ymax = double.MinValue, rmin = double.MaxValue;
        foreach (Vector4 q in sp)
        {
            xmin = Math.Min(xmin, q.x - q.w); xmax = Math.Max(xmax, q.x + q.w);
            ymin = Math.Min(ymin, q.y - q.w); ymax = Math.Max(ymax, q.y + q.w);
            rmin = Math.Min(rmin, q.w);
        }
        double span = Math.Max(xmax - xmin, ymax - ymin);
        int n = (int)Math.Ceiling(span / (rmin / 60.0));
        n = Math.Max(200, Math.Min(n, 1200)) / coarsen;
        double h = span / n;
        double[] r = new double[10];
        double[] lo = new double[sp.Length], hi = new double[sp.Length];
        int[] order = new int[sp.Length];
        for (int ix = 0; ix < n; ix++)
        {
            double x = xmin + (ix + 0.5) * h;
            for (int iy = 0; iy < n; iy++)
            {
                double y = ymin + (iy + 0.5) * h;
                int m = 0;
                for (int k = 0; k < sp.Length; k++)
                {
                    double dx = x - sp[k].x, dy = y - sp[k].y;
                    double h2 = (double)sp[k].w * sp[k].w - dx * dx - dy * dy;
                    if (h2 <= 0) continue;
                    double hz = Math.Sqrt(h2);
                    lo[m] = sp[k].z - hz; hi[m] = sp[k].z + hz; order[m] = m; m++;
                }
                if (m == 0) continue;
                Array.Sort(lo, hi, 0, m);
                double a = lo[0], b = hi[0];
                for (int k = 1; k <= m; k++)
                {
                    if (k < m && lo[k] <= b) { b = Math.Max(b, hi[k]); continue; }
                    double len = b - a, z1 = (b * b - a * a) / 2, z2 = (b * b * b - a * a * a) / 3;
                    r[0] += len; r[1] += x * len; r[2] += y * len; r[3] += z1;
                    r[4] += (x * x + h * h / 12) * len; r[5] += (y * y + h * h / 12) * len; r[6] += z2;
                    r[7] += x * y * len; r[8] += x * z1; r[9] += y * z1;
                    if (k < m) { a = lo[k]; b = hi[k]; }
                }
            }
        }
        for (int i = 0; i < 10; i++) r[i] *= h * h;
        return r;
    }

    // ---------------------------------------------------------------- inertia
    // m: central second moments per unit volume. Inertia per unit mass: I = trace(m) 1 - m, diagonalised
    // (Jacobi), with the principal frame as a rotation; the equivalent ellipsoid (same second moments)
    // has semi-axes sqrt(5 lambda) for the eigenvalues lambda of m, which gives the aspect ratios.
    static void SetInertia(Shape s, double[,] m)
    {
        double[] lambda; double[,] e;
        Jacobi(m, out lambda, out e);
        double tr = lambda[0] + lambda[1] + lambda[2];
        Vector3 col0 = new Vector3((float)e[0, 0], (float)e[1, 0], (float)e[2, 0]);
        Vector3 col1 = new Vector3((float)e[0, 1], (float)e[1, 1], (float)e[2, 1]);
        Vector3 col2 = Vector3.Cross(col0, col1).normalized;
        col1 = Vector3.Cross(col2, col0).normalized;
        // Unity: LookRotation(forward = z axis, up = y axis); its x axis is Cross(up, forward)
        Quaternion q = Quaternion.LookRotation(col2, col1);
        Vector3 xAxis = q * Vector3.right;
        if (Vector3.Dot(xAxis, col0) < 0) { q = Quaternion.LookRotation(-col2, col1); }   // keep axis 0 = col0 (up to sign)
        s.inertiaRotation = q;
        s.inertia = new Vector3((float)(tr - lambda[0]), (float)(tr - lambda[1]), (float)(tr - lambda[2]));
        double[] axes = lambda.Select(l => Math.Sqrt(Math.Max(5 * l, 0))).OrderByDescending(a => a).ToArray();
        s.aspect = new Vector2((float)(axes[0] / axes[1]), (float)(axes[1] / axes[2]));
    }

    static void Jacobi(double[,] input, out double[] values, out double[,] vectors)
    {
        double[,] a = (double[,])input.Clone();
        double[,] v = { { 1, 0, 0 }, { 0, 1, 0 }, { 0, 0, 1 } };
        for (int sweep = 0; sweep < 50; sweep++)
        {
            double off = Math.Abs(a[0, 1]) + Math.Abs(a[0, 2]) + Math.Abs(a[1, 2]);
            if (off < 1e-15 * (Math.Abs(a[0, 0]) + Math.Abs(a[1, 1]) + Math.Abs(a[2, 2]) + 1e-300)) break;
            for (int p = 0; p < 2; p++)
                for (int q = p + 1; q < 3; q++)
                {
                    if (Math.Abs(a[p, q]) < 1e-300) continue;
                    double theta = (a[q, q] - a[p, p]) / (2 * a[p, q]);
                    double t = Math.Sign(theta) / (Math.Abs(theta) + Math.Sqrt(theta * theta + 1));
                    if (theta == 0) t = 1;
                    double c = 1 / Math.Sqrt(t * t + 1), sn = t * c;
                    for (int k = 0; k < 3; k++)
                    {
                        double akp = a[k, p], akq = a[k, q];
                        a[k, p] = c * akp - sn * akq; a[k, q] = sn * akp + c * akq;
                    }
                    for (int k = 0; k < 3; k++)
                    {
                        double apk = a[p, k], aqk = a[q, k];
                        a[p, k] = c * apk - sn * aqk; a[q, k] = sn * apk + c * aqk;
                    }
                    for (int k = 0; k < 3; k++)
                    {
                        double vkp = v[k, p], vkq = v[k, q];
                        v[k, p] = c * vkp - sn * vkq; v[k, q] = sn * vkp + c * vkq;
                    }
                }
        }
        values = new double[] { a[0, 0], a[1, 1], a[2, 2] };
        vectors = v;
    }

    // ---------------------------------------------------------------- the GameObjects
    static GameObject Holder()
    {
        if (holder == null)
        {
            holder = new GameObject("ShapeTemplates");
            holder.SetActive(false);   // nothing under it is simulated, drawn or watched
        }
        return holder;
    }

    static GameObject spherePrefab;
    static Mesh sphereMesh;

    static GameObject BuildTemplate(Shape s)
    {
        if (spherePrefab == null)
        {
            spherePrefab = Resources.Load<GameObject>("Grains/Sphere");
            sphereMesh = spherePrefab.GetComponent<MeshFilter>().sharedMesh;
        }
        GameObject go = new GameObject("Shape " + s.id);
        go.transform.SetParent(Holder().transform, false);   // inactive before any component exists
        go.layer = spherePrefab.layer;
        MeshFilter mf = go.AddComponent<MeshFilter>();
        MeshRenderer mr = go.AddComponent<MeshRenderer>();
        mr.sharedMaterial = spherePrefab.GetComponent<MeshRenderer>().sharedMaterial;
        Rigidbody rb = go.AddComponent<Rigidbody>();
        Rigidbody pr = spherePrefab.GetComponent<Rigidbody>();
        rb.drag = pr.drag; rb.angularDrag = pr.angularDrag; rb.useGravity = pr.useGravity;
        rb.interpolation = pr.interpolation; rb.collisionDetectionMode = pr.collisionDetectionMode;
        rb.constraints = pr.constraints; rb.maxAngularVelocity = pr.maxAngularVelocity;
        rb.sleepThreshold = pr.sleepThreshold; rb.maxDepenetrationVelocity = pr.maxDepenetrationVelocity;
        rb.solverIterations = pr.solverIterations; rb.solverVelocityIterations = pr.solverVelocityIterations;

        Mesh mesh;
        if (s.type == "Polyhedron")
        {
            // flat-shaded: three vertices per triangle so each face gets its own normal
            mesh = new Mesh();
            mesh.name = "Polyhedron " + s.id;
            Vector3[] fv = new Vector3[s.triangles.Length];
            int[] ft = new int[s.triangles.Length];
            for (int k = 0; k < ft.Length; k++) { fv[k] = s.vertices[s.triangles[k]]; ft[k] = k; }
            mesh.vertices = fv; mesh.triangles = ft;
            mesh.RecalculateNormals(); mesh.RecalculateBounds();
            Mesh collision = new Mesh();
            collision.name = "Polyhedron hull " + s.id;
            collision.vertices = s.vertices; collision.triangles = s.triangles;
            collision.RecalculateNormals(); collision.RecalculateBounds();
            MeshCollider mc = go.AddComponent<MeshCollider>();
            mc.convex = true;
            mc.sharedMesh = collision;
            PolyhedronOperations ops = go.AddComponent<PolyhedronOperations>();
            ops.shapeId = s.id;
            ops.unitVolume = UnitVolume;
            ops.innerRadius = s.innerRadius;
            ops.outerRadius = s.outerRadius;
            ops.surfacePoints = s.vertices.Select(q => new Vector4(q.x, q.y, q.z, 0f)).ToArray();
        }
        else
        {
            // drawn as the spheres' meshes together (the STL shows each sphere whole, overlaps included)
            CombineInstance[] parts = new CombineInstance[s.spheres.Length];
            for (int i = 0; i < parts.Length; i++)
            {
                Vector4 q = s.spheres[i];
                parts[i].mesh = sphereMesh;
                parts[i].transform = Matrix4x4.TRS(new Vector3(q.x, q.y, q.z), Quaternion.identity, Vector3.one * (2f * q.w / (2f * sphereMesh.bounds.extents.x)));
            }
            mesh = new Mesh();
            mesh.name = "Clump " + s.id;
            mesh.indexFormat = UnityEngine.Rendering.IndexFormat.UInt32;
            mesh.CombineMeshes(parts, true, true);
            mesh.RecalculateBounds();
            foreach (Vector4 q in s.spheres)
            {
                SphereCollider sc = go.AddComponent<SphereCollider>();
                sc.center = new Vector3(q.x, q.y, q.z);
                sc.radius = q.w;
            }
            ClumpOperations ops = go.AddComponent<ClumpOperations>();
            ops.shapeId = s.id;
            ops.unitVolume = UnitVolume;
            ops.innerRadius = s.innerRadius;
            ops.outerRadius = s.outerRadius;
            ops.surfacePoints = (Vector4[])s.spheres.Clone();
            ops.unitInertia = s.inertia;
            ops.inertiaRotation = s.inertiaRotation;
        }
        mf.sharedMesh = mesh;
        return go;
    }

    // ---------------------------------------------------------------- files
    // A shape file named in the Parameters string: relative to the project folder and inside it, by the
    // same checks as the PSD files (BuildWorld.CheckProjectPaths): no ambiguous name part, strictly inside
    // the project folder as a full path, no symbolic link or junction on the way.
    static string CheckedFile(string name, string projectFolder, string where)
    {
        string file;
        try
        {
            if (string.IsNullOrEmpty(name)) throw new ArgumentException("it is empty");
            string device = DeviceName(name);
            if (device != null) throw new ParameterException(where + ": File = '" + name + "': '" + device + "' is a device name on Windows, not a file; such names are refused on every system");
            string why;
            string part = FileOperations.AmbiguousPart(name, out why);
            if (part != null) throw new ParameterException(where + ": File = '" + name + "': '" + part + "' " + why + "; such names are refused on every system");
            file = FileOperations.FullPath(Path.Combine(projectFolder, name));
        }
        catch (Exception e) when (e is ArgumentException || e is NotSupportedException || e is PathTooLongException)
        {
            throw new ParameterException(where + ": File = '" + name + "' is not a usable file name: " + e.Message);
        }
        if (FileOperations.IsStrictlyInside(file, projectFolder) == false)
            throw new ParameterException(where + ": File = '" + name + "' resolves to " + file + ", which is not a file inside the project folder " + projectFolder);
        string link = FileOperations.FirstLinkBetween(file, projectFolder);
        if (link != null)
            throw new ParameterException(where + ": File = '" + name + "': " + link + " is a symbolic link or junction, which can lead outside the project folder");
        if (File.Exists(file) == false)
            throw new ParameterException(where + ": File = '" + name + "': " + file + " does not exist");
        // Emptying the save folder (Override Output Folder = True) would delete it after it was read, as
        // for the PSD files and the parameter file (BuildWorld.CheckProjectPaths)
        if (SaveFolder != null && FileOperations.IsOrHolds(SaveFolder, file))
            throw new ParameterException(where + ": File = '" + name + "' is inside the save folder " + SaveFolder + ": emptying the save folder would delete it; keep shape files outside the save folder");
        return file;
    }

    // A name part that Windows reads as a device (CON, PRN, AUX, NUL, COM0 to COM9, LPT0 to LPT9, with any
    // extension and any case), or null
    static readonly string[] Devices = { "CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$" };
    static string DeviceName(string name)
    {
        foreach (string raw in name.Split('/', '\\'))
        {
            string part = raw.Trim();
            int dot = part.IndexOf('.');
            string stem = (dot >= 0 ? part.Substring(0, dot) : part).TrimEnd(' ').ToUpperInvariant();
            if (Devices.Contains(stem)) return part;
            if (stem.Length == 4 && (stem.StartsWith("COM") || stem.StartsWith("LPT")) && char.IsDigit(stem[3])) return part;
        }
        return null;
    }

    // The checked save folder (BuildWorld.CheckProjectPaths sets it before any library is built)
    public static string SaveFolder;

    // Rows of numbers separated by commas, spaces or tabs; '#' starts a comment; blank lines are skipped;
    // the first line is taken as a header only when none of its fields is a number (nan and inf count as
    // numbers, and a row with them is refused), so a bad first row is an error, not a skipped header
    static T[] ReadRowsAs<T>(string file, int count, string where, Func<float[], T> make)
    {
        List<T> rows = new List<T>();
        string[] lines;
        try { lines = File.ReadAllLines(file); }
        catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
        {
            throw new ParameterException(where + ": " + Path.GetFileName(file) + " cannot be read: " + e.Message);
        }
        for (int i = 0; i < lines.Length; i++)
        {
            string line = lines[i];
            int hash = line.IndexOf('#');
            if (hash >= 0) line = line.Substring(0, hash);
            line = line.Trim().TrimStart('\uFEFF');
            if (line.Length == 0) continue;
            string[] parts = line.Split(new[] { ',', ' ', '\t', ';' }, StringSplitOptions.RemoveEmptyEntries);
            // An empty field (two commas or semicolons with nothing between, or one at either end) would
            // shift the columns: '1,,2,3' is not the point (1, 2, 3)
            bool blank = line.Split(',', ';').Any(f => f.Trim().Length == 0);
            if (blank && parts.Any(p => LooksNumeric(p)))
                throw new ParameterException(where + ": " + Path.GetFileName(file) + " line " + (i + 1) + ": an empty field (two separators with nothing between, or one at the start or end of the line) in '" + lines[i].Trim() + "'");
            float[] x = new float[parts.Length];
            bool ok = parts.Length == count;
            for (int k = 0; ok && k < parts.Length; k++)
                ok = float.TryParse(parts[k], NumberStyles.Float, CultureInfo.InvariantCulture, out x[k]) && !float.IsNaN(x[k]) && !float.IsInfinity(x[k]);
            if (ok == false)
            {
                if (rows.Count == 0 && i == FirstContentLine(lines) && parts.All(p => LooksNumeric(p) == false)) continue;   // header
                throw new ParameterException(where + ": " + Path.GetFileName(file) + " line " + (i + 1) + ": expected " + count + " numbers (" + (count == 4 ? "x,y,z,r" : "x,y,z") + "), got '" + lines[i].Trim() + "'");
            }
            rows.Add(make(x));
        }
        return rows.ToArray();
    }

    static readonly string[] NonFinite = { "nan", "+nan", "-nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity" };

    static bool LooksNumeric(string field)
    {
        double x;
        string f = field.Trim();
        return double.TryParse(f, NumberStyles.Float, CultureInfo.InvariantCulture, out x)
               || NonFinite.Contains(f.ToLowerInvariant());
    }

    static int FirstContentLine(string[] lines)
    {
        for (int i = 0; i < lines.Length; i++)
        {
            string l = lines[i]; int h = l.IndexOf('#'); if (h >= 0) l = l.Substring(0, h);
            if (l.Trim().TrimStart('\uFEFF').Length > 0) return i;
        }
        return -1;
    }

    static Vector3[] ReadPoints(string file, string where)
    {
        return ReadRowsAs(file, 3, where, x => new Vector3(x[0], x[1], x[2]));
    }

    static Vector4[] ReadSpheres(string file, string where)
    {
        return ReadRowsAs(file, 4, where, x => new Vector4(x[0], x[1], x[2], x[3]));
    }

    // ---------------------------------------------------------------- Shapes.json
    // Every shape and which shape each grain uses. Coordinates are in the grain's own frame with Unity's
    // axes (x, y up, z), at unit size (the volume of a sphere of diameter 1, centroid at the origin).
    // A point p of a shape is at   position + R (scale * p)   in the frame of Results.dat after swapping
    // y and z, where scale is (ScaleX, ScaleZ, ScaleY) and R is Unity's rotation from Results.dat's
    // angles: Euler (RotationEu1, RotationEu3, RotationEu2), applied z, then x, then y
    // (Tools/particula/shapes.py does this).
    public static bool HasIrregular { get { return anyIrregular; } }

    public static void WriteShapesFile(string saveFolder)
    {
        StringBuilder j = new StringBuilder();
        j.Append("{\n  \"version\": 1,\n");
        j.Append("  \"frame\": \"shape coordinates: the grain's own frame with Unity axes (x, y up, z), unit size (volume pi/6, the sphere of diameter 1), centroid at the origin. "
                 + "Grain point = position + R (scale * p), then swap y and z to get Results.dat axes; scale = (ScaleX, ScaleZ, ScaleY); R = Unity rotation Euler(RotationEu1, RotationEu3, RotationEu2), "
                 + "applied about z, then x, then y. Faces are triangles of vertex indices, counter-clockwise seen from outside in Unity's left-handed axes (clockwise in Results.dat axes).\",\n");
        j.Append("  \"shapes\": [\n");
        for (int i = 0; i < shapes.Count; i++)
        {
            Shape s = shapes[i];
            j.Append("    {\"id\": ").Append(s.id).Append(", \"type\": \"").Append(s.type).Append("\", \"group\": \"").Append(s.group).Append('"');
            if (s.type == "Polyhedron" || s.type == "Clump")
            {
                j.Append(", \"source\": ").Append(Str(s.source));
                j.Append(", \"volume\": ").Append(Num(UnitVolume));
                j.Append(", \"inner_radius\": ").Append(Num(s.innerRadius)).Append(", \"outer_radius\": ").Append(Num(s.outerRadius));
                j.Append(", \"aspect\": [").Append(Num(s.aspect.x)).Append(", ").Append(Num(s.aspect.y)).Append(']');
                // principal moments of inertia per unit mass at unit size, ascending (the engine computes a
                // polyhedron's own from its hull; these are from the same second moments)
                float[] I = { s.inertia.x, s.inertia.y, s.inertia.z }; System.Array.Sort(I);
                j.Append(", \"inertia\": [").Append(Num(I[0])).Append(", ").Append(Num(I[1])).Append(", ").Append(Num(I[2])).Append(']');
            }
            if (s.type == "Polyhedron")
            {
                j.Append(", \"sphericity\": ").Append(Num((float)s.sphericity));
                j.Append(",\n     \"vertices\": [");
                for (int k = 0; k < s.vertices.Length; k++)
                    j.Append(k > 0 ? ", " : "").Append('[').Append(Num(s.vertices[k].x)).Append(", ").Append(Num(s.vertices[k].y)).Append(", ").Append(Num(s.vertices[k].z)).Append(']');
                j.Append("],\n     \"faces\": [");
                for (int k = 0; k < s.triangles.Length; k += 3)
                    j.Append(k > 0 ? ", " : "").Append('[').Append(s.triangles[k]).Append(", ").Append(s.triangles[k + 1]).Append(", ").Append(s.triangles[k + 2]).Append(']');
                j.Append(']');
            }
            else if (s.type == "Clump")
            {
                j.Append(", \"volume_rel_error\": ").Append(Num((float)s.volumeRelError));
                j.Append(",\n     \"spheres\": [");
                for (int k = 0; k < s.spheres.Length; k++)
                    j.Append(k > 0 ? ", " : "").Append('[').Append(Num(s.spheres[k].x)).Append(", ").Append(Num(s.spheres[k].y)).Append(", ").Append(Num(s.spheres[k].z)).Append(", ").Append(Num(s.spheres[k].w)).Append(']');
                j.Append(']');
            }
            else if (s.type == "Sphere")
            {
                j.Append(", \"volume\": ").Append(Num(UnitVolume)).Append(", \"spheres\": [[0, 0, 0, 0.5]]");
            }
            else
            {
                j.Append(", \"described\": false");
            }
            j.Append(i + 1 < shapes.Count ? "},\n" : "}\n");
        }
        j.Append("  ],\n  \"grains\": [\n");
        for (int i = 0; i < grainShape.Count; i++)
            j.Append("    [").Append(Str(grainShape[i].Key)).Append(", ").Append(grainShape[i].Value).Append(i + 1 < grainShape.Count ? "],\n" : "]\n");
        j.Append("  ]\n}\n");
        File.WriteAllText(Path.Combine(saveFolder, "Shapes.json"), j.ToString());
    }

    // ---------------------------------------------------------------- small helpers
    static int Mix(int seed, int bed, int group, int stream)
    {
        uint h = unchecked((uint)seed * 2654435761u ^ (uint)(bed + 1) * 2246822519u ^ (uint)(group + 1) * 3266489917u ^ (uint)stream * 668265263u);
        h ^= h >> 15; h = unchecked(h * 2246822507u); h ^= h >> 13; h = unchecked(h * 3266489909u); h ^= h >> 16;
        return (int)(h & 0x7fffffff);
    }

    // Shapes from settings are bounded: every Variation factor exp(variation x 0.5 x g) takes g from
    // Gauss2, a Gauss clamped to +-2 standard deviations (one Gauss call, so one pair of NextDouble, per
    // factor, clamped or not). A polyhedron's point set is drawn again, with the same corners, elongation
    // and flatness and the stream continuing, while the hull of the points (after stretching) is below
    // MinHullShare of the volume of the ellipsoid they were spread on (4/3 pi e f f): such a sliver,
    // scaled up to unit volume, reaches far out (outer radius above 6 at Corners = 4 without this).
    // 0.05 keeps irregular tetrahedra (a regular one is 0.1225 of its sphere; 0.1 would leave only
    // near-regular ones) and still bounds the outer radius at 2 x 2.5^(1/3) = 2.714 for a round shape.
    // After MaxRedraws redraws of one shape: exit 2.
    public const double MinHullShare = 0.05;
    public const int MaxRedraws = 1000;
    static float Gauss2(System.Random rng)
    {
        return Mathf.Clamp(Gauss(rng), -2f, 2f);
    }

    static float Gauss(System.Random rng)
    {
        double u1 = 1.0 - rng.NextDouble(), u2 = rng.NextDouble();
        return (float)(Math.Sqrt(-2.0 * Math.Log(u1)) * Math.Cos(2 * Math.PI * u2));
    }

    static string Num(float v) { return v.ToString("R", CultureInfo.InvariantCulture); }
    static string Str(string s)
    {
        StringBuilder b = new StringBuilder("\"");
        foreach (char ch in s ?? "")
        {
            if (ch == '"' || ch == '\\') b.Append('\\').Append(ch);
            else if (ch < ' ') b.Append("\\u").Append(((int)ch).ToString("x4"));
            else b.Append(ch);
        }
        return b.Append('"').ToString();
    }

    struct Vector3d
    {
        public double x, y, z;
        public Vector3d(double x, double y, double z) { this.x = x; this.y = y; this.z = z; }
        public static Vector3d operator +(Vector3d a, Vector3d b) { return new Vector3d(a.x + b.x, a.y + b.y, a.z + b.z); }
        public static Vector3d operator -(Vector3d a, Vector3d b) { return new Vector3d(a.x - b.x, a.y - b.y, a.z - b.z); }
        public static Vector3d operator *(Vector3d a, double k) { return new Vector3d(a.x * k, a.y * k, a.z * k); }
        public static double Dot(Vector3d a, Vector3d b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
        public static Vector3d Cross(Vector3d a, Vector3d b) { return new Vector3d(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x); }
        public double Length() { return Math.Sqrt(Dot(this, this)); }
        public Vector3 ToVector3() { return new Vector3((float)x, (float)y, (float)z); }
    }
}
