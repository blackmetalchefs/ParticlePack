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
    float lastGenerationTime = 0;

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

    bool saveActive = false;
    bool exitActive = false;
    bool saveStatus = false;


    [Header("Project")]
    public bool autoLoadConfigFile = false;
    public string projectNotes;
    public string configFileName = "Parameters.txt";

    // Fang lab run parameters (docs/FANG_LAB_SPEC.md, section 4)
    [Header("Run Parameters")]
    public int randomSeed = 0;                  // 0 picks a seed and logs it
    public float maxRunTime = 0;                // wall-clock seconds, 0 = no cap; reaching it is exit 5
    // Read now, used from the next version on: until then the pack is saved as in 1.3
    public float settleMaxTime = 30;
    public float settleSpeedThreshold = 0.02f;
    public float settleHoldTime = 1;
    public bool savePouredState = false;

    [Header("Agitation Parameters")]
    // Read now, used from the next version on
    public int tapCount = 0;
    public float tapHeight = 0.1f;
    public float tapRate = 2;
    public bool shakeAfterDeposition = false;
    public float shakeDuration = 0;
    public bool lidDuringAgitation = true;

    public const string Version = "1.4-fl";
    string parameterFilePath = "";
    ParameterGroup configFile;                  // the file as read, for RunInfo.json
    float depositStartTime = -1;
    float depositEndTime = -1;
    bool finished = false;                      // set once the program has decided to exit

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

        OnValidate();

    }
    //===================================================================
    // Update is called once per frame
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
            if (saveStatus == true) { Finish(); }
            else { Fail(5, "Max Run Time of " + maxRunTime.ToString(CultureInfo.InvariantCulture) + " s reached before the run finished"); }
            return;
        }

        if (saveActive == true && saveStatus == false)
        {
            Debug.Log("Starting Saving");
            saveData();
            saveStatus = true;
            if (exitActive == true)
            {
                Finish();
                return;
            }
        }

        bool userGeneratedInput = (Input.GetKey(KeyCode.Q) || Input.GetKeyDown(KeyCode.E)) && Time.time >= lastGenerationTime + (1f / depostionRatePerSec);
        bool autoGeneratedInput = automaticDepostion == true & Time.time >= lastGenerationTime + (1f / depostionRatePerSec);
        if (userGeneratedInput == true || autoGeneratedInput == true)
        {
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


            if (depositStartTime < 0) { depositStartTime = Time.time; }
            rock.instantiateGrain();
            lastGenerationTime = Time.time;
  
            // Check if we reached the next bed
            if (rock.beds[rock.currentBed].IsDeposted() == true)
            {
                AfterBedOperations();
            }
        }

        // Input
        if (Input.GetKeyUp(KeyCode.C)) { stabilizeCamera = !stabilizeCamera;}
        if (Input.GetKeyUp(KeyCode.F5) == true)
        {
            updateText("Saving...");
            saveActive = true;
            saveStatus = false;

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

        // Shaker
        shaker.shakeBox(shakeTransversely, shakeRotationaly, ShakingFraction, ShakingRotationFraction);
        OnValidate();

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
    private void AfterBedOperations()
    {
        lastGenerationTime = Time.time + rock.beds[rock.currentBed].waitAfterDepostion;
        cementationActive = rock.beds[rock.currentBed].cementAfterDeposition;
        disappearActive = rock.beds[rock.currentBed].disappearAfterDeposition;


        if (rock.currentBed+1 == rock.nBeds)
        {
            AfterRockOperations();
        }
    }
    //===================================================================
    private void AfterRockOperations()
    {
        depositEndTime = Time.time;
        saveActive = saveRockAutomatically;
        if (saveActive)
        {
            updateText("Saving...");
        }
        exitActive = exitAutomatically;
    }
    //===================================================================
    // Saves the files the parameters ask for; a folder that cannot be used is an error (exit 4).
    private void saveData()
    {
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

        LostGrains.FinalPass();     // grains outside the container now are lost, not saved
        if(saveDataFile) DataSaver.saveLocationData(rock, saveFolder);
        if (saveGrainsFile) DataSaver.saveSingleGrainsMesh(rock, saveFolder);
        if (saveRockFile) DataSaver.saveMeshData(rock, saveFolder);

        // RunInfo.json and the SAVED log line
        int savedGrains = rock.GetGrainObjectsNumber();
        int requestedGrains = rock.grainCountGoal;
        float depositEnd = depositEndTime >= 0 ? depositEndTime : Time.time;
        RunReport.WriteRunInfo(saveFolder, Version, Rock.seed, Container, requestedGrains, savedGrains,
                               Mathf.Max(depositStartTime, 0), depositEnd, configFile);
        Debug.Log("PARTICULA SAVED state=final grains=" + savedGrains + " requested=" + requestedGrains
                  + " lost=" + (requestedGrains - savedGrains) + " folder=" + Quote(directoryInfo.FullName));

        resetText();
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
                    grains[grainGroupNumber].exactVerticalCreation = configFile.getBoolean("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Disappear At Bottom");
                    grains[grainGroupNumber].disappearAtBottom = configFile.getBoolean("Bed " + bedNumberOne + " Grain " + grainGroupNumberOne + " Exact Vertical Creation");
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
        tapHeight = configFile.getFloat("Tap Height", 0.1f);
        tapRate = configFile.getFloat("Tap Rate", 2);
        shakeAfterDeposition = configFile.getBoolean("Shake After Deposition", false);
        shakeDuration = configFile.getFloat("Shake Duration", 0);
        lidDuringAgitation = configFile.getBoolean("Lid During Agitation", true);

        // Every key in the file must be one the program reads
        configFile.CheckUnknownKeys();

        // Values that parse but cannot make a pack
        if (grainCountGoal < 1) { throw new ParameterException("Grain Count Goal = " + grainCountGoal + ", it must be at least 1"); }
        if (estimatedPorosity < 0 || estimatedPorosity >= 1) { throw new ParameterException("Estimated Porosity = " + estimatedPorosity.ToString(CultureInfo.InvariantCulture) + ", it must be at least 0 and below 1"); }
        if (maxRunTime < 0) { throw new ParameterException("Max Run Time = " + maxRunTime.ToString(CultureInfo.InvariantCulture) + ", it must be 0 (no cap) or more"); }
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


