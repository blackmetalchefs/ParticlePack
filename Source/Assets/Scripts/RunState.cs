using System.Collections.Generic;
using System.Globalization;
using System.Text;

// What the run is doing right now, shared between scripts.
// The run controller (BuildWorld) writes these; anything else only reads them.
public static class RunState
{
    // One of: deposit, settle, tap, shake, settle2, save (docs/FANG_LAB_SPEC.md, section 3).
    public static string Phase = "deposit";

    // Simulated seconds since the run started, at the start of the current physics step.
    // A double: a float has only about 0.0001 s resolution after 1000 s.
    public static double SimTime = 0;

    // The phases so far, in order, for RunInfo.json. The current phase has End < 0.
    public class PhaseRecord
    {
        public string Name;
        public double Start;
        public double End = -1;
    }
    public static List<PhaseRecord> Phases = new List<PhaseRecord>();

    // True when the latest settle phase met the speed rule, false when Settle Max Time ran out
    public static bool Settled = false;

    // Tapping (docs/FANG_LAB_SPEC.md, section 9.2), for RunInfo.json. Fractions are the program's own
    // whole-container values (PackMeasure); NaN until measured (written as null).
    public static float PouredFraction = float.NaN;   // after the first settle
    public static float FinalFraction = float.NaN;    // at the final save
    public static int TapsDone = 0;
    public static bool TapPlateauReached = false;
    // Cohesion step ratio (ContactPhysics.StepRatio, section 9.1); NaN (null) when Cohesion is 0
    public static double CohesionStepRatio = double.NaN;

    //===================================================================
    // The phases as a JSON list: [{"name": "deposit", "t_start": 0.0, "t_end": 3.0}, ...].
    // A phase still running ends now.
    public static string PhasesJson(double now)
    {
        StringBuilder json = new StringBuilder("[");
        for (int i = 0; i < Phases.Count; i++)
        {
            PhaseRecord p = Phases[i];
            double end = p.End >= 0 ? p.End : now;
            if (i > 0) json.Append(", ");
            json.Append("{\"name\": \"" + p.Name + "\", \"t_start\": " + Seconds(p.Start) + ", \"t_end\": " + Seconds(end) + "}");
        }
        return json.Append("]").ToString();
    }

    public static string Seconds(double t)
    {
        return System.Math.Round(t, 4).ToString("0.0###", CultureInfo.InvariantCulture);
    }
}
