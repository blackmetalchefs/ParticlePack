using UnityEngine;
using System.Collections;

public class ContainerOperations : MonoBehaviour {

    public Vector3 scale = new Vector3(1, 1, 1);
    public GameObject Lid;
    public GameObject Bottom;
    public float lidSpeed = .001f;
    public float containerDynamicFriction = 0.6f;
    public float containerStaticFriction = 0.6f;
    public float containerBounciness = 0f;
    public PhysicMaterialCombine containerFrictionCombine = PhysicMaterialCombine.Average;
    public PhysicMaterialCombine containerBounceCombine = PhysicMaterialCombine.Average;
    public float bufferLength = 0f;
    public Rock rock;

    //===================================================================
    // Use this for initialization
    void Start () {

    }
    // ==============================================================================================================================================
    // Update is called once per frame
    void Update () {
        
        if (Input.GetKeyUp(KeyCode.L) == true)
        {
            Lid.SetActive(!Lid.activeSelf);
            rock.WakeUp();

        }

        if (Input.GetKey(KeyCode.End))
        {
            float movement = scale.y * .001f;
            Vector3 newPosition = Lid.GetComponent<Transform>().localPosition;
            newPosition.y = newPosition.y - movement;
            Lid.GetComponent<Transform>().localPosition = newPosition;
            rock.WakeUp();
        }

        if (Input.GetKey(KeyCode.Home))
        {
            float movement = scale.y * .001f;
            Vector3 newPosition = Lid.GetComponent<Transform>().localPosition;
            newPosition.y = newPosition.y + movement;
            Lid.GetComponent<Transform>().localPosition = newPosition;
            rock.WakeUp();
        }

    }
    // ==============================================================================================================================================
    public Vector3 getInitialCameraPosition()
    {
        float cameraHight = .8f * scale.y + scale.y;
        float cameraZposition = scale.z - 3.5f*scale.z;
        return new Vector3(0, cameraHight, cameraZposition);
    }
    // ==============================================================================================================================================
    public Vector3 getInitialLookLocation()
    {
       return new Vector3(0, scale.y / 2, 0);
    }
    // ==============================================================================================================================================
    public PhysicMaterial buildPhysicsMaterial(float dynamicFriction, float staticFriction, float bounciness, PhysicMaterialCombine frictionCombine, PhysicMaterialCombine bounceCombine)
    {
        PhysicMaterial physicsMaterial = new PhysicMaterial();
        physicsMaterial.dynamicFriction = dynamicFriction;
        physicsMaterial.staticFriction = staticFriction;
        physicsMaterial.bounciness = bounciness;
        physicsMaterial.frictionCombine = frictionCombine;
        physicsMaterial.bounceCombine = bounceCombine;
        return physicsMaterial;
    }
    // ==============================================================================================================================================
    public void setContainerScale(Vector3 newScale)
    {
        scale = newScale;
    }
    // ==============================================================================================================================================
    public Vector3 getContainerScale(Vector3 newScale)
    {
        return scale;
    }
    // ==============================================================================================================================================
    public void applyContainerScale()
    {
        gameObject.transform.localScale = scale;
    }
    //===================================================================

    // Disappear At Bottom: DisappearAtBottom.cs, added to the container only when a grain group has it
    // (a collision callback here would make the engine report every grain's contact with the container)


    // Polyhedron and Clump grains made at the last place tried, with falling grains near it (the spawn
    // search found no free place; CylinderOperations, BoxOperations): the first is logged when it
    // happens, the count at each save (BuildWorld)
    public static int SpawnFallbacks = 0;
    protected static void NoteSpawnFallback(int tries)
    {
        if (SpawnFallbacks == 0)
            Debug.Log("Spawn search: no free place for a Polyhedron or Clump grain after " + tries + " tries; it is made at the last place tried, where only falling grains are near (counted at the save)");
        SpawnFallbacks++;
    }

    // Overides
    public virtual Vector3 getNewLocation(GameObject grainPrefab) { return new Vector3(); }
    public virtual Vector3  GetScaleFromVolume(float grainVolume, float porosity){return new Vector3();}
    // ==============================================================================================================================================
    public  void SetVisibility(bool isVisible)
    {
        int nChildren = gameObject.transform.childCount;
        for (int i = 0; i < nChildren; i++)
        {
            MeshRenderer shown = gameObject.transform.GetChild(i).gameObject.GetComponent<MeshRenderer>();
            if (shown != null) shown.enabled = isVisible;   // the invisible wall above the rim has none

        }
    }
    // ==============================================================================================================================================


}


