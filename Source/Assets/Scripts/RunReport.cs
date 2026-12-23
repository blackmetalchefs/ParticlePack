using UnityEngine;
using System.Globalization;
using System.Text;

// Writes RunInfo.json next to Results.dat (docs/FANG_LAB_SPEC.md, section 5).
// Lengths are in simulation units and use the Results.dat axes: z is up.
public static class RunReport
{
    //===================================================================
    public static void WriteRunInfo(string saveFolder, string version, int seed, GameObject container,
                                    int grainCountGoal, int requestedGrains, int savedGrains, int disappearedGrains, ParameterGroup parameters)
    {
        StringBuilder json = new StringBuilder();
        json.Append("{\n");
        json.Append("  \"version\": " + Text(version) + ",\n");
        json.Append("  \"seed\": " + seed.ToString(CultureInfo.InvariantCulture) + ",\n");
        json.Append("  \"container\": " + ContainerJson(container) + ",\n");
        // grain_count_goal is the parameter; requested_grains is what the program set out to make
        // once each bed's and grain group's share was rounded to whole grains
        json.Append("  \"grain_count_goal\": " + grainCountGoal.ToString(CultureInfo.InvariantCulture) + ",\n");
        json.Append("  \"requested_grains\": " + requestedGrains.ToString(CultureInfo.InvariantCulture) + ",\n");
        json.Append("  \"saved_grains\": " + savedGrains.ToString(CultureInfo.InvariantCulture) + ",\n");
        json.Append("  \"lost_grains\": " + LostGrains.Count.ToString(CultureInfo.InvariantCulture) + ",\n");
        // Only when a group has Disappear At Bottom on: its grains that touched the bottom and were hidden,
        // which are not in the pack (requested = saved + lost + disappeared, unless deposition was cut short)
        if (disappearedGrains >= 0) json.Append("  \"disappeared_grains\": " + disappearedGrains.ToString(CultureInfo.InvariantCulture) + ",\n");
        json.Append("  \"lost\": " + LostGrains.CountsJson() + ",\n");
        // The pack stands higher than the container: grains at rest above the rim, kept (Containment.cs)
        json.Append("  \"overfilled\": " + (Containment.Overfilled() ? "true" : "false") + ",\n");
        json.Append("  \"phases\": " + RunState.PhasesJson(RunState.SimTime) + ",\n");
        json.Append("  \"settled\": " + (RunState.Settled ? "true" : "false") + ",\n");
        // The first settle's verdict (the poured pack): settled describes only the last settle phase
        json.Append("  \"poured_settled\": " + (RunState.PouredSettled ? "true" : "false") + ",\n");
        // Tapping (section 9.2): the program's own whole-container fractions (PackMeasure.cs)
        json.Append("  \"poured_fraction\": " + Number(RunState.PouredFraction) + ",\n");
        json.Append("  \"final_fraction\": " + Number(RunState.FinalFraction) + ",\n");
        json.Append("  \"taps_done\": " + RunState.TapsDone.ToString(CultureInfo.InvariantCulture) + ",\n");
        json.Append("  \"tap_plateau_reached\": " + (RunState.TapPlateauReached ? "true" : "false") + ",\n");
        // Cohesion (section 9.1): (C R*/m) dt^2 / Cohesion Range of the smallest grains of the binding group (the
        // largest ratio / limit); null without cohesion
        json.Append("  \"cohesion_step_ratio\": " + (double.IsNaN(RunState.CohesionStepRatio) || double.IsInfinity(RunState.CohesionStepRatio)
                    ? "null" : RunState.CohesionStepRatio.ToString("R", CultureInfo.InvariantCulture)) + ",\n");
        // That group's limit (Clump 0.05, other types 0.5, 0.005 with a Bounciness above 0), so ratio <= limit
        // in every accepted run; null without cohesion
        json.Append("  \"cohesion_step_limit\": " + (double.IsNaN(RunState.CohesionStepLimit) || double.IsInfinity(RunState.CohesionStepLimit)
                    ? "null" : ((float)RunState.CohesionStepLimit).ToString("R", CultureInfo.InvariantCulture)) + ",\n");
        // Test options in force (Containment.cs, ContactPhysics.cs; refused without -testOptions): [] in a normal run
        json.Append("  \"test_options\": " + TestOptions.Json() + ",\n");
        json.Append("  \"parameters\": {");
        if (parameters != null)
        {
            for (int i = 0; i < parameters.parameterName.Length; i++)
            {
                json.Append(i == 0 ? "\n    " : ",\n    ");
                json.Append(Text(parameters.parameterName[i]) + ": " + Text(parameters.parameterValue[i]));
            }
            if (parameters.parameterName.Length > 0) json.Append("\n  ");
        }
        json.Append("}\n}\n");

        System.IO.File.WriteAllText(saveFolder + "/RunInfo.json", json.ToString());
    }
    //===================================================================

