using UnityEngine;
using System.Collections;
using System.IO;
using System;
using System.Threading.Tasks;
using System.Globalization;

public class BuildWorld : MonoBehaviour {

    public enum ContainerType { Box, Cylinder };

    [Header("Container")]
    public ContainerType containerType = ContainerType.Box;
    //string ContainerName = "Cylinder";
    public Vector3 ContainerScale = new Vector3(1, 1, 1);
    public bool modifyScaleAutomatically = false;
    public float bufferLength = 0f;
    [Range(0, 0.99f)]
    public float estimatedPorosity = .30f;
    [Range(0,1)]
    public float containerDynamicFriction = 0.6f;
    [Range(0, 1)]
    public float containerStaticFriction = 0.6f;
    [Range(0, 1)]
    public float containerBounciness = 0f;
    PhysicMaterialCombine containerFrictionCombine = PhysicMaterialCombine.Average;
    PhysicMaterialCombine containerBounceCombine = PhysicMaterialCombine.Average;

    GameObject Container;
    GameObject userCamera;
    public Color backgroundColor = Color.black;
    bool isContainerVisible = true;

    [Header("Simulation Parameters")]
    public float FixedDeltaTime = .01f;
    [Range(1,100)]
    public int SolverIterationCount = 100;
    public int velocitySolverIterationCount = 30;
    public float SleepThreshold = .5f;
    public float BounceThreshold = 20f;
    public float TimeScale = 5f;
    public int TargetFrameRate = 30;
    public float contactOffset = .001f;

    [Header("Shaking Parameters")]
    public bool shakeTransversely = false;
    public bool shakeRotationaly = false;
    public bool stabilizeCamera = false;
    public float ShakingFraction = .002f;
    public float ShakingRotationFraction = .002f;
    Shaker shaker;

    [Header("Folders Parameters")]
    public string projectFolderPath = "./";
    public string pdfFolderName = "PDFs";
    public string saveFolderName = "Output";
    public bool createNewFolderAutomatically;
    public bool overrideOutputFolder;

    [Header("Particle Groups")]
    public bool useVolumeProportion = false;
    public int grainCountGoal = 1000;
    public Bed[] beds;

    [Header("Deposion Parameters")]
    public bool automaticDepostion = false;
    public float depostionRatePerSec = 10;
    //public bool autoFixedSolverDeltaTimeAtEnd = false;

    [Header("Saving Parameters")]
    public bool saveRockAutomatically = false;
    public bool saveDataFile = true;
    public bool saveRockFile = true;
    public bool saveGrainsFile = true;
    public bool exitAutomatically = false;

    [Header("Rock")]
    Rock rock;

    bool cementationActive = false;
    bool disappearActive = false;


    [Header("Project")]
    public bool autoLoadConfigFile = false;
    public string projectNotes;
    public string configFileName = "Parameters.txt";

    // Fang lab run parameters (docs/FANG_LAB_SPEC.md, section 4)
    [Header("Run Parameters")]
    public int randomSeed = 0;                  // 0 picks a seed and logs it
    public float maxRunTime = 0;                // wall-clock seconds, 0 = no cap; reaching it is exit 5
    public float settleMaxTime = 30;            // simulated seconds; 0 saves at once, as 1.3 did
    public float settleSpeedThreshold = 0.02f;  // units per simulated second
    public float settleHoldTime = 1;            // simulated seconds
    public bool savePouredState = false;

    [Header("Agitation Parameters")]
    public int tapCount = 0;
    public float tapHeight = 1f;                // simulation units (a grain is about 1 unit across)
    public float tapRate = 0.8f;                // taps per simulated second (at most 0.86 for a height of 1)
    public bool shakeAfterDeposition = false;
    public float shakeDuration = 0;             // simulated seconds
    public float shakeFrequency = 5;            // cycles per simulated second
    public bool lidDuringAgitation = true;

    public const string Version = "1.4-fl";
    string parameterFilePath = "";
    ParameterGroup configFile;                  // the file as read, for RunInfo.json
    bool finished = false;                      // set once the program has decided to exit

    // Phase controller (docs/FANG_LAB_SPEC.md, section 3). It runs in FixedUpdate, once per
    // physics step, so a run goes through the same steps with and without a window:
    // deposit -> settle -> (tap and/or shake, if asked) -> settle2 -> save.
    double simTime = 0;                         // simulated seconds at the start of this physics step
    double phaseStart = 0;                      // simulated time the current phase began
    double nextSpawnTime = 0;                   // simulated time the next grain may be made
    bool depositStarted = false;
    bool depositFinished = false;
    bool phasesDone = false;                    // nothing more for the controller to do
    // Settling (StepSettle): the grains that can move, and where they were when the current hold window began
    Rigidbody[] windowGrains = null;
    Vector3[] windowPositions = null;
    double windowStart = 0;
    Vector3 containerRestPosition;              // the container's rest pose: where it was built; taps and
    Quaternion containerRestRotation = Quaternion.identity;   // shakes return it there, and saves use its frame
    bool lidClosedForAgitation = false;
    bool manualSpawnRequested = false;          // Q or E pressed since the last grain was made
    bool manualSaveRequested = false;           // F5 pressed since the last physics step
    string preparedSaveFolder = null;           // set once the save folder has been checked and emptied
    bool finalSaved = false;

    // UI
    GameObject uiText;

