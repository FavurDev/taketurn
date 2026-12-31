// The few Unity types that unity/TakeTurnUnity.cs uses, with the signatures of Unity's documentation, so that it can be
// compiled here. Never shipped. Nothing in it works.

#pragma warning disable CS0067, CS0649, CS0660, CS0661

using System;

namespace UnityEngine {
    public class Object {
        public static implicit operator bool(Object one) => one is object;
        public static void DontDestroyOnLoad(Object target) { }
    }
    public class Component : Object { public Transform transform => null; }
    public class Transform : Component { public Vector3 position; }
    public class MonoBehaviour : Component { }
    public sealed class GameObject : Object {
        public GameObject(string name) { }
        public T AddComponent<T>() where T : Component => null;
        public T GetComponentInChildren<T>(bool includeInactive = false) => default;
    }
    public struct Vector3 { public float x, y, z; }
    public enum LogType { Error, Assert, Warning, Log, Exception }
    public static class Debug {
        public static void LogWarning(object message) { }
        public static void LogWarning(object message, Object context) { }
    }
    public static class Time { public static float timeScale { get; set; } }
    public static class Random { public static void InitState(int seed) { } }
    public static class Application {
        public delegate void LogCallback(string condition, string stackTrace, LogType type);
        public static event LogCallback logMessageReceived;
        public static bool runInBackground { get; set; }
        public static bool isEditor => false;
        public static string productName => "";
        public static string version => "";
        public static string unityVersion => "";
        public static string dataPath => "";
    }
    [AttributeUsage(AttributeTargets.Class)] public sealed class DefaultExecutionOrder : Attribute { public DefaultExecutionOrder(int order) { } }
    [AttributeUsage(AttributeTargets.Method)] public class RuntimeInitializeOnLoadMethodAttribute : Attribute { }
}

namespace UnityEngine.Events {
    public delegate void UnityAction<T0>(T0 arg0);
    public delegate void UnityAction<T0, T1>(T0 arg0, T1 arg1);
}

namespace UnityEngine.SceneManagement {
    public enum LoadSceneMode { Single, Additive }
    public struct LoadSceneParameters { public LoadSceneParameters(LoadSceneMode mode) { } }
    public struct Scene {
        public int buildIndex => 0;
        public string path => "";
        public GameObject[] GetRootGameObjects() => null;
    }
    public class SceneManager {
        public static event Events.UnityAction<Scene, LoadSceneMode> sceneLoaded;
        public static event Events.UnityAction<Scene> sceneUnloaded;
        public static Scene GetActiveScene() => default;
        public static void LoadScene(int sceneBuildIndex) { }
    }
}

#if UNITY_EDITOR
namespace UnityEditor {
    [AttributeUsage(AttributeTargets.Method, AllowMultiple = true)] public sealed class MenuItem : Attribute {
        public MenuItem(string itemName) { }
        public MenuItem(string itemName, bool isValidateFunction) { }
    }
    public sealed class Menu { public static void SetChecked(string menuPath, bool isChecked) { } }
    public sealed class EditorPrefs {
        public static bool GetBool(string key) => false;
        public static void SetBool(string key, bool value) { }
    }
}
namespace UnityEditor.SceneManagement {
    using UnityEngine.SceneManagement;
    public sealed class EditorSceneManager : SceneManager {
        public static Scene LoadSceneInPlayMode(string path, LoadSceneParameters parameters) => default;
    }
}
#endif

#if ENABLE_INPUT_SYSTEM
namespace UnityEngine.InputSystem {
    public enum Key { None, Space, A, D }
    public class InputDevice { }
    public class Keyboard : InputDevice { public static Keyboard current => null; }
    public class InputSettings : Object {
        public enum BackgroundBehavior { ResetAndDisableNonBackgroundDevices, ResetAndDisableAllDevices, IgnoreFocus }
        public enum EditorInputBehaviorInPlayMode { PointersAndKeyboardsRespectGameViewFocus, AllDevicesRespectGameViewFocus, AllDeviceInputAlwaysGoesToGameView }
        public BackgroundBehavior backgroundBehavior { get; set; }
        public EditorInputBehaviorInPlayMode editorInputBehaviorInPlayMode { get; set; }
    }
    public static class InputSystem {
        public static InputSettings settings { get; set; }
        public static TDevice AddDevice<TDevice>(string name = null) where TDevice : InputDevice => null;
        public static void QueueStateEvent<TState>(InputDevice device, TState state, double time = -1) where TState : struct, LowLevel.IInputStateTypeInfo { }
    }
}
namespace UnityEngine.InputSystem.LowLevel {
    public interface IInputStateTypeInfo { }
    public struct KeyboardState : IInputStateTypeInfo {
        public KeyboardState(params Key[] pressedKeys) { }
        public KeyboardState(bool imeSelected, params Key[] pressedKeys) { }
    }
}
#endif
