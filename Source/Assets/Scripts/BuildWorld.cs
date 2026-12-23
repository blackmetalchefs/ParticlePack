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
    bool containerBuilt = false;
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
    public bool tapUntilPlateau = false;        // tap until the packing fraction stops rising; Tap Count is then the most taps
    public float tapPlateauChange = 0.002f;     // plateau: mean of the last window above the one before by less than this share of it
    public int tapPlateauWindow = 10;           // taps in each of the two windows compared

    // Contact parameters (docs/FANG_LAB_SPEC.md, section 9.1; ContactPhysics.cs)
    [Header("Contact Parameters")]
    public float rollingResistance = 0f;        // coefficient; torque mu_r x reduced radius x normal force (Sphere grains of uniform scale)
    public float cohesion = 0f;                 // pull-off force / reduced radius, simulation units
    public float cohesionRange = 0.02f;         // gap over which the attraction falls to zero
    public float maxAngularVelocity = ContactPhysics.PrefabMaxAngularVelocity;   // rad/s, every grain's Rigidbody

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
    string saveFolderPath = null;               // full path of the save folder, checked to be inside the project
    string preparedSaveFolder = null;           // set once the save folder has been checked and emptied
    string checkedProjectPath = null;           // full path of the project folder, checked to exist
    string checkedPdfFolderPath = null;         // full path of the PSD folder, checked to be inside the project
    bool pouredSaved = false;
    bool finalSaved = false;
    // Tapping: taps measured so far and their (height, fraction); entry 0 is the poured pack
    int tapsMeasured = 0;
    bool tapPlateau = false;
    readonly System.Collections.Generic.List<float> tapHeights = new System.Collections.Generic.List<float>();
    readonly System.Collections.Generic.List<float> tapFractions = new System.Collections.Generic.List<float>();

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

        // Load configuration file (always when -params is given)
        if (autoLoadConfigFile == true || GetCommandLineValue("-params") != null)
        {
            LoadConfigurationFile();
        }
        // The file's Target Frame Rate, in a window (batch mode: no cap, below). The engine ignores the
        // cap while vSync is on, and the project's quality settings turn vSync on, so it goes off here.
        // 1.3 and the builds before this one set the cap before the file was read and left vSync on:
        // a window ran at the screen's refresh rate (about 56 frames per second measured here),
        // a batch run at the scene's 30, whatever the file said.
        QualitySettings.vSyncCount = 0;
        Application.targetFrameRate = TargetFrameRate;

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
            // Nobody watches the frames either: no frame-rate cap and no vSync, so the run goes as fast
            // as the machine allows (each frame still Time Scale physics steps: OnValidate)
            Application.targetFrameRate = -1;
            QualitySettings.vSyncCount = 0;
            Debug.Log("Batch mode: Target Frame Rate = " + TargetFrameRate.ToString(CultureInfo.InvariantCulture) + " is not applied (no frame-rate cap, no vSync)");
            if (saveRockAutomatically == false)
            {
                throw new ParameterException("Save Rock Automatically = False: in batch mode nothing would be saved");
            }
            if (exitAutomatically == false)
            {
                Debug.Log("Exit Automatically = False is treated as True in batch mode");
                exitAutomatically = true;
            }
            if (automaticDepostion == false)
            {
                throw new ParameterException("Automatic Deposition = False: in batch mode nobody can press Q or E to make grains, so the run would never end");
            }
        }

        // Values with which the run would never end (in any mode)
        if (!(depostionRatePerSec > 0)) { throw new ParameterException("Deposition Rate Per Sec = " + depostionRatePerSec.ToString(CultureInfo.InvariantCulture) + ", it must be above 0"); }
        if (!(TimeScale > 0)) { throw new ParameterException("Time Scale = " + TimeScale.ToString(CultureInfo.InvariantCulture) + ", it must be above 0"); }
        if (!(FixedDeltaTime > 0)) { throw new ParameterException("Fixed Delta Time = " + FixedDeltaTime.ToString(CultureInfo.InvariantCulture) + ", it must be above 0"); }

        // An elliptical cylinder (Container Scale x != z) is not run: containment is only approximate
        // for it and an overfilled elliptical pack never settles. Modify Scale Automatically scales all
        // three axes by one factor, so the file's ratio is the container's ratio.
        if (containerType == ContainerType.Cylinder
            && Mathf.Abs(ContainerScale.x - ContainerScale.z) > 1e-6f * Mathf.Max(Mathf.Abs(ContainerScale.x), Mathf.Abs(ContainerScale.z)))
        {
            throw new ParameterException("Container Scale = [" + ContainerScale.x.ToString(CultureInfo.InvariantCulture) + " " + ContainerScale.y.ToString(CultureInfo.InvariantCulture) + " "
                + ContainerScale.z.ToString(CultureInfo.InvariantCulture) + "] makes an elliptical cylinder (x and z differ), which this program does not run: use a round cylinder (equal x and z) or Container Type = Box");
        }

        // Test options without -testOptions, or with a bad value (Containment.ReadOptions gives the
        // same refusal later; checked here so the refusal comes before the save folder is touched)
        CheckTestOptions();

        // Save folder, PSD folder and PSD files must be inside the project (exit 2 before anything is touched)
        CheckProjectPaths();
        ShapeLibrary.SaveFolder = saveFolderPath;   // a shape file may not be in it (ShapeLibrary.CheckedFile)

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

        // Construct rock: reads and checks every PSD file (exit 3), from the checked paths
        ShapeLibrary.MaxRunTime = maxRunTime;          // read between shapes while the libraries are built
        rock = new Rock(beds, grainCountGoal, checkedProjectPath, checkedPdfFolderPath, useVolumeProportion);
        CheckGrainSizes();
        if (rock.grainCountGoal == grainCountGoal)
        {
            Debug.Log("Grain Count Goal = " + grainCountGoal + ": " + rock.grainCountGoal + " grains will be made");
        }
        else
        {
            Debug.Log("Grain Count Goal = " + grainCountGoal + ": " + rock.grainCountGoal + " grains will be made, because each bed's share of the goal and each grain group's share of its bed are rounded to whole grains");
        }
        if (rock.grainCountGoal < 1)
        {
            throw new ParameterException("Grain Count Goal = " + grainCountGoal + " gives 0 grains once each bed's and grain group's share is rounded to whole grains");
        }
        CheckContactParameters();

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

        // Polyhedron and Clump grains must fit across the container (exit 2; ShapeLibrary.CheckFit)
        ShapeLibrary.CheckFit(beds, ContainerPrefab.GetComponent<ContainerOperations>(), ContainerScale);

        // Every check is done. Only now is the save folder made ready, before any grain is made:
        // created, or emptied when Override Output Folder = True, or exit 4 at once. So a run that
        // ends with exit 2 or 3 has changed nothing on disk, and a run that fails later leaves no
        // Results.dat of an earlier run behind.
        PrepareSaveFolder();

        ContainerPrefab.GetComponent<ContainerOperations>().containerDynamicFriction = containerDynamicFriction;
        ContainerPrefab.GetComponent<ContainerOperations>().containerStaticFriction = containerStaticFriction;
        ContainerPrefab.GetComponent<ContainerOperations>().containerBounciness = containerBounciness;
        ContainerPrefab.GetComponent<ContainerOperations>().containerFrictionCombine = containerFrictionCombine;
        ContainerPrefab.GetComponent<ContainerOperations>().containerBounceCombine = containerBounceCombine;
        Container = Instantiate(ContainerPrefab);
        // Disappear At Bottom: the container's collision callback, only when a group has the key on (a
        // callback makes the engine report every contact with the container, in every step)
        if (AnyDisappearAtBottom()) { Container.AddComponent<DisappearAtBottom>(); }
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

        // Rolling resistance and cohesion (ContactPhysics.cs): only in the scene when asked for, so a
        // run with both at 0 is computed exactly as before
        ContactPhysics.RollingResistance = rollingResistance;
        ContactPhysics.Cohesion = cohesion;
        ContactPhysics.CohesionRange = cohesionRange;
        ContactPhysics.MaxAngularVelocity = maxAngularVelocity;
        ContactPhysics.ApplyGravityOption();
        if (rollingResistance > 0 || cohesion > 0 || maxAngularVelocity != ContactPhysics.PrefabMaxAngularVelocity || ContactPhysics.TestOptionsGiven())
        {
            ContactPhysics.Attach(gameObject, rock, Container);
        }

        OnValidate();

    }
    //===================================================================
    // Update is called once per rendered frame: wall-clock limit and the keyboard only.
    // Everything that moves grains or the container happens in FixedUpdate.
    void Update () {
        if (finished == true) { return; }
        long c0 = 0;
        if (FrameCost.On)
        {
            c0 = FrameCost.Now();
            if (FrameCost.lastFrame != 0) { FrameCost.frameTicks += c0 - FrameCost.lastFrame; FrameCost.frames++; }
            FrameCost.lastFrame = c0;
        }
        try
        {
            UpdateRun();
            if (FrameCost.On) { FrameCost.buildUpdate += FrameCost.Now() - c0; }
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
        if (Input.GetKeyUp(KeyCode.Escape)) { UserQuit("Escape"); return; }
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

        if (Input.GetKeyDown(KeyCode.F1)) { UserQuit("F1"); return; }

        OnValidate();

    }
    //===================================================================
    // FixedUpdate is called once per physics step, just before the step is simulated
    void FixedUpdate () {
        if (finished == true || rock == null) { return; }
        long c0 = FrameCost.On ? FrameCost.Now() : 0;
        try
        {
            StepRun();
            if (FrameCost.On) { long c1 = FrameCost.Now(); FrameCost.buildStep += c1 - c0; FrameCost.steps++; FrameCost.lastFixedEnd = c1; }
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
        // The container builds its walls in its own Start, which can come after the first physics step:
        // a run whose deposition ends in that step (one grain) waits for the walls before it settles and
        // saves (the save measures them). Every other run already has them here.
        if (!containerBuilt)
        {
            if (Container.transform.Find("Bottom") == null) { return false; }
            containerBuilt = true;
        }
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
            RunState.PouredSettled = speedRuleMet;
            EndPhase();
            // The poured pack's height and fraction (PackMeasure.cs): tap 0 of the tap curve. Measured
            // before Results_poured.dat is saved (SavePoured measures after the lost-grain pass), so
            // its RunInfo.json carries poured_fraction.
            bool pouredSaving = savePouredState == true && saveRockAutomatically == true;
            if (savePouredState == true && saveRockAutomatically == false)
            {
                Debug.Log("Save Poured State = True is skipped: Save Rock Automatically = False, so nothing is saved automatically (F5 saves the pack as it is then)");
            }
            if (pouredSaving) { SavePoured(); }
            else { MeasurePoured(); }
            if (tapCount > 0)
            {
                LogTap(0);
                WriteTapCurve();
            }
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
    // Tapping: Tap Count taps of Tap Height at Tap Rate (one tap is described in Shaker.TapOffset).
    // A tap ends when its period is over, with the container back at rest: then the pack is measured
    // (PackMeasure.cs: height and fraction), logged (PARTICULA TAP), TapCurve.csv is written again
    // and, with Tap Until Plateau, the run stops tapping once the mean fraction of the last Tap Plateau
    // Window taps is above the mean of the window before by less than Tap Plateau Change x that mean.
    // Measuring only reads positions, so the taps are what they were.
    bool StepTap(float dt)
    {
        float period = 1f / tapRate;
        double tapPhaseLength = tapCount * (double)period;
        while (tapsMeasured < tapCount && simTime - phaseStart >= (tapsMeasured + 1) * (double)period - 1e-6)
        {
            tapsMeasured++;
            float h, f;
            PackMeasure.Measure(rock, out h, out f);
            tapHeights.Add(h);
            tapFractions.Add(f);
            RunState.TapsDone = tapsMeasured;
            LogTap(tapsMeasured);
            WriteTapCurve();        // after every tap, so a run stopped by Max Run Time keeps its curve
            // Plateau, judged on window means (W = Tap Plateau Window): after tap n >= 2W, the mean of
            // taps n-W+1..n against the mean of taps n-2W+1..n-W (tap 0, the poured pack, is in neither)
            int w = tapPlateauWindow;
            if (tapUntilPlateau == true && tapsMeasured >= 2 * w)
            {
                double later = 0, earlier = 0;
                for (int k = tapsMeasured - w + 1; k <= tapsMeasured; k++) { later += tapFractions[k]; }
                for (int k = tapsMeasured - 2 * w + 1; k <= tapsMeasured - w; k++) { earlier += tapFractions[k]; }
                later /= w; earlier /= w;
                if (later - earlier < tapPlateauChange * earlier)
                {
                    tapPlateau = true;
                    RunState.TapPlateauReached = true;
                    Debug.Log("Tap Until Plateau: plateau after " + tapsMeasured + " taps, the mean fraction of the last " + w + " taps changed from "
                              + earlier.ToString("0.#####", CultureInfo.InvariantCulture) + " to " + later.ToString("0.#####", CultureInfo.InvariantCulture)
                              + " against the " + w + " taps before (a rise of less than " + tapPlateauChange.ToString(CultureInfo.InvariantCulture) + " of the earlier mean)");
                }
            }
        }
        if (simTime - phaseStart >= tapPhaseLength - 1e-6 || tapPlateau == true)
        {
            if (tapUntilPlateau == true && tapPlateau == false)
            {
                Debug.Log("Tap Until Plateau: Tap Count = " + tapCount + " taps done without reaching the plateau");
            }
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
    // PARTICULA TAP n=<taps so far> height=<pack height above the floor> fraction=<packing fraction>
    void LogTap(int n)
    {
        Debug.Log("PARTICULA TAP n=" + n + " height=" + Measured(tapHeights[n], "0.#####") + " fraction=" + Measured(tapFractions[n], "0.######"));
    }

    static string Measured(float value, string format)
    {
        return float.IsNaN(value) || float.IsInfinity(value) ? "nan" : value.ToString(format, CultureInfo.InvariantCulture);
    }

    // TapCurve.csv in the save folder: tap,height,fraction, one row per tap, row 0 the poured pack
    void WriteTapCurve()
    {
        string folder = PrepareSaveFolder();
        System.Text.StringBuilder csv = new System.Text.StringBuilder("tap,height,fraction\n");
        for (int i = 0; i < tapFractions.Count; i++)
        {
            csv.Append(i.ToString(CultureInfo.InvariantCulture)).Append(',').Append(Measured(tapHeights[i], "R")).Append(',').Append(Measured(tapFractions[i], "R")).Append('\n');
        }
        File.WriteAllText(Path.Combine(folder, "TapCurve.csv"), csv.ToString());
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
    // Clamps and applies the simulation settings (solver iterations, Time Scale, Fixed Delta Time,
    // thresholds, camera). Unity calls it in the editor when a value changes in the Inspector; the
    // program also calls it at the end of StartRun and every frame in UpdateRun, so keys that
    // change Time Scale or Fixed Delta Time take effect in the built program too.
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
        // Batch mode runs frames as fast as it can (no frame-rate cap), so each frame advances the
        // clock by exactly that cap: Time Scale physics steps per frame, as a capped frame always did.
        // What counts frames (LostGrains' ConfirmFrames) then sees the same frames whatever the load.
        if (Application.isBatchMode) { Time.captureDeltaTime = Time.maximumDeltaTime; }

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
    // Folders (docs/FANG_LAB_SPEC.md, section 1). The save folder and the PSD folder must each
    // resolve to a folder strictly inside the project folder (not the project folder itself), and
    // every PSD file to a file inside the PSD folder. The check is made on full paths after "." and
    // ".." are resolved, and no folder on the way may be a symbolic link or junction (it could lead
    // outside). The save folder may not be or hold the PSD folder, the parameter file or the
    // program's own folders, which Override Output Folder = True would delete; these are compared
    // as full paths and also by what they open on disk (FileOperations.IsOrHolds, DiskIdentity).
    // A name part that Windows would read differently from its text (trailing dot or space, 8.3
    // short name, NTFS stream) is refused on every system (FileOperations.AmbiguousPart). The
    // project folder must exist and may not be a drive root or the file-system root. Anything else
    // is exit 2, before anything is created or deleted.
    private void CheckProjectPaths()
    {
        string project;
        try
        {
            if (string.IsNullOrEmpty(projectFolderPath) || projectFolderPath.Trim().Length == 0) { throw new ArgumentException("it is empty"); }
            RefuseAmbiguous("Project Folder Path", projectFolderPath);
            project = FileOperations.FullPath(projectFolderPath);
        }
        catch (Exception e) when (e is ArgumentException || e is NotSupportedException || e is PathTooLongException || e is System.Security.SecurityException)
        {
            throw new ParameterException("Project Folder Path = '" + projectFolderPath + "' is not a usable folder path: " + e.Message);
        }
        if (Directory.Exists(project) == false)
        {
            throw new ParameterException("Project Folder Path = '" + projectFolderPath + "': the project folder " + project + " does not exist (it is not created: make it, or correct the path)");
        }
        string root = Path.GetPathRoot(project);
        string rootId = FileOperations.DiskIdentity(root);
        if (FileOperations.SamePath(project, root) || (rootId != null && FileOperations.DiskIdentity(project) == rootId))
        {
            throw new ParameterException("Project Folder Path = '" + projectFolderPath + "' is the root " + root + " of a drive or of the file system: use a folder of its own as the project folder");
        }
        checkedProjectPath = project;

        RefuseAmbiguous("Save Folder Name", saveFolderName);
        RefuseAmbiguous("PDF Folder Name", pdfFolderName);
        saveFolderPath = FolderInside("Save Folder Name", saveFolderName, project);
        string pdfFolder = FolderInside("PDF Folder Name", pdfFolderName, project);
        checkedPdfFolderPath = pdfFolder;

        // An existing save folder that cannot be opened to compare it on disk is not used
        if (FileOperations.IsWindows() && (Directory.Exists(saveFolderPath) || File.Exists(saveFolderPath)) && FileOperations.DiskIdentity(saveFolderPath) == null)
        {
            throw new ParameterException("Save Folder Name = '" + saveFolderName + "': the save folder " + saveFolderPath + " exists but cannot be opened to check what it is");
        }
        if (FileOperations.IsOrHolds(saveFolderPath, project))
        {
            throw new ParameterException("Save Folder Name = '" + saveFolderName + "' is or holds the project folder " + project + " on disk");
        }
        if (FileOperations.IsOrHolds(saveFolderPath, pdfFolder))
        {
            throw new ParameterException("Save Folder Name = '" + saveFolderName + "' is or holds the PSD folder " + pdfFolder + ": emptying the save folder would delete the PSD files");
        }
        if (string.IsNullOrEmpty(parameterFilePath) == false && FileOperations.IsOrHolds(saveFolderPath, parameterFilePath))
        {
            throw new ParameterException("Save Folder Name = '" + saveFolderName + "' holds the parameter file " + FileOperations.FullPath(parameterFilePath) + ": emptying the save folder would delete it");
        }
        // The program's own folders: <name>_Data (Application.dataPath), and the folders the build
        // ships beside it. Emptying one of them would break the program.
        // (holding one of the shipped folders means holding the program's folder, checked first)
        string dataFolder = FileOperations.FullPath(Application.dataPath);
        string programFolder = Path.GetDirectoryName(dataFolder) ?? dataFolder;
        string[] shippedFolders = { dataFolder, Path.Combine(programFolder, "MonoBleedingEdge"), Path.Combine(programFolder, "External Libraries Licenses") };
        bool programHit = FileOperations.IsOrHolds(saveFolderPath, programFolder) || FileOperations.IsOrHolds(saveFolderPath, dataFolder);
        foreach (string shipped in shippedFolders)
        {
            if (programHit == false && FileOperations.IsSame(saveFolderPath, shipped)) { programHit = true; }
        }
        if (programHit)
        {
            throw new ParameterException("Save Folder Name = '" + saveFolderName + "' is or holds a folder of the program itself (" + programFolder + "): emptying the save folder would delete the program's files");
        }

        for (int b = 0; b < beds.Length; b++)
        {
            for (int g = 0; g < beds[b].grains.Length; g++)
            {
                string key = "Bed " + (b + 1) + " Grain " + (g + 1) + " PDF";
                string name = beds[b].grains[g].PDF;
                string file;
                try
                {
                    if (string.IsNullOrEmpty(name) || name.Trim().Length == 0) { throw new ArgumentException("it is empty"); }
                    RefuseAmbiguous(key, name);
                    file = FileOperations.FullPath(Path.Combine(pdfFolder, name + ".txt"));
                }
                catch (Exception e) when (e is ArgumentException || e is NotSupportedException || e is PathTooLongException)
                {
                    throw new ParameterException(key + " = '" + name + "' is not a usable file name: " + e.Message);
                }
                if (FileOperations.IsStrictlyInside(file, pdfFolder) == false)
                {
                    throw new ParameterException(key + " = '" + name + "' resolves to " + file + ", which is not a file inside the PSD folder " + pdfFolder);
                }
                string link = FileOperations.FirstLinkBetween(file, project);
                if (link != null)
                {
                    throw new ParameterException(key + " = '" + name + "': " + link + " is a symbolic link or junction, which can lead outside the project folder");
                }
            }
        }
    }

    // Exit 2 for a name part that Windows would not take at face value (FileOperations.AmbiguousPart)
    private static void RefuseAmbiguous(string key, string value)
    {
        string why;
        string part = FileOperations.AmbiguousPart(value, out why);
        if (part != null)
        {
            throw new ParameterException(key + " = '" + value + "': '" + part + "' " + why + ", so the program could check one folder and use another;"
                + " such names are refused on every system: rename the folder or file");
        }
    }

    // The test options' refusals (Containment.ReadOptions, which runs later, when the container
    // exists): a test option without -testOptions, or a value that does not parse. Exit 2.
    private static void CheckTestOptions()
    {
        string[] args = Environment.GetCommandLineArgs();
        bool allowed = Array.IndexOf(args, "-testOptions") >= 0;
        for (int i = 0; i < args.Length; i++)
        {
            string a = args[i];
            bool contactOption = Array.IndexOf(ContactPhysics.OptionNames, a) >= 0;
            if (a != "-wallDiag" && a != "-launchGrain" && a != "-containmentOff" && a != "-frameCost" && contactOption == false) { continue; }
            if (allowed == false) { throw new ParameterException("command line " + a + " is a test option: add -testOptions to use it"); }
            string value = i + 1 < args.Length ? args[i + 1] : "";
            if (contactOption)
            {
                // ContactPhysics.cs test options (-gravity, -placeGrains, -contactDiag)
                string refused = ContactPhysics.CheckOption(a, value);
                if (refused != null) { throw new ParameterException(refused); }
                continue;
            }
            float number;
            if (a == "-wallDiag" && (TestNumber(value, out number) == false || number <= 0f))
            {
                throw new ParameterException("command line -wallDiag '" + value + "': give the interval in simulated seconds, a number above 0");
            }
            if (a == "-launchGrain")
            {
                string[] v = value.Split(',');
                bool ok = v.Length == 4;
                for (int k = 0; ok && k < 4; k++) { ok = TestNumber(v[k], out number); }
                if (ok == false) { throw new ParameterException("command line -launchGrain '" + value + "': give four numbers vx,vy,vz,h"); }
            }
        }
    }

    static bool TestNumber(string text, out float value)
    {
        return float.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out value)
               && !float.IsNaN(value) && !float.IsInfinity(value);
    }

    // The full path of a folder named by a parameter, checked to be strictly inside the project
    private static string FolderInside(string key, string value, string project)
    {
        string full;
        try
        {
            if (string.IsNullOrEmpty(value) || value.Trim().Length == 0) { throw new ArgumentException("it is empty"); }
            full = FileOperations.FullPath(Path.Combine(project, value));
        }
        catch (Exception e) when (e is ArgumentException || e is NotSupportedException || e is PathTooLongException)
        {
            throw new ParameterException(key + " = '" + value + "' is not a usable folder name inside the project folder " + project + ": " + e.Message);
        }
        if (FileOperations.IsStrictlyInside(full, project) == false)
        {
            throw new ParameterException(key + " = '" + value + "' resolves to " + full + ", which is not a folder inside the project folder " + project);
        }
        string link = FileOperations.FirstLinkBetween(full, project);
        if (link != null)
        {
            throw new ParameterException(key + " = '" + value + "': " + link + " is a symbolic link or junction, which can lead outside the project folder " + project);
        }
        return full;
    }
    //===================================================================
    // A grain size of 0 or less after PDF Multiplier and PDF Offset (exit 2)
    private void CheckGrainSizes()
    {
        for (int b = 0; b < beds.Length; b++)
        {
            for (int g = 0; g < beds[b].grains.Length; g++)
            {
                Grain grain = beds[b].grains[g];
                float[,] rows = grain.distribution.pdfData;
                for (int i = 0; i < rows.GetLength(0); i++)
                {
                    if (rows[i, 1] > 0 && !(rows[i, 0] > 0))
                    {
                        throw new ParameterException("Bed " + (b + 1) + " Grain " + (g + 1) + " ('" + grain.grainName + "'): PSD '" + grain.PDF + "' with PDF Multiplier = "
                            + grain.PDFMultiplier.ToString(CultureInfo.InvariantCulture) + " and PDF Offset = " + grain.PDFOffset.ToString(CultureInfo.InvariantCulture)
                            + " gives a grain size of " + rows[i, 0].ToString(CultureInfo.InvariantCulture) + "; every size must be above 0");
                    }
                }
            }
        }
    }
    //===================================================================
    // Contact parameters once the grain sizes are known (before the save folder is touched).
    // Cohesion: refused (exit 2) with a Polyhedron group; a group whose cohesion step ratio
    // (ContactPhysics.Ratios) is above its own limit (ContactPhysics.StepRatioLimit) is exit 2, with the
    // three ways back under it. Rolling Resistance: one line when a grain group gets none (only Sphere
    // grains of uniform scale do).
    private void CheckContactParameters()
    {
        if (cohesion > 0)
        {
            for (int b = 0; b < beds.Length; b++)
            {
                for (int g = 0; g < beds[b].grains.Length; g++)
                {
                    Grain grain = beds[b].grains[g];
                    if (grain.Type != Grain.GrainType.Polyhedron || grain.grainCountGoal < 1) { continue; }
                    throw new ParameterException("Cohesion = " + cohesion.ToString(CultureInfo.InvariantCulture) + " with Bed " + (b + 1) + " Grain " + (g + 1) + " ('" + grain.grainName
                        + "'), a Polyhedron: cohesion between polyhedra is not supported (the pull at their corners and faces gains energy at any step ratio)."
                        + " For cohesive angular grains use Type Clump (member spheres on one body), or set Cohesion to 0");
                }
            }
        }
        if (cohesion > 0)
        {
            for (int b = 0; b < beds.Length; b++)
            {
                for (int g = 0; g < beds[b].grains.Length; g++)
                {
                    // A Realistic or DeformedCube grain resized by its radius has no volume known before it is
                    // made, so its cohesion step ratio cannot be held to the limit (ContactPhysics.TrueVolumeAt)
                    Grain grain = beds[b].grains[g];
                    if (grain.grainCountGoal < 1 || (grain.Type != Grain.GrainType.Realistic && grain.Type != Grain.GrainType.DeformedCube)
                        || grain.resizeType == RealisticOperations.ResizeType.ByVolume) { continue; }
                    throw new ParameterException("Cohesion = " + cohesion.ToString(CultureInfo.InvariantCulture) + " with Bed " + (b + 1) + " Grain " + (g + 1) + " ('" + grain.grainName
                        + "'), a " + grain.Type + " grain with ResizeType = " + grain.resizeType + ": its volume is known only once it is made, so its cohesion step ratio cannot be checked."
                        + " Use ResizeType = ByVolume, or set Cohesion to 0");
                }
            }
        }
        // A cemented bed moves with a tapped or shaken container by its pose, not by the contact physics'
        // velocities: rolling resistance and cohesion against it would act on the wrong relative motion
        // Agitation that moves the container: a shake with Shaking Fraction (Shaking Rotation Fraction) 0
        // does not. A cemented bed hidden by Disappear After Deposition has no contacts.
        bool agitated = tapCount > 0 || ((shakeAfterDeposition == true && shakeDuration > 0) || shakeTransversely == true) && ShakingFraction != 0
                        || shakeRotationaly == true && ShakingRotationFraction != 0;
        if ((rollingResistance > 0 || cohesion > 0) && agitated)
        {
            for (int b = 0; b < beds.Length - 1; b++)
            {
                if (beds[b].cementAfterDeposition == false || beds[b].disappearAfterDeposition == true || beds[b].grainCountGoal < 1) { continue; }
                bool later = false;
                for (int n = b + 1; n < beds.Length; n++) { if (beds[n].grainCountGoal >= 1) { later = true; } }
                if (later == false) { continue; }
                throw new ParameterException("Bed " + (b + 1) + " Cement After Deposition = True with "
                    + (rollingResistance > 0 ? "Rolling Resistance = " + rollingResistance.ToString(CultureInfo.InvariantCulture) : "Cohesion = " + cohesion.ToString(CultureInfo.InvariantCulture))
                    + " and " + (tapCount > 0 ? "Tap Count = " + tapCount : (shakeAfterDeposition == true && shakeDuration > 0 && ShakingFraction != 0) ? "Shake After Deposition"
                                 : (shakeTransversely == true && ShakingFraction != 0) ? "Shake Transversely" : "Shake Rotationally")
                    + ": a cemented bed is moved with the container without the velocity the contact physics uses, so its rolling resistance and cohesion would be wrong."
                    + " Set Rolling Resistance and Cohesion to 0, or Cement After Deposition to False, or leave out the tapping and shaking");
            }
        }
        // Only groups that make grains: a group at Proportion 0 cannot bounce
        bool bouncy = containerBounciness > 0;
        for (int b = 0; b < beds.Length; b++)
        {
            for (int g = 0; g < beds[b].grains.Length; g++) { if (beds[b].grains[g].bounciness > 0 && beds[b].grains[g].grainCountGoal >= 1) { bouncy = true; } }
        }
        ContactPhysics.StepRatios c = ContactPhysics.Ratios(beds, cohesion, cohesionRange, FixedDeltaTime, bouncy);
        // The binding group's ratio and limit (the largest ratio / limit), so ratio <= limit in every accepted run
        RunState.CohesionStepRatio = c.bind;
        RunState.CohesionStepLimit = c.bindLimit;
        if (!double.IsNaN(c.bind))
        {
            Debug.Log("Cohesion = " + cohesion.ToString(CultureInfo.InvariantCulture) + ": cohesion step ratio " + c.bind.ToString("0.####", CultureInfo.InvariantCulture)
                      + " (" + c.bindWhere + ", smallest size " + c.bindSize.ToString(CultureInfo.InvariantCulture) + "), the limit is " + c.bindLimit.ToString(CultureInfo.InvariantCulture)
                      + " for " + c.bindGrain.Type + " grains");
            if (c.bind > c.bindLimit)
            {
                double share = c.bindLimit / c.bind * (1 - 1e-4);    // a little inside, so the rounded numbers pass
                float typeLimit = ContactPhysics.TypeLimit(c.bindGrain);
                throw new ParameterException("Cohesion = " + cohesion.ToString(CultureInfo.InvariantCulture) + " is too strong for the time step: its cohesion step ratio (C R*/m) dt^2 / Cohesion Range is "
                    + c.bind.ToString("0.###", CultureInfo.InvariantCulture) + " for " + c.bindWhere + " (smallest size " + c.bindSize.ToString(CultureInfo.InvariantCulture) + "), above the limit of "
                    + c.bindLimit.ToString(CultureInfo.InvariantCulture) + " for " + c.bindGrain.Type + " grains"
                    + (bouncy && c.bindLimit < typeLimit ? " (the limit with a Bounciness above 0; " + typeLimit.ToString(CultureInfo.InvariantCulture) + " with every Bounciness at 0)" : "")
                    + ", so such grains would cross the attraction range in a step and gain energy."
                    + " Lower Cohesion to at most " + ((float)(cohesion * share)).ToString("G6", CultureInfo.InvariantCulture)
                    + ", or Fixed Delta Time to at most " + ((float)(FixedDeltaTime * Math.Sqrt(share))).ToString("G6", CultureInfo.InvariantCulture)
                    + ", or raise Cohesion Range to at least " + ((float)(cohesionRange / share)).ToString("G6", CultureInfo.InvariantCulture));
            }
        }
        if (rollingResistance > 0)
        {
            for (int b = 0; b < beds.Length; b++)
            {
                for (int g = 0; g < beds[b].grains.Length; g++)
                {
                    Grain grain = beds[b].grains[g];
                    if (grain.IsRoundSphere()) { continue; }
                    Debug.Log("Rolling Resistance = " + rollingResistance.ToString(CultureInfo.InvariantCulture) + " acts on Sphere grains of uniform scale only: Bed " + (b + 1) + " Grain " + (g + 1)
                              + " ('" + grain.grainName + "', Type " + grain.Type + ", Scale " + Vector(grain.scale) + ") gets none, nor its contacts with spheres");
                }
            }
        }
    }
    //===================================================================
    // The save folder is checked (and emptied when Override Output Folder = True) once per run,
    // at the start, so Results_poured.dat survives the final save. A folder that cannot be used is exit 4.
    private string PrepareSaveFolder()
    {
        if (preparedSaveFolder != null) { return preparedSaveFolder; }
        string saveFolder = saveFolderPath;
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
                // A symbolic link or junction inside is never followed or deleted: exit 4 before
                // anything is deleted
                string link = FileOperations.FirstLinkedFolderInside(directoryInfo);
                if (link != null)
                {
                    throw new IOException("the save folder " + directoryInfo.FullName + " holds " + link + ", a symbolic link or junction: this program never follows or deletes a link, so nothing was deleted; remove the link by hand and run again");
                }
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
    // The poured pack (PackMeasure.cs): RunInfo.json's poured_fraction, and tap 0 of the tap curve
    private void MeasurePoured()
    {
        float pouredHeight, pouredFraction;
        PackMeasure.Measure(rock, out pouredHeight, out pouredFraction);
        RunState.PouredFraction = pouredFraction;
        if (tapCount > 0 && tapFractions.Count == 0)
        {
            tapHeights.Add(pouredHeight);
            tapFractions.Add(pouredFraction);
        }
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
        MeasurePoured();
        DataSaver.saveLocationData(rock, saveFolder);
        if (File.Exists(poured)) { File.Delete(poured); }
        File.Move(results, poured);
        WriteRunInfoAndLog("poured", saveFolder);
        pouredSaved = true;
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
        float finalHeight, finalFraction;
        PackMeasure.Measure(rock, out finalHeight, out finalFraction);
        RunState.FinalFraction = finalFraction;
        ContactPhysics.LogCost();
        WriteRunInfoAndLog("final", saveFolder);
        finalSaved = true;
        resetText();
    }
    //===================================================================
    bool AnyDisappearAtBottom()
    {
        for (int b = 0; b < beds.Length; b++)
        {
            for (int g = 0; g < beds[b].grains.Length; g++) { if (beds[b].grains[g].disappearAtBottom) { return true; } }
        }
        return false;
    }
    //===================================================================
    // RunInfo.json and the SAVED log line
    private void WriteRunInfoAndLog(string state, string saveFolder)
    {
        shaker.LogCementedBeds();
        GameObject[] made = rock.GetGrainObjects();
        int savedGrains = 0;
        foreach (GameObject g in made) { if (!Grain.Disappeared(g)) savedGrains++; }
        int disappeared = made.Length - savedGrains;       // hidden by Disappear At Bottom, not saved
        int requestedGrains = rock.grainCountGoal;
        // RunInfo.json describes the container at its rest pose, the frame the grains are saved in:
        // put it there for the measurement and back where it was (no physics step happens in between)
        Transform container = Container.GetComponent<Transform>();
        Vector3 positionNow = container.position;
        Quaternion rotationNow = container.rotation;
        container.SetPositionAndRotation(containerRestPosition, containerRestRotation);
        Physics.SyncTransforms();
        RunReport.WriteRunInfo(saveFolder, Version, Rock.seed, Container, grainCountGoal, requestedGrains, savedGrains, AnyDisappearAtBottom() ? disappeared : -1, configFile);
        container.SetPositionAndRotation(positionNow, rotationNow);
        Physics.SyncTransforms();
        if (savedGrains == 0 && disappeared > 0)
            Debug.Log("Every grain disappeared at the bottom (Disappear At Bottom): Results.dat holds no grains, MeshData.stl is not written, "
                      + "the packing fractions are null in RunInfo.json and nan in TapCurve.csv");
        if (ContainerOperations.SpawnFallbacks > 0)
            Debug.Log("Spawn search: " + ContainerOperations.SpawnFallbacks + " Polyhedron or Clump grains so far were made at the last place tried, near falling grains");
        Debug.Log("PARTICULA SAVED state=" + state + " grains=" + savedGrains + " requested=" + requestedGrains
                  + " lost=" + (requestedGrains - savedGrains - disappeared)
                  + (AnyDisappearAtBottom() ? " disappeared=" + disappeared : "")
                  + (state == "poured" ? " settled=" + (RunState.PouredSettled ? "true" : "false") : "")
                  + " folder=" + Quote(saveFolder));
    }
    //===================================================================
    // Escape or F1 in a window: quit at once (exit 0, as 1.3), saying what was saved
    private void UserQuit(string key)
    {
        finished = true;
        if (finalSaved == true) { Debug.Log("The user quit with " + key + " after the save"); }
        else if (pouredSaved == true) { Debug.Log("The user quit with " + key + " before the final save: only Results_poured.dat was saved"); }
        else { Debug.Log("The user quit with " + key + " before a save: nothing was saved"); }
        Application.Quit();
    }
    //===================================================================
    // Ending the run (docs/FANG_LAB_SPEC.md, sections 2 and 3)
    private void Finish()
    {
        finished = true;
        if (FrameCost.On) { Debug.Log(FrameCost.Line()); }
        Debug.Log("PARTICULA DONE code=0");
        Application.Quit(0);
    }

    private void Fail(Exception e)
    {
        if (e is ParameterException) { Fail(2, e.Message); }
        else if (e is RunStopException) { Fail(((RunStopException)e).code, e.Message); }
        else if (e is PsdException) { Fail(3, e.Message); }
        else { Debug.Log("internal error, stack trace:\n" + e.StackTrace); Fail(4, e.GetType().Name + ": " + e.Message); }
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
        if (type == LogType.Exception) { if (!finished) Debug.Log("internal error, stack trace:\n" + stackTrace); Fail(4, condition); }
    }

    // A log value in double quotes, with / for every backslash and a space for every control character
    // (below ' ', as a binary shape file can bring in), so a shell-style parser reads it on one line
    public static string Quote(string value)
    {
        char[] c = value.Replace('\\', '/').Replace('"', '\'').ToCharArray();
        for (int i = 0; i < c.Length; i++)
        {
            // control characters (C0, DEL, C1) and the Unicode line and paragraph separators, which
            // Python's str.splitlines() also breaks at
            if (c[i] < ' ' || (c[i] >= '\u007F' && c[i] <= '\u009F') || c[i] == '\u2028' || c[i] == '\u2029') c[i] = ' ';
        }
        return "\"" + new string(c) + "\"";
    }

    // Options of this program and of Unity's player that may follow an option whose value is missing
    static readonly string[] KnownOptions = { "-params", "-project", "-seed", "-logFile", "-batchmode", "-nographics",
                                              "-testOptions", "-containmentOff", "-launchGrain", "-wallDiag", "-frameCost",
                                              "-gravity", "-placeGrains", "-contactDiag", "-rollingDrive", "-maxStepRatio" };

    // The value after a command-line option, or null when the option is not given. An option
    // that is last, or followed by another option (a known one, or '-' and a letter), has no value: exit 2.
    private static string GetCommandLineValue(string option)
    {
        string[] args = Environment.GetCommandLineArgs();
        for (int i = 1; i < args.Length; i++)
        {
            if (args[i] != option) { continue; }
            if (i + 1 >= args.Length)
            {
                throw new ParameterException("command line option " + option + " has no value");
            }
            string value = args[i + 1];
            bool isOption = Array.IndexOf(KnownOptions, value) >= 0 || (value.Length > 1 && value[0] == '-' && char.IsLetter(value[1]));
            if (isOption)
            {
                throw new ParameterException("command line option " + option + " has no value: it is followed by the option " + value);
            }
            return value;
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
        uiText.GetComponent<UnityEngine.UI.Text>().text = "Particula " + Version + ", a fork of Particula 1.3 (M. Al Ibrahim), BSD-3-Clause";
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
        tapUntilPlateau = configFile.getBoolean("Tap Until Plateau", false);
        tapPlateauChange = configFile.getFloat("Tap Plateau Change", 0.002f);
        tapPlateauWindow = configFile.getInteger("Tap Plateau Window", 10);

        // Contact Parameters (new, optional)
        rollingResistance = configFile.getFloat("Rolling Resistance", 0f);
        cohesion = configFile.getFloat("Cohesion", 0f);
        cohesionRange = configFile.getFloat("Cohesion Range", 0.02f);
        maxAngularVelocity = configFile.getFloat("Max Angular Velocity", ContactPhysics.PrefabMaxAngularVelocity);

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
                // A grain needs a size and a mass: every Scale axis and the Density above 0 (not checked
                // for a group at Proportion 0, which makes no grains)
                Vector3 gs = beds[b].grains[g].scale;
                if (!(beds[b].grains[g].proportion > 0)) { continue; }
                if (!(gs.x > 0) || !(gs.y > 0) || !(gs.z > 0))
                    throw new ParameterException("Bed " + (b + 1) + " Grain " + (g + 1) + " Scale = " + Vector(gs) + ", every axis must be above 0");
                if (!(beds[b].grains[g].density > 0))
                    throw new ParameterException("Bed " + (b + 1) + " Grain " + (g + 1) + " Density = " + beds[b].grains[g].density.ToString(CultureInfo.InvariantCulture) + ", it must be above 0");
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
        // Tapping to a plateau
        CheckNotNegative("Tap Plateau Change", tapPlateauChange);
        if (tapPlateauWindow < 1) { throw new ParameterException("Tap Plateau Window = " + tapPlateauWindow + ", it must be at least 1"); }
        if (tapUntilPlateau == true)
        {
            if (tapCount < 1) { throw new ParameterException("Tap Until Plateau = True with Tap Count = " + tapCount + ": Tap Count is the most taps allowed, so it must be at least 1"); }
            if (2L * tapPlateauWindow > tapCount)
            {
                throw new ParameterException("Tap Plateau Window = " + tapPlateauWindow + " needs at least " + (2L * tapPlateauWindow) + " taps (two windows are compared) but Tap Count = " + tapCount
                    + ": with Tap Until Plateau = True the plateau could never be judged; raise Tap Count to at least twice the window or lower the window");
            }
        }
        // Contact parameters
        CheckNotNegative("Rolling Resistance", rollingResistance);
        CheckNotNegative("Cohesion", cohesion);
        if (!(cohesionRange > 0)) { throw new ParameterException("Cohesion Range = " + cohesionRange.ToString(CultureInfo.InvariantCulture) + ", it must be above 0"); }
        if (!(maxAngularVelocity > 0) || float.IsInfinity(maxAngularVelocity)) { throw new ParameterException("Max Angular Velocity = " + maxAngularVelocity.ToString(CultureInfo.InvariantCulture) + ", it must be above 0 (rad/s)"); }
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
    // The editor's Save Configuration button: writes every key LoadConfigurationFile reads, numbers
    // in the invariant culture (a decimal point, whatever the machine's language), so the strict
    // reader takes the file back.
    public void SaveConfigurationFile()
    {
        string parameterFilePath = FileOperations.GetApplicationDirectory() + configFileName;
        System.Text.StringBuilder rawData = new System.Text.StringBuilder();
        const string rule = "-----------------------------------------------";

        // Project
        Line(rawData, "Notes", projectNotes);
        rawData.AppendLine(rule);

        // Container
        rawData.AppendLine("- Container Parameters");
        Line(rawData, "Container Type", containerType.ToString());
        Line(rawData, "Container Scale", Vector(ContainerScale));
        Line(rawData, "Container Dynamic Friction", Number(containerDynamicFriction));
        Line(rawData, "Container Static Friction", Number(containerStaticFriction));
        Line(rawData, "Container Bounciness", Number(containerBounciness));
        Line(rawData, "Modify Scale Automatically", modifyScaleAutomatically.ToString());
        Line(rawData, "Buffer Length", Number(bufferLength));
        Line(rawData, "Estimated Porosity", Number(estimatedPorosity));
        Line(rawData, "Background Color", ColorText(backgroundColor));
        rawData.AppendLine(rule);

        // Simulation Parameters
        rawData.AppendLine("- Simulation Parameters");
        Line(rawData, "Fixed Delta Time", Number(FixedDeltaTime));
        Line(rawData, "Solver Iteration Count", Whole(SolverIterationCount));
        Line(rawData, "Velocity Solver Iteration Count", Whole(velocitySolverIterationCount));
        Line(rawData, "Sleep Threshold", Number(SleepThreshold));
        Line(rawData, "Bounce Threshold", Number(BounceThreshold));
        Line(rawData, "Time Scale", Number(TimeScale));
        Line(rawData, "Target Frame Rate", Whole(TargetFrameRate));
        Line(rawData, "Contact Offset", Number(contactOffset));
        rawData.AppendLine(rule);

        // Shaking Parameters
        rawData.AppendLine("- Shaking Parameters");
        Line(rawData, "Shake Transversely", shakeTransversely.ToString());
        Line(rawData, "Shake Rotationally", shakeRotationaly.ToString());
        Line(rawData, "Stabilize Camera", stabilizeCamera.ToString());
        Line(rawData, "Shaking Fraction", Number(ShakingFraction));
        Line(rawData, "Shaking Rotation Fraction", Number(ShakingRotationFraction));
        rawData.AppendLine(rule);

        // Folder Parameters
        rawData.AppendLine("- Folders Parameters");
        Line(rawData, "Project Folder Path", projectFolderPath);
        Line(rawData, "PDF Folder Name", pdfFolderName);
        Line(rawData, "Save Folder Name", saveFolderName);
        Line(rawData, "Create New Folder Automatically", createNewFolderAutomatically.ToString());
        Line(rawData, "Override Output Folder", overrideOutputFolder.ToString());
        rawData.AppendLine(rule);

        // Particle Groups
        rawData.AppendLine("- Particle Groups");
        Line(rawData, "Use Volume Proportion", useVolumeProportion.ToString());
        Line(rawData, "Grain Count Goal", Whole(grainCountGoal));
        Line(rawData, "Number of Beds", Whole(beds.Length));
        rawData.AppendLine(rule);

        // Beds
        for (int bedNumber = 0; bedNumber < beds.Length; bedNumber++)
        {
            string bed = "Bed " + (bedNumber + 1) + " ";
            rawData.AppendLine("- Bed " + (bedNumber + 1));
            Line(rawData, bed + "Name", beds[bedNumber].bedName);
            Line(rawData, bed + "Proportion", Number(beds[bedNumber].proportion));
            Line(rawData, bed + "Wait After Deposition", Whole(beds[bedNumber].waitAfterDepostion));
            Line(rawData, bed + "Cement After Deposition", beds[bedNumber].cementAfterDeposition.ToString());
            Line(rawData, bed + "Disappear After Deposition", beds[bedNumber].disappearAfterDeposition.ToString());
            Line(rawData, bed + "Number of Grains", Whole(beds[bedNumber].grains.Length));

            for (int grainGroupNumber = 0; grainGroupNumber < beds[bedNumber].grains.Length; grainGroupNumber++)
            {
                string g = bed + "Grain " + (grainGroupNumber + 1) + " ";
                Grain grain = beds[bedNumber].grains[grainGroupNumber];
                rawData.AppendLine("-- " + g.Trim());
                Line(rawData, g + "Name", grain.grainName);
                Line(rawData, g + "Type", grain.Type.ToString());
                Line(rawData, g + "Parameters", grain.parameters);
                Line(rawData, g + "PDF", grain.PDF);
                Line(rawData, g + "PDF Multiplier", Number(grain.PDFMultiplier));
                Line(rawData, g + "PDF Offset", Number(grain.PDFOffset));
                Line(rawData, g + "Density", Number(grain.density));
                Line(rawData, g + "Exact Vertical Creation", grain.exactVerticalCreation.ToString());
                Line(rawData, g + "Disappear At Bottom", grain.disappearAtBottom.ToString());
                Line(rawData, g + "Proportion", Number(grain.proportion));
                Line(rawData, g + "Deposition Type", grain.depostionType.ToString());
                Line(rawData, g + "Dynamic Friction", Number(grain.dynamicFriction));
                Line(rawData, g + "Static Friction", Number(grain.staticFriction));
                Line(rawData, g + "Bounciness", Number(grain.bounciness));
                Line(rawData, g + "Friction Combine", grain.frictionCombine.ToString());
                Line(rawData, g + "Bounce Combine", grain.bounceCombine.ToString());
                Line(rawData, g + "Color Type", grain.colorType.ToString());
                Line(rawData, g + "Base Color", ColorText(grain.baseColor));
                Line(rawData, g + "Secondary Color", ColorText(grain.secondaryColor));
                Line(rawData, g + "Scale", Vector(grain.scale));
            }
            rawData.AppendLine(rule);
        }

        rawData.AppendLine("- Deposition Parameters");
        Line(rawData, "Automatic Deposition", automaticDepostion.ToString());
        Line(rawData, "Deposition Rate Per Sec", Number(depostionRatePerSec));
        rawData.AppendLine(rule);

        rawData.AppendLine("- Saving Parameters");
        Line(rawData, "Save Rock Automatically", saveRockAutomatically.ToString());
        Line(rawData, "Save Data File", saveDataFile.ToString());
        Line(rawData, "Save Rock File", saveRockFile.ToString());
        Line(rawData, "Save Grains File", saveGrainsFile.ToString());
        Line(rawData, "Exit Automatically", exitAutomatically.ToString());
        rawData.AppendLine(rule);

        rawData.AppendLine("- Run Parameters");
        Line(rawData, "Random Seed", Whole(randomSeed));
        Line(rawData, "Max Run Time", Number(maxRunTime));
        Line(rawData, "Settle Max Time", Number(settleMaxTime));
        Line(rawData, "Settle Speed Threshold", Number(settleSpeedThreshold));
        Line(rawData, "Settle Hold Time", Number(settleHoldTime));
        Line(rawData, "Save Poured State", savePouredState.ToString());
        rawData.AppendLine(rule);

        rawData.AppendLine("- Agitation Parameters");
        Line(rawData, "Tap Count", Whole(tapCount));
        Line(rawData, "Tap Height", Number(tapHeight));
        Line(rawData, "Tap Rate", Number(tapRate));
        Line(rawData, "Shake After Deposition", shakeAfterDeposition.ToString());
        Line(rawData, "Shake Frequency", Number(shakeFrequency));
        Line(rawData, "Shake Duration", Number(shakeDuration));
        Line(rawData, "Lid During Agitation", lidDuringAgitation.ToString());
        Line(rawData, "Tap Until Plateau", tapUntilPlateau.ToString());
        Line(rawData, "Tap Plateau Change", Number(tapPlateauChange));
        Line(rawData, "Tap Plateau Window", Whole(tapPlateauWindow));
        rawData.AppendLine(rule);

        rawData.AppendLine("- Contact Parameters");
        Line(rawData, "Rolling Resistance", Number(rollingResistance));
        Line(rawData, "Cohesion", Number(cohesion));
        Line(rawData, "Cohesion Range", Number(cohesionRange));
        Line(rawData, "Max Angular Velocity", Number(maxAngularVelocity));
        rawData.AppendLine(rule);

        System.IO.File.WriteAllText(parameterFilePath, rawData.ToString());
        Debug.Log("Parameter file saved: " + parameterFilePath);
    }

    static void Line(System.Text.StringBuilder text, string key, string value)
    {
        text.Append(key).Append(" = ").AppendLine(value);
    }
    static string Number(float value) { return value.ToString("R", CultureInfo.InvariantCulture); }
    static string Whole(int value) { return value.ToString(CultureInfo.InvariantCulture); }
    static string Vector(Vector3 v) { return "[" + Number(v.x) + " " + Number(v.y) + " " + Number(v.z) + "]"; }
    static string ColorText(Color c) { return "[" + Number(255 * c.r) + " " + Number(255 * c.g) + " " + Number(255 * c.b) + " " + Number(255 * c.a) + "]"; }
    //===================================================================
}