    //===================================================================
    // Use this for initialization
    void Start () {
        // Any exception anywhere (also in other scripts) ends the run with exit code 4
        Application.logMessageReceived += OnLogMessage;
        Application.SetStackTraceLogType(LogType.Log, StackTraceLogType.None);
        try
        {
            StartRun();
        }
        catch (Exception e)
        {
            Fail(e);
        }
    }
    //===================================================================
    void StartRun () {

        Screen.fullScreen = false;

        // UI
        uiText = GameObject.FindGameObjectWithTag("UI");        


        Application.runInBackground = true;
        Application.targetFrameRate = TargetFrameRate;

        // Load configuration file (always when -params is given)
        if (autoLoadConfigFile == true || GetCommandLineValue("-params") != null)
        {
            LoadConfigurationFile();
        }

        // Command-line options override the file
        string projectArgument = GetCommandLineValue("-project");
        if (projectArgument != null) { projectFolderPath = projectArgument; }
        string seedArgument = GetCommandLineValue("-seed");
        if (seedArgument != null)
        {
            if (int.TryParse(seedArgument, NumberStyles.Integer, CultureInfo.InvariantCulture, out randomSeed) == false)
            {
                throw new ParameterException("command line -seed '" + seedArgument + "' is not a whole number");
            }
        }

        // Batch mode has nobody to press F5 or close the window
        if (Application.isBatchMode == true)
        {
            if (saveRockAutomatically == false)
            {
                throw new ParameterException("Save Rock Automatically = False: in batch mode nothing would be saved");
            }
            if (exitAutomatically == false)
            {
                Debug.Log("Exit Automatically = False is treated as True in batch mode");
                exitAutomatically = true;
            }
        }

        // Random seed: 0 picks one (not from the clock, so runs started together differ),
        // and the log line lets every run be repeated
        int seed = randomSeed;
        while (seed == 0) { seed = BitConverter.ToInt32(Guid.NewGuid().ToByteArray(), 0) & int.MaxValue; }
        Rock.SetSeed(seed);
        Debug.Log("PARTICULA START version=" + Version + " seed=" + seed + " params=" + Quote(parameterFilePath));
        if (1.0 / depostionRatePerSec < (double)FixedDeltaTime * TimeScale)
        {
            Debug.Log("Deposition Rate Per Sec = " + depostionRatePerSec.ToString(CultureInfo.InvariantCulture) + " is above the cap of one grain per Fixed Delta Time x Time Scale: "
                      + (1.0 / ((double)FixedDeltaTime * TimeScale)).ToString("0.###", CultureInfo.InvariantCulture) + " grains per simulated second will be used");
        }


        // Construct rock
        rock = new Rock(beds, grainCountGoal, projectFolderPath, pdfFolderName, useVolumeProportion);
        
        // Construct container
        string ContainerName = containerType.ToString();
        GameObject ContainerPrefab = Resources.Load("Containers/" + ContainerName) as GameObject;
        ContainerPrefab.GetComponent<ContainerOperations>().setContainerScale(ContainerScale);
        ContainerPrefab.GetComponent<ContainerOperations>().bufferLength = bufferLength;

        if (modifyScaleAutomatically == true)
        {
            float grainVolume = rock.GetVolume() * rock.grainCountGoal;
            ContainerScale = ContainerPrefab.GetComponent<ContainerOperations>().GetScaleFromVolume(grainVolume, estimatedPorosity);
            ContainerPrefab.GetComponent<ContainerOperations>().setContainerScale(ContainerScale);
        }

        ContainerPrefab.GetComponent<ContainerOperations>().containerDynamicFriction = containerDynamicFriction;
        ContainerPrefab.GetComponent<ContainerOperations>().containerStaticFriction = containerStaticFriction;
        ContainerPrefab.GetComponent<ContainerOperations>().containerBounciness = containerBounciness;
        ContainerPrefab.GetComponent<ContainerOperations>().containerFrictionCombine = containerFrictionCombine;
        ContainerPrefab.GetComponent<ContainerOperations>().containerBounceCombine = containerBounceCombine;
        Container = Instantiate(ContainerPrefab);
        containerRestPosition = Container.GetComponent<Transform>().position;
        containerRestRotation = Container.GetComponent<Transform>().rotation;

        // Attach Camera
        userCamera = Camera.main.gameObject;
        userCamera.GetComponent<CameraController>().Container = Container;
        userCamera.GetComponent<CameraController>().initializeCamera(Container.GetComponent<ContainerOperations>().getInitialCameraPosition(), Container.GetComponent<ContainerOperations>().getInitialLookLocation());
        userCamera.GetComponent<CameraController>().isStabilizeCamera = stabilizeCamera;

        // Load Beds and Grains
        rock.container = Container;
        Container.GetComponent<ContainerOperations>().rock = rock;

        // Attach Shaker to Container
        shaker = new Shaker();
        shaker.container = Container;
        shaker.rock = rock;
        shaker.SetSeed(Rock.seed);

        OnValidate();

    }
    //===================================================================
    // Update is called once per rendered frame: wall-clock limit and the keyboard only.
    // Everything that moves grains or the container happens in FixedUpdate.
    void Update () {
        if (finished == true) { return; }
        try
        {
            UpdateRun();
        }
        catch (Exception e)
        {
            Fail(e);
        }
    }
    //===================================================================
    void UpdateRun () {

        if (maxRunTime > 0 && Time.realtimeSinceStartup > maxRunTime)
        {
            // After a complete save the run has done its job: exit 0
            if (finalSaved == true) { Finish(); }
            else { Fail(5, "Max Run Time of " + maxRunTime.ToString(CultureInfo.InvariantCulture) + " s reached before the run finished"); }
            return;
        }

        // Input. Keys that make grains or save are handed to the next physics step.
        if (Input.GetKey(KeyCode.Q) || Input.GetKeyDown(KeyCode.E)) { manualSpawnRequested = true; }
        if (Input.GetKeyUp(KeyCode.C)) { stabilizeCamera = !stabilizeCamera;}
        if (Input.GetKeyUp(KeyCode.F5) == true)
        {
            updateText("Saving...");
            manualSaveRequested = true;
        }

        if (Input.GetKeyDown(KeyCode.J)) { ShakingFraction += .0001f;}
        if (Input.GetKeyDown(KeyCode.H)) {ShakingFraction -= .0001f; }
        if (Input.GetKeyDown(KeyCode.N)) {ShakingRotationFraction += .0001f;}
        if (Input.GetKeyDown(KeyCode.B)) { ShakingRotationFraction -= .0001f;}
        if (Input.GetKeyUp(KeyCode.K)) { shakeTransversely = !shakeTransversely;}
        if (Input.GetKeyUp(KeyCode.M)) { shakeRotationaly = !shakeRotationaly;}

        if (Input.GetKeyUp(KeyCode.R)) { automaticDepostion = !automaticDepostion;}
        if (Input.GetKeyUp(KeyCode.Escape)) {CloseApplication();}
        if (Input.GetKeyUp(KeyCode.G)) {Physics.gravity = new Vector3(0, -1f * Mathf.Abs(Physics.gravity.y + 9.81f), 0);}
        if (Input.GetKeyUp(KeyCode.X)) { rock.CementAndUnCement(false); }
        if (Input.GetKeyUp(KeyCode.Z)) { rock.CementAndUnCement(true);}
        if (Input.GetKeyUp(KeyCode.P)) {
            if (backgroundColor == Color.black) { backgroundColor = Color.white; }
            else {backgroundColor = Color.black; }
            Camera.main.backgroundColor = backgroundColor; 
        }
        if (Input.GetKeyUp(KeyCode.O))
        {
            isContainerVisible = !isContainerVisible;
            Container.GetComponent<ContainerOperations>().SetVisibility(isContainerVisible);
        }
        
        if (Input.GetKeyDown(KeyCode.Equals)) { TimeScale += 0.2f; }
        if (Input.GetKeyDown(KeyCode.Minus)) { TimeScale -= 0.2f; }

        if (Input.GetKeyDown(KeyCode.Y)) { FixedDeltaTime += 0.001f; }
        if (Input.GetKeyDown(KeyCode.T)) { FixedDeltaTime -= 0.001f; }

        if (Input.GetKeyDown(KeyCode.F1)) { Application.Quit(); }

        OnValidate();

    }
    //===================================================================
    // FixedUpdate is called once per physics step, just before the step is simulated
    void FixedUpdate () {
        if (finished == true || rock == null) { return; }
        try
        {
            StepRun();
        }
        catch (Exception e)
        {
            Fail(e);
        }
    }
    //===================================================================
    void StepRun () {
        float dt = Time.fixedDeltaTime;
        RunState.SimTime = simTime;

        // F5: save the pack as it is now; after deposition, exit too if Exit Automatically (as 1.3)
        if (manualSaveRequested == true)
        {
            manualSaveRequested = false;
            SaveFinal();
            if (exitAutomatically == true && depositFinished == true)
            {
                Finish();
                return;
            }
        }

        // 1.3 shaking (Shake Transversely / Shake Rotationally, keys K and M). While the tap or
        // shake phase runs, that phase alone moves the container.
        if (RunState.Phase != "tap" && RunState.Phase != "shake")
        {
            shaker.Jitter(shakeTransversely, shakeRotationaly, ShakingFraction, ShakingRotationFraction, dt, FixedDeltaTime * TimeScale,
                          containerRestPosition, containerRestRotation);
        }

        // A phase that ends in this step hands over to the next one in the same step,
        // so Settle Max Time = 0 saves in the step the last grain is made, as 1.3 did.
        for (int handovers = 0; handovers < 10 && phasesDone == false && finished == false; handovers++)
        {
            if (StepPhase(dt) == false) { break; }
        }
        shaker.FollowCementedBeds();

        simTime += dt;
    }
    //===================================================================
    // One physics step of the current phase. Returns true when the phase ended in this step.
    bool StepPhase(float dt)
    {
        switch (RunState.Phase)
        {
            case "deposit": return StepDeposit();
            case "settle":
            case "settle2": return StepSettle();
            case "tap": return StepTap(dt);
            case "shake": return StepShake(dt);
            default: return false;
        }
    }
    //===================================================================
    // Make grains at Deposition Rate Per Sec, but at most one grain every Fixed Delta Time x Time Scale
    // simulated seconds. 1.3 made at most one grain per rendered frame, and a frame was that long
    // (see Shaker.Jitter), so a lab file with Deposition Rate Per Sec = 100, Fixed Delta Time = 0.01 and
    // Time Scale = 5 rained 20 grains per simulated second; it still does. Raining faster throws many
    // more grains out of the container (in one 300-grain test: 35 % at 100 per second, none at 20).
    bool StepDeposit()
    {
        bool wanted = automaticDepostion == true || manualSpawnRequested == true;
        if (wanted == false || simTime < nextSpawnTime - 1e-6) { return false; }
        manualSpawnRequested = false;

        if (cementationActive == true)
        {
            rock.beds[rock.currentBed].CementAndUncement(true);
            cementationActive = false;
        }
        if (disappearActive == true)
        {
            rock.beds[rock.currentBed].AppearAndDisappear(false);
            disappearActive = false;
        }

        if (depositStarted == false)
        {
            depositStarted = true;
            BeginPhase("deposit");
        }
        rock.instantiateGrain();
        // Next grain one interval later; a schedule that has fallen behind does not catch up in bursts
        nextSpawnTime = Math.Max(nextSpawnTime + SpawnInterval(), simTime);

        if (rock.beds[rock.currentBed].IsDeposted() == true)
        {
            AfterBedOperations();
        }
        if (rock.IsDeposted() == true)
        {
            depositFinished = true;
            // Shake Transversely / Shake Rotationally shake from the first grain on and stop here, where
            // 1.3 saved the pack; the container goes back to rest so the grains can settle. In a window,
            // K and M start them again at any time.
            if (shakeTransversely == true || shakeRotationaly == true)
            {
                shakeTransversely = false;
                shakeRotationaly = false;
                shaker.MoveTo(containerRestPosition, containerRestRotation, Vector3.zero);
                Debug.Log("Shake Transversely / Shake Rotationally: stopped at the end of deposition, container back at rest");
            }
            BeginPhase("settle");
            return true;
        }
        return false;
    }
    //===================================================================
    // Settling, judged over hold windows of Settle Hold Time simulated seconds. At the start of a
    // window the position of every grain that can move is noted. At its end the pack is settled when
    // no grain has moved further than Settle Speed Threshold x Settle Hold Time from where it was
    // (so the threshold is a mean speed over the window) and no grain has appeared or gone; otherwise
    // a new window starts from where the grains are now. A grain jittering in place (instantaneous
    // speed above the threshold, but going nowhere) does not stop the pack from settling; a grain
    // still falling, or one just made, does. Settle Max Time after the phase began ends it anyway.
    // Positions are compared only at the end of each window, so the cost per step stays low.
    bool StepSettle()
    {
        bool speedRuleMet = false;
        if (windowGrains == null)
        {
            StartHoldWindow();
        }
        else if (simTime - windowStart >= settleHoldTime - 1e-6)
        {
            speedRuleMet = GrainsStayedPut();
            if (speedRuleMet == false) { StartHoldWindow(); }
        }
        bool outOfTime = simTime - phaseStart >= settleMaxTime - 1e-6;
        if (speedRuleMet == false && outOfTime == false) { return false; }

        RunState.Settled = speedRuleMet;
        Debug.Log(RunState.Phase + ": " + (speedRuleMet ? "no grain moved faster than " + settleSpeedThreshold.ToString(CultureInfo.InvariantCulture) + " units/s on average over "
                  + settleHoldTime.ToString(CultureInfo.InvariantCulture) + " s" : "Settle Max Time reached before the grains settled"));

        if (RunState.Phase == "settle")
        {
            EndPhase();
            if (savePouredState == true && saveRockAutomatically == true) { SavePoured(); }
            if (tapCount > 0) { BeginAgitation("tap"); }
            else if (shakeAfterDeposition == true && shakeDuration > 0) { BeginAgitation("shake"); }
            else { BeginSave(); }
        }
        else
        {
            BeginSave();
        }
        return true;
    }
    //===================================================================
    // Tapping: Tap Count taps of Tap Height at Tap Rate (one tap is described in Shaker.TapOffset)
    bool StepTap(float dt)
    {
        float period = 1f / tapRate;
        double tapPhaseLength = tapCount * (double)period;
        if (simTime - phaseStart >= tapPhaseLength - 1e-6)
        {
            EndPhase();
            if (shakeAfterDeposition == true && shakeDuration > 0) { BeginAgitation("shake"); }
            else { EndAgitation(); }
            return true;
        }
        // Where the container must be at the end of this step
        double t = simTime + dt - phaseStart;
        int tapNumber = (int)Math.Floor(t / period);
        float timeInTap = (float)(t - tapNumber * (double)period);
        float lift = tapNumber < tapCount ? Shaker.TapOffset(timeInTap, tapHeight, period, Gravity()) : 0f;
        shaker.MoveTo(containerRestPosition, containerRestRotation, new Vector3(0, lift, 0));
        return false;
    }
    //===================================================================
    // Sideways shake after deposition (the motion is described in Shaker.ShakeOffset)
    bool StepShake(float dt)
    {
        if (simTime - phaseStart >= shakeDuration - 1e-6)
        {
            EndPhase();
            EndAgitation();
            return true;
        }
        float t = (float)(simTime + dt - phaseStart);
        float amplitude = ShakingFraction * Container.GetComponent<ContainerOperations>().scale.x;
        shaker.MoveTo(containerRestPosition, containerRestRotation, new Vector3(Shaker.ShakeOffset(t, shakeDuration, amplitude, shakeFrequency), 0, 0));
        return false;
    }
    //===================================================================
    void BeginAgitation(string phase)
    {
        if (RunState.Phase != "tap" && RunState.Phase != "shake")
        {
            if (lidDuringAgitation == true) { CloseLid(); }
        }
        BeginPhase(phase);
    }

