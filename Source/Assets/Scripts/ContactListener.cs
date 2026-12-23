using UnityEngine;

// Put on each grain by ContactPhysics when Rolling Resistance is above 0: hands the engine's contacts
// of the step just simulated (points, normal and the normal impulse the solver applied) to
// ContactPhysics, which applies the rolling resistance before the next step. Without it the engine
// reports no contacts and costs nothing extra, so runs with Rolling Resistance = 0 are unchanged.
public class ContactListener : MonoBehaviour
{
    public ContactPhysics.GrainRec rec;

    void OnCollisionEnter(Collision collision) { ContactPhysics.Report(rec, collision); }
    void OnCollisionStay(Collision collision) { ContactPhysics.Report(rec, collision); }
}
