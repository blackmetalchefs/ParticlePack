using UnityEngine;
using System;
using System.Collections.Generic;

// The pack's height and packing fraction as the program sees them while it runs, for tapping to a
// plateau, the TAP log lines, TapCurve.csv and RunInfo.json (docs/FANG_LAB_SPEC.md, section 9.2).
// The Python tools stay the reference for packing fractions; this is the same measurement as their
// density.surface_height and density.whole_pack, grain for grain:
//
// Height: the free surface, the median over square cells (side 2 x D43, the volume-weighted mean
// diameter sum d^4 / sum d^3, laid from the container's axis) whose centres lie inside the container,
// of the highest grain top among the grains centred in the cell (density.surface_height). A few
// grains standing high raise only the cells they are in, and the median ignores them.
// Fraction: the grains' volume between the floor and that height, inside the container's
// cross-section, over the cross-section times the height (density.whole_pack).
//
// Each grain as the Python tools take it:
//   Sphere of uniform scale: the sphere of its collider; a grain cut by the surface counts its
//     spherical cap below it. (The tools also cut a sphere that pokes through the wall; this does
//     not: resting spheres stay inside it, measured within 0.002.)
//   Polyhedron and Clump (ShapedGrain): d = (ScaleX ScaleY ScaleZ)^(1/3) for D43, the top of its true
//     shape (highest corner, or highest member sphere top) for the surface, and its true volume
//     (grainVolume, Results.dat's Volume). A grain wholly inside the region counts whole; a polyhedron
//     inside the cross-section and cut by the floor or the surface is clipped exactly (as
//     shapes.clip_volume_below); any other cut grain (a clump cut by any boundary, a polyhedron with a
//     corner past the wall) counts its true volume times the share of its shape inside the region,
//     taken on a grid of 40 x 40 vertical columns over the grain, each column's chord through the shape
//     exact. The tools take that share from a lattice of points (spacing 0.025 d); both are within
//     about 1e-3 of a cut grain's volume.
//   A stretched Sphere: the sphere of the ellipsoid's volume, diameter (ScaleX ScaleY ScaleZ)^(1/3), as
//     the tools take it (the same height; that sphere pokes through the wall where the ellipsoid lies
//     against it on its short axis, and only the tools cut it there: about 1 % higher at Scale [1 1 2]).
//     Its true volume (grainVolume, its mass and Results.dat's Volume) is its mesh's, 2.2 % less.
//   Realistic, Cube, DeformedCube: the sphere of equal true volume (grainVolume, Results.dat's Volume)
//     about the centre. The tools take the sphere of diameter (ScaleX ScaleY ScaleZ)^(1/3). A Realistic
//     (ResizeType = ByVolume) or DeformedCube grain's mesh has that sphere's volume, so the two agree (measured, 150 grains of
//     d = 1: within 1.1e-3, the tools cutting spheres at the wall); a Cube of edge d has volume d^3,
//     6 / pi times the tools' sphere, so for Cube grains the program's fraction is the true one and
//     the tools' is low by that factor (0.407 against 0.215).
public static class PackMeasure
{
    public const int Columns = 40;

    // The volume of the sphere a grain of the other types is measured as (header): a stretched Sphere,
    // the ellipsoid of its sphere collider's radius and Scale vector, (4/3) pi r0^3 |sx sy sz|, whose
    // equal-volume diameter is the tools' (ScaleX ScaleY ScaleZ)^(1/3); a Realistic, Cube or DeformedCube
    // grain, its true volume (grainVolume already holds its size and the group's Scale vector)
    static float SphereVolume(GrainOperations g, SphereCollider sphere)
    {
        if (g is SphereOperations && sphere != null)
        {
            Vector3 s = g.transform.lossyScale;
            double product = Math.Abs((double)s.x * s.y * s.z);
            double r0 = sphere.radius;
            return (float)(4.0 / 3.0 * Math.PI * r0 * r0 * r0 * product);
        }
        return g.grainVolume;
    }

