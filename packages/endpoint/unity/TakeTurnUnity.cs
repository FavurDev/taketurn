// TakeTurn endpoint 1.0.0 for Unity. MIT license. Does nothing unless the game is started with ?taketurn=1.
// Written for Unity 2021.3 and newer, from Unity's documentation. It has not run in the real Unity yet.
//
// Put this file and TakeTurnEndpoint.cs into Assets/TakeTurn, and a script of your own beside them. No scene changes:
//
//     using System.Collections.Generic;
//     using UnityEngine;
//
//     public class MyTakeTurn : TakeTurnUnity {
//         public static readonly TakeTurnStick Move = new TakeTurnStick();
//         public static readonly TakeTurnButton Jump = new TakeTurnButton();
//
//         [RuntimeInitializeOnLoadMethod] static void Begin() => Join<MyTakeTurn>();
//
//         protected override void Share(TakeTurnEndpoint game) {
//             game.State = () => new Dictionary<string, object> { ["player"] = Find<Player>().transform.position };
//             game.About["player"] = "y is up";
//             game.AddStick("move", "Walk. Holds until changed. 0 stops", Move);
//             game.AddButton("jump", "Jump, from the ground", Jump);
//         }
//     }
//
// The old Input class cannot be pressed from code, so your input code asks both: Input.GetKey(KeyCode.Space) ||
// MyTakeTurn.Jump.Down. With the Input System it need not change: give AddButton a Press(Key.Space) and AddStick a
// Walk(Key.A, Key.D), and TakeTurn presses those keys. A "reset" that you do not add loads the active scene again.
//
// In the editor, tick Tools > TakeTurn and press Play. A development build starts with MyGame.exe ?taketurn=1.
// Any other build has none of this. The title of a Unity window cannot be changed from the game. So when two windows of
// one program have the same title, and the host asks for a mark, a warning says so and it asks again every second.

using System.Collections;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.SceneManagement;
#if UNITY_EDITOR
using UnityEditor;
using UnityEditor.SceneManagement;
#endif
#if ENABLE_INPUT_SYSTEM
using UnityEngine.InputSystem;
using UnityEngine.InputSystem.LowLevel;
#endif

[DefaultExecutionOrder(-10000)] // before the game reads its input
public abstract class TakeTurnUnity : MonoBehaviour {
    readonly Dictionary<System.Type, Component> _found = new Dictionary<System.Type, Component>();
    TakeTurnEndpoint _game;
    bool _loading, _ranInBackground;
    int _seed;

    /// <summary>Say here what the game shares: State, About, AddAction, AddButton, AddStick, AddTool.</summary>
    protected abstract void Share(TakeTurnEndpoint game);

    /// <summary>Starts it when somebody asked for it, on an object of its own that lives through every scene.</summary>
    protected static void Join<T>() where T : TakeTurnUnity {
#if UNITY_EDITOR
        if (!EditorPrefs.GetBool(Switch) && !TakeTurnEndpoint.Wanted) return;
#elif DEVELOPMENT_BUILD
        if (!TakeTurnEndpoint.Wanted) return;
#endif
#if UNITY_EDITOR || DEVELOPMENT_BUILD
        var place = new GameObject("TakeTurn");
        DontDestroyOnLoad(place);
        place.AddComponent<T>();
#endif
    }

    /// <summary>The T of the active scene. It is looked for once in every scene, so State may ask in every frame.</summary>
    protected T Find<T>() where T : Component {
        if (_found.TryGetValue(typeof(T), out var known) && known) return (T)known;
        var one = SceneManager.GetActiveScene().GetRootGameObjects().Select(root => root.GetComponentInChildren<T>(true)).FirstOrDefault(found => found);
        _found[typeof(T)] = one;
        return one;
    }

    // OnEnable and not Awake: Unity calls it again when scripts were compiled during Play, and by then _game is gone.
    void OnEnable() {
        _game = new TakeTurnEndpoint(Application.productName, Application.version) {
            // The host finds the window by a part of its title. The editor's main window has Unity's version in it.
            Title = () => Application.isEditor ? "Unity " + Application.unityVersion : Application.productName,
            Ready = () => !_loading,
            Log = Debug.LogWarning,
        };
        _game.AddTool("reset", "Load the scene again. The same seed gives the same UnityEngine.Random", LoadAgain, ("seed", 1));
        Share(_game);
        _ranInBackground = Application.runInBackground;
        Application.runInBackground = true; // the agent's own window has the focus
        Application.logMessageReceived += OnLog;
        SceneManager.sceneUnloaded += OnUnloaded;
        SceneManager.sceneLoaded += OnLoaded;
        ListenWithoutFocus(true);
        _game.Start(true); // Join has checked that somebody asked
    }

