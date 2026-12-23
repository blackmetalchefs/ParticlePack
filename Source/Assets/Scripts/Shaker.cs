using UnityEngine;
using System;

// Moves the container. Every method here is called from FixedUpdate, once per physics step,
// so the motion depends on simulated time only, never on the frame rate.
//
// Three kinds of motion:
// - Jitter: the 1.3 "Shake Transversely" / "Shake Rotationally" keys (and the K and M keys).
// - Tap: one vertical tap of a tap-density tester (see TapOffset).
// - Sideways shake: a sine along x after deposition (see ShakeOffset).
public class Shaker
{
    public GameObject container;
    public Rock rock;
    Rigidbody body;                 // the container's, once it has one (Place)


    System.Random jitterRandom = new System.Random(1);
    float jitterClock = 0;          // simulated seconds since the last 1.3-style jump

    // Where the container has been told to be (MovePosition / MoveRotation act at the next physics step)
    bool targetKnown = false;
    Vector3 targetPosition;
    Quaternion targetRotation;

    // A cemented or hidden bed moves rigidly with the container: its pose in the container's frame,
    // noted in the step it was cemented or hidden
    System.Collections.Generic.Dictionary<Bed, Pose> cementedInContainer = new System.Collections.Generic.Dictionary<Bed, Pose>();

    //===================================================================
    public void SetSeed(int seed)
    {
        jitterRandom = new System.Random(seed);
    }

    //===================================================================
    // 1.3 jitter. In 1.3 this ran once per rendered frame, and 1.3 capped every frame at
    // Fixed Delta Time of real time (Time.maximumDeltaTime), which is Fixed Delta Time x Time Scale
    // of simulated time (0.05 s, five physics steps, with the lab's settings) whenever the frame
    // rate is 100 per second or lower, as it is in the lab's runs (Target Frame Rate 30, or a
    // 60 Hz screen). To keep the same strength, one jump is made every Fixed Delta Time x Time Scale
    // of simulated time, whatever the frame rate.
    // Each jump puts the container at a random offset of up to Shaking Fraction x container size on
    // each axis from its rest position, and at a random tilt of up to 180 x Shaking Rotation Fraction
    // degrees about each axis from its rest rotation (the tilt is as in 1.3). 1.3 added each offset to
    // where the container already was, so the container wandered without bound (2.4 units in 15
    // simulated seconds in one test); here it stays within the offset of its rest position.
    public void Jitter(bool isShaking, bool isShakingR, float shakingFraction, float shakingRFraction,
                       float stepTime, float jumpInterval, Vector3 restPosition, Quaternion restRotation)
    {
        if (isShaking == false && isShakingR == false) { jitterClock = 0; return; }
        jitterClock += stepTime;
        if (jitterClock + 1e-6f < jumpInterval) { return; }
        jitterClock = 0;

        if (targetKnown == false) { NoteCurrentPose(); }
        Vector3 position = targetPosition;
        Quaternion rotation = targetRotation;
        if (isShaking == true)
        {
            Vector3 boxScale = container.GetComponent<Transform>().localScale;
            position = restPosition + new Vector3(Uniform() * shakingFraction * boxScale.x, Uniform() * shakingFraction * boxScale.y, Uniform() * shakingFraction * boxScale.z);
        }
        if (isShakingR == true)
        {
            Quaternion shakeR = Quaternion.Euler(180 * Uniform() * shakingRFraction, 180 * Uniform() * shakingRFraction, 180 * Uniform() * shakingRFraction);
            rotation = restRotation * shakeR;
        }
        Place(position, rotation);
    }

    float Uniform()
    {
        return (float)(2.0 * jitterRandom.NextDouble() - 1.0);
    }

    //===================================================================
    // One tap, as a tap-density tester does it: a cam lifts the cylinder by the tap height, lets it
    // fall freely, and the cylinder stops dead on the anvil at its rest height. The powder falls
    // with the cylinder and hits the floor at the speed of that fall, sqrt(2 g height).
    //
    // Within one tap period (1 / Tap Rate):
    //   lift:  smooth rise (half a cosine) from 0 to height in liftTime
    //   fall:  free fall, height - g t^2 / 2, for fallTime = sqrt(2 height / g)
    //   rest:  at the rest height for the remainder, so the powder comes to rest before the next lift
    // The lift is never faster than (pi / 2) x fallTime: then the container's deceleration at the top
    // of the lift stays below g and the powder is not thrown off the floor before the fall.
    public static float TapFallTime(float height, float g)
    {
        return Mathf.Sqrt(2f * height / g);
    }

    public static float TapMinimumPeriod(float height, float g)
    {
        return (1f + Mathf.PI / 2f) * TapFallTime(height, g);
    }

    // Height of the container above its rest height, at time t (simulated seconds) into one tap
    public static float TapOffset(float t, float height, float period, float g)
    {
        float fallTime = TapFallTime(height, g);
        float liftTime = Mathf.Max((Mathf.PI / 2f) * fallTime, (period - fallTime) / 2f);
        if (t <= 0) { return 0; }
        if (t < liftTime) { return height * (1f - Mathf.Cos(Mathf.PI * t / liftTime)) / 2f; }
        float tf = t - liftTime;
        if (tf < fallTime) { return Mathf.Max(height - g * tf * tf / 2f, 0f); }
        return 0;
    }