    // False (and NaN) when there are no grains or the container is not known yet
    public static bool Measure(Rock rock, out float height, out float fraction)
    {
        height = float.NaN; fraction = float.NaN;
        bool cyl; float floor, rim, wallR, lidUnder; Vector2 axis; Vector4 box; bool lid;
        if (rock == null || rock.rockObject == null) return false;
        if (!Containment.Surfaces(out cyl, out floor, out rim, out axis, out wallR, out box, out lid, out lidUnder)) return false;
        GameObject container = GameObject.FindWithTag("Container");
        if (container == null) return false;
        Rigidbody cb = container.GetComponent<Rigidbody>();
        Vector3 cpos = cb != null ? cb.position : container.transform.position;
        Quaternion inv = Quaternion.Inverse(cb != null ? cb.rotation : container.transform.rotation);

        GrainOperations[] grains = System.Array.FindAll(rock.rockObject.GetComponentsInChildren<GrainOperations>(true), g => !Grain.Disappeared(g.gameObject));
        int n = grains.Length;
        if (n == 0) return false;
        float[] x = new float[n], y = new float[n], z = new float[n], r = new float[n], top = new float[n];
        int[] first = new int[n], count = new int[n];
        List<Vector4> pts = new List<Vector4>();          // shaped grains' corners or member spheres: x, y above the floor, z, radius
        double s3 = 0, s4 = 0;
        float cx = cyl ? axis.x : (box.x + box.y) / 2f, cz = cyl ? axis.y : (box.z + box.w) / 2f;
        for (int i = 0; i < n; i++)
        {
            GrainOperations g = grains[i];
            Transform t = g.transform;
            Vector3 q = inv * (t.position - cpos);
            // Horizontal from the axis (box: from its centre), height above the floor
            x[i] = q.x - cx; z[i] = q.z - cz; y[i] = q.y - floor;
            ShapedGrain shaped = g as ShapedGrain;
            double d;
            if (shaped != null && shaped.surfacePoints != null && shaped.surfacePoints.Length > 0)
            {
                Vector3 ls = t.localScale;                  // as Results.dat writes it
                float lo = Mathf.Min(ls.x, Mathf.Min(ls.y, ls.z)), hi = Mathf.Max(ls.x, Mathf.Max(ls.y, ls.z));
                d = hi - lo > 1e-6f * hi ? Math.Pow(Math.Abs((double)ls.x * ls.y * ls.z), 1.0 / 3.0) : ls.x;   // results.sphere_diameters
                bool clump = shaped is ClumpOperations;
                Vector3 s = g.MadeScale();
                first[i] = pts.Count; count[i] = shaped.surfacePoints.Length;
                float best = float.NegativeInfinity;
                foreach (Vector4 p in shaped.surfacePoints)
                {
                    Vector3 w = t.position + t.rotation * new Vector3(p.x * s.x, p.y * s.y, p.z * s.z);
                    Vector3 qp = inv * (w - cpos);
                    float rad = clump ? p.w * Mathf.Abs(s.x) : 0f;
                    pts.Add(new Vector4(qp.x - cx, qp.y - floor, qp.z - cz, rad));
                    best = Mathf.Max(best, qp.y - floor + rad);
                }
                top[i] = best;
                r[i] = -1f;                                 // marks a shaped grain
            }
            else
            {
                SphereCollider sphere = g.GetComponent<SphereCollider>();
                float radius;
                if (sphere != null && sphere.enabled)
                {
                    Vector3 s = t.lossyScale;
                    radius = sphere.radius * Mathf.Max(Mathf.Abs(s.x), Mathf.Max(Mathf.Abs(s.y), Mathf.Abs(s.z)));
                }
                else
                {
                    float volume = SphereVolume(g, sphere);
                    radius = volume > 0f ? (float)Math.Pow(3.0 * volume / (4.0 * Math.PI), 1.0 / 3.0) : 0f;
                }
                r[i] = radius;
                top[i] = y[i] + radius;
                d = 2.0 * radius;
            }
            s3 += d * d * d; s4 += d * d * d * d;
        }
        if (!(s3 > 0)) return false;
        double cell = 2.0 * s4 / s3;

        // Highest top per cell
        Dictionary<long, float> highest = new Dictionary<long, float>();
        Dictionary<long, Vector2> centre = new Dictionary<long, Vector2>();
        for (int i = 0; i < n; i++)
        {
            long ix = (long)Math.Floor(x[i] / cell), iz = (long)Math.Floor(z[i] / cell);
            long key = ix * 100003L + iz;
            float tp = top[i];
            float best;
            if (!highest.TryGetValue(key, out best) || tp > best) highest[key] = tp;
            if (!centre.ContainsKey(key)) centre[key] = new Vector2((float)((ix + 0.5) * cell), (float)((iz + 0.5) * cell));
        }
        List<float> tops = new List<float>(), all = new List<float>();
        float halfX = (box.y - box.x) / 2f, halfZ = (box.w - box.z) / 2f;
        foreach (KeyValuePair<long, float> kv in highest)
        {
            Vector2 c = centre[kv.Key];
            bool inside = cyl ? Mathf.Sqrt(c.x * c.x + c.y * c.y) <= wallR : (Mathf.Abs(c.x) <= halfX && Mathf.Abs(c.y) <= halfZ);
            all.Add(kv.Value);
            if (inside) tops.Add(kv.Value);
        }
        if (tops.Count == 0) tops = all;
        tops.Sort();
        int m = tops.Count;
        double h = m % 2 == 1 ? tops[m / 2] : 0.5 * ((double)tops[m / 2 - 1] + tops[m / 2]);
        if (!(h > 0)) return false;

        // Solid volume below the surface
        double solid = 0;
        Region reg = new Region { cyl = cyl, radius = wallR, halfX = halfX, halfZ = halfZ, top = h };
        for (int i = 0; i < n; i++)
        {
            if (r[i] < 0f)
            {
                solid += ShapedVolume((ShapedGrain)grains[i], pts, first[i], count[i], reg);
                continue;
            }
            double rad = r[i], below = h - (y[i] - rad);     // height of the part of the sphere below the plane
            if (below <= 0) continue;
            if (below >= 2 * rad) solid += 4.0 / 3.0 * Math.PI * rad * rad * rad;
            else solid += Math.PI * below * below * (3 * rad - below) / 3.0;
        }
        double area = cyl ? Math.PI * wallR * (double)wallR : (box.y - box.x) * (double)(box.w - box.z);
        height = (float)h;
        fraction = (float)(solid / (area * h));
        return true;
    }

