// The example at the top of unity/TakeTurnUnity.cs, pasted, so that it is known to compile.

using System.Collections.Generic;
using UnityEngine;

public class Player : MonoBehaviour { }

public class MyTakeTurn : TakeTurnUnity {
    public static readonly TakeTurnStick Move = new TakeTurnStick();
    public static readonly TakeTurnButton Jump = new TakeTurnButton();

    [RuntimeInitializeOnLoadMethod] static void Begin() => Join<MyTakeTurn>();

    protected override void Share(TakeTurnEndpoint game) {
        game.State = () => new Dictionary<string, object> { ["player"] = Find<Player>().transform.position };
        game.About["player"] = "y is up";
        game.AddStick("move", "Walk. Holds until changed. 0 stops", Move);
        game.AddButton("jump", "Jump, from the ground", Jump);
#if ENABLE_INPUT_SYSTEM
        game.AddButton("jump", "Jump, from the ground", Press(UnityEngine.InputSystem.Key.Space));
        game.AddStick("move", "Walk. Holds until changed. 0 stops", Walk(UnityEngine.InputSystem.Key.A, UnityEngine.InputSystem.Key.D));
#endif
    }
}