    void OnDisable() {
        _game.Stop();
        ListenWithoutFocus(false);
        SceneManager.sceneLoaded -= OnLoaded;
        SceneManager.sceneUnloaded -= OnUnloaded;
        Application.logMessageReceived -= OnLog;
        Application.runInBackground = _ranInBackground;
    }

    void Update() => _game.Frame(); // Unity calls it while Time.timeScale is 0, too

    /// <summary>Unity catches every error of a script, and the game plays on. This is where it says so.</summary>
    void OnLog(string message, string stack, LogType type) {
        if (type != LogType.Exception) return;
        var own = string.Join("\n", stack.Split('\n').Where(line => line.Replace('\\', '/').Contains("Assets/")));
        _game.Crashed(message, TakeTurnEndpoint.Where(own == "" ? stack : own));
    }

    IEnumerator LoadAgain(TakeTurnArgs args) {
        var scene = SceneManager.GetActiveScene();
        if (Application.isEditor ? scene.path == "" : scene.buildIndex < 0) {
            yield return new Dictionary<string, object> { ["error"] = "this scene is not saved or not in the build list, so the game needs a reset of its own" };
            yield break;
        }
        _loading = true;
        _seed = args.Whole("seed");
        Time.timeScale = 1;
#if UNITY_EDITOR // in the editor a scene need not be in the build list
        EditorSceneManager.LoadSceneInPlayMode(scene.path, new LoadSceneParameters(LoadSceneMode.Single));
#else
        SceneManager.LoadScene(scene.buildIndex);
#endif
        while (_loading) yield return null; // Unity has called every Start before the next Update
    }

    // The old scene may still have used the random numbers in its last frame. So set the seed when it is gone.
    void OnUnloaded(Scene scene) {
        if (_loading) Random.InitState(_seed);
    }

    void OnLoaded(Scene scene, LoadSceneMode mode) => _loading = false;

#if ENABLE_INPUT_SYSTEM
    readonly HashSet<Key> _keys = new HashSet<Key>();
    InputSettings.BackgroundBehavior _background;
#if UNITY_EDITOR
    InputSettings.EditorInputBehaviorInPlayMode _inPlayMode;
#endif

    /// <summary>For AddButton: it holds this key of the keyboard.</summary>
    protected TakeTurnButton Press(Key key) => new TakeTurnButton { Changed = down => Hold(key, down) };

    /// <summary>For AddStick: it holds these keys. A key knows no half way. up is for z over 0.</summary>
    protected TakeTurnStick Walk(Key left, Key right, Key down = Key.None, Key up = Key.None) => new TakeTurnStick {
        Changed = (x, z) => {
            Hold(left, x < 0);
            Hold(right, x > 0);
            Hold(down, z < 0);
            Hold(up, z > 0);
        },
    };

    void Hold(Key key, bool down) {
        if (key == Key.None || !(down ? _keys.Add(key) : _keys.Remove(key))) return;
        InputSystem.QueueStateEvent(Keyboard.current ?? InputSystem.AddDevice<Keyboard>(), new KeyboardState(_keys.ToArray()));
    }

    /// <summary>Without this the Input System turns the keyboard off while another window has the focus.</summary>
    void ListenWithoutFocus(bool on) {
        if (on) _background = InputSystem.settings.backgroundBehavior;
        InputSystem.settings.backgroundBehavior = on ? InputSettings.BackgroundBehavior.IgnoreFocus : _background;
#if UNITY_EDITOR
        if (on) _inPlayMode = InputSystem.settings.editorInputBehaviorInPlayMode;
        InputSystem.settings.editorInputBehaviorInPlayMode =
            on ? InputSettings.EditorInputBehaviorInPlayMode.AllDeviceInputAlwaysGoesToGameView : _inPlayMode;
#endif
    }
#else
    void ListenWithoutFocus(bool on) { }
#endif

#if UNITY_EDITOR
    const string Item = "Tools/TakeTurn";
    static string Switch => "TakeTurn " + Application.dataPath; // the editor keeps one list for all projects

    [MenuItem(Item)]
    static void Toggle() => EditorPrefs.SetBool(Switch, !EditorPrefs.GetBool(Switch));

    [MenuItem(Item, true)]
    static bool ShowTick() {
        Menu.SetChecked(Item, EditorPrefs.GetBool(Switch));
        return true;
    }
#endif
}