    // The whole-pack region in the frame of the points: floor at 0, top at `top`, the cylinder's
    // radius about the axis or the box's half widths about its centre
    struct Region
    {
        public bool cyl;
        public double radius, halfX, halfZ, top;
        public bool Inside(double px, double pz)
        {
            return cyl ? px * px + pz * pz <= radius * radius : Math.Abs(px) <= halfX && Math.Abs(pz) <= halfZ;
        }
    }

    // One Polyhedron or Clump grain's volume inside the region (density.pack_solid_volume)
    static double ShapedVolume(ShapedGrain g, List<Vector4> pts, int first, int count, Region reg)
    {
        bool clump = g is ClumpOperations;
        double V = g.grainVolume;
        double zlo = double.PositiveInfinity, zhi = double.NegativeInfinity;
        double xlo = double.PositiveInfinity, xhi = double.NegativeInfinity, wlo = double.PositiveInfinity, whi = double.NegativeInfinity;
        bool allIn = true, allOut = true;
        for (int k = 0; k < count; k++)
        {
            Vector4 p = pts[first + k];
            zlo = Math.Min(zlo, p.y - p.w); zhi = Math.Max(zhi, p.y + p.w);
            xlo = Math.Min(xlo, p.x - p.w); xhi = Math.Max(xhi, p.x + p.w);
            wlo = Math.Min(wlo, p.z - p.w); whi = Math.Max(whi, p.z + p.w);
            if (reg.cyl)
            {
                double rho = Math.Sqrt((double)p.x * p.x + (double)p.z * p.z);
                if (rho + p.w > reg.radius) allIn = false;
                if (rho - p.w < reg.radius) allOut = false;
            }
        }
        if (!reg.cyl)
        {
            allIn = xlo >= -reg.halfX && xhi <= reg.halfX && wlo >= -reg.halfZ && whi <= reg.halfZ;
            allOut = xhi <= -reg.halfX || xlo >= reg.halfX || whi <= -reg.halfZ || wlo >= reg.halfZ;
        }
        if (zhi <= 0 || zlo >= reg.top) return 0;
        // (density._lateral_state: a polyhedron whose corners all lie outside a circle is not taken as outside it)
        if (reg.cyl ? (clump && allOut) : allOut) return 0;
        if (allIn && zlo >= 0 && zhi <= reg.top) return V;
        if (allIn && !clump)
        {
            int[] tri = ShapeLibrary.Get(g.shapeId).triangles;
            double whole = ClipBelow(pts, first, tri, double.PositiveInfinity);
            if (whole == 0) return 0;
            return V * (ClipBelow(pts, first, tri, reg.top) - ClipBelow(pts, first, tri, 0.0)) / whole;
        }
        return V * ColumnShare(g, pts, first, count, clump, reg);
    }

