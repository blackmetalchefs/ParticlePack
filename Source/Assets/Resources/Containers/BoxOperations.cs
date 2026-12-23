using UnityEngine;
using System.Collections;

public class BoxOperations : ContainerOperations {

    [Header("Size")]
    public Vector3 InnerSize =  new Vector3 (1,1,1);
    public Vector3 WallWidth =  new Vector3(0.1f, 0.1f, 0.1f);

    // Names
    string containerName = "Box";
    string containerTag = "Container";
    string containerSideTag = "ContainerSide";
    string containerLidTag = "ContainerLid";
    string containerBottomTag = "ContainerBottom";

    // Used Properties
    string materialName = "Container";
    // ==============================================================================================================================================
    void Start()
    {
        buildContainer();
        applyContainerScale();
        gameObject.AddComponent<Containment>();   // exact wall, floor and lid (Containment.cs)
    }
    // ==============================================================================================================================================
    // Build the box
    void buildContainer()
    {
        gameObject.name = containerName;
        gameObject.tag = containerTag;
        Material renderMaterial = Resources.Load("Material\\" + materialName) as Material;
        PhysicMaterial physMaterial = buildPhysicsMaterial(containerDynamicFriction, containerStaticFriction, containerBounciness, containerFrictionCombine, containerBounceCombine);

        gameObject.AddComponent<Rigidbody>();
        gameObject.GetComponent<Rigidbody>().isKinematic = true;
        //gameObject.GetComponent<Rigidbody>().collisionDetectionMode =CollisionDetectionMode.Continuous;


        Vector3 slapWidth = InnerSize + 2 * WallWidth;

        // Bottom side
        Vector3 BottomSideLocation = new Vector3(0, -WallWidth.y / 2, 0);
        Vector3 BottomSideScale = new Vector3(slapWidth.x, WallWidth.y, slapWidth.z);
        GameObject BottomSide = buildSide(BottomSideLocation, BottomSideScale, renderMaterial, physMaterial, "Bottom", containerBottomTag);
        //BottomSide.AddComponent<BottomOperations>();

        // Back side
        Vector3 backSideLocation = new Vector3(0, InnerSize.y / 2, InnerSize.z/2 + WallWidth.z/2);
        Vector3 backSideScale = new Vector3(slapWidth.x, InnerSize.y, WallWidth.z);
        GameObject BackSide = buildSide(backSideLocation, backSideScale, renderMaterial, physMaterial, "Back", containerSideTag);

        // Front side
        Vector3 FrontSideLocation = new Vector3(0, InnerSize.y / 2, - (InnerSize.z / 2 + WallWidth.z / 2));
        Vector3 FrontSideScale = new Vector3(slapWidth.x, InnerSize.y, WallWidth.z);
        GameObject FrontSide = buildSide(FrontSideLocation, FrontSideScale, renderMaterial, physMaterial, "Front", containerSideTag);

        // Right side
        Vector3 RightSideLocation = new Vector3(InnerSize.x / 2 + WallWidth.x / 2, InnerSize.y / 2, 0);
        Vector3 RightSideScale = new Vector3(WallWidth.x, InnerSize.y, slapWidth.z);
        GameObject RightSide = buildSide(RightSideLocation, RightSideScale, renderMaterial, physMaterial, "Right", containerSideTag);

        // Left side
        Vector3 LeftSideLocation = new Vector3(-(InnerSize.x / 2 + WallWidth.x / 2), InnerSize.y / 2, 0);
        Vector3 LeftSideScale = new Vector3(WallWidth.x, InnerSize.y, slapWidth.z);
        GameObject LeftSide = buildSide(LeftSideLocation, LeftSideScale, renderMaterial, physMaterial, "Left", containerSideTag);

        // Top side
        Vector3 TopSideLocation = new Vector3(0, InnerSize.y + WallWidth.y / 2, 0);
        Vector3 TopSideScale = new Vector3(slapWidth.x, WallWidth.y, slapWidth.z);
        GameObject TopSide = buildSide(TopSideLocation, TopSideScale, renderMaterial, physMaterial, "Top", containerLidTag);

        TopSide.SetActive(false);

        gameObject.GetComponent<ContainerOperations>().Lid = TopSide;
    }

    // ==============================================================================================================================================
    // Build one side of the box
    GameObject buildSide(Vector3 location, Vector3 scale, Material renderMaterial, PhysicMaterial physMaterial, string name, string tag)
    {
        GameObject boxSide = GameObject.CreatePrimitive(PrimitiveType.Cube);
        boxSide.GetComponent<Transform>().localPosition = location;
        boxSide.GetComponent<Transform>().localScale = scale;
        boxSide.GetComponent<Transform>().parent = transform;
        boxSide.GetComponent<BoxCollider>().material = physMaterial;
        boxSide.GetComponent<MeshRenderer>().material = renderMaterial;
        boxSide.name = name;
        boxSide.tag = tag;
        return boxSide;
    }
    // ==============================================================================================================================================
    // The spawn search ignores the wall carried above the rim (Containment.cs), as 1.3 had nothing there
    static readonly int SpawnSearchMask = ~(1 << Containment.WallAboveLayer);