    void EndAgitation()
    {
        // Back exactly to the rest pose before settle2 (also undoes any 1.3 jitter before the agitation)
        shaker.MoveTo(containerRestPosition, containerRestRotation, Vector3.zero);
        if (lidClosedForAgitation == true)
        {
            Container.GetComponent<ContainerOperations>().Lid.SetActive(false);
            lidClosedForAgitation = false;
            rock.WakeUp();
            Debug.Log("Lid During Agitation: lid opened");
        }
        BeginPhase("settle2");
    }
    //===================================================================
    // Lid During Agitation: close the lid unless it is closed already. A lid that appeared inside
    // grains standing above the rim would throw them out, so then it stays open (with a log line).
    void CloseLid()
    {
        GameObject lid = Container.GetComponent<ContainerOperations>().Lid;
        if (lid == null || lid.activeSelf == true) { return; }
        Mesh lidMesh = lid.GetComponent<MeshFilter>().sharedMesh;
        float lidBottom = lid.GetComponent<Transform>().TransformPoint(new Vector3(0, lidMesh.bounds.min.y, 0)).y;
        float highestGrainTop = float.NegativeInfinity;
        foreach (Collider grain in rock.rockObject.GetComponentsInChildren<Collider>())
        {
            highestGrainTop = Mathf.Max(highestGrainTop, grain.bounds.max.y);
        }
        if (highestGrainTop >= lidBottom)
        {
            Debug.Log("Lid During Agitation: lid left open, grains reach " + highestGrainTop.ToString(CultureInfo.InvariantCulture)
                      + " and the lid's underside is at " + lidBottom.ToString(CultureInfo.InvariantCulture));
            return;
        }
        lid.SetActive(true);
        lidClosedForAgitation = true;
        Debug.Log("Lid During Agitation: lid closed");
    }
    //===================================================================
    void BeginSave()
    {
        if (saveRockAutomatically == false)
        {
            // A windowed run without automatic saving waits for F5
            phasesDone = true;
            updateText("Done: press F5 to save");
            return;
        }
        BeginPhase("save");
        phasesDone = true;
        updateText("Saving...");
        SaveFinal();
        EndPhase();
        if (exitAutomatically == true) { Finish(); }
    }
    //===================================================================
    // Phase bookkeeping: RunState, the PHASE log line and the list for RunInfo.json
    void BeginPhase(string phase)
    {
        if (RunState.Phases.Count > 0 && RunState.Phases[RunState.Phases.Count - 1].End < 0) { EndPhase(); }
        RunState.Phase = phase;
        RunState.Phases.Add(new RunState.PhaseRecord { Name = phase, Start = simTime });
        phaseStart = simTime;
        windowGrains = null;
        Debug.Log("PARTICULA PHASE name=" + phase + " t=" + RunState.Seconds(simTime));
        if (phase != "save") { updateText("Phase: " + phase); }
    }

