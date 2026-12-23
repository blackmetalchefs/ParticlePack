using UnityEngine;
using System;
using System.Collections.Generic;

// The pack's height and packing fraction as the program sees them while it runs, for tapping to a
// plateau, the TAP log lines, TapCurve.csv and RunInfo.json (docs/FANG_LAB_SPEC.md, section 9.2).
// The Python tools stay the reference for packing fractions; this is the same measurement as their
// density.whole_pack, and the two agree on the same pack of Type Sphere grains of uniform scale (to
// 0.002). A stretched sphere is the ellipsoid, which both take as the sphere of equal volume: the same
// height, but that sphere pokes through the wall where the ellipsoid lies against it on its short
// axis, and only the tools cut it there (about 1 % higher here at Scale [1 1 2]). For Cube and
// Realistic grains they differ: the Python tools take the sphere of diameter (ScaleX ScaleY ScaleZ)^(1/3)
// from Results.dat, which is not those grains' volume; this takes their mesh volume:
//
// Height: the free surface, the median over square cells (side 2 x D43, the volume-weighted mean
// diameter sum d^4 / sum d^3, laid from the container's axis) whose centres lie inside the container,
// of the highest grain top (centre height + radius) among the grains centred in the cell
// (density.surface_height). A few grains standing high raise only the cells they are in, and the
// median ignores them.
// Fraction: the grains' volume below that height (a grain cut by it counts with its part below, a
// spherical cap) over the container's cross-section times the height above the floor.
// Each grain is its sphere (collider radius) or, for other shapes, the sphere of equal volume, the
// volume taken with the whole Scale vector (ContactPhysics.GrainVolume).
public static class PackMeasure
{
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

        GrainOperations[] grains = rock.rockObject.GetComponentsInChildren<GrainOperations>(true);
        int n = grains.Length;
        if (n == 0) return false;
        float[] x = new float[n], y = new float[n], z = new float[n], r = new float[n];
        double s3 = 0, s4 = 0;
        for (int i = 0; i < n; i++)
        {
            GrainOperations g = grains[i];
            Transform t = g.transform;
            SphereCollider sphere = g.GetComponent<SphereCollider>();
            float radius;
            if (sphere != null && sphere.enabled)
            {
                Vector3 s = t.lossyScale;
                radius = sphere.radius * Mathf.Max(Mathf.Abs(s.x), Mathf.Max(Mathf.Abs(s.y), Mathf.Abs(s.z)));
            }
            else
            {
                float volume = ContactPhysics.GrainVolume(g);
                radius = volume > 0f ? (float)Math.Pow(3.0 * volume / (4.0 * Math.PI), 1.0 / 3.0) : 0f;
            }
            Vector3 q = inv * (t.position - cpos);
            // Horizontal from the axis (box: from its centre), height above the floor
            float cx = cyl ? axis.x : (box.x + box.y) / 2f, cz = cyl ? axis.y : (box.z + box.w) / 2f;
            x[i] = q.x - cx; z[i] = q.z - cz; y[i] = q.y - floor; r[i] = radius;
            double d = 2.0 * radius;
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
            float top = y[i] + r[i];
            float best;
            if (!highest.TryGetValue(key, out best) || top > best) highest[key] = top;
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
        for (int i = 0; i < n; i++)
        {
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
}