    public override Vector3 getNewLocation(GameObject grainPrefab)
    {
        Vector3 grainLocation;

        float minimumDistanceToContainer = 2f;
        float maximumDistanceToContainer = 5f;
        bool exactVerticalCreation = grainPrefab.GetComponent<GrainOperations>().exactVerticalCreation;
        if (exactVerticalCreation == true) { maximumDistanceToContainer = minimumDistanceToContainer; }

        Vector3 grainScale = grainPrefab.GetComponent<Transform>().localScale;
        float maxScale = Mathf.Max(Mathf.Max(grainScale.x, grainScale.y), grainScale.z);

        Bounds bounds = grainPrefab.GetComponent<MeshFilter>().sharedMesh.bounds;
        float hitColliderSearch = Mathf.Max(Mathf.Max(bounds.size.x, bounds.size.y), bounds.size.z) * maxScale;
        // Polyhedron and Clump (ShapedGrain): the search sphere is the sphere about the centre that holds
        // the grain at any turn (outer radius x scale), and the grain is kept that far from the wall. The
        // drawn bounding length used for the other types (twice the radius as a radius) made long grains
        // fail the search so often that the height doubled without end (grains dropped from 2000 up).
        // The other types are searched exactly as before.
        float lateral = hitColliderSearch;
        ShapedGrain shaped = grainPrefab.GetComponent<ShapedGrain>();
        if (shaped != null) { hitColliderSearch = shaped.outerRadius * maxScale; lateral = 2f * hitColliderSearch; }
        float heightCap = 4f * maximumDistanceToContainer + 2f * lateral;   // shaped grains only
        float packCap = float.NaN;                                           // heightCap above the pack's top
        float packFloor = float.NegativeInfinity;                            // lowest centre clear of the pack

        float xLocation = Random.Range((-scale.x + lateral) / 2 + bufferLength, (scale.x - lateral) / 2 - bufferLength);
        float yLocation = Random.Range(scale.y + minimumDistanceToContainer, scale.y + maximumDistanceToContainer);
        float zLocation = Random.Range((-scale.z + lateral) / 2 + bufferLength, (scale.z - lateral) / 2)- bufferLength;
        grainLocation = this.GetComponent<Transform>().position + new Vector3(xLocation, yLocation, zLocation);

        Collider[] hitColliders = Physics.OverlapSphere(grainLocation, hitColliderSearch, SpawnSearchMask);
        int nTrys = 0;
        while (hitColliders.Length != 0 & nTrys <= 1000)
        {

             xLocation = Random.Range((-scale.x + lateral) / 2 + bufferLength, (scale.x - lateral) / 2 - bufferLength);
             float yLow = Mathf.Max(scale.y + minimumDistanceToContainer, packFloor);
             yLocation = Random.Range(yLow, Mathf.Max(scale.y + maximumDistanceToContainer, yLow));
             zLocation = Random.Range((-scale.z + lateral) / 2 + bufferLength, (scale.z - lateral) / 2) - bufferLength;
            grainLocation = this.GetComponent<Transform>().position + new Vector3(xLocation, yLocation, zLocation);
            //grainLocation = Container.GetComponent<Transform>().position + new Vector3(UnityEngine.Random.Range(-scale.x / bufferZone, scale.x / bufferZone), UnityEngine.Random.Range(scale.y + minimumDistanceToContainer, scale.y + maximumDistanceToContainer), UnityEngine.Random.Range(-scale.z / bufferZone, scale.z / bufferZone));
            hitColliders = Physics.OverlapSphere(grainLocation, hitColliderSearch, SpawnSearchMask);
            nTrys += 1;
            if (nTrys > 500)
            {
                maximumDistanceToContainer *= 2;
                if (shaped != null)
                {
                    // The band tried is measured from the top of the pack once it stands above the rim:
                    // it starts one search radius above the pack and reaches heightCap above it
                    if (float.IsNaN(packCap))
                    {
                        float packTop = Containment.RestingTop();
                        packCap = Mathf.Max(heightCap, packTop - scale.y + heightCap);
                        packFloor = packTop + hitColliderSearch;
                    }
                    maximumDistanceToContainer = Mathf.Min(maximumDistanceToContainer, packCap);
                }
            }
        }
        // A Polyhedron or Clump grain with no free place after the tries: when only falling grains fill
        // the band (a narrow container rained on fast) the last place tried is used, as in 1.3, and the
        // grains move apart as they fall; when the last place is inside the pack, exit 4.
        if (shaped != null && hitColliders.Length != 0)
        {
            bool inPack = false;
            foreach (Collider c in hitColliders) { if (Containment.OnPack(c)) inPack = true; }
            float packTop = Containment.RestingTop();
            if (inPack)
                throw new RunStopException(4, "no free place to make a grain above the pack after " + nTrys + " tries: the container is too short for this many grains"
                    + " (the pack stands " + (packTop - scale.y).ToString("0.##", System.Globalization.CultureInfo.InvariantCulture)
                    + " above the rim). Use a taller container, fewer grains (Grain Count Goal) or Modify Scale Automatically = True");
            NoteSpawnFallback(nTrys);
        }

        return grainLocation;
    }
    // ==============================================================================================================================================
    public float GetVolume()
    {
        float volume =  scale.x * scale.z  * scale.y;
        return volume;
    }
    // ==============================================================================================================================================
    public override Vector3 GetScaleFromVolume(float grainVolume, float porosity)
    {
        //float expectedTotalVolume = grainVolume + porosity * grainVolume;
        float expectedTotalVolume = grainVolume / (1-porosity);
        //Debug.Log("Grain Volume + Porosity " + expectedTotalVolume);
        float scalingFactor = Mathf.Pow(expectedTotalVolume / GetVolume(), 1f/3f);
        //Debug.Log("scale " + scale);
        //Debug.Log("ScalingFactor " + scalingFactor);
        scale = scale * scalingFactor;
        return scale;
    }
    // ==============================================================================================================================================


}