    void EndPhase()
    {
        if (RunState.Phases.Count > 0) { RunState.Phases[RunState.Phases.Count - 1].End = simTime; }
    }
    //===================================================================
    // The grains that can move: active and not cemented
    Rigidbody[] MovingGrains()
    {
        System.Collections.Generic.List<Rigidbody> moving = new System.Collections.Generic.List<Rigidbody>();
        foreach (Rigidbody body in rock.rockObject.GetComponentsInChildren<Rigidbody>())
        {
            if (body.isKinematic == false) { moving.Add(body); }
        }
        return moving.ToArray();
    }

    void StartHoldWindow()
    {
        windowGrains = MovingGrains();
        windowPositions = new Vector3[windowGrains.Length];
        for (int i = 0; i < windowGrains.Length; i++) { windowPositions[i] = windowGrains[i].position; }
        windowStart = simTime;
    }

    // True when the same grains are there as at the start of the window and none has moved further
    // than Settle Speed Threshold x Settle Hold Time
    bool GrainsStayedPut()
    {
        Rigidbody[] now = MovingGrains();
        if (now.Length != windowGrains.Length) { return false; }
        float allowed = settleSpeedThreshold * settleHoldTime;
        for (int i = 0; i < windowGrains.Length; i++)
        {
            Rigidbody grain = windowGrains[i];
            // a grain destroyed (fell out), switched off or cemented since the window began
            if (grain == null || grain.gameObject.activeInHierarchy == false || grain.isKinematic == true) { return false; }
            if ((grain.position - windowPositions[i]).sqrMagnitude > allowed * allowed) { return false; }
        }
        return true;
    }

    double SpawnInterval()
    {
        return Math.Max(1.0 / depostionRatePerSec, (double)FixedDeltaTime * TimeScale);
    }

