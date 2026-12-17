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

    // Shake After Deposition: frequency of the sideways sine, in cycles per simulated second.
    // Not a parameter yet. 5 Hz gives 20 physics steps per cycle at Fixed Delta Time 0.01.
    public const float SideShakeFrequency = 5f;

    System.Random jitterRandom = new System.Random(1);
    float jitterClock = 0;          // simulated seconds since the last 1.3-style jump
    Vector3 lastOffset = Vector3.zero;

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

        Vector3 offset = lastOffset;
        if (isShaking == true)
        {
            Vector3 boxScale = container.GetComponent<Transform>().localScale;
            offset = new Vector3(Uniform() * shakingFraction * boxScale.x, Uniform() * shakingFraction * boxScale.y, Uniform() * shakingFraction * boxScale.z);
            container.GetComponent<Rigidbody>().MovePosition(restPosition + offset);
            rock.MoveCementedGrains(offset - lastOffset, Quaternion.identity);
            lastOffset = offset;
            rock.WakeUp();
        }

        if (isShakingR == true)
        {
            Quaternion shakeR = Quaternion.Euler(180 * Uniform() * shakingRFraction, 180 * Uniform() * shakingRFraction, 180 * Uniform() * shakingRFraction);
            container.GetComponent<Rigidbody>().MoveRotation(restRotation * shakeR);
            rock.MoveCementedGrains(new Vector3(), shakeR);
            rock.WakeUp();
        }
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
    //   x(t) = amplitude * envelope(t) * sin(2 pi f t),   f = SideShakeFrequency,
    // amplitude = Shaking Fraction x the container's inner width along x (its diameter for a
    // cylinder), the same scale 1.3 used for one jump. The envelope rises from 0 to 1 over the first
    // cycle and falls back to 0 over the last one (over half the duration if that is shorter), so the
    // container starts and stops without a jolt and ends exactly where it started.
    public static float ShakeOffset(float t, float duration, float amplitude)
    {
        if (t <= 0 || t >= duration) { return 0; }
        float ramp = Mathf.Min(1f / SideShakeFrequency, duration / 2f);
        float envelope = Mathf.Min(1f, Mathf.Min(t / ramp, (duration - t) / ramp));
        return amplitude * envelope * Mathf.Sin(2f * Mathf.PI * SideShakeFrequency * t);
    }

    //===================================================================
    // Put the container at restPosition + offset, upright (restRotation), at the end of this physics step.
    // Cemented beds move with it, as they do with the 1.3 jitter.
    public void MoveTo(Vector3 restPosition, Quaternion restRotation, Vector3 offset)
    {
        container.GetComponent<Rigidbody>().MovePosition(restPosition + offset);
        container.GetComponent<Rigidbody>().MoveRotation(restRotation);
        Vector3 step = offset - lastOffset;
        if (step != Vector3.zero) { rock.MoveCementedGrains(step, Quaternion.identity); }
        lastOffset = offset;
        rock.WakeUp();   // a sleeping grain would hang in the air while the floor drops away
    }

    public void ResetMotion()
    {
        lastOffset = Vector3.zero;
    }
}