    //===================================================================
    // The space grains can occupy, measured from the container's own walls as they are now.
    // Cylinder: inner wall radius from the side mesh (built with inner radius InnerDiameter/2),
    // floor = top face of the bottom cover, height = floor to top of the side wall.
    // Box: inner faces of the four walls and the bottom. size = [x, y, z] with z up.
    static string ContainerJson(GameObject container)
    {
        Transform walls = container.transform;
        float floorY = walls.Find("Bottom").GetComponent<Collider>().bounds.max.y;

        CylinderOperations cylinder = container.GetComponent<CylinderOperations>();
        if (cylinder != null)
        {
            Transform side = walls.Find("Side");
            Vector3 axis = side.TransformPoint(Vector3.zero);
            float radius = cylinder.InnerDiameter / 2f;
            float diameterX = 2f * (side.TransformPoint(new Vector3(radius, 0, 0)) - axis).magnitude;   // Results.dat x
            float diameterY = 2f * (side.TransformPoint(new Vector3(0, 0, radius)) - axis).magnitude;   // Results.dat y
            float height = side.TransformPoint(new Vector3(0, 1, 0)).y - floorY;
            // A Container Scale with x != z would give an elliptical cylinder, with no single diameter.
            // Such a Cylinder is refused at start (exit 2), so isRound is always true here; the check
            // stays so that RunInfo.json could never report one diameter for an ellipse.
            bool isRound = Mathf.Abs(diameterX - diameterY) <= 1e-6f * Mathf.Max(diameterX, diameterY);
            return "{\"type\": \"Cylinder\", \"inner_diameter\": " + (isRound ? Number(diameterX) : "null")
                   + ", \"inner_diameters\": [" + Number(diameterX) + ", " + Number(diameterY) + "]"
                   + ", \"height\": " + Number(height) + ", \"floor_z\": " + Number(floorY) + "}";
        }

        float sizeX = walls.Find("Right").GetComponent<Collider>().bounds.min.x - walls.Find("Left").GetComponent<Collider>().bounds.max.x;
        float sizeY = walls.Find("Back").GetComponent<Collider>().bounds.min.z - walls.Find("Front").GetComponent<Collider>().bounds.max.z;
        float sizeZ = walls.Find("Back").GetComponent<Collider>().bounds.max.y - floorY;
        return "{\"type\": \"Box\", \"size\": [" + Number(sizeX) + ", " + Number(sizeY) + ", " + Number(sizeZ) + "], \"floor_z\": " + Number(floorY) + "}";
    }
    //===================================================================

    //===================================================================
    // JSON has no NaN or Infinity: a value that could not be computed is null
    static string Number(float value)
    {
        if (float.IsNaN(value) || float.IsInfinity(value)) return "null";
        return value.ToString("R", CultureInfo.InvariantCulture);
    }

    static string Text(string value)
    {
        StringBuilder s = new StringBuilder("\"");
        foreach (char c in value)
        {
            if (c == '"' || c == '\\') { s.Append('\\').Append(c); }
            else if (c < ' ') { s.Append("\\u").Append(((int)c).ToString("x4")); }
            else { s.Append(c); }
        }
        return s.Append('"').ToString();
    }
    //===================================================================
}