    static float Gravity()
    {
        float g = Mathf.Abs(Physics.gravity.y);
        return g > 0 ? g : 9.81f;
    }
    //===================================================================
    // Editor function, does not affect the EXE
    void OnValidate()
    {
        // Validate
        SolverIterationCount = Mathf.RoundToInt(Mathf.Clamp(SolverIterationCount, 1, float.MaxValue));
        velocitySolverIterationCount = Mathf.RoundToInt(Mathf.Clamp(velocitySolverIterationCount, 1, float.MaxValue));

        TimeScale = Mathf.Clamp(TimeScale, 0, float.MaxValue);
        FixedDeltaTime = Mathf.Clamp(FixedDeltaTime, 0, float.MaxValue);

        SleepThreshold = Mathf.Clamp(SleepThreshold, 0, float.MaxValue);
        BounceThreshold = Mathf.Clamp(BounceThreshold, 0, float.MaxValue);

        ShakingFraction = Mathf.Clamp(ShakingFraction, 0, .1f);
        ShakingRotationFraction = Mathf.Clamp(ShakingRotationFraction, 0, .1f);

        // Apply
        Physics.defaultSolverIterations = SolverIterationCount;
        Physics.defaultSolverVelocityIterations = velocitySolverIterationCount;

        Time.timeScale = TimeScale;
        Time.fixedDeltaTime = FixedDeltaTime;
        Time.maximumDeltaTime = Time.fixedDeltaTime;

        Physics.sleepThreshold = SleepThreshold;
        Physics.bounceThreshold = BounceThreshold;
        Physics.defaultContactOffset = contactOffset;

        Camera.main.GetComponent<CameraController>().isStabilizeCamera = stabilizeCamera;
        Camera.main.backgroundColor = backgroundColor;

    }
    //===================================================================
    // A bed is complete: as in 1.3, the next bed starts Wait After Deposition simulated seconds
    // later, and the cement / disappear settings of the finished bed act when it starts.
    private void AfterBedOperations()
    {
        nextSpawnTime = simTime + rock.beds[rock.currentBed].waitAfterDepostion + SpawnInterval();
        cementationActive = rock.beds[rock.currentBed].cementAfterDeposition;
        disappearActive = rock.beds[rock.currentBed].disappearAfterDeposition;
    }
    //===================================================================
    // The save folder is checked (and emptied when Override Output Folder = True) once per run,
    // at the first save, so Results_poured.dat survives the final save.
    private string PrepareSaveFolder()
    {
        if (preparedSaveFolder != null) { return preparedSaveFolder; }
        string saveFolder;
        saveFolder = Path.Combine(projectFolderPath, saveFolderName);
        DirectoryInfo directoryInfo  = new DirectoryInfo(saveFolder);

        if (directoryInfo.Exists == false)
        {
            if (createNewFolderAutomatically == true)
            {
                directoryInfo.Create();
                directoryInfo = new DirectoryInfo(saveFolder);
            }
            else {
                throw new Exception("save folder " + directoryInfo.FullName + " does not exist and Create New Folder Automatically = False");
            }
        }

        if (FileOperations.IsDirectoryEmpty(directoryInfo) == false)
        {
            if (overrideOutputFolder == true)
            {
                FileOperations.EmptyDirectory(directoryInfo);
            }
            else {
                throw new Exception("save folder " + directoryInfo.FullName + " is not empty and Override Output Folder = False");
            }
        }
        preparedSaveFolder = directoryInfo.FullName;
        return preparedSaveFolder;
    }
    //===================================================================
    // Save Poured State: Results_poured.dat (same format as Results.dat) after the first settle
    private void SavePoured()
    {
        string saveFolder = PrepareSaveFolder();
        string results = Path.Combine(saveFolder, "Results.dat");
        string poured = Path.Combine(saveFolder, "Results_poured.dat");
        ContainerFrame.Set(Container.GetComponent<Transform>(), containerRestPosition, containerRestRotation);
        LostGrains.FinalPass();     // grains outside the container now are lost, not saved
        DataSaver.saveLocationData(rock, saveFolder);
        if (File.Exists(poured)) { File.Delete(poured); }
        File.Move(results, poured);
        WriteRunInfoAndLog("poured", saveFolder);
    }
    //===================================================================
    // Saves the files the parameters ask for; a folder that cannot be used is an error (exit 4).
    private void SaveFinal()
    {
        string saveFolder = PrepareSaveFolder();
        ContainerFrame.Set(Container.GetComponent<Transform>(), containerRestPosition, containerRestRotation);
        LostGrains.FinalPass();     // grains outside the container now are lost, not saved
        if(saveDataFile) DataSaver.saveLocationData(rock, saveFolder);
        if (saveGrainsFile) DataSaver.saveSingleGrainsMesh(rock, saveFolder);
        if (saveRockFile) DataSaver.saveMeshData(rock, saveFolder);
        WriteRunInfoAndLog("final", saveFolder);
        finalSaved = true;
        resetText();
    }
    //===================================================================
    // RunInfo.json and the SAVED log line
    private void WriteRunInfoAndLog(string state, string saveFolder)
    {
        shaker.LogCementedBeds();
        int savedGrains = rock.GetGrainObjectsNumber();
        int requestedGrains = rock.grainCountGoal;
        // RunInfo.json describes the container at its rest pose, the frame the grains are saved in:
        // put it there for the measurement and back where it was (no physics step happens in between)
        Transform container = Container.GetComponent<Transform>();
        Vector3 positionNow = container.position;
        Quaternion rotationNow = container.rotation;
        container.SetPositionAndRotation(containerRestPosition, containerRestRotation);
        Physics.SyncTransforms();
        RunReport.WriteRunInfo(saveFolder, Version, Rock.seed, Container, requestedGrains, savedGrains, configFile);
        container.SetPositionAndRotation(positionNow, rotationNow);
        Physics.SyncTransforms();
        Debug.Log("PARTICULA SAVED state=" + state + " grains=" + savedGrains + " requested=" + requestedGrains
                  + " lost=" + (requestedGrains - savedGrains) + " folder=" + Quote(saveFolder));
    }
    //===================================================================
    private void CloseApplication()
    {
        Application.Quit();
    }
    //===================================================================
    // Ending the run (docs/FANG_LAB_SPEC.md, sections 2 and 3)
    private void Finish()
    {
        finished = true;
        Debug.Log("PARTICULA DONE code=0");
        Application.Quit(0);
    }

    private void Fail(Exception e)
    {
        if (e is ParameterException) { Fail(2, e.Message); }
        else if (e is PsdException) { Fail(3, e.Message); }
        else { Fail(4, e.GetType().Name + ": " + e.Message); }
    }

    private void Fail(int code, string message)
    {
        if (finished == true) { return; }
        finished = true;
        Debug.Log("PARTICULA ERROR code=" + code + " msg=" + Quote(message));
        Application.Quit(code);
    }

    private void OnLogMessage(string condition, string stackTrace, LogType type)
    {
        if (type == LogType.Exception) { Fail(4, condition); }
    }

    // A log value in double quotes, with / for every backslash so a shell-style parser reads it unchanged
    public static string Quote(string value)
    {
        return "\"" + value.Replace('\\', '/').Replace('"', '\'').Replace('\r', ' ').Replace('\n', ' ') + "\"";
    }

    // The value after a command-line option, or null when the option is not given
    private static string GetCommandLineValue(string option)
    {
        string[] args = Environment.GetCommandLineArgs();
        for (int i = 0; i < args.Length - 1; i++)
        {
            if (args[i] == option) { return args[i + 1]; }
        }
        if (args.Length > 0 && args[args.Length - 1] == option)
        {
            throw new ParameterException("command line option " + option + " has no value");
        }
        return null;
    }
    //===================================================================
    private void updateText(string text)
    {
        uiText.GetComponent<UnityEngine.UI.Text>().text = text;        
    }