    //===================================================================
    // Sideways shake after deposition: the container moves along x as
    //   x(t) = amplitude * envelope(t) * sin(2 pi f t),   f = Shake Frequency,
    // amplitude = Shaking Fraction x the container's inner width along x (its diameter for a
    // cylinder), the same scale 1.3 used for one jump. The envelope rises from 0 to 1 over the first
    // cycle and falls back to 0 over the last one (over half the duration if that is shorter), so the
    // container starts and stops without a jolt and ends exactly where it started.
    public static float ShakeOffset(float t, float duration, float amplitude, float frequency)
    {
        if (t <= 0 || t >= duration) { return 0; }
        float ramp = Mathf.Min(1f / frequency, duration / 2f);
        float envelope = Mathf.Min(1f, Mathf.Min(t / ramp, (duration - t) / ramp));
        return amplitude * envelope * Mathf.Sin(2f * Mathf.PI * frequency * t);
    }

    //===================================================================
    // Put the container at restPosition + offset, upright (restRotation), at the end of this physics step.
    // Cemented beds move with it.
    public void MoveTo(Vector3 restPosition, Quaternion restRotation, Vector3 offset)
    {
        Place(restPosition + offset, restRotation);
    }

    //===================================================================
    // Move the container to a new pose at the end of this physics step (cemented beds follow in
    // FollowCementedBeds). Nothing moves until the container has its Rigidbody: it builds its walls and
    // body in its own Start, which can come after the first physics steps (one grain shaken, or a jump
    // every step at Time Scale 1 or below). Every call before that threw a NullReferenceException, so a
    // run that worked before moves exactly as before.
    void Place(Vector3 position, Quaternion rotation)
    {
        if (body == null) { body = container.GetComponent<Rigidbody>(); }
        if (body == null) { return; }
        body.MovePosition(position);
        body.MoveRotation(rotation);
        targetPosition = position;
        targetRotation = rotation;
        targetKnown = true;
        rock.WakeUp();   // a sleeping grain would hang in the air while the floor drops away
    }

    void NoteCurrentPose()
    {
        targetPosition = container.GetComponent<Transform>().position;
        targetRotation = container.GetComponent<Transform>().rotation;
        targetKnown = true;
    }

    //===================================================================
    // Called once per physics step, after the container has been told where to go. A cemented bed
    // keeps the pose relative to the container that it had in the step it was cemented, so it moves,
    // tilts and comes back to rest with the container. A hidden bed (Disappear After Deposition) does
    // the same from the step it was hidden: it is not simulated, but it is saved, so it must stay where
    // it was in the container rather than where it was in the world when the 1.3 jitter had moved the
    // container (the save writes grains in the container's rest frame).
    public void FollowCementedBeds()
    {
        Transform containerNow = container.GetComponent<Transform>();
        foreach (Bed bed in rock.beds)
        {
            bool hidden = bed.bedObject.activeSelf == false;
            if (bed.cemented == false && hidden == false) { cementedInContainer.Remove(bed); continue; }
            if (cementedInContainer.ContainsKey(bed) == false)
            {
                // Cemented or hidden in this step: its grains lie where the container is now (before this step's move)
                Transform bedNow = bed.bedObject.GetComponent<Transform>();
                Quaternion inverse = Quaternion.Inverse(containerNow.rotation);
                cementedInContainer[bed] = new Pose(inverse * (bedNow.position - containerNow.position), inverse * bedNow.rotation);
            }
            if (targetKnown == false) { continue; }   // the container has never been moved
            Pose inContainer = cementedInContainer[bed];
            if (hidden)
            {
                // Inactive: no physics, so its transform is set directly to where the container will be
                // after this step
                bed.bedObject.GetComponent<Transform>().SetPositionAndRotation(targetPosition + targetRotation * inContainer.position,
                                                                               targetRotation * inContainer.rotation);
                continue;
            }
            Rigidbody bedBody = bed.bedObject.GetComponent<Rigidbody>();
            bedBody.MovePosition(targetPosition + targetRotation * inContainer.position);
            bedBody.MoveRotation(targetRotation * inContainer.rotation);
        }
    }

    //===================================================================
    // For the log at a save: how far each cemented bed is from its place in the container
    // (0 when it has followed every move of the container)
    public void LogCementedBeds()
    {
        Transform containerNow = container.GetComponent<Transform>();
        foreach (Bed bed in rock.beds)
        {
            if (bed.cemented == false || cementedInContainer.ContainsKey(bed) == false) { continue; }
            Pose inContainer = cementedInContainer[bed];
            Transform bedNow = bed.bedObject.GetComponent<Transform>();
            float turned = Quaternion.Angle(bedNow.rotation, containerNow.rotation * inContainer.rotation);
            float moved = (bedNow.position - (containerNow.position + containerNow.rotation * inContainer.position)).magnitude;
            Debug.Log("Cemented bed " + (bed.bedNumber + 1) + ": " + turned.ToString("0.####", System.Globalization.CultureInfo.InvariantCulture) + " degrees and "
                      + moved.ToString("0.#####", System.Globalization.CultureInfo.InvariantCulture) + " units from its place in the container");
        }
    }
}