    // Signed volume of the closed triangle mesh (corners pts[first + i], triangles tri) below the plane
    // y = c: each triangle clipped to y <= c, its tetrahedron taken from a point of the plane, so the
    // cut face the plane closes adds nothing; c = infinity gives the whole volume, of the same sign
    static double ClipBelow(List<Vector4> pts, int first, int[] tri, double c)
    {
        double ox = 0, oy = double.IsInfinity(c) ? 0 : c, oz = 0;
        double total = 0;
        for (int k = 0; k + 2 < tri.Length; k += 3)
        {
            int nPoly = 0;
            for (int e = 0; e < 3; e++)
            {
                Vector4 a = pts[first + tri[k + e]], b = pts[first + tri[k + (e + 1) % 3]];
                bool ina = a.y <= c, inb = b.y <= c;
                if (ina) { px[nPoly] = a.x; py[nPoly] = a.y; pz[nPoly] = a.z; nPoly++; }
                if (ina != inb)
                {
                    double t = (c - a.y) / ((double)b.y - a.y);
                    px[nPoly] = a.x + t * (b.x - a.x); py[nPoly] = c; pz[nPoly] = a.z + t * (b.z - a.z); nPoly++;
                }
            }
            for (int j = 1; j + 1 < nPoly; j++)
            {
                double ax = px[0] - ox, ay = py[0] - oy, az = pz[0] - oz;
                double bx = px[j] - ox, by = py[j] - oy, bz = pz[j] - oz;
                double cx = px[j + 1] - ox, cy = py[j + 1] - oy, cz = pz[j + 1] - oz;
                total += (ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)) / 6.0;
            }
        }
        return total;
    }
    static readonly double[] px = new double[4], py = new double[4], pz = new double[4];

    // Share of the grain's shape inside the region, from Columns x Columns vertical columns over its
    // footprint: each column's chord through the shape (a clump: the union of its spheres' chords; a
    // polyhedron: the line clipped by its face planes) is exact, and the share is the chord length
    // inside (column inside the cross-section, chord cut to 0..top) over all the chord length
    static double ColumnShare(ShapedGrain g, List<Vector4> pts, int first, int count, bool clump, Region reg)
    {
        double x0 = double.PositiveInfinity, x1 = double.NegativeInfinity, z0 = double.PositiveInfinity, z1 = double.NegativeInfinity;
        for (int k = 0; k < count; k++)
        {
            Vector4 p = pts[first + k];
            x0 = Math.Min(x0, p.x - p.w); x1 = Math.Max(x1, p.x + p.w);
            z0 = Math.Min(z0, p.z - p.w); z1 = Math.Max(z1, p.z + p.w);
        }
        // a polyhedron's outward face planes: n . p <= off
        int[] tri = null;
        int faces = 0;
        if (!clump)
        {
            tri = ShapeLibrary.Get(g.shapeId).triangles;
            faces = tri.Length / 3;
            if (planes.Length < 4 * faces) planes = new double[4 * faces];
            double mx = 0, my = 0, mz = 0;
            for (int k = 0; k < count; k++) { Vector4 p = pts[first + k]; mx += p.x; my += p.y; mz += p.z; }
            mx /= count; my /= count; mz /= count;
            for (int f = 0; f < faces; f++)
            {
                Vector4 a = pts[first + tri[3 * f]], b = pts[first + tri[3 * f + 1]], c = pts[first + tri[3 * f + 2]];
                double ux = b.x - a.x, uy = b.y - a.y, uz = b.z - a.z, vx = c.x - a.x, vy = c.y - a.y, vz = c.z - a.z;
                double nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
                double off = nx * a.x + ny * a.y + nz * a.z;
                if (nx * mx + ny * my + nz * mz > off) { nx = -nx; ny = -ny; nz = -nz; off = -off; }   // outward
                planes[4 * f] = nx; planes[4 * f + 1] = ny; planes[4 * f + 2] = nz; planes[4 * f + 3] = off;
            }
        }
        double hx = (x1 - x0) / Columns, hz = (z1 - z0) / Columns;
        double total = 0, inside = 0;
        for (int i = 0; i < Columns; i++)
        {
            double cxp = x0 + (i + 0.5) * hx;
            for (int j = 0; j < Columns; j++)
            {
                double czp = z0 + (j + 0.5) * hz;
                bool lateral = reg.Inside(cxp, czp);
                if (clump)
                {
                    // union of the spheres' chords: sort-free merge of at most `count` intervals
                    int m = 0;
                    for (int k = 0; k < count; k++)
                    {
                        Vector4 p = pts[first + k];
                        double dx = cxp - p.x, dz = czp - p.z, q = (double)p.w * p.w - dx * dx - dz * dz;
                        if (q <= 0) continue;
                        double hh = Math.Sqrt(q);
                        if (lo.Length <= m) { Array.Resize(ref lo, 2 * lo.Length); Array.Resize(ref hi, 2 * hi.Length); }
                        lo[m] = p.y - hh; hi[m] = p.y + hh; m++;
                    }
                    if (m == 0) continue;
                    Array.Sort(lo, hi, 0, m);
                    double runLo = lo[0], runHi = hi[0];
                    for (int k = 1; k <= m; k++)
                    {
                        if (k < m && lo[k] <= runHi) { runHi = Math.Max(runHi, hi[k]); continue; }
                        total += runHi - runLo;
                        if (lateral) inside += Math.Max(0, Math.Min(runHi, reg.top) - Math.Max(runLo, 0));
                        if (k < m) { runLo = lo[k]; runHi = hi[k]; }
                    }
                }
                else
                {
                    double ylo = double.NegativeInfinity, yhi = double.PositiveInfinity;
                    bool empty = false;
                    for (int f = 0; f < faces && !empty; f++)
                    {
                        double nx = planes[4 * f], ny = planes[4 * f + 1], nz = planes[4 * f + 2], off = planes[4 * f + 3];
                        double rest = off - nx * cxp - nz * czp;      // ny y <= rest
                        if (Math.Abs(ny) < 1e-15) { if (rest < 0) empty = true; continue; }
                        double yb = rest / ny;
                        if (ny > 0) yhi = Math.Min(yhi, yb); else ylo = Math.Max(ylo, yb);
                        if (ylo >= yhi) empty = true;
                    }
                    if (empty || double.IsInfinity(ylo) || double.IsInfinity(yhi)) continue;
                    total += yhi - ylo;
                    if (lateral) inside += Math.Max(0, Math.Min(yhi, reg.top) - Math.Max(ylo, 0));
                }
            }
        }
        return total > 0 ? inside / total : 0;
    }
    static double[] planes = new double[64 * 4];
    static double[] lo = new double[64], hi = new double[64];
}