    //===================================================================
    private void resetText()
    {
        uiText.GetComponent<UnityEngine.UI.Text>().text = "Mustafa Al Ibrahim (Mustafa.Geoscientist@Outlook.com)\nAll Rights Reserved, 2019, Version 1.12";
    }
    //===================================================================
    public void LoadConfigurationFile()
    {

        // -params <file>, or <exe>_Data/Parameters.txt as in 1.3
        parameterFilePath = GetCommandLineValue("-params");
        if (parameterFilePath == null)
        {
            parameterFilePath = FileOperations.GetApplicationDirectory() + configFileName;
        }

        //uiText.GetComponent<UnityEngine.UI.Text>().text = parameterFilePath;
        configFile = new ParameterGroup(parameterFilePath);

        // Project
        projectNotes = configFile.getString("Notes");

        // Container
        containerType = configFile.getEnum<ContainerType>("Container Type");
        ContainerScale = configFile.getVector3("Container Scale");
        containerDynamicFriction = configFile.getFloat("Container Dynamic Friction");
        containerStaticFriction = configFile.getFloat("Container Static Friction");
        containerBounciness = configFile.getFloat("Container Bounciness");
        modifyScaleAutomatically = configFile.getBoolean("Modify Scale Automatically");
        bufferLength = configFile.getFloat("Buffer Length");
        estimatedPorosity = configFile.getFloat("Estimated Porosity");
        backgroundColor = configFile.getColor("Background Color");

        // Simulation
        FixedDeltaTime = configFile.getFloat("Fixed Delta Time");
        SolverIterationCount = configFile.getInteger("Solver Iteration Count");
        velocitySolverIterationCount = configFile.getInteger("Velocity Solver Iteration Count");
        SleepThreshold = configFile.getFloat("Sleep Threshold");
        BounceThreshold = configFile.getFloat("Bounce Threshold");
        TimeScale = configFile.getFloat("Time Scale");
        TargetFrameRate = configFile.getInteger("Target Frame Rate");
        contactOffset = configFile.getFloat("Contact Offset");

        // Shaking
        shakeTransversely = configFile.getBoolean("Shake Transversely");
        shakeRotationaly = configFile.getBoolean("Shake Rotationally");
        stabilizeCamera = configFile.getBoolean("Stabilize Camera");
        ShakingFraction = configFile.getFloat("Shaking Fraction");
        ShakingRotationFraction = configFile.getFloat("Shaking Rotation Fraction");

        // Folder
        projectFolderPath = configFile.getString("Project Folder Path");
        pdfFolderName = configFile.getString("PDF Folder Name");
        saveFolderName = configFile.getString("Save Folder Name");
        createNewFolderAutomatically = configFile.getBoolean("Create New Folder Automatically");
        overrideOutputFolder = configFile.getBoolean("Override Output Folder");

        // Particle Groups
        useVolumeProportion = configFile.getBoolean("Use Volume Proportion");
        grainCountGoal = configFile.getInteger("Grain Count Goal");
        int nbeds = configFile.getInteger("Number of Beds");
        if (nbeds < 1) { throw new ParameterException("Number of Beds = " + nbeds + ", it must be at least 1"); }

        beds = new Bed[nbeds];
        for (int bedNumber= 0; bedNumber < nbeds; bedNumber++)
        {
            int bedNumberOne = bedNumber+1;
            if (configFile.hasKey("Bed " + bedNumberOne + " Name") == false)
            {
                throw new ParameterException("Number of Beds = " + nbeds + " but the file has no Bed " + bedNumberOne + " section (no key 'Bed " + bedNumberOne + " Name')");
            }
            beds[bedNumber] = new Bed();
            beds[bedNumber].bedName = configFile.getString("Bed " + bedNumberOne + " Name");
            beds[bedNumber].proportion = configFile.getFloat("Bed " + bedNumberOne + " Proportion");
            beds[bedNumber].waitAfterDepostion = configFile.getInteger("Bed " + bedNumberOne + " Wait After Deposition");
            beds[bedNumber].cementAfterDeposition = configFile.getBoolean("Bed " + bedNumberOne + " Cement After Deposition");
            beds[bedNumber].disappearAfterDeposition = configFile.getBoolean("Bed " + bedNumberOne + " Disappear After Deposition");
            int nGrainGroups = configFile.getInteger("Bed " + bedNumberOne + " Number of Grains");
            if (nGrainGroups < 1) { throw new ParameterException("Bed " + bedNumberOne + " Number of Grains = " + nGrainGroups + ", it must be at least 1"); }

            if (nGrainGroups > 0)
            {
                Grain[] grains = new Grain[nGrainGroups];
                for (int grainGroupNumber = 0; grainGroupNumber < nGrainGroups; grainGroupNumber++)
                {

                    int grainGroupNumberOne = grainGroupNumber + 1;
                    if (configFile.hasKey("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Name") == false)
                    {
                        throw new ParameterException("Bed " + bedNumberOne + " Number of Grains = " + nGrainGroups + " but the file has no Bed " + bedNumberOne + " Grain " + grainGroupNumberOne
                            + " section (no key 'Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Name')");
                    }
                    grains[grainGroupNumber] = new Grain();
                    grains[grainGroupNumber].grainName = configFile.getString("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Name");
                    grains[grainGroupNumber].Type = configFile.getEnum<Grain.GrainType>("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Type");
                    grains[grainGroupNumber].parameters = configFile.getString("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Parameters");
                    grains[grainGroupNumber].PDF = configFile.getString("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " PDF");
                    grains[grainGroupNumber].PDFMultiplier = configFile.getFloat("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " PDF Multiplier");
                    grains[grainGroupNumber].PDFOffset = configFile.getFloat("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " PDF Offset");
                    grains[grainGroupNumber].density = configFile.getFloat("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Density");
                    grains[grainGroupNumber].exactVerticalCreation = configFile.getBoolean("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Exact Vertical Creation");   // 1.3 read these two keys swapped
                    grains[grainGroupNumber].disappearAtBottom = configFile.getBoolean("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Disappear At Bottom");
                    grains[grainGroupNumber].proportion = configFile.getFloat("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Proportion");
                    grains[grainGroupNumber].depostionType = configFile.getEnum<Grain.DepostionType>("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Deposition Type");
                    grains[grainGroupNumber].dynamicFriction = configFile.getFloat("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Dynamic Friction");
                    grains[grainGroupNumber].staticFriction = configFile.getFloat("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Static Friction");
                    grains[grainGroupNumber].bounciness = configFile.getFloat("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Bounciness");
                    grains[grainGroupNumber].frictionCombine = configFile.getEnum<PhysicMaterialCombine>("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Friction Combine");
                    grains[grainGroupNumber].bounceCombine = configFile.getEnum<PhysicMaterialCombine>("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Bounce Combine");
                    grains[grainGroupNumber].colorType = configFile.getEnum<Grain.GrainColorType>("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Color Type");
                    grains[grainGroupNumber].baseColor = configFile.getColor("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Base Color");
                    grains[grainGroupNumber].secondaryColor = configFile.getColor("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Secondary Color");
                    grains[grainGroupNumber].scale = configFile.getVector3("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Scale");

                }

                beds[bedNumber].grains = grains;
            }
        }

        // Deposition
        automaticDepostion = configFile.getBoolean("Automatic Deposition");
        depostionRatePerSec = configFile.getFloat("Deposition Rate Per Sec");

        // Saving
        saveRockAutomatically = configFile.getBoolean("Save Rock Automatically");
        saveDataFile = configFile.getBoolean("Save Data File");
        saveRockFile = configFile.getBoolean("Save Rock File");
        saveGrainsFile = configFile.getBoolean("Save Grains File");
        exitAutomatically = configFile.getBoolean("Exit Automatically");

        // Run Parameters (new, optional)
        randomSeed = configFile.getInteger("Random Seed", 0);
        maxRunTime = configFile.getFloat("Max Run Time", 0);
        settleMaxTime = configFile.getFloat("Settle Max Time", 30);
        settleSpeedThreshold = configFile.getFloat("Settle Speed Threshold", 0.02f);
        settleHoldTime = configFile.getFloat("Settle Hold Time", 1);
        savePouredState = configFile.getBoolean("Save Poured State", false);

        // Agitation Parameters (new, optional)
        tapCount = configFile.getInteger("Tap Count", 0);
        tapHeight = configFile.getFloat("Tap Height", 1f);
        tapRate = configFile.getFloat("Tap Rate", 0.8f);
        shakeAfterDeposition = configFile.getBoolean("Shake After Deposition", false);
        shakeDuration = configFile.getFloat("Shake Duration", 0);
        shakeFrequency = configFile.getFloat("Shake Frequency", 5);
        lidDuringAgitation = configFile.getBoolean("Lid During Agitation", true);

        // Every key in the file must be one the program reads
        configFile.CheckUnknownKeys();

        // Values that parse but cannot make a pack
        if (grainCountGoal < 1) { throw new ParameterException("Grain Count Goal = " + grainCountGoal + ", it must be at least 1"); }
        if (estimatedPorosity < 0 || estimatedPorosity >= 1) { throw new ParameterException("Estimated Porosity = " + estimatedPorosity.ToString(CultureInfo.InvariantCulture) + ", it must be at least 0 and below 1"); }
        if (maxRunTime < 0) { throw new ParameterException("Max Run Time = " + maxRunTime.ToString(CultureInfo.InvariantCulture) + ", it must be 0 (no cap) or more"); }
        CheckPhaseParameters();
        float bedProportionSum = 0;
        for (int b = 0; b < beds.Length; b++)
        {
            CheckProportion("Bed " + (b + 1) + " Proportion", beds[b].proportion);
            bedProportionSum += beds[b].proportion;
            float grainProportionSum = 0;
            for (int g = 0; g < beds[b].grains.Length; g++)
            {
                CheckProportion("Bed " + (b + 1) + " Grain " + (g + 1) + " Proportion", beds[b].grains[g].proportion);
                grainProportionSum += beds[b].grains[g].proportion;
            }
            if (grainProportionSum <= 0) { throw new ParameterException("the grain proportions of Bed " + (b + 1) + " add up to 0"); }
        }
        if (bedProportionSum <= 0) { throw new ParameterException("the bed proportions add up to 0"); }
    }

    //===================================================================
    // Settle and agitation values that parse but cannot be run (exit 2)
    private void CheckPhaseParameters()
    {
        CheckNotNegative("Settle Max Time", settleMaxTime);
        CheckNotNegative("Settle Speed Threshold", settleSpeedThreshold);
        if (!(settleHoldTime > 0)) { throw new ParameterException("Settle Hold Time = " + settleHoldTime.ToString(CultureInfo.InvariantCulture) + ", it must be above 0"); }
        if (!(shakeFrequency > 0)) { throw new ParameterException("Shake Frequency = " + shakeFrequency.ToString(CultureInfo.InvariantCulture) + ", it must be above 0"); }
        if (shakeAfterDeposition == true && shakeDuration > 0)
        {
            // A sine sampled fewer than 8 times per cycle is not a shake (at 2 per cycle it can vanish)
            float largestStep = 1f / (8f * shakeFrequency);
            if (FixedDeltaTime > largestStep + 1e-7f)
            {
                throw new ParameterException("Fixed Delta Time = " + FixedDeltaTime.ToString(CultureInfo.InvariantCulture) + " is too large for Shake Frequency = "
                    + shakeFrequency.ToString(CultureInfo.InvariantCulture) + ": the shake needs at least 8 steps per cycle, so Fixed Delta Time must be at most "
                    + largestStep.ToString("0.#####", CultureInfo.InvariantCulture));
            }
        }
        CheckNotNegative("Shake Duration", shakeDuration);
        if (tapCount < 0) { throw new ParameterException("Tap Count = " + tapCount + ", it must be 0 (no taps) or more"); }
        if (tapCount > 0)
        {
            if (!(tapHeight > 0)) { throw new ParameterException("Tap Height = " + tapHeight.ToString(CultureInfo.InvariantCulture) + ", it must be above 0 when Tap Count is above 0"); }
            if (!(tapRate > 0)) { throw new ParameterException("Tap Rate = " + tapRate.ToString(CultureInfo.InvariantCulture) + ", it must be above 0 when Tap Count is above 0"); }
            // One tap needs a gentle lift and the free fall (Shaker.TapOffset)
            float shortestPeriod = Shaker.TapMinimumPeriod(tapHeight, Gravity());
            if (1f / tapRate < shortestPeriod - 1e-6f)
            {
                throw new ParameterException("Tap Rate = " + tapRate.ToString(CultureInfo.InvariantCulture) + " is too fast for Tap Height = " + tapHeight.ToString(CultureInfo.InvariantCulture)
                    + ": one tap (lift, then free fall) takes at least " + shortestPeriod.ToString("0.###", CultureInfo.InvariantCulture)
                    + " simulated s, so Tap Rate must be at most " + (1f / shortestPeriod).ToString("0.###", CultureInfo.InvariantCulture));
            }
        }
    }

    private static void CheckNotNegative(string what, float value)
    {
        if (!(value >= 0)) { throw new ParameterException(what + " = " + value.ToString(CultureInfo.InvariantCulture) + ", it must be 0 or more"); }
    }
    //===================================================================
    private static void CheckProportion(string what, float proportion)
    {
        if (proportion < 0) { throw new ParameterException(what + " = " + proportion.ToString(CultureInfo.InvariantCulture) + ", it must not be negative"); }
    }
    //===================================================================
    public void SaveConfigurationFile()
    {
        string folderPath = FileOperations.GetApplicationDirectory();
        string parameterFilePath = folderPath + configFileName;

        System.Text.StringBuilder rawData = new System.Text.StringBuilder();

        Debug.Log(parameterFilePath);
        // Project
        rawData.AppendLine("Notes" + " = " + projectNotes);
        rawData.AppendLine("-----------------------------------------------");

        // Container
        rawData.AppendLine("- Container Parameters");
        rawData.AppendLine("Container Type" + " = " + containerType.ToString());
        rawData.AppendLine("Container Scale" + " = " + "[" + ContainerScale.x + " " + ContainerScale.y + " " + ContainerScale.z + "]");
        rawData.AppendLine("Container Dynamic Friction" + " = " + containerDynamicFriction);
        rawData.AppendLine("Container Static Friction" + " = " + containerStaticFriction);
        rawData.AppendLine("Container Bounciness" + " = " + containerBounciness);
        rawData.AppendLine("Modify Scale Automatically" + " = " + modifyScaleAutomatically.ToString());
        rawData.AppendLine("Buffer Length" + " = " + bufferLength);
        rawData.AppendLine("Estimated Porosity" + " = " + estimatedPorosity);
        rawData.AppendLine("Background Color" + " = "  + "[" + 255 * backgroundColor.r + " " + 255 * backgroundColor.g + " " + 255 * backgroundColor.b + " " + 255 * backgroundColor.a + "]");
        rawData.AppendLine("-----------------------------------------------");

        // Simulation Parameters
        rawData.AppendLine("- Simulation Parameters");
        rawData.AppendLine("Fixed Delta Time" + " = " + FixedDeltaTime);
        rawData.AppendLine("Solver Iteration Count" + " = " + SolverIterationCount);
        rawData.AppendLine("Velocity Solver Iteration Count" + " = " + velocitySolverIterationCount);
        rawData.AppendLine("Sleep Threshold" + " = " + SleepThreshold);
        rawData.AppendLine("Bounce Threshold" + " = " + BounceThreshold);
        rawData.AppendLine("Time Scale" + " = " + TimeScale);
        rawData.AppendLine("Target Frame Rate" + " = " + TargetFrameRate);
        rawData.AppendLine("Contact Offset" + " = " + contactOffset);
        rawData.AppendLine("-----------------------------------------------");

        // Shaking Parameters
        rawData.AppendLine("- Shaking Parameters");
        rawData.AppendLine("Shake Transversely" + " = " + shakeTransversely.ToString());
        rawData.AppendLine("Shake Rotationally" + " = " + shakeRotationaly.ToString());
        rawData.AppendLine("Stabilize Camera" + " = " + stabilizeCamera.ToString());
        rawData.AppendLine("Shaking Fraction" + " = " + ShakingFraction);
        rawData.AppendLine("Shaking Rotation Fraction" + " = " + ShakingRotationFraction);
        rawData.AppendLine("-----------------------------------------------");

        // Folder Parameters
        rawData.AppendLine("- Folders Parameters");
        rawData.AppendLine("Project Folder Path" + " = " + projectFolderPath);
        rawData.AppendLine("PDF Folder Name" + " = " + pdfFolderName);
        rawData.AppendLine("Save Folder Name" + " = " + saveFolderName);
        rawData.AppendLine("Create New Folder Automatically" + " = " + createNewFolderAutomatically.ToString());
        rawData.AppendLine("Override Output Folder" + " = " + overrideOutputFolder.ToString());
        rawData.AppendLine("-----------------------------------------------");

        // Folder Parameters
        rawData.AppendLine("- Particle Groups");
        rawData.AppendLine("Use Volume Proportion" + " = " + useVolumeProportion);
        rawData.AppendLine("Grain Count Goal" + " = " + grainCountGoal);
        rawData.AppendLine("Number of Beds" + " = " + beds.Length);
        rawData.AppendLine("-----------------------------------------------");

        // Beds
        for (int bedNumber = 0; bedNumber < beds.Length; bedNumber++)
        {
            int bedNumberOne = bedNumber + 1;
            rawData.AppendLine("- Bed " + bedNumberOne);
            rawData.AppendLine("Bed " + bedNumberOne + " " + "Name" + " = " + beds[bedNumber].bedName);
            rawData.AppendLine("Bed " + bedNumberOne + " " + "Proportion" + " = " + beds[bedNumber].proportion);
            rawData.AppendLine("Bed " + bedNumberOne + " " + "Wait After Deposition" + " = " + beds[bedNumber].waitAfterDepostion);
            rawData.AppendLine("Bed " + bedNumberOne + " " + "Cement After Deposition" + " = " + beds[bedNumber].cementAfterDeposition);
            rawData.AppendLine("Bed " + bedNumberOne + " " + "Disappear After Deposition" + " = " + beds[bedNumber].disappearAfterDeposition);
            rawData.AppendLine("Bed " + bedNumberOne + " " + "Number of Grains" + " = " + beds[bedNumber].grains.Length);

            for (int grainGroupNumber = 0; grainGroupNumber < beds[bedNumber].grains.Length; grainGroupNumber++)
            {
                int grainGroupNumberOne = grainGroupNumber + 1;
                Grain grain = beds[bedNumber].grains[grainGroupNumber];
                rawData.AppendLine("-- Bed " + bedNumberOne + " Grain " + grainGroupNumberOne);
                rawData.AppendLine("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " " + "Name" + " = " + grain.grainName);
                rawData.AppendLine("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " " + "Type" + " = " + grain.Type.ToString());
                rawData.AppendLine("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " " + "Parameters" + " = " + grain.parameters);
                rawData.AppendLine("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " " + "PDF" + " = " + grain.PDF);
                rawData.AppendLine("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " " + "PDF Multiplier" + " = " + grain.PDFMultiplier);
                rawData.AppendLine("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " " + "PDF Offset" + " = " + grain.PDFOffset);
                rawData.AppendLine("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " " + "Density" + " = " + grain.density);
                rawData.AppendLine("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " " + "Exact Vertical Creation" + " = " + grain.exactVerticalCreation);
                rawData.AppendLine("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " " + "Disappear At Bottom" + " = " + grain.disappearAtBottom);
                rawData.AppendLine("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " " + "Proportion" + " = " + grain.proportion);
                rawData.AppendLine("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " " + "Deposition Type" + " = " + grain.depostionType.ToString());
                rawData.AppendLine("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " " + "Dynamic Friction" + " = " + grain.dynamicFriction);
                rawData.AppendLine("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " " + "Static Friction" + " = " + grain.staticFriction);
                rawData.AppendLine("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " " + "Bounciness" + " = " + grain.bounciness);
                rawData.AppendLine("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " " + "Friction Combine" + " = " + grain.frictionCombine.ToString());
                rawData.AppendLine("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " " + "Bounce Combine" + " = " + grain.bounceCombine.ToString());
                rawData.AppendLine("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " " + "Color Type" + " = " + grain.colorType.ToString());
                rawData.AppendLine("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " " + "Base Color" + " = " + "[" + 255*grain.baseColor.r + " " + 255*grain.baseColor.g + " " + 255*grain.baseColor.b + " " + 255*grain.baseColor.a + "]");
                rawData.AppendLine("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " " + "Secondary Color" + " = " + "[" + 255 * grain.secondaryColor.r + " " + 255 * grain.secondaryColor.g + " " + 255 * grain.secondaryColor.b + " " + 255 * grain.secondaryColor.a + "]");
                rawData.AppendLine("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " " + "Scale" + " = " + "[" + grain.scale.x + " " + grain.scale.y + " " + grain.scale.z + "]");

            }

            rawData.AppendLine("-----------------------------------------------");

        }

        rawData.AppendLine("- Deposition Parameters");
        rawData.AppendLine("Automatic Deposition" + " = " + automaticDepostion.ToString());
        rawData.AppendLine("Deposition Rate Per Sec" + " = " + depostionRatePerSec);
        rawData.AppendLine("-----------------------------------------------");

        rawData.AppendLine("- Saving Parameters");
        rawData.AppendLine("Save Rock Automatically" + " = " + saveRockAutomatically.ToString());
        rawData.AppendLine("Save Data File" + " = " + saveDataFile.ToString());
        rawData.AppendLine("Save Rock File" + " = " + saveRockFile.ToString());
        rawData.AppendLine("Save Grains File" + " = " + saveGrainsFile.ToString());

        rawData.AppendLine("Exit Automatically" + " = " + exitAutomatically.ToString());
        rawData.AppendLine("-----------------------------------------------");

        System.IO.File.WriteAllText(parameterFilePath, rawData.ToString());
        Debug.Log("Saving Parameter File Done");
    }
    //===================================================================






}


