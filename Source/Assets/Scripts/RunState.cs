// What the run is doing right now, shared between scripts.
// The run controller (BuildWorld) writes these; anything else only reads them.
public static class RunState
{
    // One of: deposit, settle, tap, shake, settle2, save (docs/FANG_LAB_SPEC.md, section 3).
    public static string Phase = "deposit";

    // Simulated seconds since the run started (Time.time of the latest physics step).
    public static float SimTime = 0f;
}
