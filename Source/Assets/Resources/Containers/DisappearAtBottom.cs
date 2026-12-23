using UnityEngine;

// Disappear At Bottom (a grain group's key): a grain of such a group that touches the container's bottom
// is hidden. On the container, added by BuildWorld.StartRun when it is made and a group has the key on:
// a collision callback makes the engine report contacts with the container, which costs time in every
// step, so a run without the key has none.
public class DisappearAtBottom : MonoBehaviour
{
    void OnCollisionEnter(Collision collision)
    {
        if (collision.contacts[0].thisCollider.tag == "ContainerBottom")
        {
            if (collision.gameObject.GetComponent<GrainOperations>().disappearAtBottom == true)
            {
                collision.gameObject.SetActive(false);
            }
        }
    }
}
